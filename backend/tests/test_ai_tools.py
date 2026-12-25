"""Exercise real CLI processes and the MCP stdio protocol against isolated data."""

import json
import os
from datetime import timedelta
from pathlib import Path
import subprocess
import sys

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from backend.core.config import Settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.models import Customer, FollowupLog, FollowupMethod, FollowupResult, Role, User
from backend.models.enums import TERMINAL_STAGES
from backend.seed_data import seed_database
from backend.mcp_server.runtime import ToolRuntime


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TOOL_NAMES = {
    "list_recent_customers", "search_customers", "get_customer_detail",
    "get_overdue_followups", "get_pipeline_summary",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def ai_database(tmp_path):
    database_url = f"sqlite:///{(tmp_path / 'ai-tools.sqlite3').as_posix()}"
    settings = Settings(
        database_url=database_url, host="127.0.0.1", port=8000,
        demo_auth_enabled=True, _env_file=None,
    )
    engine = create_db_engine(settings)
    create_tables(engine)
    factory = make_session_factory(engine)
    with factory() as session:
        seed_database(session)
        customers = list(session.scalars(select(Customer)).all())
        owned = [customer for customer in customers if customer.owner_id == "sales_a"]
        first = owned[0]
        # More than five records proves that the AI detail adapter limits history.
        for number in range(4):
            session.add(FollowupLog(
                customer_id=first.customer_id, operator_id="sales_a",
                followup_date=first.last_followup_at - timedelta(days=80 + number),
                followup_method=FollowupMethod.PHONE, content=f"旧记录 {number}",
                result=FollowupResult.FOLLOW_UP_NEEDED,
            ))
        session.add(User(
            user_id="disabled_demo", name="停用演示账号", job_title="业务员",
            role=Role.SALESPERSON, department_id="sales", is_active=False,
        ))
        session.commit()
        visible = {
            customer.customer_id for customer in customers
            if customer.owner_id == "sales_a"
            or any(user.user_id == "sales_a" for user in customer.collaborators)
        }
        support = {
            customer.customer_id for customer in customers
            if customer.need_support and customer.support_assignee_id == "presales" and customer.stage not in TERMINAL_STAGES
        }
        outsider = next(customer for customer in customers if customer.customer_id not in visible)
        info = {
            "url": database_url, "factory": factory,
            "own_id": first.customer_id, "own_name": first.customer_name,
            "own_second_id": owned[1].customer_id,
            "visible_ids": visible, "support_ids": support,
            "support_id": next(iter(support)), "outsider_id": outsider.customer_id,
            "all_count": len(customers), "owner_name": session.get(User, "sales_b").name,
            "owner_b_ids": {customer.customer_id for customer in customers if customer.owner_id == "sales_b"},
            "date_filter": first.last_followup_at.date().isoformat(),
            "date_filter_count": sum(
                customer.last_followup_at.date() == first.last_followup_at.date()
                for customer in customers
            ),
        }
    yield info
    engine.dispose()


@pytest.fixture
def ai_env(ai_database):
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": ai_database["url"], "HOST": "127.0.0.1", "PORT": "8000",
        "DEMO_AUTH_ENABLED": "true", "AI_ROLE_SWITCH_STRICT": "false",
        "CRM_DEMO_USER_ID": "", "CRM_USER_ID": "", "CRM_SWITCH_TOKEN": "", "PYTHONUTF8": "1",
    })
    return env


def run_cli(env, *arguments, direct_script=False, cwd=PROJECT_ROOT):
    entry = (
        [str(PROJECT_ROOT / "backend" / "mcp_server" / "crm_cli.py")]
        if direct_script else ["-m", "backend.mcp_server.crm_cli"]
    )
    completed = subprocess.run(
        [sys.executable, *entry, *arguments], cwd=cwd, env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    try:
        payload = json.loads(completed.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        pytest.fail(f"CLI did not return a single JSON document: {completed.stdout!r}; {completed.stderr!r}; {exc}")
    return completed, payload


def assert_success(payload, user_id):
    assert payload["ok"] is True, payload
    assert payload["context"]["user_id"] == user_id
    assert payload["context"]["role"]
    assert payload["context"]["scope"]
    assert payload["context"]["as_of_date"]
    assert payload["context"]["timezone"] == "UTC"
    assert isinstance(payload["data"], dict)
    return payload["data"]


def assert_no_amount(value):
    if isinstance(value, dict):
        assert not any("amount" in key.lower() for key in value), value
        for nested in value.values():
            assert_no_amount(nested)
    elif isinstance(value, list):
        for nested in value:
            assert_no_amount(nested)


@pytest.mark.parametrize("tool", sorted(TOOL_NAMES))
def test_cli_all_five_tools_return_structured_authorized_results(tool, ai_database, ai_env):
    arguments = [tool, "--user-id", "sales_a"]
    if tool == "get_customer_detail":
        arguments += ["--customer-id", ai_database["own_id"]]
    elif tool == "list_recent_customers":
        arguments += ["--days", "365", "--limit", "200"]
    elif tool == "get_pipeline_summary":
        arguments += ["--dimension", "owner"]
    else:
        arguments += ["--limit", "200"]
    completed, payload = run_cli(ai_env, *arguments)
    assert completed.returncode == 0, completed.stderr
    data = assert_success(payload, "sales_a")
    if tool == "get_customer_detail":
        assert data["customer_id"] == ai_database["own_id"]
        assert len(data["followup_logs"]) == 5
        assert data["followup_logs"] == sorted(
            data["followup_logs"], key=lambda log: log["followup_date"], reverse=True,
        )
    elif tool == "get_pipeline_summary":
        assert data["dimension"] == "owner"
        assert data["total_customers"] == len(ai_database["visible_ids"])
        assert isinstance(data["items"], list)
        assert "estimated_amount_total" in data
    else:
        assert {item["customer_id"] for item in data["items"]} <= ai_database["visible_ids"]
        assert data["total"] >= len(data["items"])
        if tool == "search_customers":
            assert data["total"] == len(ai_database["visible_ids"])
        if tool == "get_overdue_followups":
            assert data["items"]
            assert all(item["overdue_days"] >= 1 for item in data["items"])


def test_cli_environment_identity_and_direct_script_work_from_another_directory(ai_database, ai_env, tmp_path):
    ai_env["CRM_DEMO_USER_ID"] = "presales"
    completed, payload = run_cli(
        ai_env, "search_customers", "--limit", "200", direct_script=True, cwd=tmp_path,
    )
    assert completed.returncode == 0, completed.stderr
    data = assert_success(payload, "presales")
    assert {item["customer_id"] for item in data["items"]} == ai_database["support_ids"]
    assert_no_amount(payload)


@pytest.mark.parametrize("user_id", ["does-not-exist", "disabled_demo"])
def test_cli_rejects_unknown_and_disabled_identities(ai_env, user_id):
    arguments = ["search_customers"]
    if user_id is not None:
        arguments += ["--user-id", user_id]
    completed, payload = run_cli(ai_env, *arguments)
    assert completed.returncode != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_cli_defaults_to_sales_a_without_configured_identity(ai_env):
    completed, payload = run_cli(ai_env, "search_customers")
    assert completed.returncode == 0
    assert_success(payload, "sales_a")


def test_cli_demo_switch_and_system_admin_are_enforced(ai_env):
    completed, payload = run_cli(ai_env, "search_customers", "--user-id", "sysadmin")
    assert completed.returncode != 0
    assert payload["error"]["code"] == "FORBIDDEN"
    ai_env["DEMO_AUTH_ENABLED"] = "false"
    completed, payload = run_cli(ai_env, "search_customers", "--user-id", "ceo")
    assert completed.returncode != 0
    assert payload["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_cli_out_of_scope_detail_is_not_found(ai_database, ai_env):
    completed, payload = run_cli(
        ai_env, "get_customer_detail", "--user-id", "sales_a",
        "--customer-id", ai_database["outsider_id"],
    )
    assert completed.returncode != 0
    assert payload["error"]["code"] == "NOT_FOUND"


def test_cli_owner_name_filter_only_narrows_current_user_scope(ai_database, ai_env):
    completed, payload = run_cli(
        ai_env, "search_customers", "--user-id", "sales_a",
        "--owner-name", ai_database["owner_name"],
    )
    assert completed.returncode == 0, completed.stderr
    data = assert_success(payload, "sales_a")
    expected = ai_database["visible_ids"] & ai_database["owner_b_ids"]
    assert {item["customer_id"] for item in data["items"]} == expected
    assert expected
    assert_no_amount(data)


def test_cli_pipeline_date_range_filters_last_followup_inclusively(ai_database, ai_env):
    date_filter = ai_database["date_filter"]
    completed, payload = run_cli(
        ai_env, "get_pipeline_summary", "--user-id", "ceo", "--dimension", "type",
        "--start-date", date_filter, "--end-date", date_filter,
    )
    assert completed.returncode == 0, completed.stderr
    data = assert_success(payload, "ceo")
    assert data["total_customers"] == ai_database["date_filter_count"]
    assert 0 < data["total_customers"] < ai_database["all_count"]
    assert data["date_range"] == {"start": date_filter, "end": date_filter}


@pytest.mark.parametrize("arguments", [
    ["list_recent_customers", "--days", "0"],
    ["search_customers", "--limit", "0"],
    ["get_overdue_followups", "--days-overdue", "-1"],
    ["get_pipeline_summary", "--dimension", "unknown"],
    ["get_pipeline_summary", "--start-date", "2026-12-20", "--end-date", "2026-12-01"],
])
def test_cli_invalid_arguments_return_json_and_nonzero_exit(ai_env, arguments):
    completed, payload = run_cli(ai_env, *arguments, "--user-id", "sales_a")
    assert completed.returncode != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_ARGUMENT"


def test_cli_duplicate_customer_names_require_an_id(ai_database, ai_env):
    with ai_database["factory"]() as session:
        first = session.get(Customer, ai_database["own_id"])
        second = session.get(Customer, ai_database["own_second_id"])
        first.customer_name = second.customer_name = "同名演示客户"
        session.commit()
    completed, payload = run_cli(
        ai_env, "get_customer_detail", "--customer-name", "同名演示客户",
        "--user-id", "sales_a",
    )
    assert completed.returncode != 0
    assert payload["error"]["code"] == "INVALID_ARGUMENT"


def test_ai_readonly_connection_rejects_database_writes(ai_database):
    settings = Settings(
        database_url=ai_database["url"], host="127.0.0.1", port=8000,
        demo_auth_enabled=True, _env_file=None,
    )
    runtime = ToolRuntime(settings)
    try:
        with runtime.session_factory() as session:
            customer = session.get(Customer, ai_database["own_id"])
            customer.remark = "this write must be rejected"
            with pytest.raises(OperationalError, match="readonly"):
                session.commit()
    finally:
        runtime.close()


def test_ai_bad_database_path_does_not_create_files(ai_env, tmp_path):
    missing = tmp_path / "missing-directory" / "missing.sqlite3"
    ai_env["DATABASE_URL"] = f"sqlite:///{missing.as_posix()}"
    completed, payload = run_cli(ai_env, "search_customers", "--user-id", "sales_a")
    assert completed.returncode != 0
    assert payload["error"]["code"] == "STORAGE_ERROR"
    assert not missing.parent.exists()


@pytest.mark.anyio
async def test_mcp_stdio_discovers_and_calls_all_five_tools_with_rbac(ai_database, ai_env):
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "backend.mcp_server"],
        cwd=PROJECT_ROOT, env=ai_env,
    )
    with anyio.fail_after(60):
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                listing = await session.list_tools()
                assert {tool.name for tool in listing.tools} == TOOL_NAMES | {"add-followup", "create-customer", "update-customer"}
                for tool in listing.tools:
                    assert "user_id" in tool.inputSchema["properties"]
                    assert tool.annotations.readOnlyHint is (tool.name in TOOL_NAMES)
                    assert tool.inputSchema["additionalProperties"] is False

                calls = {
                    "list_recent_customers": {"days": 365},
                    "search_customers": {"limit": 200},
                    "get_customer_detail": {"customer_id": ai_database["support_id"]},
                    "get_overdue_followups": {"days_overdue": 1},
                    "get_pipeline_summary": {"dimension": "stage"},
                }
                for tool_name, arguments in calls.items():
                    result = await session.call_tool(tool_name, {**arguments, "user_id": "presales"})
                    assert result.isError is False, result
                    assert result.structuredContent is not None
                    data = assert_success(result.structuredContent, "presales")
                    assert_no_amount(result.structuredContent)
                    if tool_name == "get_customer_detail":
                        assert data["customer_id"] == ai_database["support_id"]
                    elif tool_name == "get_pipeline_summary":
                        assert data["total_customers"] == len(ai_database["support_ids"])
                    else:
                        assert {row["customer_id"] for row in data["items"]} <= ai_database["support_ids"]

                denied = await session.call_tool("get_customer_detail", {
                    "customer_id": ai_database["outsider_id"], "user_id": "sales_a",
                })
                assert denied.isError is True
                assert denied.structuredContent["error"]["code"] == "NOT_FOUND"
                default_identity = await session.call_tool("search_customers", {"limit": 200})
                assert default_identity.isError is False
                assert_success(default_identity.structuredContent, "sales_a")
                admin = await session.call_tool("get_pipeline_summary", {"user_id": "sysadmin"})
                assert admin.isError is True
                assert admin.structuredContent["error"]["code"] == "FORBIDDEN"
                invalid = await session.call_tool("list_recent_customers", {"days": 0, "user_id": "sales_a"})
                assert invalid.isError is True
                misspelled = await session.call_tool("search_customers", {
                    "need_suport": True, "user_id": "sales_a",
                })
                assert misspelled.isError is True
                assert misspelled.structuredContent["error"]["code"] == "INVALID_ARGUMENT"
                assert "data" not in misspelled.structuredContent


@pytest.mark.anyio
async def test_mcp_uses_environment_default_identity(ai_database, ai_env):
    ai_env["CRM_DEMO_USER_ID"] = "sales_a"
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "backend.mcp_server"],
        cwd=PROJECT_ROOT, env=ai_env,
    )
    with anyio.fail_after(45):
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                result = await session.call_tool("search_customers", {"limit": 200})
                assert result.isError is False, result
                data = assert_success(result.structuredContent, "sales_a")
                assert {row["customer_id"] for row in data["items"]} == ai_database["visible_ids"]
