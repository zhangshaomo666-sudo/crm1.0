"""Verify that the same application runs both templates without data loss."""

import json
from pathlib import Path
import subprocess
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.database import create_db_engine, create_tables
from backend.core.product_config import DEFAULT_TEMPLATE, get_product, read_template
from backend.core.config import Settings
from backend.models import AuditLog, Customer, FollowupLog
from backend.seed_data import seed_database
from backend.schemas.template import ProductTemplate
from backend.services.templates import apply_product
from backend.tests.test_v2 import payload

GENERAL = DEFAULT_TEMPLATE.with_name("general_b2b.yaml")


def test_default_config_and_schema_use_same_vocabulary(client, auth):
    headers = auth("sales_a")
    config = client.get("/api/meta/config", headers=headers).json()
    schema = client.get("/api/meta/schema", headers=headers).json()
    assert config["template_code"] == "ai_solution"
    assert config["branding"]["amount_unit"] == "万元"
    assert [card["metric"] for card in config["dashboard"]["kpis"]] == [
        "estimated_amount_total", "closed_amount_total", "received_amount_total", "pending_amount_total",
    ]
    assert {stage["name"] for stage in config["stages"] if stage["is_won"]} == {"签署协议", "FDE交付"}
    assert schema == {key: config[key] for key in schema}
    assert "assign_web" not in schema["role"]["permissions"]
    assert schema["role"]["other_field_policy"] == {"contact": "hidden", "finance": "hidden", "notes": "hidden"}
    assert client.get("/api/meta/schema", headers={**auth("ceo"), "X-Client-Source": "ai_skill"}).status_code == 200


def test_general_template_changes_scope_export_status_and_semantic_totals(client, db, auth):
    before = {model: db.scalar(select(func.count()).select_from(model)) for model in (Customer, AuditLog, FollowupLog)}
    report = apply_product(db, read_template(GENERAL), {"delivery": "signed"})
    db.commit()
    assert report["customers"] == before[Customer] == 150
    for model, count in before.items():
        assert db.scalar(select(func.count()).select_from(model)) == count
    ceo = auth("ceo")
    config = client.get("/api/meta/config", headers=ceo).json()
    assert config["branding"]["app_title"] == "通用客户管理系统"
    assert not config["features"]["enable_sub_statuses"]
    assert not any(stage["sub_statuses"] for stage in config["stages"])
    assert "FDE" not in json.dumps(config, ensure_ascii=False)
    assert client.get("/api/customers/export", headers=ceo).status_code == 403
    assert client.get("/api/audit-logs/export", headers=ceo).status_code == 403
    assert client.get("/api/audit-logs", headers=ceo).status_code == 200
    assert client.get("/api/customers/cust-004", headers=auth("sales_a")).status_code == 404
    assert client.get("/api/customers/cust-002", headers=auth("sales_a")).status_code == 200
    rows = client.get("/api/customers", params={"board": "delivery"}, headers=ceo).json()["items"]
    assert rows and all(row["stage"] == "已成交" and row["delivery_status"] is None for row in rows)
    assert client.get("/api/customers", params={"delivery_status": "complete"}, headers=ceo).status_code == 422

    generalist = auth("generalist")
    created = client.post("/api/customers", headers=ceo, json=payload(
        customer_name="模板验收通用商机", stage="signed", estimated_amount="111.25",
        received_amount="0.05", owner_id="sales_a", extra_fields={"tender_ref": "BID-009"},
    ))
    assert created.status_code == 201, created.text
    assert created.json()["stage"] == "已成交" and created.json()["signed_at"]
    key = created.json()["customer_id"]
    path = f"/api/customers/{key}"
    assert client.get(path, headers=generalist).json()["extra_fields"] == {"tender_ref": "BID-009"}
    assert client.get(path, headers=auth("sales_b")).json()["extra_fields"] == {}
    assert client.get(path, headers=auth("sales_a")).json()["extra_fields"] == {"tender_ref": "BID-009"}
    assert client.patch(path, headers=auth("sales_b"), json={"extra_fields": {"tender_ref": "伪造"}}).status_code == 403
    assert client.patch(path, headers=auth("sales_a"), json={"extra_fields": {"tender_ref": 13}}).status_code == 422
    assert client.patch(path, headers=ceo, json={"extra_fields": {"unknown": "拒绝"}}).status_code == 422
    filters = {"keyword": "模板验收通用商机"}
    matched = client.get("/api/customers", headers=ceo, params=[*filters.items(), ("stage", "proposal,signed"), ("stage", "lost")]).json()
    assert matched["total"] == 1 and matched["items"][0]["extra_fields"]["tender_ref"] == "BID-009"
    assert client.patch(path + "/assignment", headers={**ceo, "X-Client-Source": "ai_skill"},
                        json={"owner_id": "sales_b"}).status_code == 403
    summary = client.get("/api/dashboard/summary", headers=ceo, params=filters).json()
    assert (summary["won_count"], summary["lost_count"]) == (1, 0)
    assert (summary["closed_amount_total"], summary["pending_amount_total"]) == (111.25, 111.20)
    assert client.patch(path, headers=ceo, json={"stage": "lost"}).json()["stage"] == "已流失"
    summary = client.get("/api/dashboard/summary", headers=ceo, params=filters).json()
    assert (summary["won_count"], summary["lost_count"], summary["pending_amount_total"]) == (0, 1, 0)
    assert summary["collection_rate"] is None
    assert client.get(path, headers=generalist).status_code == 404


def test_flags_and_masking_control_read_write_and_summary(client, db, auth):
    definition = read_template(GENERAL).model_dump()
    definition["features"].update(enable_payment_tracking=False, enable_collaborators=False, enable_high_priority_tags=False)
    sales = next(role for role in definition["roles"] if role["code"] == "ai_expert")
    sales["other_field_policy"].update(notes="masked", contact="masked", finance="masked")
    apply_product(db, ProductTemplate.model_validate(definition), {"delivery": "signed"})
    db.commit()
    path = "/api/customers/cust-001"
    ceo = auth("ceo")
    assert client.patch(path, headers=ceo, json={"extra_fields": {"tender_ref": "受限记录"}}).status_code == 200
    assert client.patch(path, headers=ceo, json={"received_amount": 3}).status_code == 403
    assert client.patch(path + "/assignment", headers=ceo, json={"collaborator_ids": ["sales_b"]}).status_code == 403
    row = client.get(path, headers=auth("sales_b")).json()
    assert row["extra_fields"] == {"tender_ref": "••••"}
    assert row["contact_info"] == row["estimated_amount"] == "••••"
    assert not row["followup_logs"] and not row["high_priority_tags"] and not row["collaborator_ids"]
    assert "received_amount" not in row and "pending_amount" not in row
    summary = client.get("/api/dashboard/summary", headers=ceo).json()
    assert not {"received_amount_total", "pending_amount_total", "collection_rate"} & summary.keys()


def test_cli_preflight_is_read_only_accepts_json_and_requires_mapping(tmp_path):
    path = tmp_path / "crm.sqlite3"
    url = "sqlite:///" + path.as_posix()
    engine = create_db_engine(Settings(database_url=url, host="127.0.0.1", port=8000, _env_file=None))
    try:
        create_tables(engine)
        with Session(engine) as session:
            seed_database(session)
            session.commit()
        original = path.read_bytes()
        config = tmp_path / "general.json"
        config.write_text(read_template(GENERAL).model_dump_json(), encoding="utf-8")
        script = Path(__file__).resolve().parents[2] / "scripts" / "apply_template.py"

        def run(*args):
            result = subprocess.run([sys.executable, str(script), "--database-url", url, "--file", str(config), *args],
                                    check=False, capture_output=True, encoding="utf-8")
            return result.returncode, json.loads(result.stdout)

        status, failure = run("--dry-run")
        assert status == 1 and "--stage-map" in failure["error"]
        mapping = ("--stage-map", '{"delivery":"signed"}')
        status, report = run("--dry-run", *mapping)
        assert status == 0 and report["dry_run"] and report["customers"] == 150
        assert path.read_bytes() == original
        assert report["stages"] and all(item["new"] == "已成交" for item in report["stages"])
        status, report = run(*mapping)
        assert status == 0 and Path(report["backup"]).is_file()
        with Session(engine) as session:
            assert get_product(session).template_code == "general_b2b"
            assert session.scalar(select(func.count()).select_from(Customer)) == 150
        forbidden = read_template(GENERAL).model_dump()
        forbidden["ai_redlines"]["forbid_assign_owner"] = False
        forbidden["database_url"] = "forbidden-example"
        config.write_text(json.dumps(forbidden, ensure_ascii=False), encoding="utf-8")
        status, error = run("--dry-run", *mapping)
        assert status == 1 and "forbid_assign_owner" in error["error"] and "forbidden-example" not in error["error"]
    finally:
        engine.dispose()


def test_v2_upgrade_retains_business_rows_and_populates_default_template(tmp_path):
    settings = Settings(database_url="sqlite:///" + (tmp_path / "v2.sqlite3").as_posix(),
                        host="127.0.0.1", port=8000, _env_file=None)
    engine = create_db_engine(settings)
    try:
        create_tables(engine)
        with Session(engine) as session:
            seed_database(session)
            session.commit()
        with engine.begin() as conn:
            saved = {table: conn.exec_driver_sql(f"SELECT * FROM {table} ORDER BY 1").all()
                     for table in ("users", "customer_collaborators", "followup_logs", "customer_payment_logs", "audit_logs")}
            conn.exec_driver_sql("ALTER TABLE customers DROP COLUMN extra_fields")
            conn.exec_driver_sql("DELETE FROM app_settings")
        # A v2 DB has neither the JSON column nor an active template record.
        create_tables(engine)
        create_tables(engine)
        with Session(engine) as session:
            assert get_product(session).template_code == "ai_solution"
            assert session.scalar(select(func.count()).select_from(Customer)) == 150
            assert session.get(Customer, "cust-001").extra_fields == {}
        with engine.connect() as conn:
            assert not conn.exec_driver_sql("PRAGMA foreign_key_check").first()
            for table, rows in saved.items():
                assert conn.exec_driver_sql(f"SELECT * FROM {table} ORDER BY 1").all() == rows
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE app_settings SET dashboard=json_remove(dashboard, '$.kpis')")
        with Session(engine) as session:
            assert len(get_product(session).dashboard.kpis) == 4
    finally:
        engine.dispose()
