"""Real HTTP coverage for duplicates, export, assignment, diffs, and migration."""

import csv
from io import StringIO
import json

import pytest
from sqlalchemy import func, inspect, select, text

from backend.core.config import Settings
from backend.core.database import create_db_engine, create_tables
from backend.models import AuditLog, Customer, FollowupLog, User


def csv_rows(response):
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    assert response.headers["content-type"].startswith("text/csv")
    assert b"\r\n" in response.content
    return list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"), newline="")))


def test_duplicate_normalization_and_exclusion(client, db, auth):
    customer = db.get(Customer, "cust-001")
    customer.customer_name = "  ACME Demo  "
    customer.contact_info = "+86 (138) 0000-1111"
    db.commit()
    response = client.get("/api/customers/check-duplicate", params={"name": "acme DEMO", "phone": "13800001111"}, headers=auth("sales_a"))
    assert response.status_code == 200, response.text
    item = next(item for item in response.json()["items"] if item["id"] == customer.customer_id)
    assert set(item["match_fields"]) == {"name", "phone"}
    response = client.get("/api/customers/check-duplicate", params={"name": " ACME DEMO ", "phone": "13800001111", "exclude_id": customer.customer_id}, headers=auth("sales_a"))
    assert response.json()["items"] == []


def test_duplicate_hidden_match_does_not_leak_business_fields(client, db, auth):
    customer = db.get(Customer, "cust-004")
    customer.customer_name = "Hidden Confidential Name"
    customer.contact_info = "+86 (139) 0000-2222"
    db.commit()
    response = client.get("/api/customers/check-duplicate", params={"phone": "13900002222"}, headers=auth("sales_a"))
    body = response.json()
    assert body["has_hidden_match"] is True and body["items"] == []
    assert "Hidden Confidential Name" not in response.text
    assert "13900002222" not in response.text
    assert customer.owner.name not in response.text


def test_duplicate_visible_phone_uses_field_mask(client, db, auth):
    customer = db.get(Customer, "cust-001")
    customer.contact_info = "13800001111"
    db.commit()
    response = client.get("/api/customers/check-duplicate", params={"phone": "+86 (138) 0000-1111"}, headers=auth("presales"))
    assert response.json()["items"][0]["phone"] == "138****1111"
    assert client.get("/api/customers/check-duplicate?name=x", headers=auth("sysadmin")).status_code == 403


def test_customer_export_all_filtered_rows_ignores_pagination(client, db, auth):
    total = db.scalar(select(func.count()).select_from(Customer))
    all_rows = csv_rows(client.get("/api/customers/export?limit=1&offset=1", headers=auth("ceo")))
    assert len(all_rows) == total
    filtered = csv_rows(client.get("/api/customers/export?customer_type=代理&need_support=true&limit=1", headers=auth("ceo")))
    expected = db.scalars(select(Customer).where(Customer.customer_type == "代理", Customer.need_support.is_(True))).all()
    assert len(filtered) == len(expected)
    assert all(row["类型"] == "代理" and row["需支持"] == "是" for row in filtered)


def test_export_applies_per_row_amount_scope_and_formula_safety(client, db, auth):
    own = db.get(Customer, "cust-001")
    own.customer_name = '=HYPERLINK("https://example.invalid")'
    own.remark = "  @danger,\r\nquoted\"field"
    db.commit()
    rows = csv_rows(client.get("/api/customers/export", headers=auth("sales_a")))
    row = next(row for row in rows if row["客户ID"] == own.customer_id)
    assert row["客户名称"].startswith("'=")
    assert row["备注"].startswith("'  @danger") and "quoted\"field" in row["备注"]
    collaborated = next(row for row in rows if row["客户ID"] == "cust-002")
    assert collaborated["预计金额（万元）"] == ""
    support = csv_rows(client.get("/api/customers/export", headers=auth("presales")))
    assert support and all(row["预计金额（万元）"] == "" for row in support)


@pytest.mark.parametrize("role", ["sales_a", "sales_b", "sales_director", "presales", "marketing"])
def test_audit_export_rejects_non_admin(client, auth, role):
    assert client.get("/api/audit-logs/export", headers=auth(role)).status_code == 403


def test_audit_export_filters_keyword_source_and_includes_diff(client, db, auth):
    response = client.patch("/api/customers/cust-001", headers=auth("sales_a"), json={"stage": "合作细节"})
    assert response.status_code == 200
    rows = csv_rows(client.get("/api/audit-logs/export?source=web&action=update_customer&keyword=华东启航代理商&limit=1", headers=auth("ceo")))
    assert rows and all(row["来源"] == "web" and row["操作"] == "update_customer" for row in rows)
    assert any("阶段" in row["变更明细"] and "合作细节" in row["变更明细"] for row in rows)


def test_customer_edit_and_ai_followup_record_true_diffs(client, db, auth):
    customer = db.get(Customer, "cust-001")
    old_stage = customer.stage.value
    response = client.patch("/api/customers/cust-001", headers=auth("sales_a"), json={"stage": "合作细节", "estimated_amount": "99.25"})
    assert response.status_code == 200
    logs = client.get("/api/audit-logs?keyword=华东启航代理商&action=update_customer", headers=auth("ceo")).json()["items"]
    diff = {item["field"]: item for item in logs[0]["changes"]}
    assert diff["stage"]["old"] == old_stage and diff["stage"]["new"] == "合作细节"
    assert diff["estimated_amount"]["new"] == "99.25"
    admin = client.get("/api/audit-logs?keyword=华东启航代理商&action=update_customer", headers=auth("sysadmin")).json()["items"][0]
    assert next(item for item in admin["changes"] if item["field"] == "estimated_amount")["new"] == "权限受限"
    response = client.post("/api/customers/cust-001/followups", headers={**auth("sales_a"), "X-Client-Source": "ai_skill"}, json={"content": "推进新阶段", "followup_method": "电话", "result": "实质性洽谈", "stage_after": "成交", "next_followup_at": "2027-03-01"})
    assert response.status_code == 201, response.text
    item = client.get("/api/audit-logs?action=add_followup&source=ai_skill&keyword=华东启航代理商", headers=auth("ceo")).json()["items"][0]
    diff = {entry["field"]: entry for entry in item["changes"]}
    assert diff["stage"]["old"] == "合作细节" and diff["stage"]["new"] == "成交"
    assert diff["next_followup_at"]["new"] == "2027-03-01"


@pytest.mark.parametrize("role", ["sales_a", "sales_b", "presales", "marketing"])
def test_assignment_rejects_disallowed_roles(client, auth, role):
    assert client.patch("/api/customers/cust-001/assignment", headers=auth(role), json={"owner_id": "sales_b"}).status_code == 403


def test_assignment_transfer_updates_scope_department_and_diff(client, db, auth, outside_salesperson):
    response = client.patch("/api/customers/cust-001/assignment", headers=auth("ceo"), json={"owner_id": outside_salesperson, "collaborator_ids": ["sales_b"]})
    assert response.status_code == 200, response.text
    assert response.json()["owner_id"] == outside_salesperson
    assert response.json()["department_id"] == db.get(User, outside_salesperson).department_id
    assert client.get("/api/customers/cust-001", headers=auth("sales_a")).status_code == 404
    collaborator = client.get("/api/customers/cust-001", headers=auth("sales_b")).json()
    assert collaborator["permissions"]["can_edit"] is False
    assert "estimated_amount" not in collaborator
    item = client.get("/api/audit-logs?action=update_assignment", headers=auth("ceo")).json()["items"][0]
    assert {diff["field"] for diff in item["changes"]} == {"owner_id", "collaborator_ids"}


def test_manager_cannot_transfer_across_departments_and_admin_can_assign(client, auth, outside_salesperson):
    response = client.patch("/api/customers/cust-001/assignment", headers=auth("sales_director"), json={"owner_id": outside_salesperson})
    assert response.status_code == 403
    response = client.patch("/api/customers/cust-001/assignment", headers=auth("sysadmin"), json={"owner_id": "sales_b", "collaborator_ids": []})
    assert response.status_code == 200 and response.json()["owner_id"] == "sales_b"
    assert "estimated_amount" not in response.json()


def test_director_can_transfer_within_sales_but_cannot_export_audit(client, auth):
    path = "/api/customers/cust-001"
    response = client.patch(path + "/assignment", headers=auth("sales_director"), json={
        "owner_id": "sales_b", "collaborator_ids": ["sales_a"],
    })
    assert response.status_code == 200 and response.json()["owner_id"] == "sales_b"
    assert client.get(path, headers=auth("sales_b")).json()["permissions"]["can_edit"] is True
    readonly = client.get(path, headers=auth("sales_a")).json()
    assert readonly["permissions"]["can_edit"] is False and "estimated_amount" not in readonly
    assert client.get("/api/audit-logs/export", headers=auth("sales_director")).status_code == 403


def test_health_counts_match_database_and_no_configuration_leak(client, db):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["database"]["status"] == "connected"
    for key, model in (("users", User), ("customers", Customer), ("followups", FollowupLog), ("audit_logs", AuditLog)):
        assert body["counts"][key] == db.scalar(select(func.count()).select_from(model))
    assert "sqlite" not in response.text and "password" not in response.text


def test_legacy_audit_table_adds_nullable_column_without_losing_history(tmp_path):
    engine = create_db_engine(Settings(database_url=f"sqlite:///{tmp_path / 'legacy.db'}", host="127.0.0.1", port=8000, _env_file=None))
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE audit_logs (id VARCHAR(36) PRIMARY KEY, created_at DATETIME, actor_id VARCHAR(36), actor_name VARCHAR(100), source VARCHAR(20), action VARCHAR(50), target_type VARCHAR(30), target_id VARCHAR(36), target_name VARCHAR(200), summary VARCHAR(1000))"))
        connection.execute(text("INSERT INTO audit_logs (id, source, summary) VALUES ('old-row', 'web', 'legacy preserved')"))
    create_tables(engine)
    create_tables(engine)
    assert "changes_json" in {column["name"] for column in inspect(engine).get_columns("audit_logs")}
    with engine.connect() as connection:
        row = connection.execute(text("SELECT summary, changes_json FROM audit_logs WHERE id='old-row'")).one()
        assert row.summary == "legacy preserved" and row.changes_json is None
    engine.dispose()


def test_list_summary_is_full_filtered_scope_not_page(client, db, auth):
    response = client.get("/api/customers?limit=1&offset=1&need_support=true", headers=auth("ceo"))
    body = response.json()
    assert len(body["items"]) == 1
    assert body["summary"]["need_support_count"] == body["total"]
    assert body["summary"]["total_customers"] > 1
