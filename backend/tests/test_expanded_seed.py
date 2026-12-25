"""Fixed-seed scale, anchor stability, role isolation and reset safety."""

from collections import Counter
from datetime import timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from sqlalchemy import select

from backend.core.config import Settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.models import AuditLog, Customer, Department, FollowupLog, Role, User
from backend.seed_data import BASE_DATE, DEMO_CUSTOMERS, STAGE_COUNTS, TYPE_COUNTS, seed_database
from scripts.reset_demo_db import rebuild


def snapshot():
    engine = create_db_engine(Settings(database_url="sqlite://", host="127.0.0.1", port=8000, _env_file=None))
    try:
        create_tables(engine)
        with make_session_factory(engine)() as session:
            seed_database(session)
            session.commit()
            return [
                tuple((key, str(value)) for key, value in sorted(vars(row).items()) if not key.startswith("_"))
                for model in (User, Department, Customer, FollowupLog, AuditLog)
                for row in session.scalars(select(model)).all()
            ]
    finally:
        engine.dispose()


def test_expanded_seed_exact_counts_distribution_and_masked_uniqueness(db):
    customers = db.scalars(select(Customer)).all()
    logs = db.scalars(select(FollowupLog)).all()
    users = db.scalars(select(User)).all()
    assert len(customers) == 150
    assert len(logs) == 540
    user_ids = {user.user_id for user in users}
    assert user_ids == {"ceo", "sales_director", "sales_a", "sales_b", "presales", "marketing", "sysadmin"}
    assert sum(user.role == Role.SALESPERSON for user in users) == 2
    assert Counter(row.owner_id for row in customers) == {"sales_a": 72, "sales_b": 72, "marketing": 6}
    audits = db.scalars(select(AuditLog)).all()
    assert len(audits) == 36
    assert {row.actor_id for row in audits} <= user_ids
    assert {row.operator_id for row in logs} <= user_ids
    assert all(row.created_by_id in user_ids and {user.user_id for user in row.collaborators} <= user_ids for row in customers)
    assert all(row.support_assignee_id == ("presales" if row.need_support else None) for row in customers)
    assert all(row.estimated_amount is None for row in customers if row.owner_id == "marketing")
    assert 8_000 < sum(row.estimated_amount or 0 for row in customers) < 10_000
    assert any(row.owner_id == "sales_a" and row.need_support and row.next_followup_at < BASE_DATE for row in customers)
    assert Counter(customer.stage for customer in customers) == STAGE_COUNTS
    assert Counter(customer.customer_type for customer in customers) == TYPE_COUNTS
    added = [row for row in customers if int(row.customer_id[-3:]) > 15]
    assert len({row.customer_name for row in added}) == 135
    assert len({row.contact_info for row in added}) == 135
    assert len({row.customer_name for row in customers}) == 150
    assert all("****" in row.contact_info for row in customers)
    assert all(not re.search(r"脱敏样本|虚构|示例|\d+号", row.customer_name) for row in customers)
    assert all(BASE_DATE - timedelta(days=60) <= log.followup_date.date() <= BASE_DATE for log in logs)
    assert 25 <= sum(log.followup_date.date() >= BASE_DATE - timedelta(days=7) for log in logs) <= 35
    assert sum(row.need_support for row in customers) == 20
    assert sum(row.next_followup_at < BASE_DATE and row.stage.value not in {"成交", "搁置", "流失"} for row in customers) == 22


def test_anchor_ids_roles_and_relationships_preserved(db):
    for number, (name, kind, owner, stage, priority, amount, offset, assignee) in enumerate(DEMO_CUSTOMERS, 1):
        customer = db.get(Customer, f"cust-{number:03d}")
        assert (customer.customer_name, customer.customer_type, customer.owner_id, customer.stage, customer.priority) == (name, kind, owner, stage, priority)
        assert customer.support_assignee_id == assignee
        assert customer.next_followup_at == BASE_DATE + timedelta(days=offset)
    assert [user.user_id for user in db.get(Customer, "cust-002").collaborators] == ["sales_a"]
    assert db.get(User, "sales_a").department_id == db.get(User, "sales_b").department_id == "sales"
    assert db.get(Department, "sales").name == "销售部"
    assert db.get(Department, "operations").name == "市场部"


def test_expanded_seed_is_byte_value_reproducible():
    assert snapshot() == snapshot()


def test_sales_director_sees_both_salespeople_and_neither_sees_market_queue(client, auth):
    def ids(actor):
        response = client.get("/api/customers?limit=200", headers=auth(actor))
        assert response.status_code == 200
        return {row["customer_id"] for row in response.json()["items"]}

    director, first, second = (ids(actor) for actor in ("sales_director", "sales_a", "sales_b"))
    assert len(director) == 144 and director == first | second
    assert first - second and second - first and first & second
    assert client.get("/api/customers/cust-004", headers=auth("sales_director")).status_code == 404
    assert client.get("/api/customers/cust-004", headers=auth("ceo")).status_code == 200


def test_reset_cli_rebuilds_scaled_database_and_keeps_backup(tmp_path):
    root = Path(__file__).resolve().parents[2]
    database = tmp_path / "reset.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE user_marker (value TEXT)")
        connection.execute("INSERT INTO user_marker VALUES ('preserve me in backup')")
    connection.close()
    result = subprocess.run(
        [sys.executable, str(root / "scripts/reset_demo_db.py"), "--yes", "--database-url", "sqlite:///" + database.as_posix()],
        cwd=tmp_path, env={**os.environ, "PYTHONUTF8": "1"}, text=True, encoding="utf-8", capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    body = json.loads(result.stdout)
    assert body["counts"] == {"users": 7, "customers": 150, "followups": 540, "audit_logs": 36}
    with sqlite3.connect(body["backup"]) as connection:
        assert connection.execute("SELECT value FROM user_marker").fetchone()[0] == "preserve me in backup"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM customers").fetchone()[0] == 150


def test_reset_uses_sqlite_transaction_if_windows_blocks_file_replace(tmp_path, monkeypatch):
    database = tmp_path / "crm.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE user_marker (value TEXT)")
        connection.execute("INSERT INTO user_marker VALUES ('original')")
    connection.close()

    def blocked_replace(source, target):
        assert source.parent == target.parent == tmp_path
        error = PermissionError("file cannot be renamed")
        error.winerror = 5
        raise error

    monkeypatch.setattr(Path, "replace", blocked_replace)
    result = rebuild(database)
    with sqlite3.connect(result["backup"]) as backup:
        assert backup.execute("SELECT value FROM user_marker").fetchone() == ("original",)
    backup.close()
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM users").fetchone() == (7,)
        assert connection.execute("SELECT count(*) FROM customers").fetchone() == (150,)
        assert connection.execute("PRAGMA quick_check").fetchone() == ("ok",)
    connection.close()
