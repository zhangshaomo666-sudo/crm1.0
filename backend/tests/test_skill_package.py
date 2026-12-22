"""Verify the upload package and its dependency-free HTTP client end to end."""

import ast
from datetime import timedelta
import json
import os
from pathlib import Path, PurePosixPath
import socket
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
from zipfile import ZipFile

import pytest
from sqlalchemy import select
import uvicorn

from backend.core.config import Settings
from backend.core.database import create_tables
from backend.main import create_app
from backend.models import Customer, FollowupLog, FollowupMethod, FollowupResult
from backend.seed_data import seed_database


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = PROJECT_ROOT / "dist" / "crm-skill"
QUERY_SCRIPT = PACKAGE_ROOT / "scripts" / "crm_query.py"
PACKAGE_ZIP = PROJECT_ROOT / "dist" / "crm-skill.zip"


@pytest.fixture(scope="module")
def remote_crm(tmp_path_factory):
    """Serve an isolated database over a real loopback HTTP socket."""
    workdir = tmp_path_factory.mktemp("upload-http")
    settings = Settings(
        database_url=f"sqlite:///{(workdir / 'crm.sqlite3').as_posix()}",
        host="127.0.0.1", port=8000, demo_auth_enabled=True, _env_file=None,
    )
    application = create_app(settings)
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
        visible_ids = {
            customer.customer_id for customer in customers
            if customer.owner_id == "sales_a"
            or any(user.user_id == "sales_a" for user in customer.collaborators)
        }
        support_ids = {
            customer.customer_id for customer in customers
            if customer.need_support and customer.support_assignee_id == "presales"
        }
        info = {
            "own_id": first.customer_id, "own_name": first.customer_name,
            "visible_ids": visible_ids, "support_ids": support_ids,
            "support_id": next(iter(support_ids)),
            "outsider_id": next(customer.customer_id for customer in customers if customer.customer_id not in visible_ids),
            "date_filter": first.last_followup_at.date().isoformat(),
            "date_count": sum(
                customer.last_followup_at.date() == first.last_followup_at.date()
                for customer in customers
            ),
            "all_count": len(customers), "workdir": workdir,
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
    assert payload["context"]["timezone"] == "UTC"
    return payload["data"]


def assert_no_amount(value):
    if isinstance(value, dict):
        assert not any("amount" in key.lower() for key in value), value
        for nested in value.values():
            assert_no_amount(nested)
    elif isinstance(value, list):
        for nested in value:
            assert_no_amount(nested)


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


def test_upload_client_respects_detail_rbac(remote_crm, package_env):
    result, payload = run_query(
        remote_crm, package_env, "get_customer_detail", "--customer-id", remote_crm["outsider_id"],
    )
    assert result.returncode != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "NOT_FOUND"
    assert "data" not in payload


@pytest.mark.parametrize("command", ["search_customers", "get_customer_detail", "get_pipeline_summary"])
def test_upload_client_presales_never_receives_amount(remote_crm, package_env, command):
    arguments = ["--user-id", "presales", command]
    if command == "get_customer_detail":
        arguments.extend(["--customer-id", remote_crm["support_id"]])
    result, payload = run_query(remote_crm, package_env, *arguments)
    successful_data(result, payload, "presales")
    assert_no_amount(payload)


def test_upload_client_date_range_reaches_server_aggregation(remote_crm, package_env):
    date_filter = remote_crm["date_filter"]
    result, payload = run_query(
        remote_crm, package_env, "get_pipeline_summary", "--user-id", "ceo",
        "--dimension", "type", "--start-date", date_filter, "--end-date", date_filter,
    )
    data = successful_data(result, payload, "ceo")
    assert data["date_range"] == {"start": date_filter, "end": date_filter}
    assert data["total_customers"] == remote_crm["date_count"]
    assert 0 < data["total_customers"] < remote_crm["all_count"]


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
    }
    assert "scripts/crm_query.py" in expected
    assert not any("__pycache__" in name or name.endswith(".pyc") for name in expected)
    with ZipFile(PACKAGE_ZIP) as archive:
        assert archive.testzip() is None
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        assert len(names) == len(set(names))
        assert sorted(name for name in names if PurePosixPath(name).name == "SKILL.md") == ["SKILL.md"]
        assert set(names) == set(expected)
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
