"""Verify the upload package and its dependency-free HTTP client end to end."""

import ast
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path, PurePosixPath
import socket
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pytest
from sqlalchemy import select
import uvicorn

from backend.core.clock import BUSINESS_TIMEZONE_NAME, BUSINESS_TZ, business_range_utc, business_today
from backend.core.config import Settings
from backend.core.database import create_tables
from backend.main import create_app
from backend.models import Customer, FollowupLog, FollowupMethod, FollowupResult
from backend.models.enums import SIGNED_STAGES
from backend.seed_data import BASE_DATE, seed_database


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_SWITCH_PIN = "local-test-operator"
PACKAGE_ROOT = PROJECT_ROOT / "dist" / "crm-skill"
QUERY_SCRIPT = PACKAGE_ROOT / "scripts" / "crm_query.py"
PACKAGE_ZIP = PROJECT_ROOT / "dist" / "crm-skill.zip"


@pytest.fixture(scope="module")
def remote_crm(tmp_path_factory):
    """Serve an isolated database over a real loopback HTTP socket."""
    workdir = tmp_path_factory.mktemp("upload-http")
    settings = Settings(
        database_url=f"sqlite:///{(workdir / 'crm.sqlite3').as_posix()}",
        host="127.0.0.1", port=8000, demo_auth_enabled=True, ai_role_switch_strict=True,
        demo_switch_pin=TEST_SWITCH_PIN, _env_file=None,
    )
    application = create_app(settings)
    audit_requests = []

    @application.middleware("http")
    async def capture_audit_requests(request, call_next):
        if request.url.path == "/api/audit-logs":
            audit_requests.append((request.method, request.headers.get("X-User-Id"), dict(request.query_params)))
        return await call_next(request)

    create_tables(application.state.engine)
    with application.state.session_factory() as session:
        seed_database(session)
        customers = list(session.scalars(select(Customer)).all())
        first = next(customer for customer in customers if customer.owner_id == "sales_a")
        for number in range(4):
            session.add(FollowupLog(
                customer_id=first.customer_id, operator_id="sales_a",
                followup_date=first.last_followup_at - timedelta(days=80 + number),
                followup_method=FollowupMethod.PHONE,
                content=f"上传包历史记录 {number}", result=FollowupResult.FOLLOW_UP_NEEDED,
            ))
        session.commit()
        visible_ids = {customer.customer_id for customer in customers}
        support_ids = {
            customer.customer_id for customer in customers
            if customer.stage in SIGNED_STAGES or customer.stage == "搁置" and customer.signed_at is not None
        }
        info = {
            "own_id": first.customer_id, "own_name": first.customer_name,
            "visible_ids": visible_ids, "support_ids": support_ids,
            "support_id": next(iter(support_ids)),
            "outsider_id": next(customer.customer_id for customer in customers if customer.customer_id not in support_ids),
            "date_filter": first.last_followup_at.date().isoformat(),
            "date_count": sum(
                customer.last_followup_at.date() == first.last_followup_at.date()
                for customer in customers
            ),
            "all_count": len(customers), "workdir": workdir, "audit_requests": audit_requests,
        }

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(application, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    info["base_url"] = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    try:
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, "Temporary FastAPI test server failed to start"
        with urlopen(info["base_url"] + "/health", timeout=2) as response:
            assert json.load(response)["status"] == "ok"
        info["switch_tokens"] = {}
        for user in ("ceo", "guo", "generalist", "sales_c"):
            request = Request(info["base_url"] + "/api/demo/switch-tokens",
                              data=json.dumps({"target_user_id": user, "reason": "HTTP test fixture"}).encode(),
                              headers={"X-Demo-Switch-Pin": TEST_SWITCH_PIN, "Content-Type": "application/json"})
            with urlopen(request, timeout=5) as response:
                info["switch_tokens"][user] = json.load(response)
        yield info
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive(), "Temporary HTTP server did not stop"


@pytest.fixture
def package_env(remote_crm):
    environment = os.environ.copy()
    environment.update({
        "CRM_API_BASE_URL": remote_crm["base_url"],
        "CRM_USER_ID": "sales_a",
        "CRM_SWITCH_TOKEN": "",
        "PYTHONUTF8": "1",
    })
    return environment


def run_query(remote_crm, environment, *arguments):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(QUERY_SCRIPT), *arguments],
        cwd=remote_crm["workdir"], env=environment,
        text=True, encoding="utf-8", capture_output=True, timeout=20,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"Client did not emit one JSON document: {result.stdout!r}; stderr={result.stderr!r}")
    return result, payload


def successful_data(result, payload, user_id="sales_a"):
    assert result.returncode == 0, (payload, result.stderr)
    assert payload["ok"] is True
    assert payload["context"]["user_id"] == user_id
    assert payload["context"]["role"]
    assert payload["context"]["scope"]
    assert payload["context"]["as_of_date"]
    assert payload["context"]["timezone"] == BUSINESS_TIMEZONE_NAME
    return payload["data"]


def switched_env(remote_crm, environment, user_id):
    return {**environment, "CRM_SWITCH_TOKEN": remote_crm["switch_tokens"][user_id]["token"]}


@pytest.mark.parametrize("command", [
    "list_recent_customers", "search_customers", "get_customer_detail",
    "get_overdue_followups", "get_pipeline_summary",
])
def test_upload_client_calls_five_scenarios_over_http(remote_crm, package_env, command):
    arguments = [command]
    if command == "get_customer_detail":
        arguments.extend(["--customer-id", remote_crm["own_id"]])
    elif command == "list_recent_customers":
        arguments.extend(["--days", "365", "--limit", "200"])
    elif command == "get_pipeline_summary":
        arguments.extend(["--dimension", "owner"])
    else:
        arguments.extend(["--limit", "200"])
    result, payload = run_query(remote_crm, package_env, *arguments)
    data = successful_data(result, payload)
    if command == "get_customer_detail":
        assert data["customer_id"] == remote_crm["own_id"]
        assert len(data["followup_logs"]) == 5
    elif command == "get_pipeline_summary":
        assert data["dimension"] == "owner"
        assert data["total_customers"] == len(remote_crm["visible_ids"])
    else:
        ids = {item["customer_id"] for item in data["items"]}
        assert ids <= remote_crm["visible_ids"]
        if command == "search_customers":
            assert ids == remote_crm["visible_ids"]
        if command == "get_overdue_followups":
            assert data["items"]
            assert all(item["overdue_days"] >= 1 for item in data["items"])


def test_upload_client_chinese_customer_name_is_exact(remote_crm, package_env):
    result, payload = run_query(
        remote_crm, package_env, "get_customer_detail", "--customer-name", remote_crm["own_name"],
    )
    assert successful_data(result, payload)["customer_id"] == remote_crm["own_id"]
    result, payload = run_query(
        remote_crm, package_env, "get_customer_detail", "--customer-name", remote_crm["own_name"][:2],
    )
    assert result.returncode != 0
    assert payload["error"]["code"] == "NOT_FOUND"


def test_upload_client_queries_v2_board_filters_and_growth(remote_crm, package_env):
    board = successful_data(*run_query(
        remote_crm, package_env, "search_customers", "--board", "delivery", "--delivery-status", "交付完成",
        "--customer-type", "代理商,渠道", "--customer-type", "C端", "--stage", "FDE交付", "--limit", "200",
    ))
    assert board["items"] and all(
        row["board"] == "delivery" and row["stage"] == "FDE交付" and row["delivery_status"] == "交付完成"
        and row["customer_type"] in {"代理商", "渠道", "C端"} for row in board["items"]
    )
    dashboard = successful_data(*run_query(remote_crm, package_env, "get_pipeline_summary", "--dimension", "stage"))
    assert len(dashboard["items"]) == 7 and "closed_amount_total" in dashboard
    growth = successful_data(*run_query(remote_crm, package_env, "growth-trends", "--granularity", "year", "--period", "2026"))
    assert growth["period"] == "2026" and len(growth["periods"]) == 12
    assert {row["owner_id"] for row in growth["items"]} == {"sales_a"}


def test_upload_client_reads_active_template_and_uses_stable_stage_codes(remote_crm, package_env):
    schema = successful_data(*run_query(remote_crm, package_env, "meta-schema"))
    assert schema["template_code"] == "ai_solution" and schema["branding"]["amount_unit"] == "万元"
    assert schema["role"]["row_scope"] == "shared_masked"
    records = successful_data(*run_query(remote_crm, package_env, "search_customers",
                                        "--board", "delivery", "--stage", "delivery", "--delivery-status", "complete"))
    assert records["items"] and all(row["stage_code"] == "delivery" for row in records["items"])


def test_upload_client_respects_detail_rbac(remote_crm, package_env):
    package_env = switched_env(remote_crm, package_env, "generalist")
    result, payload = run_query(
        remote_crm, package_env, "get_customer_detail", "--user-id", "generalist", "--customer-id", remote_crm["outsider_id"],
    )
    assert result.returncode != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "NOT_FOUND"
    assert "data" not in payload


@pytest.mark.parametrize("command", ["search_customers", "get_customer_detail", "get_pipeline_summary"])
def test_upload_client_generalist_receives_financial_fields_in_scope(remote_crm, package_env, command):
    package_env = switched_env(remote_crm, package_env, "generalist")
    arguments = ["--user-id", "generalist", command]
    if command == "get_customer_detail":
        arguments.extend(["--customer-id", remote_crm["support_id"]])
    result, payload = run_query(remote_crm, package_env, *arguments)
    data = successful_data(result, payload, "generalist")
    if command == "get_pipeline_summary":
        assert "closed_amount_total" in data
    elif command == "search_customers":
        assert all("contract_amount" in row for row in data["items"])
    else:
        assert "contact_info" in data and "contract_amount" in data


def test_upload_client_date_range_reaches_server_aggregation(remote_crm, package_env):
    package_env = switched_env(remote_crm, package_env, "ceo")
    date_filter = remote_crm["date_filter"]
    result, payload = run_query(
        remote_crm, package_env, "get_pipeline_summary", "--user-id", "ceo",
        "--dimension", "type", "--start-date", date_filter, "--end-date", date_filter,
    )
    data = successful_data(result, payload, "ceo")
    assert data["date_range"] == {"start": date_filter, "end": date_filter}
    assert data["total_customers"] == remote_crm["date_count"]
    assert 0 < data["total_customers"] < remote_crm["all_count"]


def test_upload_audit_logs_passes_filters_and_offset_to_read_only_endpoint(remote_crm, package_env):
    token = remote_crm["switch_tokens"]["ceo"]
    package_env["CRM_SWITCH_TOKEN"] = "tok_" + "x" * 43
    day = (BASE_DATE - timedelta(days=1)).isoformat()
    result, payload = run_query(
        remote_crm, package_env, "audit-logs", "--user-id", "ceo",
        "--switch-token", token["token"],
        "--start-date", day, "--end-date", day, "--source", "ai_skill",
        "--action", "add_followup", "--keyword", "新增跟进记录", "--limit", "1", "--offset", "1",
    )
    data = successful_data(result, payload, "ceo")
    assert payload["context"]["authentication"] == {"method": "switch_token", "token_id": token["token_id"]}
    assert token["token"] not in result.stdout and token["token"] not in result.stderr
    assert data["date_range"] == {"start": day, "end": day}
    assert data["limit"] == data["offset"] == 1 and data["total"] > 1
    row, = data["items"]
    assert row["source"] == "ai_skill" and row["created_at"].startswith(day)
    assert "新增跟进记录" in row["summary"]
    expected_from, expected_to = business_range_utc(BASE_DATE - timedelta(days=1), BASE_DATE - timedelta(days=1))
    assert remote_crm["audit_requests"][-1] == ("GET", "ceo", {
        "created_from": expected_from.isoformat() + "Z", "created_to": expected_to.isoformat() + "Z",
        "source": "ai_skill", "action": "add_followup", "keyword": "新增跟进记录", "limit": "1", "offset": "1",
    })


def test_upload_audit_logs_recent_days_and_default_limit(remote_crm, package_env):
    package_env = switched_env(remote_crm, package_env, "guo")
    before = business_today()
    result, payload = run_query(remote_crm, package_env, "audit-logs", "--user-id", "guo", "--days", "7")
    data = successful_data(result, payload, "guo")
    end = datetime.fromisoformat(data["date_range"]["end"]).date()
    assert before <= end <= business_today()
    assert data["date_range"]["start"] == (end - timedelta(days=6)).isoformat()
    assert data["limit"] == 15 and data["offset"] == 0
    assert all(
        data["date_range"]["start"]
        <= datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).replace(tzinfo=timezone.utc).astimezone(BUSINESS_TZ).date().isoformat()
        <= end.isoformat()
        for row in data["items"]
    )


def test_upload_audit_logs_does_not_retry_or_elevate_default_identity(remote_crm, package_env):
    package_env["CRM_USER_ID"] = ""
    package_env["CRM_DEMO_USER_ID"] = "ceo"
    before = len(remote_crm["audit_requests"])
    result, payload = run_query(remote_crm, package_env, "audit-logs", "--days", "7")
    assert result.returncode == 1 and payload["ok"] is False
    assert payload["error"]["code"] == "FORBIDDEN" and "data" not in payload
    assert payload["context"]["user_id"] == "sales_a"
    assert [(method, actor) for method, actor, _ in remote_crm["audit_requests"][before:]] == [("GET", "sales_a")]


def test_upload_rejects_target_without_token_before_http(remote_crm, package_env):
    package_env["CRM_API_BASE_URL"] = "invalid http endpoint"
    result, payload = run_query(remote_crm, package_env, "audit-logs", "--user-id", "ceo")
    assert result.returncode == 1 and payload["error"]["code"] == "FORBIDDEN"
    assert "--switch-token" in payload["error"]["message"]
    assert "context" not in payload


def test_operator_helper_issues_and_revokes_over_http_without_printing_pin(remote_crm, package_env):
    entry = PROJECT_ROOT / "scripts/issue_switch_token.py"
    environment = {**package_env, "DEMO_SWITCH_PIN": TEST_SWITCH_PIN}

    def call(*args):
        result = subprocess.run([sys.executable, str(entry), *args], env=environment,
                                capture_output=True, text=True, encoding="utf-8", timeout=20)
        assert TEST_SWITCH_PIN not in result.stdout and TEST_SWITCH_PIN not in result.stderr
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    issued = call("issue", "--target", "ceo", "--reason", "校验操作命令", "--ttl", "5")
    assert issued["target_user_id"] == "ceo" and issued["token"].startswith("tok_")
    revoked = call("revoke", "--token-id", issued["token_id"])
    assert revoked["token_id"] == issued["token_id"] and "token" not in revoked
    result, data = run_query(remote_crm, package_env, "audit-logs", "--user-id", "ceo", "--switch-token", issued["token"])
    assert result.returncode == 1 and data["error"]["code"] == "FORBIDDEN"
    assert issued["token"] not in result.stdout and issued["token"] not in result.stderr


@pytest.mark.parametrize("dates", [
    ("--start-date", "2026-12-20"),
    ("--start-date", "2026-12-21", "--end-date", "2026-12-20"),
    ("--days", "7", "--start-date", "2026-12-20", "--end-date", "2026-12-21"),
])
def test_upload_audit_logs_rejects_invalid_date_filters_without_querying(remote_crm, package_env, dates):
    before = len(remote_crm["audit_requests"])
    result, payload = run_query(remote_crm, package_env, "audit-logs", "--user-id", "ceo", *dates)
    assert result.returncode == 1 and payload["error"]["code"] == "INVALID_ARGUMENT"
    assert len(remote_crm["audit_requests"]) == before


def test_upload_client_defaults_to_sales_a_without_configured_identity(remote_crm, package_env):
    package_env["CRM_USER_ID"] = ""
    package_env["CRM_DEMO_USER_ID"] = "ceo"
    result, payload = run_query(remote_crm, package_env, "search_customers")
    successful_data(result, payload, "sales_a")


def test_upload_client_rejects_invalid_base_url(remote_crm, package_env):
    package_env["CRM_API_BASE_URL"] = "ftp://127.0.0.1:8000"
    result, payload = run_query(remote_crm, package_env, "search_customers")
    assert result.returncode != 0
    assert payload["error"]["code"] in {"INVALID_ARGUMENT", "CONFIGURATION_ERROR"}


def test_upload_client_reports_network_failure(remote_crm, package_env):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        package_env["CRM_API_BASE_URL"] = f"http://127.0.0.1:{unavailable.getsockname()[1]}"
        result, payload = run_query(remote_crm, package_env, "search_customers", "--timeout", "1")
    assert result.returncode != 0
    assert payload["error"]["code"] == "NETWORK_ERROR"


def test_upload_script_imports_only_standard_library():
    source = QUERY_SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "Upload client must not import local project modules"
            imported_roots.add((node.module or "").split(".", 1)[0])
    assert imported_roots <= sys.stdlib_module_names | {"__future__"}
    assert "backend" not in imported_roots


def test_upload_archive_has_one_root_skill_and_matches_directory(tmp_path):
    skills = sorted(path.relative_to(PACKAGE_ROOT).as_posix() for path in PACKAGE_ROOT.rglob("SKILL.md"))
    assert skills == ["SKILL.md"]
    skill_text = (PACKAGE_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill_text.startswith("---\n")
    frontmatter = skill_text.split("---", 2)[1]
    assert "name: enterprise-crm-assistant" in frontmatter
    assert any(line.startswith("description:") and line.partition(":")[2].strip() for line in frontmatter.splitlines())
    expected = {
        path.relative_to(PACKAGE_ROOT).as_posix(): path.read_bytes()
        for path in PACKAGE_ROOT.rglob("*") if path.is_file()
        and path.relative_to(PACKAGE_ROOT).as_posix() not in {"config.json", "scripts/config.json"}
    }
    assert "scripts/crm_query.py" in expected
    assert not any("__pycache__" in name or name.endswith(".pyc") for name in expected)
    with ZipFile(PACKAGE_ZIP) as archive:
        assert archive.testzip() is None
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        assert len(names) == len(set(names))
        assert sorted(name for name in names if PurePosixPath(name).name == "SKILL.md") == ["SKILL.md"]
        assert set(names) == set(expected)
        assert not any(PurePosixPath(name).name in {".env", "config.json"} for name in names)
        for name in names:
            relative = PurePosixPath(name)
            assert not relative.is_absolute() and ".." not in relative.parts and "\\" not in name
            assert archive.read(name) == expected[name]
        archive.extractall(tmp_path / "extracted")
    extracted = {
        path.relative_to(tmp_path / "extracted").as_posix(): path.read_bytes()
        for path in (tmp_path / "extracted").rglob("*") if path.is_file()
    }
    assert extracted == expected
