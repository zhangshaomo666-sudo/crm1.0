"""CRM tool writes use the authenticated HTTP API."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from backend.core.clock import normalize_utc


WRITE_UNCONFIRMED = "写入结果未确认，请先查询客户档案或跟进记录，避免重复提交"


class RemoteToolError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FollowupClient:
    def __init__(self, user_id: str, switch_token: str | None = None):
        base = os.getenv("CRM_API_BASE_URL", "http://192.168.3.10:8000").strip().rstrip("/")
        try:
            parts = urlsplit(base)
            valid = parts.scheme in {"http", "https"} and parts.hostname and parts.port != 0
        except ValueError:
            valid = False
        if not valid or parts.username or parts.password or parts.query or parts.fragment or any(ord(c) < 33 for c in base):
            raise RemoteToolError("CONFIGURATION_ERROR", "CRM_API_BASE_URL 必须为有效的 HTTP(S) 后端根地址")
        self.base = base
        self.user_id = user_id
        self.switch_token = switch_token
        self.switch_token_id = None
        self.opener = build_opener(NoRedirect())
        self.now = datetime.now(UTC)

    def request(self, path: str, *, query: dict | None = None, body: dict | None = None,
                method: str | None = None, expected_status: int = 201, confirmed: bool = False):
        encoded = urlencode(query) if query else ""
        url = self.base + path + ("?" + encoded if encoded else "")
        headers = {"Accept": "application/json", "X-User-Id": self.user_id, "X-Client-Source": "ai_skill"}
        if self.switch_token:
            headers["X-Demo-Switch-Token"] = self.switch_token
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if confirmed:
            headers["X-Confirm-Create"] = "true"
        request = Request(url, data=data, headers=headers, method=method or ("POST" if data is not None else "GET"))
        try:
            with self.opener.open(request, timeout=10) as response:
                if body is not None and response.status != expected_status:
                    raise RemoteToolError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
                content_type = response.headers.get_content_type()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    message = WRITE_UNCONFIRMED if body is not None else "后端未返回 JSON"
                    raise RemoteToolError("INVALID_RESPONSE", message)
                raw = response.read(5 * 1024 * 1024 + 1)
                if len(raw) > 5 * 1024 * 1024:
                    raise RemoteToolError("INVALID_RESPONSE", WRITE_UNCONFIRMED if body is not None else "后端响应过大")
                if response.headers.get("Date"):
                    try:
                        self.now = parsedate_to_datetime(response.headers["Date"]).astimezone(UTC)
                    except (ValueError, TypeError, OverflowError):
                        pass
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise RemoteToolError("INVALID_RESPONSE", WRITE_UNCONFIRMED if body is not None else "后端响应格式错误")
                if path == "/api/me":
                    self.switch_token_id = response.headers.get("X-Demo-Switch-Token-Id")
                return result
        except HTTPError as exc:
            if 300 <= exc.code < 400:
                raise RemoteToolError("REDIRECT_REFUSED", "后端重定向被拒绝，请配置最终 API 地址") from exc
            code = {401: "AUTHENTICATION_REQUIRED", 403: "FORBIDDEN", 404: "NOT_FOUND",
                    409: "DUPLICATE_CUSTOMER", 422: "INVALID_ARGUMENT"}.get(exc.code, "HTTP_ERROR")
            if body is not None and exc.code >= 500:
                raise RemoteToolError("HTTP_ERROR", WRITE_UNCONFIRMED) from exc
            message = f"HTTP {exc.code}"
            try:
                detail = json.loads(exc.read(65536).decode("utf-8")).get("detail")
                if isinstance(detail, str):
                    message = detail
            except (ValueError, UnicodeError, AttributeError):
                pass
            raise RemoteToolError(code, message) from exc
        except (URLError, OSError, HTTPException) as exc:
            message = WRITE_UNCONFIRMED if body is not None else "无法连接 CRM 后端"
            raise RemoteToolError("NETWORK_ERROR", message) from exc
        except (ValueError, UnicodeError) as exc:
            message = WRITE_UNCONFIRMED if body is not None else "后端返回的 JSON 无法解析"
            raise RemoteToolError("INVALID_RESPONSE", message) from exc

    def append_followup(self, customer_id: str, payload: dict):
        response = self.request(f"/api/customers/{quote(customer_id, safe='')}/followups", body=payload)
        if (not isinstance(response.get("log_id"), str) or not response["log_id"].strip()
                or response.get("customer_id") != customer_id
                or response.get("operator_id") != self.user_id
                or any(response.get(key) != value for key, value in payload.items() if key != "followup_at")
                or ("followup_at" in payload and not self.same_time(response.get("followup_at"), payload["followup_at"]))):
            raise RemoteToolError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
        return response

    def create_customer(self, payload: dict):
        matches = self.request("/api/customers/check-duplicate", query={
            "name": payload["customer_name"], "phone": payload["contact_info"],
        })
        if not isinstance(matches.get("items"), list) or type(matches.get("has_hidden_match")) is not bool:
            raise RemoteToolError("INVALID_RESPONSE", "查重结果未确认，无法新建")
        if matches["items"] or matches["has_hidden_match"]:
            raise RemoteToolError("DUPLICATE_CUSTOMER", "检测到重复客户名称或联系方式，请核对现有档案")
        response = self.request("/api/customers", body=payload, confirmed=True)
        return self.confirm_customer(response, "create_customer", payload)

    def update_customer(self, customer_id: str, payload: dict):
        response = self.request(f"/api/customers/{quote(customer_id, safe='')}", body=payload,
                                method="PATCH", expected_status=200)
        return self.confirm_customer(response, "update_customer", payload, customer_id)

    def confirm_customer(self, response: dict, action: str, payload: dict, customer_id: str | None = None):
        returned_id = response.get("customer_id")
        receipt = {"action": action, "customer_id": returned_id, "actor_id": self.user_id, "fields": sorted(payload)}
        if (not isinstance(returned_id, str) or not returned_id.strip()
                or (customer_id is not None and returned_id != customer_id)
                or response.get("write_confirmation") != receipt
                or (action == "create_customer" and (
                    response.get("created_by_id") != self.user_id
                    or response.get("owner_id") != (payload.get("owner_id") or self.user_id)
                    or response.get("customer_name") != payload["customer_name"]
                    or (payload.get("last_followup_at") is not None
                        and not self.same_time(response.get("last_followup_at"), payload["last_followup_at"]))
                ))):
            raise RemoteToolError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
        return response

    @staticmethod
    def same_time(actual, expected):
        try:
            return normalize_utc(datetime.fromisoformat(actual)) == normalize_utc(datetime.fromisoformat(expected))
        except (ValueError, TypeError, OverflowError):
            return False

    def customer_id(self, customer_id: str | None, customer_name: str | None) -> str:
        if customer_id is not None:
            return customer_id
        offset, matches = 0, []
        while True:
            page = self.request("/api/customers", query={"keyword": customer_name, "offset": offset, "limit": 200})
            rows, total = page.get("items"), page.get("total")
            if not isinstance(rows, list) or not isinstance(total, int):
                raise RemoteToolError("INVALID_RESPONSE", "客户列表响应格式错误")
            matches.extend(row["customer_id"] for row in rows if row.get("customer_name") == customer_name)
            if len(matches) > 1:
                raise RemoteToolError("INVALID_ARGUMENT", "存在多个同名可见客户，请使用 customer_id 查询")
            offset += len(rows)
            if not rows or offset >= total:
                break
        if not matches:
            raise RemoteToolError("NOT_FOUND", "未找到可见客户")
        return matches[0]
