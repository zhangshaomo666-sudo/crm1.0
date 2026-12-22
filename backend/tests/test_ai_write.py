"""Real HTTP/stdio tests for the only mutation exposed to AI callers."""

from datetime import timedelta
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from backend.tests.test_skill_package import remote_crm, package_env, run_query, successful_data
from backend.mcp_server.http_followup import FollowupClient, RemoteToolError


ROOT = Path(__file__).resolve().parents[2]


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"
        self.raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size):
        return self.raw[:size]


class FakeOpener:
    def __init__(self, status, payload):
        self.status, self.payload, self.calls = status, payload, 0

    def open(self, request, timeout):
        self.calls += 1
        if self.status >= 400:
            raise HTTPError(request.full_url, self.status, "Server error", {}, BytesIO(b'{}'))
        return FakeResponse(self.status, self.payload)


def packaged_client():
    script = ROOT / "dist/crm-skill/scripts/crm_query.py"
    module = ModuleType("packaged_crm_query")
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), module.__dict__)
    return module.Client("http://127.0.0.1:8000", "sales_a", 1), module.QueryError


@pytest.mark.parametrize("adapter", ["mcp", "packaged"])
@pytest.mark.parametrize("status,payload", [
    (201, {}),
    (201, {"log_id": "log", "customer_id": "wrong", "operator_id": "sales_a", "content": "confirmed", "followup_method": "电话", "result": "需再跟进"}),
    (201, {"log_id": "log", "customer_id": "cust-001", "operator_id": "ceo", "content": "confirmed", "followup_method": "电话", "result": "需再跟进"}),
    (201, {"log_id": "log", "customer_id": "cust-001", "operator_id": "sales_a", "content": "altered", "followup_method": "电话", "result": "需再跟进"}),
    (200, {}),
    (500, {}),
])
def test_ai_write_requires_confirmed_response_and_never_retries(adapter, status, payload):
    body = {"content": "confirmed", "followup_method": "电话", "result": "需再跟进"}
    if adapter == "mcp":
        client, error = FollowupClient("sales_a"), RemoteToolError
        call = client.append_followup
    else:
        client, error = packaged_client()
        call = client.add_followup
    opener = FakeOpener(status, payload)
    client.opener = opener
    with pytest.raises(error, match="写入结果未确认"):
        call("cust-001", body)
    assert opener.calls == 1


@pytest.mark.parametrize("adapter", ["mcp", "packaged"])
@pytest.mark.parametrize("changed_field", ["stage_after", "next_followup_at"])
def test_ai_write_checks_requested_stage_and_date(adapter, changed_field):
    body = {"content": "confirmed", "followup_method": "电话", "result": "需再跟进",
            "stage_after": "方案报价", "next_followup_at": "2027-02-10"}
    response = {"log_id": "log", "customer_id": "cust-001", "operator_id": "sales_a", **body}
    response[changed_field] = None
    if adapter == "mcp":
        client, error = FollowupClient("sales_a"), RemoteToolError
        call = client.append_followup
    else:
        client, error = packaged_client()
        call = client.add_followup
    client.opener = FakeOpener(201, response)
    with pytest.raises(error, match="写入结果未确认"):
        call("cust-001", body)
    assert client.opener.calls == 1


@pytest.fixture
def anyio_backend():
    return "asyncio"


def http_json(remote, path, user="ceo"):
    request = Request(remote["base_url"] + path, headers={"X-User-Id": user})
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def write_args(remote, **kwargs):
    values = {"customer-id": remote["own_id"], "content": "AI闭环验证：客户确认需求，待发送方案。", "method": "电话", "result": "需再跟进"}
    values.update(kwargs)
    return ["add-followup", *(item for key, value in values.items() for item in ("--" + key, str(value)))]


def test_upload_ai_write_appends_followup_and_atomic_audit(remote_crm, package_env):
    package_env["CRM_USER_ID"] = ""
    before = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
    result, envelope = run_query(remote_crm, package_env, *write_args(remote_crm))
    log = successful_data(result, envelope)
    assert log["operator_id"] == "sales_a"
    after = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
    assert len(after["followup_logs"]) == len(before["followup_logs"]) + 1
    assert after["last_followup_at"] >= before["last_followup_at"]
    assert after["next_followup_at"] == before["next_followup_at"]
    assert after["stage"] == before["stage"]
    audit = http_json(remote_crm, "/api/audit-logs?limit=200")
    matching = [row for row in audit["items"] if row["action"] == "add_followup" and row["target_id"] == remote_crm["own_id"]]
    assert matching[0]["source"] == "ai_skill"
    assert matching[0]["actor_id"] == "sales_a"


def test_upload_ai_write_exact_name_and_whitelist_updates(remote_crm, package_env):
    result, envelope = run_query(
        remote_crm, package_env, "add-followup", "--customer-name", remote_crm["own_name"],
        "--content", "客户确认方案", "--method", "微信", "--result", "实质性洽谈",
        "--stage", "方案报价", "--next-date", "2027-02-10",
    )
    successful_data(result, envelope)
    after = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
    assert after["stage"] == "方案报价"
    assert after["next_followup_at"] == "2027-02-10"


@pytest.mark.parametrize("user,customer", [
    ("sales_a", "cust-002"), ("presales", "cust-001"), ("marketing", "cust-002"), ("sysadmin", "cust-001"),
])
def test_upload_ai_write_rejects_collaboration_support_and_unauthorized(remote_crm, package_env, user, customer):
    before = http_json(remote_crm, "/api/audit-logs")["total"]
    args = write_args(remote_crm, **{"customer-id": customer, "user-id": user})
    result, envelope = run_query(remote_crm, package_env, *args)
    assert result.returncode != 0
    assert envelope["error"]["code"] == "FORBIDDEN"
    assert http_json(remote_crm, "/api/audit-logs")["total"] == before


@pytest.mark.parametrize("extra", [["--owner-id", "ceo"], ["--next-plan", "fake"], ["--followup-date", "2000-01-01"]])
def test_upload_ai_write_does_not_expose_non_whitelist_fields(remote_crm, package_env, extra):
    result, envelope = run_query(remote_crm, package_env, *write_args(remote_crm), *extra)
    assert result.returncode != 0
    assert envelope["error"]["code"] == "INVALID_ARGUMENT"


def test_ai_cli_write_uses_http_and_preserves_omitted_plan(remote_crm, package_env):
    before = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
    environment = package_env.copy()
    environment.update({"CRM_USER_ID": "sales_a", "CRM_DEMO_USER_ID": "", "DEMO_AUTH_ENABLED": "true"})
    completed = subprocess.run(
        [sys.executable, "-m", "backend.mcp_server.crm_cli", *write_args(remote_crm)],
        cwd=ROOT, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=20,
    )
    payload = json.loads(completed.stdout)
    assert completed.returncode == 0, payload
    assert payload["data"]["operator_id"] == "sales_a"
    after = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
    assert after["next_followup_at"] == before["next_followup_at"]


@pytest.mark.anyio
async def test_mcp_append_only_tool_calls_http_and_cannot_delete(remote_crm, package_env):
    environment = package_env.copy()
    environment.update({"CRM_USER_ID": "sales_a", "DEMO_AUTH_ENABLED": "true"})
    parameters = StdioServerParameters(command=sys.executable, args=["-m", "backend.mcp_server"], cwd=ROOT, env=environment)
    with anyio.fail_after(45):
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                listing = await session.list_tools()
                names = {tool.name for tool in listing.tools}
                assert "add-followup" in names
                assert not any("delete" in name or "remove" in name for name in names)
                tool = next(item for item in listing.tools if item.name == "add-followup")
                assert tool.annotations.readOnlyHint is False
                assert tool.annotations.idempotentHint is False
                assert tool.annotations.destructiveHint is False
                assert set(tool.inputSchema["properties"]) == {
                    "content", "followup_method", "result", "customer_id", "customer_name", "stage_after", "next_followup_at", "user_id",
                }
                before = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
                result = await session.call_tool("add-followup", {
                    "customer_id": remote_crm["own_id"], "content": "MCP追加闭环已验证", "followup_method": "电话", "result": "需再跟进",
                })
                assert not result.isError, result
                assert result.structuredContent["data"]["operator_id"] == "sales_a"
                after = http_json(remote_crm, f"/api/customers/{remote_crm['own_id']}", "sales_a")
                assert after["next_followup_at"] == before["next_followup_at"]
                denied = await session.call_tool("add-followup", {
                    "customer_id": "cust-001", "content": "售前AI不允许写入", "followup_method": "电话", "result": "需再跟进", "user_id": "presales",
                })
                assert denied.isError
                assert denied.structuredContent["error"]["code"] == "FORBIDDEN"
                bad_field = await session.call_tool("add-followup", {
                    "customer_id": remote_crm["own_id"], "content": "bad field", "followup_method": "电话", "result": "需再跟进", "owner_id": "ceo",
                })
                assert bad_field.isError
                assert bad_field.structuredContent["error"]["code"] == "INVALID_ARGUMENT"
