from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from backend.api.dependencies import ClientSource, CurrentUser, CustomerWriter, DbSession, DemoUserId, resolve_user
from backend.models import AuditLog, Customer, FollowupLog, User
from backend.core.clock import utc_now
from backend.core.product_config import get_product
from backend.core.rbac import can_assign_customer, can_create_customer, can_view_amount, can_view_audit_logs, permitted
from backend.schemas import (
    CurrentUserRead, CustomerCreate, CustomerFilters, CustomerUpdate, FollowupCreate, UserRead,
)
from backend.schemas.customer import CustomerListQuery, GrowthQuery
from backend.schemas.dicts import DictMigrate, DictStatusChange
from backend.schemas.user import DirectoryUserRead
from backend.schemas.assignment import CustomerAssignment
from backend.services import (
    add_followup,
    get_customer_detail,
    get_dashboard_summary,
    list_customers,
    create_customer,
    update_customer,
)
from backend.services.audit import list_audit_logs
from backend.services.customer_admin import check_duplicates, update_assignment
from backend.services.exports import audit_export_rows, csv_chunks, customer_export_rows
from backend.services.dashboard import get_growth_trends
from backend.services.dict_governance import admin_dict_items, filter_options, migrate_dict_item, toggle_dict_item_status
from backend.services.metadata import configuration, tool_schema


router = APIRouter(prefix="/api")


def csv_response(headers, rows, title):
    filename = f"{title}_{utc_now():%Y%m%d_%H%M%S}.csv"
    return StreamingResponse(csv_chunks(headers, rows), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@router.get("/health", tags=["健康检查"])
def api_health(session: DbSession):
    try:
        session.execute(text("SELECT 1"))
        counts = {name: session.scalar(select(func.count()).select_from(model))
                  for name, model in (("users", User), ("customers", Customer), ("followups", FollowupLog), ("audit_logs", AuditLog))}
        return {"status": "ok", "database": {"status": "connected"}, "counts": counts}
    except SQLAlchemyError:
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": {"status": "unavailable"}})


@router.get("/users", response_model=list[DirectoryUserRead], tags=["演示身份"])
def demo_users(request: Request, session: DbSession, response: Response, source: ClientSource = "web", user_id: DemoUserId = None):
    response.headers["Cache-Control"] = "no-store"
    if not request.app.state.settings.demo_auth_enabled:
        raise HTTPException(status_code=403, detail="演示身份切换器未开启")
    if source == "ai_skill":
        resolve_user(request, session, source, user_id)
    policies = {role.code: role for role in get_product(session).roles}
    return [{**UserRead.model_validate(user).model_dump(),
             "job_title": policies[user.role].name, "actions": policies[user.role].permissions}
            for user in session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.user_id))
            if user.role in policies]


@router.get("/departments", tags=["组织"])
def departments(session: DbSession, actor: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return [{"department_id": row.code, "name": row.name, "parent_id": row.parent_code}
            for row in get_product(session).items("department")]


@router.get("/meta/config", tags=["元数据"])
def meta_config(session: DbSession, actor: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return configuration(session, actor)


@router.get("/meta/schema", tags=["元数据"])
def meta_schema(session: DbSession, actor: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return tool_schema(session, actor)


@router.get("/me", response_model=CurrentUserRead, tags=["演示身份"])
def current_user(actor: CustomerWriter, session: DbSession, request: Request,
                 response: Response, source: ClientSource = "web"):
    if source == "ai_skill":
        token_id = session.info.get("switch_token_id")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-CRM-AI-Auth"] = (
            "switch_token" if token_id else
            "default" if actor.user_id == request.app.state.settings.ai_default_user_id else "legacy"
        )
        if token_id:
            response.headers["X-Demo-Switch-Token-Id"] = token_id
    result = UserRead.model_validate(actor).model_dump()
    if policy := next((role for role in get_product(session).roles if role.code == actor.role), None):
        result["job_title"] = policy.name
    result["permissions"] = {
        "can_create_customer": can_create_customer(actor), "can_view_amount": can_view_amount(actor),
        "can_view_audit_logs": can_view_audit_logs(actor),
        "can_assign_customer": can_assign_customer(actor),
        "can_export": get_product(session).features.enable_export and permitted(actor, "export"),
    }
    return result


@router.get("/customers", tags=["客户"])
def customers(
    session: DbSession,
    actor: CurrentUser,
    filters: Annotated[CustomerListQuery, Query()],
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    return list_customers(session, actor, filters, filters.offset, filters.limit)


@router.post("/customers", status_code=201, tags=["客户"])
def new_customer(
    payload: CustomerCreate, session: DbSession, actor: CustomerWriter, source: ClientSource = "web",
    confirmed: Annotated[bool, Header(alias="X-Confirm-Create")] = False,
):
    return create_customer(session, actor, payload, source=source, confirmed=confirmed)


@router.get("/customers/check-duplicate", tags=["客户"])
def duplicate_customers(session: DbSession, actor: CurrentUser,
                        name: Annotated[str | None, Query(max_length=200)] = None,
                        phone: Annotated[str | None, Query(max_length=200)] = None,
                        exclude_id: Annotated[str | None, Query(max_length=36)] = None):
    return check_duplicates(session, actor, name=name, phone=phone, exclude_id=exclude_id)


@router.get("/customers/filter-options", tags=["客户"])
def customer_filter_options(session: DbSession, actor: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return filter_options(session, actor)


@router.get("/admin/dicts", tags=["字典治理"])
def list_admin_dicts(session: DbSession, actor: CurrentUser, response: Response, source: ClientSource = "web"):
    response.headers["Cache-Control"] = "no-store"
    return admin_dict_items(session, actor, source=source)


@router.patch("/admin/dicts/{dict_type}/{code}/status", tags=["字典治理"])
def patch_dict_status(
    dict_type: str,
    code: str,
    payload: DictStatusChange,
    session: DbSession,
    actor: CurrentUser,
    source: ClientSource = "web",
):
    return toggle_dict_item_status(session, actor, dict_type, code, payload.enabled, source=source)


@router.post("/admin/dicts/migrate", tags=["字典治理"])
def post_dict_migrate(
    payload: DictMigrate,
    session: DbSession,
    actor: CurrentUser,
    source: ClientSource = "web",
):
    return migrate_dict_item(session, actor, payload.dict_type, payload.source_code, payload.target_code, source=source)


@router.get("/customers/export", tags=["客户"])
def export_customers(session: DbSession, actor: CurrentUser, filters: Annotated[CustomerListQuery, Query()]):
    headers, rows = customer_export_rows(session, actor, filters)
    return csv_response(headers, rows, "客户列表")


@router.get("/customers/{customer_id}", tags=["客户"])
def customer_detail(customer_id: str, session: DbSession, actor: CurrentUser):
    return get_customer_detail(session, actor, customer_id)


@router.patch("/customers/{customer_id}", tags=["客户"])
def patch_customer(customer_id: str, payload: CustomerUpdate, session: DbSession, actor: CustomerWriter, source: ClientSource = "web"):
    return update_customer(session, actor, customer_id, payload, source=source)


@router.patch("/customers/{customer_id}/assignment", tags=["客户"])
def assign_customer(customer_id: str, payload: CustomerAssignment, session: DbSession, actor: CurrentUser,
                    source: ClientSource = "web"):
    return update_assignment(session, actor, customer_id, payload, source=source)


@router.post("/customers/{customer_id}/followups", status_code=201, tags=["跟进"])
def create_followup(
    customer_id: str, payload: FollowupCreate, session: DbSession, actor: CurrentUser, source: ClientSource = "web"
):
    return add_followup(session, actor, customer_id, payload, source=source)


@router.get("/dashboard/summary", tags=["看板"])
def dashboard_summary(
    session: DbSession,
    actor: CurrentUser,
    filters: Annotated[CustomerFilters, Query()],
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    return get_dashboard_summary(session, actor, filters)


@router.get("/dashboard/growth-trends", tags=["看板"])
def growth_trends(session: DbSession, actor: CurrentUser, filters: Annotated[GrowthQuery, Query()], response: Response):
    response.headers["Cache-Control"] = "no-store"
    return get_growth_trends(session, actor, filters.granularity, filters, period=filters.period)


@router.get("/audit-logs", tags=["审计"])
def audit_logs(
    session: DbSession,
    actor: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    source: Annotated[Literal["web", "ai_skill"] | None, Query()] = None,
    action: Annotated[str | None, Query(max_length=50)] = None,
    keyword: Annotated[str | None, Query(max_length=200)] = None,
    created_from: Annotated[datetime | None, Query(description="操作时间起点（包含，未带时区时按 UTC）")] = None,
    created_to: Annotated[datetime | None, Query(description="操作时间终点（包含，未带时区时按 UTC）")] = None,
):
    return list_audit_logs(session, actor, offset=offset, limit=limit, source=source, action=action,
                           keyword=keyword, created_from=created_from, created_to=created_to)


@router.get("/audit-logs/export", tags=["审计"])
def export_audit_logs(session: DbSession, actor: CurrentUser,
                      source: Annotated[Literal["web", "ai_skill"] | None, Query()] = None,
                      action: Annotated[str | None, Query(max_length=50)] = None,
                      keyword: Annotated[str | None, Query(max_length=200)] = None,
                      offset: Annotated[int, Query(ge=0)] = 0,
                      limit: Annotated[int, Query(ge=1, le=200)] = 20):
    headers, rows = audit_export_rows(session, actor, source=source, action=action, keyword=keyword)
    return csv_response(headers, rows, "审计日志")
