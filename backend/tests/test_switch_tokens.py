"""Exercise strict AI identities, lifecycle audits, and additive migration."""

from contextlib import closing
from datetime import timedelta
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest
from sqlalchemy import func, select

from backend.core.clock import utc_now
from backend.core.config import Settings
from backend.core.database import create_db_engine, create_tables
from backend.core.identity import switch_token_digest
from backend.main import create_app
from backend.mcp_server.runtime import ToolRuntime
from backend.models import AuditLog, Customer, DemoSwitchToken, User
from backend.seed_data import seed_database


PIN = "test-only-switch-pin"
PIN_HEADERS = {"X-Demo-Switch-Pin": PIN}
TOKEN_PATH = "/api/demo/switch-tokens"


@pytest.fixture
def strict_client(tmp_path):
    settings = Settings(database_url="sqlite:///" + (tmp_path / "strict.db").as_posix(),
                        host="127.0.0.1", port=8000, demo_auth_enabled=True,
                        ai_role_switch_strict=True, demo_switch_pin=PIN, _env_file=None)
    app = create_app(settings)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        yield client


def ai(user, token=None):
    headers = {"X-Client-Source": "ai_skill", "X-User-Id": user}
    if token:
        headers["X-Demo-Switch-Token"] = token
    return headers


def test_template_metadata_uses_the_existing_strict_ai_identity(strict_client):
    assert strict_client.get("/api/meta/schema", headers=ai("ceo")).status_code == 403
    default = strict_client.get("/api/meta/schema", headers=ai("sales_a"))
    assert default.status_code == 200 and default.json()["role"]["code"] == "ai_expert"


def issue(client, target, **kwargs):
    response = client.post(TOKEN_PATH, headers=PIN_HEADERS, json={
        "target_user_id": target, "reason": "测试授权", **kwargs,
    })
    assert response.status_code == 201 and response.headers["Cache-Control"] == "no-store"
    assert PIN not in response.text
    return response.json()


@pytest.mark.parametrize("user", ["ceo", "guo"])
def test_strict_ai_rejects_privileged_id_without_token_but_preserves_web(strict_client, user):
    for path in ("/api/me", "/api/users", "/api/customers", "/api/audit-logs", "/api/audit-logs/export"):
        assert strict_client.get(path, headers=ai(user)).status_code == 403
    assert strict_client.patch("/api/customers/cust-001", headers=ai(user),
                               json={"remark": "不能保存"}).status_code == 403
    assert strict_client.get("/api/me", headers={"X-User-Id": user}).status_code == 200
    assert strict_client.get("/api/audit-logs", headers={"X-User-Id": user}).status_code == 200
    assert strict_client.get("/api/customers", headers=ai("sales_a")).status_code == 200
    assert strict_client.get("/api/audit-logs", headers=ai("sales_a")).status_code == 403


def test_effective_token_is_hashed_and_attached_to_atomic_write_audit(strict_client):
    credential = issue(strict_client, "ceo")
    token = credential["token"]
    token_id = credential["token_id"]
    headers = ai("ceo", token)
    identity = strict_client.get("/api/me", headers=headers)
    assert identity.status_code == 200 and identity.json()["user_id"] == "ceo"
    assert identity.headers["X-CRM-AI-Auth"] == "switch_token"
    assert identity.headers["X-Demo-Switch-Token-Id"] == token_id
    assert strict_client.get("/api/customers?limit=1", headers=headers).json()["total"] == 150
    assert strict_client.patch("/api/customers/cust-002/assignment", headers=headers,
                               json={"owner_id": "sales_a"}).status_code == 403
    assert strict_client.delete("/api/customers/cust-002", headers=headers).status_code == 405
    path = "/api/customers/cust-002"
    updated = strict_client.patch(path, headers=headers, json={"remark": "令牌授权修改"})
    assert updated.status_code == 200
    assert updated.json()["write_confirmation"]["actor_id"] == "ceo"
    logs = strict_client.get("/api/audit-logs?limit=200", headers=headers)
    assert logs.status_code == 200 and token not in logs.text and PIN not in logs.text
    item = next(row for row in logs.json()["items"] if row.get("switch_token_id") == token_id
                and row["action"] == "update_customer")
    assert item["source"] == "ai_skill" and item["actor_id"] == "ceo" and item["target_id"] == "cust-002"
    assert item["changes"][0]["new"] == "令牌授权修改"
    with strict_client.app.state.session_factory() as db:
        stored = db.get(DemoSwitchToken, token_id)
        assert stored.token_hash == switch_token_digest(token) and stored.token_hash != token
        assert stored.issued_by == "demo-switch-pin" and stored.reason == "测试授权"
        assert stored.expires_at - stored.created_at == timedelta(minutes=15)
        lifecycle = db.scalar(select(AuditLog).where(AuditLog.target_id == token_id))
        assert lifecycle.action == "issue_switch_token" and lifecycle.target_type == "demo_switch_token"


def test_invalid_expired_wrong_target_and_revoked_tokens_never_grant_access(strict_client):
    credential = issue(strict_client, "ceo", ttl_minutes=1)
    token, token_id = credential["token"], credential["token_id"]
    assert strict_client.get("/api/me", headers=ai("ceo", "tok_" + "X" * 43)).status_code == 403
    assert strict_client.get("/api/me", headers=ai("guo", token)).status_code == 403
    with strict_client.app.state.session_factory() as db:
        db.get(DemoSwitchToken, token_id).expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    assert strict_client.get("/api/me", headers=ai("ceo", token)).status_code == 403
    active = issue(strict_client, "guo", ttl_minutes=60)
    assert strict_client.get("/api/audit-logs", headers=ai("guo", active["token"])).status_code == 200
    for selector in ({"token": active["token"]}, {"token_id": active["token_id"]}):
        revoked = strict_client.post(TOKEN_PATH + "/revoke", headers=PIN_HEADERS, json=selector)
        assert revoked.status_code == 200 and active["token"] not in revoked.text
        assert revoked.json()["token_id"] == active["token_id"]
    assert strict_client.get("/api/audit-logs", headers=ai("guo", active["token"])).status_code == 403
    history = strict_client.get("/api/audit-logs?action=revoke_switch_token", headers={"X-User-Id": "ceo"}).json()
    assert history["total"] == 1 and history["items"][0]["switch_token_id"] == active["token_id"]


def test_operator_pin_required_and_secrets_not_reflected(strict_client):
    body = {"target_user_id": "ceo", "reason": "测试"}
    assert strict_client.post(TOKEN_PATH, json=body).status_code == 403
    wrong_pin = "test-wrong-secret"
    denied = strict_client.post(TOKEN_PATH, headers={"X-Demo-Switch-Pin": wrong_pin}, json=body)
    assert denied.status_code == 403 and wrong_pin not in denied.text
    assert strict_client.post(TOKEN_PATH, headers=PIN_HEADERS, json=body | {"ttl_minutes": 61}).status_code == 422
    assert strict_client.post(TOKEN_PATH, headers=PIN_HEADERS, json=body | {"target_user_id": "missing"}).status_code == 403
    token = issue(strict_client, "ceo")
    invalid = strict_client.post(TOKEN_PATH + "/revoke", headers=PIN_HEADERS, json={
        "token_id": token["token_id"], "token": token["token"], "extra": PIN,
    })
    assert invalid.status_code == 422 and token["token"] not in invalid.text and PIN not in invalid.text
    with strict_client.app.state.session_factory() as db:
        db.get(User, "ceo").is_active = False
        db.commit()
    assert strict_client.post(TOKEN_PATH, headers=PIN_HEADERS, json=body).status_code == 403
    assert strict_client.get("/api/me", headers=ai("ceo", token["token"])).status_code == 403
    settings = strict_client.app.state.settings
    strict_client.app.state.settings = settings.model_copy(update={"demo_switch_pin": SecretStr("")})
    assert strict_client.post(TOKEN_PATH, headers=PIN_HEADERS, json=body).status_code == 403
    assert strict_client.post(TOKEN_PATH + "/revoke", headers=PIN_HEADERS, json={"token_id": token["token_id"]}).status_code == 403


def test_pin_lifecycle_rolls_back_if_audit_fails(strict_client, monkeypatch):
    issued = issue(strict_client, "ceo")

    def audit_unavailable(*args):
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr("backend.services.demo_switch.record_switch_audit", audit_unavailable)
    with pytest.raises(RuntimeError, match="audit insert failed"):
        issue(strict_client, "ceo")
    with pytest.raises(RuntimeError, match="audit insert failed"):
        strict_client.post(TOKEN_PATH + "/revoke", headers=PIN_HEADERS, json={"token_id": issued["token_id"]})
    with strict_client.app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(DemoSwitchToken)) == 1
        assert db.get(DemoSwitchToken, issued["token_id"]).revoked_at is None


def test_new_table_and_optional_metadata_preserve_seeded_database(strict_client):
    settings = strict_client.app.state.settings
    path = Path(settings.database_url.removeprefix("sqlite:///"))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE demo_switch_tokens")
        db.execute("ALTER TABLE audit_logs DROP COLUMN switch_token_id")
        old_customers = db.execute("SELECT * FROM customers ORDER BY customer_id").fetchall()
        old_audits = db.execute("SELECT id, changes_json FROM audit_logs ORDER BY id").fetchall()
    engine = create_db_engine(settings)
    try:
        create_tables(engine)
        create_tables(engine)
    finally:
        engine.dispose()
    with closing(sqlite3.connect(path)) as db:
        assert len(old_customers) == 150 and db.execute("SELECT * FROM customers ORDER BY customer_id").fetchall() == old_customers
        assert db.execute("SELECT id, changes_json FROM audit_logs ORDER BY id").fetchall() == old_audits
        assert db.execute("SELECT COUNT(*) FROM demo_switch_tokens").fetchone() == (0,)
        assert db.execute("SELECT COUNT(switch_token_id) FROM audit_logs").fetchone() == (0,)


def test_mcp_service_queries_cannot_bypass_strict_switch(strict_client, monkeypatch):
    runtime = ToolRuntime(strict_client.app.state.settings)
    try:
        monkeypatch.delenv("CRM_SWITCH_TOKEN", raising=False)
        arguments = {"user_id": "ceo", "limit": 1}
        assert runtime.execute("search_customers", arguments)["error"]["code"] == "FORBIDDEN"
        monkeypatch.setenv("CRM_SWITCH_TOKEN", issue(strict_client, "ceo")["token"])
        assert runtime.execute("search_customers", arguments)["data"]["total"] == 150
        assert runtime.execute("search_customers", {**arguments, "user_id": "guo"})["error"]["code"] == "FORBIDDEN"
    finally:
        runtime.close()
