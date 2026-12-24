"""Fixed-seed scale, anchor stability, department isolation and reset safety."""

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
    assert len(users) == 18
    assert sum(user.role == Role.SALESPERSON for user in users) == 8
    assert len(db.scalars(select(AuditLog)).all()) == 36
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
    assert db.get(User, "sales_b").department_id == "sales_east"
    assert db.get(User, "sales_c").department_id == "operations"
    assert db.get(Department, "sales").name == "销售一部"
    assert db.get(Department, "operations").name == "销售二部"


def test_expanded_seed_is_byte_value_reproducible():
    assert snapshot() == snapshot()


def test_two_department_managers_do_not_cross_scopes(client, db, auth):
    first = client.get("/api/customers?limit=200", headers=auth("sales_director")).json()
    second = client.get("/api/customers?limit=200", headers=auth("sales_director_b")).json()
    first_ids = {row["customer_id"] for row in first["items"]}
    second_ids = {row["customer_id"] for row in second["items"]}
    assert first_ids and second_ids and first_ids.isdisjoint(second_ids)
    assert len(first_ids | second_ids) == 150
    assert client.get("/api/customers/cust-004", headers=auth("sales_director")).status_code == 404
    assert client.get("/api/customers/cust-001", headers=auth("sales_director_b")).status_code == 404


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
    assert body["counts"] == {"users": 18, "customers": 150, "followups": 540, "audit_logs": 36}
    with sqlite3.connect(body["backup"]) as connection:
        assert connection.execute("SELECT value FROM user_marker").fetchone()[0] == "preserve me in backup"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM customers").fetchone()[0] == 150
