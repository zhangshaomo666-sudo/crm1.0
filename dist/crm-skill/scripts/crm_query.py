#!/usr/bin/env python3
"""CRM query and controlled write client. Python 3.9+; standard library only."""

import argparse
from datetime import date, datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import socket
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

BUSINESS_TIMEZONE_NAME = "Asia/Shanghai"
BUSINESS_TZ = timezone(timedelta(hours=8), name=BUSINESS_TIMEZONE_NAME)


MAX_RESPONSE_BYTES = 5 * 1024 * 1024
CUSTOMER_FIELDS = {
    "customer_name", "customer_type", "contact_name", "contact_info", "source_channel",
    "stage", "priority", "start_date", "estimated_amount", "need_support",
    "support_detail", "support_assignee_id", "next_followup_at", "remark",
    "delivery_status", "high_priority_tags", "high_priority_note", "contract_amount", "received_amount", "extra_fields",
}
CREATE_REQUIRED = {"customer_name", "customer_type", "contact_name", "contact_info", "source_channel"}
WRITE_UNCONFIRMED = "写入结果未确认，请先查询客户档案或跟进记录，避免重复提交"
MULTI_FILTERS = ("customer_type", "stage", "priority", "high_priority_tags", "owner_id")
BOARD_FILTERS = ("board", "delivery_status")


class QueryError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise QueryError("INVALID_ARGUMENT", re.sub(r"tok_[A-Za-z0-9_-]+", "[令牌已隐藏]", message))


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
    parser = Parser(description="通过 HTTP 查询客户、跟进和审计日志，或受控写入客户与跟进")

    def common(target):
        target.add_argument("--user-id", default=argparse.SUPPRESS,
                            help="演示用户 ID；默认环境变量 CRM_USER_ID，未配置时 sales_a")
        target.add_argument("--switch-token", default=argparse.SUPPRESS, help="当前操作的 CRM 短时切换令牌")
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

    def customer_filters(item):
        for field in MULTI_FILTERS:
            item.add_argument("--" + field.replace("_", "-"), action="append", help="可重复传参或以逗号分隔")
        item.add_argument("--board", help="板块代码或名称，见 meta-schema")
        item.add_argument("--delivery-status", help="启用的子状态代码或名称，见 meta-schema")

    command("meta-schema", "读取当前 CRM 模板、可选词汇和账号权限")
    recent = command("list_recent_customers", "最近 N 天跟进客户", True)
    recent.add_argument("--days", type=integer_between(1, 3650), default=7)
    customer_filters(recent)

    search = command("search_customers", "权限内筛选客户", True)
    search.add_argument("--keyword")
    customer_filters(search)
    search.add_argument("--owner-name", help="负责人完整姓名，精确匹配")
    search.add_argument("--need-support", type=boolean)

    detail = command("get_customer_detail", "客户主档与最近 5 条跟进")
    selector = detail.add_mutually_exclusive_group(required=True)
    selector.add_argument("--customer-id")
    selector.add_argument("--customer-name", help="完整客户名称，精确匹配")

    overdue = command("get_overdue_followups", "至少逾期 N 天的未终态客户", True)
    overdue.add_argument("--days-overdue", type=integer_between(1, 3650), default=1)
    customer_filters(overdue)

    pipeline = command("get_pipeline_summary", "权限内的客户分组汇总")
    pipeline.add_argument("--dimension", choices=["owner", "stage", "type"], default="stage")
    pipeline.add_argument("--start-date", help="UTC 日期 YYYY-MM-DD，包含当日")
    pipeline.add_argument("--end-date", help="UTC 日期 YYYY-MM-DD，包含当日")
    customer_filters(pipeline)
    growth = command("growth-trends", "查询当前模板启用的签约及回款趋势")
    growth.add_argument("--granularity", choices=["week", "month", "quarter", "year"], default="month")
    growth.add_argument("--period", help="ISO 周 YYYY-Www、月 YYYY-MM、季 YYYY-Qn、年 YYYY；留空查当前周期")
    customer_filters(growth)
    audit = command("audit-logs", "只读查询授权范围内的客户审计日志", True)
    audit.add_argument("--days", type=integer_between(1, 3650), help="最近 N 个 UTC 自然日，含当天")
    audit.add_argument("--start-date", help="UTC 开始日期 YYYY-MM-DD，与 --end-date 同用")
    audit.add_argument("--end-date", help="UTC 结束日期 YYYY-MM-DD，包含当日")
    audit.add_argument("--source", choices=["web", "ai_skill"])
    audit.add_argument("--action", help="操作类型，如 update_customer")
    audit.add_argument("--keyword", help="匹配操作人、客户名称或摘要")
    followup = command("add-followup", "追加跟进，仅支持内容、方式、结果及阶段/下次日期")
    selector = followup.add_mutually_exclusive_group(required=True)
    selector.add_argument("--customer-id")
    selector.add_argument("--customer-name", help="完整客户名称，精确匹配")
    followup.add_argument("--content", required=True)
    followup.add_argument("--method", "--followup-method", dest="followup_method", required=True,
                          choices=["线上会议", "拜访", "来访", "微信", "电话", "邮件"])
    followup.add_argument("--result", required=True,
                          choices=["有意向", "实质性洽谈", "需再跟进", "暂无意向", "成交", "搁置", "流失"])
    followup.add_argument("--stage", dest="stage_after", help="阶段代码或名称，见 meta-schema")
    followup.add_argument("--next-date", dest="next_followup_at", help="下次跟进日期 YYYY-MM-DD")
    followup.add_argument("--followup-at", help="本次跟进时间（ISO 8601，未带时区按 UTC）")
    create = command("create-customer", "查重后新建客户档案")
    create.add_argument("--data", required=True, help="使用 API 字段名的 JSON 对象")
    create.add_argument("--confirm", action="store_true", required=True, help="显式确认创建")
    edit = command("update-customer", "按 ID 编辑客户白名单字段")
    edit.add_argument("--customer-id", required=True)
    edit.add_argument("--data", required=True, help="只传需要更新的白名单字段 JSON 对象")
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
    def __init__(self, base_url, user_id, timeout, switch_token=None):
        self.base_url = validate_base_url(base_url)
        self.user_id = user_id
        self.timeout = timeout
        self.switch_token = switch_token
        self.authentication_mode = None
        self.switch_token_id = None
        self.opener = build_opener(NoRedirect())
        self.now = datetime.now(timezone.utc)
        self.time_source = "client_clock"

    def get(self, path, parameters=None):
        return self.request(path, parameters)

    def add_followup(self, customer_id, payload):
        response = self.request("/api/customers/" + quote(customer_id, safe="") + "/followups", body=payload)
        if (not isinstance(response.get("log_id"), str) or not response["log_id"].strip()
                or response.get("customer_id") != customer_id
                or response.get("operator_id") != self.user_id
                or any(response.get(key) != value for key, value in payload.items() if key != "followup_at")
                or ("followup_at" in payload and not same_time(response.get("followup_at"), payload["followup_at"]))):
            raise QueryError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
        return response

    def create_customer(self, payload, *, confirmed):
        if not confirmed:
            raise QueryError("INVALID_ARGUMENT", "新建客户必须显式确认")
        matches = self.get("/api/customers/check-duplicate", {
            "name": payload["customer_name"], "phone": payload["contact_info"],
        })
        if not isinstance(matches.get("items"), list) or type(matches.get("has_hidden_match")) is not bool:
            raise QueryError("INVALID_RESPONSE", "查重结果未确认，无法新建")
        if matches["items"] or matches["has_hidden_match"]:
            raise QueryError("DUPLICATE_CUSTOMER", "检测到重复客户名称或联系方式，请核对现有档案")
        response = self.request("/api/customers", body=payload, confirmed=True)
        return self.confirm_customer(response, "create_customer", payload)

    def update_customer(self, customer_id, payload):
        path = "/api/customers/" + quote(customer_id, safe="")
        response = self.request(path, body=payload, method="PATCH", expected_status=200)
        return self.confirm_customer(response, "update_customer", payload, customer_id)

    def confirm_customer(self, response, action, payload, customer_id=None):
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
                        and not same_time(response.get("last_followup_at"), payload["last_followup_at"]))
                ))):
            raise QueryError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
        return response

    def request(self, path, parameters=None, body=None, *, method=None, expected_status=201, confirmed=False):
        query = urlencode({key: value for key, value in (parameters or {}).items() if value is not None}, doseq=True)
        url = self.base_url + path + (("?" + query) if query else "")
        headers = {"Accept": "application/json", "X-User-Id": self.user_id, "X-Client-Source": "ai_skill"}
        if self.switch_token is not None:
            headers["X-Demo-Switch-Token"] = self.switch_token
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if confirmed:
            headers["X-Confirm-Create"] = "true"
        request = Request(url, data=data, headers=headers, method=method or ("POST" if body is not None else "GET"))
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if body is not None and response.status != expected_status:
                    raise QueryError("INVALID_RESPONSE", WRITE_UNCONFIRMED)
                content_type = response.headers.get_content_type()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    message = WRITE_UNCONFIRMED if body is not None else "后端未返回 JSON，检查 API 地址或代理配置"
                    raise QueryError("INVALID_RESPONSE", message)
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise QueryError("INVALID_RESPONSE", WRITE_UNCONFIRMED if body is not None else "后端响应过大，请缩小查询范围或分页")
                if response.headers.get("Date"):
                    try:
                        server_time = parsedate_to_datetime(response.headers["Date"])
                        self.now = server_time.astimezone(timezone.utc)
                        self.time_source = "server_date_header"
                    except (TypeError, ValueError, OverflowError):
                        pass
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise QueryError("INVALID_RESPONSE", WRITE_UNCONFIRMED if body is not None else "后端响应格式不正确")
                if path == "/api/me":
                    self.authentication_mode = response.headers.get("X-CRM-AI-Auth")
                    self.switch_token_id = response.headers.get("X-Demo-Switch-Token-Id")
                return result
        except HTTPError as exc:
            if 300 <= exc.code < 400:
                raise QueryError("REDIRECT_REFUSED", "API 返回重定向，请直接配置最终后端地址") from exc
            code = {401: "AUTHENTICATION_REQUIRED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "DUPLICATE_CUSTOMER",
                    422: "INVALID_ARGUMENT"}.get(exc.code, "HTTP_ERROR")
            if body is not None and exc.code >= 500:
                raise QueryError("HTTP_ERROR", WRITE_UNCONFIRMED) from exc
            message = "HTTP %s" % exc.code
            try:
                detail = json.loads(exc.read(MAX_RESPONSE_BYTES).decode("utf-8")).get("detail")
                if isinstance(detail, str):
                    message = detail.replace(self.switch_token, "[令牌已隐藏]") if self.switch_token else detail
            except (ValueError, AttributeError, UnicodeError):
                pass
            if exc.code == 404:
                message = "未找到可见记录或 API 路径不存在"
            raise QueryError(code, message) from exc
        except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError, HTTPException) as exc:
            message = WRITE_UNCONFIRMED if body is not None else "无法连接 CRM 后端或请求超时，请检查地址、网络及后端服务"
            raise QueryError("NETWORK_ERROR", message) from exc
        except (json.JSONDecodeError, UnicodeError) as exc:
            message = WRITE_UNCONFIRMED if body is not None else "后端返回的 JSON 无法解析"
            raise QueryError("INVALID_RESPONSE", message) from exc


def iso_time(value):
    return value.isoformat().replace("+00:00", "Z")


def utc_timestamp(value):
    if not isinstance(value, str) or not re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}", value):
        raise ValueError("timestamp")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def same_time(actual, expected):
    try:
        return utc_timestamp(actual) == utc_timestamp(expected)
    except (ValueError, OverflowError):
        return False


def parse_timestamp(value):
    try:
        return iso_time(utc_timestamp(value))
    except (ValueError, OverflowError) as exc:
        raise QueryError("INVALID_ARGUMENT", "跟进时间必须是有效 ISO 8601 日期时间") from exc


def date_range(args):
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


def customer_payload(raw, *, create):
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise QueryError("INVALID_ARGUMENT", "--data 必须是 JSON 对象") from exc
    if not isinstance(data, dict) or not data:
        raise QueryError("INVALID_ARGUMENT", "--data 必须是非空 JSON 对象")
    allowed = CUSTOMER_FIELDS | ({"last_followup_at"} if create else set())
    if data.keys() - allowed:
        raise QueryError("INVALID_ARGUMENT", "--data 包含白名单以外的字段")
    if create and any(not isinstance(data.get(key), str) or not data[key].strip() for key in CREATE_REQUIRED):
        raise QueryError("INVALID_ARGUMENT", "新建客户须提供名称、类型、联系人、联系方式及来源")
    payload = {key: value.strip() if isinstance(value, str) else value for key, value in data.items()}
    if payload.get("last_followup_at") is not None:
        payload["last_followup_at"] = parse_timestamp(payload["last_followup_at"])
    return payload


def execute(client, args):
    now = client.now
    if args.command == "meta-schema":
        return client.get("/api/meta/schema")
    if args.command == "audit-logs":
        period = date_range(args)
        if args.days is not None:
            today = now.astimezone(BUSINESS_TZ).date()
            period = (today - timedelta(days=args.days - 1), today)
        filters = {"source": args.source, "action": args.action, "keyword": args.keyword,
                   "limit": args.limit, "offset": args.offset}
        if period is not None:
            start, end = period
            filters["created_from"] = iso_time(datetime.combine(start, time.min, BUSINESS_TZ).astimezone(timezone.utc))
            filters["created_to"] = iso_time(datetime.combine(end, time.max, BUSINESS_TZ).astimezone(timezone.utc))
        data = client.get("/api/audit-logs", filters)
        data["date_range"] = {"start": period[0].isoformat(), "end": period[1].isoformat()} if period else None
        return data
    if args.command == "create-customer":
        return client.create_customer(args.payload, confirmed=args.confirm)
    if args.command == "update-customer":
        return client.update_customer(args.customer_id, args.payload)
    if args.command == "add-followup":
        customer_id = args.customer_id or customer_by_name(client, args.customer_name)
        payload = {"content": args.content.strip(), "followup_method": args.followup_method, "result": args.result}
        if args.stage_after is not None:
            payload["stage_after"] = args.stage_after
        if args.next_followup_at is not None:
            payload["next_followup_at"] = args.next_followup_at
        if args.followup_at is not None:
            payload["followup_at"] = args.followup_at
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
        filters = {key: getattr(args, key) for key in MULTI_FILTERS + BOARD_FILTERS}
        period = None
        parsed_period = date_range(args)
        if parsed_period is not None:
            start, end = parsed_period
            period = {"start": start.isoformat(), "end": end.isoformat()}
            filters.update({
                "last_followup_from": iso_time(datetime.combine(start, time.min, BUSINESS_TZ).astimezone(timezone.utc)),
                "last_followup_to": iso_time(datetime.combine(end, time.max, BUSINESS_TZ).astimezone(timezone.utc)),
            })
        summary = client.get("/api/dashboard/summary", filters)
        data = {"dimension": args.dimension, "items": summary["by_" + args.dimension],
                "total_customers": summary["total_customers"], "date_range": period,
                "date_basis": "last_followup_at"}
        for field in ("estimated_amount_total", "closed_amount_total", "received_amount_total",
                      "pending_amount_total", "collection_rate", "won_count", "lost_count"):
            if field in summary:
                data[field] = summary[field]
        return data
    filters = {key: getattr(args, key) for key in MULTI_FILTERS + BOARD_FILTERS}
    if args.command == "growth-trends":
        return client.get("/api/dashboard/growth-trends", {**filters, "granularity": args.granularity, "period": args.period})
    filters.update(limit=args.limit, offset=args.offset)
    if args.command == "list_recent_customers":
        filters.update({"last_followup_from": iso_time(now - timedelta(days=args.days)),
                        "last_followup_to": iso_time(now)})
    elif args.command == "search_customers":
        filters.update({"keyword": args.keyword,
                        "owner_name": args.owner_name, "need_support": args.need_support})
    else:
        filters.update({"overdue": "true", "next_followup_on_or_before":
                        (now.astimezone(BUSINESS_TZ).date() - timedelta(days=args.days_overdue)).isoformat()})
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
        if args.command in {"create-customer", "update-customer"}:
            args.payload = customer_payload(args.data, create=args.command == "create-customer")
        if args.command == "update-customer":
            args.customer_id = args.customer_id.strip()
            if not 1 <= len(args.customer_id) <= 36:
                raise QueryError("INVALID_ARGUMENT", "客户 ID 必须为 1–36 个字符")
        if args.command in {"get_pipeline_summary", "audit-logs"}:
            period = date_range(args)
            if args.command == "audit-logs" and args.days is not None and period is not None:
                raise QueryError("INVALID_ARGUMENT", "--days 不能与 --start-date / --end-date 同用")
        if args.command in {"get_customer_detail", "add-followup"}:
            selected = args.customer_id if args.customer_id is not None else args.customer_name
            if not selected or not selected.strip():
                raise QueryError("INVALID_ARGUMENT", "客户 ID 或名称不能为空")
        if args.command == "add-followup":
            if not args.content.strip() or len(args.content.strip()) > 10000:
                raise QueryError("INVALID_ARGUMENT", "跟进内容不能为空且不能超过 10000 字")
            if args.followup_at is not None:
                args.followup_at = parse_timestamp(args.followup_at)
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
        switch_token = getattr(args, "switch_token", os.environ.get("CRM_SWITCH_TOKEN") or None)
        if user_id != "sales_a" and not switch_token:
            raise QueryError("FORBIDDEN", "非默认 AI 身份需要通过 --switch-token 提供有效的短时切换令牌")
        if switch_token is not None and not re.fullmatch(r"tok_[A-Za-z0-9_-]{43}", switch_token):
            raise QueryError("FORBIDDEN", "短时切换令牌格式无效")
        timeout = getattr(args, "timeout", 10.0)
        if not math.isfinite(timeout) or not 1 <= timeout <= 120:
            raise QueryError("INVALID_ARGUMENT", "timeout 必须在 1 到 120 秒之间")
        client = Client(resolve_base_url(), user_id, timeout, switch_token)
        actor = client.get("/api/me")
        if actor.get("user_id") != user_id or not isinstance(actor.get("role"), str):
            raise QueryError("INVALID_RESPONSE", "后端返回的身份与当前请求不一致")
        authentication = {"method": "default"}
        if client.authentication_mode == "switch_token":
            try:
                token_id = str(UUID(client.switch_token_id))
            except (ValueError, TypeError, AttributeError) as exc:
                raise QueryError("INVALID_RESPONSE", "后端未返回有效的切换令牌编号") from exc
            authentication = {"method": "switch_token", "token_id": token_id}
        elif user_id != "sales_a" and client.authentication_mode != "default":
            raise QueryError("FORBIDDEN", "后端未确认短时令牌切换")
        context = {"user_id": user_id, "name": actor.get("name"), "role": actor["role"],
                   "scope": actor.get("job_title") or actor["role"], "as_of_date": client.now.astimezone(BUSINESS_TZ).date().isoformat(),
                   "timezone": BUSINESS_TIMEZONE_NAME, "time_source": client.time_source, "authentication": authentication}
        if args.command == "create-customer" and not actor.get("permissions", {}).get("can_create_customer"):
            raise QueryError("FORBIDDEN", "当前角色不能通过 AI 新建客户")
        data = execute(client, args)
        if args.command == "audit-logs":
            context["scope"] = "客户审计日志（字段按后端权限返回）"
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
