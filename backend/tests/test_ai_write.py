"""Real HTTP/stdio tests for role-scoped AI writes."""

from datetime import timedelta
from decimal import Decimal
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from backend.tests.test_skill_package import remote_crm, package_env, run_query, successful_data, switched_env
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
    if user != "sales_a":
        package_env = switched_env(remote_crm, package_env, user)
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
async def test_mcp_writes_call_http_and_cannot_delete(remote_crm, package_env):
    environment = package_env.copy()
    environment.update({"CRM_USER_ID": "sales_a", "DEMO_AUTH_ENABLED": "true"})
    parameters = StdioServerParameters(command=sys.executable, args=["-m", "backend.mcp_server"], cwd=ROOT, env=environment)
    with anyio.fail_after(45):
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                listing = await session.list_tools()
                names = {tool.name for tool in listing.tools}
                assert {"add-followup", "create-customer", "update-customer"} <= names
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
                customer = master_payload(customer_name="青湾交付中心", contact_info="qingwan@example.com")
                audit_total = http_json(remote_crm, "/api/audit-logs")["total"]
                unconfirmed = await session.call_tool("create-customer", {"customer": customer, "confirm": False})
                assert unconfirmed.isError
                assert "confirm" in unconfirmed.content[0].text
                assert http_json(remote_crm, "/api/audit-logs")["total"] == audit_total
                created = await session.call_tool("create-customer", {"customer": customer, "confirm": True})
                assert not created.isError, created
                record = created.structuredContent["data"]
                assert record["owner_id"] == "sales_a"
                assert record["write_confirmation"]["action"] == "create_customer"
                customer_id = record["customer_id"]
                patch = {"customer_id": customer_id, "changes": {"remark": "确认交付安排"}}
                updated = await session.call_tool("update-customer", patch)
                assert not updated.isError, updated
                assert updated.structuredContent["data"]["write_confirmation"]["fields"] == ["remark"]
                assert http_json(remote_crm, f"/api/customers/{customer_id}", "sales_a")["remark"] == "确认交付安排"
                denied = await session.call_tool("update-customer", {**patch, "user_id": "presales"})
                assert denied.isError
                assert denied.structuredContent["error"]["code"] == "FORBIDDEN"
                invalid = await session.call_tool("update-customer", {**patch, "changes": {"owner_id": "ceo"}})
                assert invalid.isError
                assert "owner_id" in invalid.content[0].text
                assert http_json(remote_crm, "/api/audit-logs")["total"] == audit_total + 2


def master_payload(**overrides):
    return {"customer_name": "澄禾设备", "customer_type": "项目", "contact_name": "宋宁",
            "contact_info": "sales@example.com", "source_channel": "推荐", **overrides}


def ai_headers(user, *, confirm=True):
    return {"X-User-Id": user, "X-Client-Source": "ai_skill", "X-Confirm-Create": str(confirm).lower()}


@pytest.mark.parametrize("user,owner,editable", [
    ("ceo", "sales_b", "cust-004"), ("sales_director", "sales_b", "cust-002"),
    ("sales_a", None, "cust-001"), ("sales_b", "sales_b", "cust-002"),
])
def test_ai_master_permissions_and_true_audit_diff(client, user, owner, editable):
    headers = ai_headers(user)
    customer = {**master_payload(), **({"owner_id": owner} if owner else {})}
    created = client.post("/api/customers", headers=headers, json=customer)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["owner_id"] == (owner or user) and data["created_by_id"] == user
    assert data["write_confirmation"] == {"actor_id": user, "action": "create_customer",
                                           "customer_id": data["customer_id"], "fields": sorted(customer)}
    before = client.get(f"/api/customers/{editable}", headers=headers).json()
    patch = {"remark": "确认采购窗口", "estimated_amount": "19.50"}
    edited = client.patch(f"/api/customers/{editable}", headers=headers, json=patch)
    assert edited.status_code == 200, edited.text
    assert edited.json()["owner_id"] == before["owner_id"]
    assert edited.json()["last_followup_at"] == before["last_followup_at"]
    assert edited.json()["write_confirmation"] == {"actor_id": user, "action": "update_customer",
                                                    "customer_id": editable, "fields": sorted(patch)}
    audits = client.get("/api/audit-logs?source=ai_skill&limit=200", headers=ai_headers("ceo")).json()["items"]
    created_audit = next(row for row in audits if row["target_id"] == data["customer_id"])
    updated_audit = next(row for row in audits if row["target_id"] == editable and row["action"] == "update_customer")
    initial = {entry["field"]: (entry["old"], entry["new"]) for entry in created_audit["changes"]}
    diff = {entry["field"]: (entry["old"], entry["new"]) for entry in updated_audit["changes"]}
    assert created_audit["actor_id"] == updated_audit["actor_id"] == user
    assert initial["customer_name"] == (None, customer["customer_name"])
    assert initial["contact_info"] == (None, customer["contact_info"])
    assert set(diff) == {"remark", "estimated_amount"}
    assert diff["remark"] == (before["remark"], patch["remark"])
    old_amount, new_amount = diff["estimated_amount"]
    expected_old = before["estimated_amount"]
    assert old_amount == (None if expected_old is None else format(Decimal(str(expected_old)), ".2f"))
    assert new_amount == "19.50"
    admin_audit = client.get("/api/audit-logs?source=ai_skill&limit=200", headers=ai_headers("sysadmin")).json()["items"]
    for record, field in [(created_audit, "contact_info"), (updated_audit, "estimated_amount")]:
        row = next(item for item in admin_audit if item["id"] == record["id"])
        masked = next(change for change in row["changes"] if change["field"] == field)
        assert masked["old"] == masked["new"] == "权限受限"


@pytest.mark.parametrize("user", ["chairman", "presales", "sysadmin", "disabled_demo"])
def test_ai_master_rejects_read_only_and_disabled_roles(client, db, user, request):
    if user == "chairman":
        request.getfixturevalue("legacy_chairman")
    if user == "disabled_demo":
        from backend.models import Role, User
        db.add(User(user_id=user, name="停用业务员", job_title="客户经理", role=Role.SALESPERSON,
                    department_id="sales", is_active=False))
        db.commit()
    headers = ai_headers(user)
    assert client.post("/api/customers", headers=headers, json=master_payload()).status_code == 403
    assert client.patch("/api/customers/cust-001", headers=headers, json={"remark": "拒绝"}).status_code == 403
    assert client.get("/api/audit-logs", headers=ai_headers("ceo")).json()["total"] == 36


def test_ai_master_scope_marketing_and_system_owned_fields(client, outside_salesperson):
    assert client.post("/api/customers", headers=ai_headers("sales_a"), json=master_payload(owner_id="sales_b")).status_code == 403
    assert client.post("/api/customers", headers=ai_headers("sales_director"), json=master_payload(owner_id=outside_salesperson)).status_code == 403
    assert client.patch("/api/customers/cust-004", headers=ai_headers("sales_director"), json={"remark": "跨部门"}).status_code == 404
    assert client.patch("/api/customers/cust-002", headers=ai_headers("sales_a"), json={"remark": "协作只读"}).status_code == 403
    assert client.post("/api/customers", headers=ai_headers("marketing"), json=master_payload()).status_code == 403
    assert client.patch("/api/customers/cust-002", headers=ai_headers("marketing"), json={"remark": "已分配"}).status_code == 403
    for field in ("owner_id", "created_by_id", "department_id", "last_followup_at", "collaborator_ids"):
        assert client.patch("/api/customers/cust-001", headers=ai_headers("ceo"), json={field: "sales_a"}).status_code == 422
    assert client.patch("/api/customers/cust-001/assignment", headers=ai_headers("ceo"), json={"owner_id": "sales_b"}).status_code == 403
    assert client.patch("/api/customers/cust-001", headers=ai_headers("ceo"), json={}).status_code == 422
    assert client.get("/api/audit-logs", headers=ai_headers("ceo")).json()["total"] == 36
    lead = client.post("/api/customers", headers={"X-User-Id": "marketing"}, json=master_payload())
    assert lead.status_code == 201, lead.text
    path = "/api/customers/" + lead.json()["customer_id"]
    assert client.patch(path, headers=ai_headers("marketing"), json={"estimated_amount": "1"}).status_code == 403
    edited = client.patch(path, headers=ai_headers("marketing"), json={"remark": "等待市场确认"})
    assert edited.status_code == 200 and edited.json()["remark"] == "等待市场确认"
    assert "estimated_amount" not in edited.json()
    assert edited.json()["contact_info"] == "s***@example.com"
    assert client.patch(path + "/assignment", headers=ai_headers("ceo") | {"X-Client-Source": "web"},
                        json={"owner_id": "sales_b"}).status_code == 200
    assert client.get(path, headers=ai_headers("marketing")).json()["permissions"]["can_edit"] is False
    assert client.patch(path, headers=ai_headers("marketing"), json={"remark": "已分配只读"}).status_code == 403


def test_ai_master_confirm_and_duplicates_are_enforced_server_side(client):
    assert client.post("/api/customers", headers=ai_headers("sales_a", confirm=False), json=master_payload()).status_code == 422
    assert client.post("/api/customers", headers=ai_headers("sales_a"), json=master_payload(department_id="sales")).status_code == 422
    for duplicate in [master_payload(customer_name=" 江滨云桥渠道商 "), master_payload(contact_info="+86 138-****0001")]:
        denied = client.post("/api/customers", headers=ai_headers("sales_a"), json=duplicate)
        assert denied.status_code == 409
        assert "江滨云桥渠道商" not in denied.text and "138" not in denied.text
    denied = client.patch("/api/customers/cust-001", headers=ai_headers("sales_a"), json={"customer_name": "江滨云桥渠道商"})
    assert denied.status_code == 409
    assert client.get("/api/audit-logs", headers=ai_headers("ceo")).json()["total"] == 36


@pytest.mark.parametrize("adapter", ["mcp", "packaged"])
@pytest.mark.parametrize("operation,status", [("create", 201), ("create", 200), ("create", 503), ("create", None),
                                               ("update", 200), ("update", 201), ("update", 503), ("update", None)])
def test_master_write_fails_closed_and_never_retries(adapter, operation, status):
    class RejectWrite(FakeOpener):
        def __init__(self):
            super().__init__(status, {"customer_id": "cust-001"})
            self.writes = []

        def open(self, request, timeout):
            if request.get_method() == "GET":
                return FakeResponse(200, {"items": [], "has_hidden_match": False})
            self.writes.append(request.get_method())
            if self.status is None:
                raise URLError("connection closed before write response")
            return super().open(request, timeout)

    client, error = (FollowupClient("sales_a"), RemoteToolError) if adapter == "mcp" else packaged_client()
    opener = RejectWrite()
    client.opener = opener
    with pytest.raises(error, match="写入结果未确认"):
        if operation == "create":
            options = {"confirmed": True} if adapter == "packaged" else {}
            client.create_customer(master_payload(), **options)
        else:
            client.update_customer("cust-001", {"remark": "等待确认"})
    assert opener.writes == (["POST"] if operation == "create" else ["PATCH"])


def test_upload_master_cli_confirms_then_rejects_duplicate(remote_crm, package_env):
    package_env["CRM_USER_ID"] = ""
    data = master_payload(customer_name="澄禾设备自动化")
    args = ["create-customer", "--data", json.dumps(data, ensure_ascii=False)]
    run, invalid = run_query(remote_crm, package_env, *args)
    assert run.returncode and invalid["error"]["code"] == "INVALID_ARGUMENT"
    record = successful_data(*run_query(remote_crm, package_env, *args, "--confirm"))
    assert record["created_by_id"] == record["owner_id"] == "sales_a"
    run, duplicate = run_query(remote_crm, package_env, *args, "--confirm")
    assert run.returncode and duplicate["error"]["code"] == "DUPLICATE_CUSTOMER"
    edit = ["update-customer", "--customer-id", record["customer_id"], "--data"]
    successful_data(*run_query(remote_crm, package_env, *edit, '{"remark":"确认交付安排"}'))
    run, invalid = run_query(remote_crm, package_env, *edit, '{"owner_id":"sales_b"}')
    assert run.returncode and invalid["error"]["code"] == "INVALID_ARGUMENT"


def test_concurrent_ai_creates_are_serialized_with_duplicate_check(remote_crm):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)
    body = master_payload(customer_name="岚桥设备服务", contact_info="lanqiao@example.com")

    def submit():
        request = Request(remote_crm["base_url"] + "/api/customers",
                          data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                          headers={**ai_headers("sales_a"), "Content-Type": "application/json"})
        barrier.wait(timeout=5)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status
        except HTTPError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(submit) for _ in range(2)]
        assert sorted(attempt.result() for attempt in attempts) == [201, 409]
