"""Transport-independent tool dispatch, identity, and JSON result envelopes."""

from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
import logging
import os
from typing import Any

from pydantic import BaseModel, ValidationError as InputValidationError
from sqlalchemy.exc import SQLAlchemyError

from backend import services
from backend.core.clock import BUSINESS_TIMEZONE_NAME, BUSINESS_TZ, business_today
from backend.core.config import Settings, get_settings
from backend.core.database import create_db_engine, make_session_factory
from backend.core.errors import (
    AuthenticationError, ForbiddenError, NotFoundError, ValidationError,
)
from backend.core.identity import SWITCH_TOKEN_PATTERN, require_ai_user
from backend.core.rbac import role_policy
from backend.models import User
from backend.schemas.ai_tools import (
    AddFollowupInput, CreateCustomerInput, DetailInput, OverdueInput, PipelineInput, RecentInput, SearchInput,
    UpdateCustomerInput,
)
from backend.mcp_server.http_followup import FollowupClient, RemoteToolError


logger = logging.getLogger(__name__)
TOOL_INPUTS: dict[str, type[BaseModel]] = {
    "list_recent_customers": RecentInput,
    "search_customers": SearchInput,
    "get_customer_detail": DetailInput,
    "get_overdue_followups": OverdueInput,
    "get_pipeline_summary": PipelineInput,
    "add-followup": AddFollowupInput,
    "create-customer": CreateCustomerInput,
    "update-customer": UpdateCustomerInput,
}


def json_ready(value: Any) -> Any:
    """Preserve decimal precision and mark stored naive datetimes as UTC."""
    if isinstance(value, Enum):
        return json_ready(value.value)
    if isinstance(value, datetime):
        utc = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return utc.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    return value


def error_result(code: str, message: str, context: dict | None = None) -> dict:
    result = {"ok": False, "error": {"code": code, "message": message}}
    if context is not None:
        result["context"] = context
    return result


def identity_context(actor: User) -> dict:
    policy = role_policy(actor)
    return {
        "user_id": actor.user_id, "name": actor.name, "role": actor.role,
        "department_id": actor.department_id, "scope": policy.name if policy else "无业务访问权限",
        "as_of_date": business_today().isoformat(), "timezone": BUSINESS_TIMEZONE_NAME,
    }


class ToolRuntime:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.engine = create_db_engine(self.settings, read_only=True)
        self.session_factory = make_session_factory(self.engine)

    def close(self) -> None:
        self.engine.dispose()

    def execute(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict:
        context = None
        try:
            model = TOOL_INPUTS.get(tool_name)
            if model is None:
                return error_result("INVALID_ARGUMENT", "未知 CRM 工具")
            payload = model.model_validate(arguments or {})
            selected_id = (
                payload.user_id if payload.user_id is not None
                else os.getenv("CRM_USER_ID") or self.settings.crm_demo_user_id or self.settings.ai_default_user_id
            )
            token = os.getenv("CRM_SWITCH_TOKEN") or None
            if token and not SWITCH_TOKEN_PATTERN.fullmatch(token):
                raise ForbiddenError("短时切换令牌格式无效")
            if tool_name in {"add-followup", "create-customer", "update-customer"}:
                if not self.settings.demo_auth_enabled:
                    raise AuthenticationError("演示身份认证未开启")
                if not selected_id or not selected_id.strip():
                    raise AuthenticationError("无效的演示身份")
                remote = FollowupClient(selected_id.strip(), token)
                actor = remote.request("/api/me")
                if actor.get("user_id") != selected_id.strip() or not isinstance(actor.get("role"), str):
                    raise RemoteToolError("INVALID_RESPONSE", "后端身份响应与请求不一致")
                context = {
                    "user_id": actor["user_id"], "name": actor.get("name"), "role": actor["role"],
                    "scope": actor["role"], "timezone": BUSINESS_TIMEZONE_NAME,
                    "as_of_date": remote.now.astimezone(BUSINESS_TZ).date().isoformat(),
                }
                if remote.switch_token_id:
                    context["authentication"] = {"method": "switch_token", "token_id": remote.switch_token_id}
                if isinstance(payload, CreateCustomerInput):
                    if not actor.get("permissions", {}).get("can_create_customer"):
                        raise ForbiddenError("当前角色不能通过 AI 新建客户")
                    data = remote.create_customer(payload.customer.model_dump(mode="json", exclude_unset=True))
                elif isinstance(payload, UpdateCustomerInput):
                    data = remote.update_customer(payload.customer_id, payload.changes.model_dump(mode="json", exclude_unset=True))
                else:
                    customer_id = remote.customer_id(payload.customer_id, payload.customer_name)
                    body = json_ready(payload.model_dump(exclude={"customer_id", "customer_name", "user_id"}, exclude_none=True))
                    data = remote.append_followup(customer_id, body)
                return {"ok": True, "context": context, "data": data}
            with self.session_factory() as session:
                actor = require_ai_user(session, self.settings, selected_id, token)
                context = identity_context(actor)
                if token_id := session.info.get("switch_token_id"):
                    context["authentication"] = {"method": "switch_token", "token_id": token_id}
                # Keep schema values (enums and DateRange) intact for services.
                kwargs = {
                    name: getattr(payload, name)
                    for name in type(payload).model_fields if name != "user_id"
                }
                if tool_name == "get_customer_detail":
                    kwargs["history_limit"] = 5
                handler = getattr(services, tool_name)
                data = handler(session, actor, **kwargs)
                return json_ready({"ok": True, "context": context, "data": data})
        except AuthenticationError as exc:
            return error_result("AUTHENTICATION_REQUIRED", str(exc))
        except RemoteToolError as exc:
            return error_result(exc.code, str(exc), context)
        except ForbiddenError as exc:
            return error_result("FORBIDDEN", str(exc), context)
        except NotFoundError as exc:
            return error_result("NOT_FOUND", str(exc), context)
        except ValidationError as exc:
            return error_result("INVALID_ARGUMENT", str(exc), context)
        except InputValidationError as exc:
            # Omit raw input and internal documentation URLs from error output.
            details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc']) or 'arguments'}: {item['msg']}"
                for item in exc.errors(include_input=False, include_url=False)
            )
            return error_result("INVALID_ARGUMENT", details, context)
        except SQLAlchemyError:
            logger.exception("CRM tool database operation failed")
            return error_result("STORAGE_ERROR", "数据库不可用，请检查配置并先初始化数据库", context)
        except Exception:
            logger.exception("Unexpected CRM tool error")
            return error_result("INTERNAL_ERROR", "工具执行失败，请查看服务诊断日志", context)


@contextmanager
def open_runtime(settings: Settings | None = None):
    runtime = ToolRuntime(settings)
    try:
        yield runtime
    finally:
        runtime.close()
