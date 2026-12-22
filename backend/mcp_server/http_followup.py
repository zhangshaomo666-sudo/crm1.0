"""The sole AI mutation path: append a follow-up through authenticated HTTP."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class RemoteToolError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FollowupClient:
    def __init__(self, user_id: str):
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
        self.opener = build_opener(NoRedirect())
        self.now = datetime.now(UTC)

    def request(self, path: str, *, query: dict | None = None, body: dict | None = None):
        encoded = urlencode(query) if query else ""
        url = self.base + path + ("?" + encoded if encoded else "")
        headers = {"Accept": "application/json", "X-User-Id": self.user_id, "X-Client-Source": "ai_skill"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        try:
            with self.opener.open(request, timeout=10) as response:
                if body is not None and response.status != 201:
                    raise RemoteToolError("INVALID_RESPONSE", "写入结果未确认，请先查询客户跟进记录，避免重复提交")
                content_type = response.headers.get_content_type()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "后端未返回 JSON"
                    raise RemoteToolError("INVALID_RESPONSE", message)
                raw = response.read(5 * 1024 * 1024 + 1)
                if len(raw) > 5 * 1024 * 1024:
                    raise RemoteToolError("INVALID_RESPONSE", "后端响应过大")
                if response.headers.get("Date"):
                    try:
                        self.now = parsedate_to_datetime(response.headers["Date"]).astimezone(UTC)
                    except (ValueError, TypeError, OverflowError):
                        pass
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise RemoteToolError("INVALID_RESPONSE", "后端响应格式错误")
                return result
        except HTTPError as exc:
            if 300 <= exc.code < 400:
                raise RemoteToolError("REDIRECT_REFUSED", "后端重定向被拒绝，请配置最终 API 地址") from exc
            code = {401: "AUTHENTICATION_REQUIRED", 403: "FORBIDDEN", 404: "NOT_FOUND", 422: "INVALID_ARGUMENT"}.get(exc.code, "HTTP_ERROR")
            if body is not None and exc.code >= 500:
                raise RemoteToolError("HTTP_ERROR", "写入结果未确认，请先查询客户跟进记录，避免重复提交") from exc
            message = f"HTTP {exc.code}"
            try:
                detail = json.loads(exc.read(65536).decode("utf-8")).get("detail")
                if isinstance(detail, str):
                    message = detail
            except (ValueError, UnicodeError, AttributeError):
                pass
            raise RemoteToolError(code, message) from exc
        except (URLError, OSError, HTTPException) as exc:
            message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "无法连接 CRM 后端"
            raise RemoteToolError("NETWORK_ERROR", message) from exc
        except (ValueError, UnicodeError) as exc:
            message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "后端返回的 JSON 无法解析"
            raise RemoteToolError("INVALID_RESPONSE", message) from exc

    def append_followup(self, customer_id: str, payload: dict):
        response = self.request(f"/api/customers/{quote(customer_id, safe='')}/followups", body=payload)
        if (not isinstance(response.get("log_id"), str) or not response["log_id"].strip()
                or response.get("customer_id") != customer_id
                or response.get("operator_id") != self.user_id
                or any(response.get(key) != value for key, value in payload.items())):
            raise RemoteToolError("INVALID_RESPONSE", "写入结果未确认，请先查询客户跟进记录，避免重复提交")
        return response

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
