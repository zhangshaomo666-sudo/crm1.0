"""CLI: python -m backend.mcp_server.crm_cli <tool> [options]."""

import argparse
import json
import logging
from pathlib import Path
import sys

# Also allow an absolute script path from a client's arbitrary working directory.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pydantic import ValidationError as ConfigurationError
from sqlalchemy.exc import SQLAlchemyError

from backend.mcp_server.runtime import error_result, open_runtime


class ArgumentError(Exception):
    pass


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def parse_bool(value: str) -> bool:
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    raise argparse.ArgumentTypeError("expected true or false")


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(description="CRM 查询与受控写入；stdout 输出结构化 JSON")
    parser.add_argument("--user-id", default=argparse.SUPPRESS, help="演示账号；默认 CRM_DEMO_USER_ID")
    commands = parser.add_subparsers(dest="tool", required=True)

    def command(name: str, help_text: str, paginated: bool = False):
        item = commands.add_parser(name, help=help_text)
        item.add_argument("--user-id", default=argparse.SUPPRESS, help="演示账号；默认 CRM_DEMO_USER_ID")
        if paginated:
            item.add_argument("--limit", type=int, default=15)
            item.add_argument("--offset", type=int, default=0)
        return item

    recent = command("list_recent_customers", "最近 N 天跟进的客户", True)
    recent.add_argument("--days", type=int, default=7)
    recent.add_argument("--customer-type", choices=["代理商", "B端", "G端", "渠道", "C端"])
    recent.add_argument("--priority", choices=["高", "中", "低"])

    search = command("search_customers", "权限内客户检索", True)
    search.add_argument("--keyword")
    search.add_argument("--stage")
    search.add_argument("--owner-name")
    search.add_argument("--need-support", type=parse_bool)

    detail = command("get_customer_detail", "客户主档及最近5条跟进")
    detail.add_argument("--customer-id")
    detail.add_argument("--customer-name")

    overdue = command("get_overdue_followups", "逾期客户", True)
    overdue.add_argument("--days-overdue", type=int, default=1)

    pipeline = command("get_pipeline_summary", "owner/stage/type维度汇总")
    pipeline.add_argument("--dimension", choices=["owner", "stage", "type"], default="stage")
    pipeline.add_argument("--start-date", help="UTC日期 YYYY-MM-DD")
    pipeline.add_argument("--end-date", help="UTC日期 YYYY-MM-DD，包含当日")
    followup = command("add-followup", "追加客户跟进（受控写入）")
    selector = followup.add_mutually_exclusive_group(required=True)
    selector.add_argument("--customer-id")
    selector.add_argument("--customer-name")
    followup.add_argument("--content", required=True)
    followup.add_argument("--method", "--followup-method", dest="followup_method", required=True)
    followup.add_argument("--result", required=True)
    followup.add_argument("--stage", dest="stage_after")
    followup.add_argument("--next-date", dest="next_followup_at")
    followup.add_argument("--followup-at", help="本次跟进时间（ISO 8601）")
    create = command("create-customer", "查重后新建客户档案")
    create.add_argument("--data", required=True, dest="customer", type=json.loads)
    create.add_argument("--confirm", action="store_true", required=True)
    edit = command("update-customer", "按 ID 编辑白名单字段")
    edit.add_argument("--customer-id", required=True)
    edit.add_argument("--data", required=True, dest="changes", type=json.loads)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Unicode customer names must survive Windows pipes and console code pages.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    try:
        arguments = vars(build_parser().parse_args(argv))
        tool = arguments.pop("tool")
        if tool == "get_pipeline_summary":
            start, end = arguments.pop("start_date"), arguments.pop("end_date")
            if start is not None or end is not None:
                arguments["date_range"] = {"start": start, "end": end}
        with open_runtime() as runtime:
            result = runtime.execute(tool, arguments)
    except ArgumentError as exc:
        result = error_result("INVALID_ARGUMENT", str(exc))
    except (ConfigurationError, ValueError):
        result = error_result("CONFIGURATION_ERROR", "请检查 backend/.env 中的数据库、端口等配置")
    except SQLAlchemyError:
        result = error_result("STORAGE_ERROR", "数据库不可用，请检查配置")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
