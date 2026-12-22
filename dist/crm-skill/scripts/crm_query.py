#!/usr/bin/env python3
"""CRM query and controlled follow-up client. Python 3.9+; standard library only."""

import argparse
from datetime import date, datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import socket
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_RESPONSE_BYTES = 5 * 1024 * 1024
SCOPES = {
    "decision_maker": "全公司客户",
    "company_leader": "全公司客户",
    "department_manager": "本部门及下属子部门客户",
    "salesperson": "本人负责及显式协作客户；协作客户只读且隐藏金额",
    "presales_support": "需要支持且指派给本人的客户；隐藏金额",
    "marketing": "本人录入的线索；隐藏金额",
    "system_admin": "仅系统配置，无业务数据权限",
}


class QueryError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise QueryError("INVALID_ARGUMENT", message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the identity header to another destination.
        return None


def integer_between(low, high):
    def parse(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError("应为 %s 到 %s 的整数" % (low, high))
        return number
    return parse


def boolean(value):
    if value.lower() not in {"true", "false"}:
        raise argparse.ArgumentTypeError("仅支持 true 或 false")
    return value.lower()


def make_parser():
    parser = Parser(description="通过 HTTP 查询和追加权限内客户跟进，输出一个 JSON 对象")

    def common(target):
        target.add_argument("--user-id", default=argparse.SUPPRESS,
                            help="演示用户 ID；默认环境变量 CRM_USER_ID，未配置时 sales_a")
        target.add_argument("--timeout", type=float, default=argparse.SUPPRESS,
                            help="单次 HTTP 超时秒数，默认 10，范围 1–120")

    common(parser)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, description, page=False):
        item = commands.add_parser(name, help=description)
        common(item)
        if page:
            item.add_argument("--limit", type=integer_between(1, 200), default=15)
            item.add_argument("--offset", type=integer_between(0, 2**31 - 1), default=0)
        return item

    recent = command("list_recent_customers", "最近 N 天跟进客户", True)
    recent.add_argument("--days", type=integer_between(1, 3650), default=7)
    recent.add_argument("--customer-type", choices=["代理", "项目", "C端"])
    recent.add_argument("--priority", choices=["高", "中", "低"])

    search = command("search_customers", "权限内筛选客户", True)
    search.add_argument("--keyword")
    search.add_argument("--stage", choices=["初次接触", "需求沟通", "方案报价", "谈判跟进", "合作细节", "成交", "搁置", "流失"])
    search.add_argument("--owner-name", help="负责人完整姓名，精确匹配")
    search.add_argument("--need-support", type=boolean)

    detail = command("get_customer_detail", "客户主档与最近 5 条跟进")
    selector = detail.add_mutually_exclusive_group(required=True)
    selector.add_argument("--customer-id")
    selector.add_argument("--customer-name", help="完整客户名称，精确匹配")

    overdue = command("get_overdue_followups", "至少逾期 N 天的未终态客户", True)
    overdue.add_argument("--days-overdue", type=integer_between(1, 3650), default=1)

    pipeline = command("get_pipeline_summary", "权限内的客户分组汇总")
    pipeline.add_argument("--dimension", choices=["owner", "stage", "type"], default="stage")
    pipeline.add_argument("--start-date", help="UTC 日期 YYYY-MM-DD，包含当日")
    pipeline.add_argument("--end-date", help="UTC 日期 YYYY-MM-DD，包含当日")
    followup = command("add-followup", "追加跟进，仅支持内容、方式、结果及阶段/下次日期")
    selector = followup.add_mutually_exclusive_group(required=True)
    selector.add_argument("--customer-id")
    selector.add_argument("--customer-name", help="完整客户名称，精确匹配")
    followup.add_argument("--content", required=True)
    followup.add_argument("--method", "--followup-method", dest="followup_method", required=True,
                          choices=["线上会议", "拜访", "来访", "微信", "电话", "邮件"])
    followup.add_argument("--result", required=True,
                          choices=["有意向", "实质性洽谈", "需再跟进", "暂无意向", "成交", "搁置", "流失"])
    followup.add_argument("--stage", dest="stage_after", choices=["初次接触", "需求沟通", "方案报价", "谈判跟进", "合作细节", "成交", "搁置", "流失"])
    followup.add_argument("--next-date", dest="next_followup_at", help="下次跟进日期 YYYY-MM-DD")
    return parser


def validate_base_url(value):
    value = value.strip().rstrip("/")
    try:
        parts = urlsplit(value)
        valid = parts.scheme in {"http", "https"} and parts.hostname and parts.port != 0
    except ValueError:
        valid = False
    if (not valid or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or any(ord(char) < 33 for char in value)):
        raise QueryError("CONFIGURATION_ERROR", "CRM_API_BASE_URL 必须是无账号、查询串或片段的 HTTP(S) 地址")
    return value


def resolve_base_url():
    """Environment overrides a local, unbundled config next to this script."""
    configured = os.environ.get("CRM_API_BASE_URL")
    if configured and configured.strip():
        return validate_base_url(configured)
    config_file = Path(__file__).resolve().with_name("config.json")
    if config_file.exists():
        try:
            if config_file.stat().st_size > 65536:
                raise ValueError("configuration too large")
            config = json.loads(config_file.read_text(encoding="utf-8-sig"))
            configured = config.get("api_base_url") if isinstance(config, dict) else None
            if not isinstance(configured, str) or not configured.strip():
                raise ValueError("api_base_url missing")
        except (OSError, ValueError) as exc:
            raise QueryError("CONFIGURATION_ERROR", "scripts/config.json 必须为包含 api_base_url 的有效 JSON") from exc
        return validate_base_url(configured)
    return "http://192.168.3.10:8000"


class Client:
    def __init__(self, base_url, user_id, timeout):
        self.base_url = validate_base_url(base_url)
        self.user_id = user_id
        self.timeout = timeout
        self.opener = build_opener(NoRedirect())
        self.now = datetime.now(timezone.utc)
        self.time_source = "client_clock"

    def get(self, path, parameters=None):
        return self.request(path, parameters)

    def add_followup(self, customer_id, payload):
        # The only write URL is constructed here; no arbitrary methods or paths.
        response = self.request("/api/customers/" + quote(customer_id, safe="") + "/followups", body=payload)
        if (not isinstance(response.get("log_id"), str) or not response["log_id"].strip()
                or response.get("customer_id") != customer_id
                or response.get("operator_id") != self.user_id
                or any(response.get(key) != value for key, value in payload.items())):
            raise QueryError("INVALID_RESPONSE", "写入结果未确认，请先查询客户跟进记录，避免重复提交")
        return response

    def request(self, path, parameters=None, body=None):
        query = urlencode({key: value for key, value in (parameters or {}).items() if value is not None})
        url = self.base_url + path + (("?" + query) if query else "")
        headers = {"Accept": "application/json", "X-User-Id": self.user_id, "X-Client-Source": "ai_skill"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if body is not None and response.status != 201:
                    raise QueryError("INVALID_RESPONSE", "写入结果未确认，请先查询客户跟进记录，避免重复提交")
                content_type = response.headers.get_content_type()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "后端未返回 JSON，检查 API 地址或代理配置"
                    raise QueryError("INVALID_RESPONSE", message)
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise QueryError("INVALID_RESPONSE", "后端响应过大，请缩小查询范围或分页")
                if response.headers.get("Date"):
                    try:
                        server_time = parsedate_to_datetime(response.headers["Date"])
                        self.now = server_time.astimezone(timezone.utc)
                        self.time_source = "server_date_header"
                    except (TypeError, ValueError, OverflowError):
                        pass
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise QueryError("INVALID_RESPONSE", "后端响应格式不正确")
                return result
        except HTTPError as exc:
            if 300 <= exc.code < 400:
                raise QueryError("REDIRECT_REFUSED", "API 返回重定向，请直接配置最终后端地址") from exc
            code = {401: "AUTHENTICATION_REQUIRED", 403: "FORBIDDEN", 404: "NOT_FOUND",
                    422: "INVALID_ARGUMENT"}.get(exc.code, "HTTP_ERROR")
            if body is not None and exc.code >= 500:
                raise QueryError("HTTP_ERROR", "写入结果未确认，请先查询客户跟进记录，避免重复提交") from exc
            message = "HTTP %s" % exc.code
            try:
                detail = json.loads(exc.read(MAX_RESPONSE_BYTES).decode("utf-8")).get("detail")
                if isinstance(detail, str):
                    message = detail
            except (ValueError, AttributeError, UnicodeError):
                pass
            if exc.code == 404:
                message = "未找到可见记录或 API 路径不存在"
            raise QueryError(code, message) from exc
        except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError, HTTPException) as exc:
            message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "无法连接 CRM 后端或请求超时，请检查地址、网络及后端服务"
            raise QueryError("NETWORK_ERROR", message) from exc
        except (json.JSONDecodeError, UnicodeError) as exc:
            message = "写入结果未确认，请先查询客户跟进记录，避免重复提交" if body is not None else "后端返回的 JSON 无法解析"
            raise QueryError("INVALID_RESPONSE", message) from exc


def iso_time(value):
    return value.isoformat().replace("+00:00", "Z")


def pipeline_period(args):
    if (args.start_date is None) != (args.end_date is None):
        raise QueryError("INVALID_ARGUMENT", "start-date 与 end-date 必须同时提供")
    if args.start_date is None:
        return None
    try:
        start, end = date.fromisoformat(args.start_date), date.fromisoformat(args.end_date)
    except ValueError as exc:
        raise QueryError("INVALID_ARGUMENT", "日期必须为 YYYY-MM-DD") from exc
    if start > end:
        raise QueryError("INVALID_ARGUMENT", "开始日期不能晚于结束日期")
    return start, end


def customer_by_name(client, name):
    offset, matches = 0, []
    while True:
        page = client.get("/api/customers", {"keyword": name, "limit": 200, "offset": offset})
        rows = page.get("items")
        total = page.get("total")
        if not isinstance(rows, list) or not isinstance(total, int):
            raise QueryError("INVALID_RESPONSE", "客户列表响应格式不正确")
        matches.extend(row for row in rows if row.get("customer_name") == name)
        if len(matches) > 1:
            raise QueryError("INVALID_ARGUMENT", "存在多个同名可见客户，请使用 customer_id 查询")
        offset += len(rows)
        if not rows or offset >= total:
            break
    if not matches:
        raise QueryError("NOT_FOUND", "未找到可见客户")
    return matches[0]["customer_id"]


def execute(client, args):
    now = client.now
    if args.command == "add-followup":
        customer_id = args.customer_id or customer_by_name(client, args.customer_name)
        payload = {"content": args.content.strip(), "followup_method": args.followup_method, "result": args.result}
        if args.stage_after is not None:
            payload["stage_after"] = args.stage_after
        if args.next_followup_at is not None:
            payload["next_followup_at"] = args.next_followup_at
        return client.add_followup(customer_id, payload)
    if args.command == "get_customer_detail":
        value = args.customer_id if args.customer_id is not None else args.customer_name
        if not value or not value.strip():
            raise QueryError("INVALID_ARGUMENT", "客户 ID 或名称不能为空")
        customer_id = args.customer_id or customer_by_name(client, args.customer_name)
        data = client.get("/api/customers/" + quote(customer_id, safe=""))
        if not isinstance(data.get("followup_logs"), list):
            raise QueryError("INVALID_RESPONSE", "客户跟进响应格式不正确")
        data["followup_logs"] = data["followup_logs"][:5]
        return data
    if args.command == "get_pipeline_summary":
        filters, period = {}, None
        parsed_period = pipeline_period(args)
        if parsed_period is not None:
            start, end = parsed_period
            period = {"start": start.isoformat(), "end": end.isoformat()}
            filters = {
                "last_followup_from": iso_time(datetime.combine(start, time.min, timezone.utc)),
                "last_followup_to": iso_time(datetime.combine(end, time.max, timezone.utc)),
            }
        summary = client.get("/api/dashboard/summary", filters)
        data = {"dimension": args.dimension, "items": summary["by_" + args.dimension],
                "total_customers": summary["total_customers"], "date_range": period,
                "date_basis": "last_followup_at"}
        if "estimated_amount_total" in summary:
            data["estimated_amount_total"] = summary["estimated_amount_total"]
        return data
    filters = {"limit": args.limit, "offset": args.offset}
    if args.command == "list_recent_customers":
        filters.update({"customer_type": args.customer_type, "priority": args.priority,
                        "last_followup_from": iso_time(now - timedelta(days=args.days)),
                        "last_followup_to": iso_time(now)})
    elif args.command == "search_customers":
        filters.update({"keyword": args.keyword, "stage": args.stage,
                        "owner_name": args.owner_name, "need_support": args.need_support})
    else:
        filters.update({"overdue": "true", "next_followup_on_or_before":
                        (now.date() - timedelta(days=args.days_overdue)).isoformat()})
    data = client.get("/api/customers", filters)
    if args.command == "list_recent_customers":
        data["period"] = {"start": filters["last_followup_from"], "end": filters["last_followup_to"]}
    return data


def main(argv=None):
    context = None
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = make_parser().parse_args(argv)
        if args.command == "get_pipeline_summary":
            pipeline_period(args)
        if args.command in {"get_customer_detail", "add-followup"}:
            selected = args.customer_id if args.customer_id is not None else args.customer_name
            if not selected or not selected.strip():
                raise QueryError("INVALID_ARGUMENT", "客户 ID 或名称不能为空")
        if args.command == "add-followup":
            if not args.content.strip() or len(args.content.strip()) > 10000:
                raise QueryError("INVALID_ARGUMENT", "跟进内容不能为空且不能超过 10000 字")
            if args.next_followup_at is not None:
                try:
                    args.next_followup_at = date.fromisoformat(args.next_followup_at).isoformat()
                except ValueError as exc:
                    raise QueryError("INVALID_ARGUMENT", "下次跟进日期必须为 YYYY-MM-DD") from exc
        user_id = getattr(args, "user_id", os.environ.get("CRM_USER_ID") or "sales_a").strip()
        if not user_id:
            raise QueryError("AUTHENTICATION_REQUIRED", "请通过 --user-id 或 CRM_USER_ID 配置演示身份")
        if len(user_id) > 36 or not user_id.isascii() or any(ord(char) < 33 for char in user_id):
            raise QueryError("INVALID_ARGUMENT", "演示用户 ID 必须为 1–36 个无空白 ASCII 字符")
        timeout = getattr(args, "timeout", 10.0)
        if not math.isfinite(timeout) or not 1 <= timeout <= 120:
            raise QueryError("INVALID_ARGUMENT", "timeout 必须在 1 到 120 秒之间")
        client = Client(resolve_base_url(), user_id, timeout)
        actor = client.get("/api/me")
        if actor.get("user_id") != user_id or actor.get("role") not in SCOPES:
            raise QueryError("INVALID_RESPONSE", "后端返回的身份与当前请求不一致")
        context = {"user_id": user_id, "name": actor.get("name"), "role": actor["role"],
                   "scope": SCOPES[actor["role"]], "as_of_date": client.now.date().isoformat(),
                   "timezone": "UTC", "time_source": client.time_source}
        data = execute(client, args)
        result = {"ok": True, "context": context, "data": data}
    except QueryError as exc:
        result = {"ok": False, "error": {"code": exc.code, "message": str(exc)}}
        if context is not None:
            result["context"] = context
    except (KeyError, TypeError, AttributeError) as exc:
        result = {"ok": False, "error": {"code": "INVALID_RESPONSE", "message": "后端响应字段不完整或类型不正确"}}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
