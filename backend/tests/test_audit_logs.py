"""Audit access and atomicity around successful Web and AI mutations."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from backend.core.errors import ForbiddenError, ValidationError
from backend.models import AuditLog, Customer, FollowupLog, User
from backend.schemas import CustomerCreate, CustomerUpdate, FollowupCreate
from backend.seed_data import TOTAL_AUDIT_LOGS, seed_database
from backend.services import add_followup, create_customer, list_audit_logs, update_customer


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def followup_payload(**overrides):
    data = {"content": "确认下一步方案", "followup_method": "电话", "result": "需再跟进"}
    data.update(overrides)
    return data


def customer_payload(**overrides):
    data = {
        "customer_name": "审计用客户", "customer_type": "项目",
        "contact_name": "审计联系人", "contact_info": "138****0123", "source_channel": "推荐",
    }
    data.update(overrides)
    return data


def test_audit_seed_contains_both_sources_without_replacing_history(db):
    before = list(db.scalars(select(AuditLog)).all())
    assert len(before) == TOTAL_AUDIT_LOGS
    assert {row.source for row in before} == {"web", "ai_skill"}
    first = before[0]
    previous_time = first.created_at - timedelta(days=1)
    first.created_at = previous_time
    db.commit()
    seed_database(db)
    db.commit()
    assert count(db, AuditLog) == TOTAL_AUDIT_LOGS
    assert db.get(AuditLog, first.id).created_at == previous_time


@pytest.mark.parametrize("user_id", ["chairman", "ceo", "sysadmin"])
def test_audit_authorized_roles_can_read_paginated_records(client, auth, user_id, request):
    if user_id == "chairman":
        request.getfixturevalue("legacy_chairman")
    response = client.get("/api/audit-logs?limit=2&offset=1", headers=auth(user_id))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == TOTAL_AUDIT_LOGS
    assert len(body["items"]) == 2
    assert body["items"][0]["created_at"] >= body["items"][1]["created_at"]
    expected = {"id", "created_at", "actor_id", "actor_name", "source", "action", "target_type", "target_id", "target_name", "summary", "changes_json", "changes"}
    assert set(body["items"][0]) == expected
    assert client.get("/api/me", headers=auth(user_id)).json()["permissions"]["can_view_audit_logs"] is True


@pytest.mark.parametrize("user_id", ["sales_director", "sales_a", "sales_b", "presales", "marketing"])
def test_other_roles_cannot_read_audit_records(client, db, auth, user_id):
    response = client.get("/api/audit-logs", headers=auth(user_id))
    assert response.status_code == 403
    assert client.get("/api/me", headers=auth(user_id)).json()["permissions"]["can_view_audit_logs"] is False
    with pytest.raises(ForbiddenError):
        list_audit_logs(db, db.get(User, user_id))


def test_audit_requires_identity_and_filters_source(client, db, auth):
    assert client.get("/api/audit-logs").status_code == 401
    response = client.get("/api/audit-logs?source=ai_skill&action=add_followup", headers=auth("sysadmin"))
    assert response.status_code == 200
    assert response.json()["total"] == db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.source == "ai_skill", AuditLog.action == "add_followup"))
    assert all(row["source"] == "ai_skill" for row in response.json()["items"])
    assert client.get("/api/audit-logs?source=unknown", headers=auth("sysadmin")).status_code == 422
    assert client.get("/api/audit-logs?limit=0", headers=auth("sysadmin")).status_code == 422


def test_audit_operation_time_uses_inclusive_utc_boundaries_before_pagination(client, db, auth):
    records = db.scalars(select(AuditLog).order_by(AuditLog.id).limit(5)).all()
    start = datetime(2026, 12, 20)
    end = datetime(2026, 12, 20, 23, 59, 59, 999999)
    timestamps = (start - timedelta(microseconds=1), start, end, end + timedelta(microseconds=1), start)
    for row, timestamp in zip(records, timestamps):
        row.created_at = timestamp
        row.source = "web"
        row.action = "update_customer"
        row.summary = "操作时间筛选样本"
    records[-1].source = "ai_skill"
    db.commit()
    params = {
        "created_from": "2026-12-20T08:00:00+08:00", "created_to": end.isoformat() + "Z",
        "source": "web", "action": "update_customer", "keyword": records[0].summary, "limit": 1, "offset": 1,
    }
    response = client.get("/api/audit-logs", params=params, headers=auth("ceo"))
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    assert [row["id"] for row in response.json()["items"]] == [records[1].id]
    response = client.get("/api/audit-logs", params=params | {"offset": 0}, headers=auth("sysadmin"))
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == [records[2].id]
    assert client.get("/api/audit-logs", params=params, headers=auth("sales_a")).status_code == 403
    invalid = client.get("/api/audit-logs", params={"created_from": "invalid"}, headers=auth("ceo"))
    assert invalid.status_code == 422
    inverted = client.get("/api/audit-logs", params={
        "created_from": "2026-12-21T00:00:00Z", "created_to": end.isoformat() + "Z",
    }, headers=auth("ceo"))
    assert inverted.status_code == 422 and inverted.json()["detail"] == "审计开始时间不能晚于结束时间"


def test_three_web_writes_record_server_identity_and_target(client, db, auth):
    actor_name = db.get(User, "sales_a").name
    response = client.post("/api/customers", headers=auth("sales_a"), json=customer_payload())
    assert response.status_code == 201, response.text
    customer_id = response.json()["customer_id"]
    response = client.patch(f"/api/customers/{customer_id}", headers=auth("sales_a"), json={"remark": "机密备注不可进入审计"})
    assert response.status_code == 200
    response = client.post(f"/api/customers/{customer_id}/followups", headers=auth("sales_a"), json=followup_payload(content="私有业务原文不可进入审计"))
    assert response.status_code == 201
    records = list(db.scalars(select(AuditLog).where(AuditLog.target_id == customer_id)).all())
    assert {row.action for row in records} == {"create_customer", "update_customer", "add_followup"}
    assert len(records) == 3
    for row in records:
        assert row.source == "web"
        assert row.actor_id == "sales_a" and row.actor_name == actor_name
        assert row.target_name == "审计用客户" and row.target_type == "customer"
        assert "机密备注" not in row.summary and "私有业务原文" not in row.summary


def test_ai_followup_updates_master_and_records_source(client, db, auth):
    customer = db.get(Customer, "cust-001")
    before_time = customer.last_followup_at
    next_date = "2027-06-01"
    response = client.post(
        "/api/customers/cust-001/followups",
        headers={**auth("sales_a"), "X-Client-Source": "ai_skill"},
        json=followup_payload(stage_after="方案报价", next_followup_at=next_date),
    )
    assert response.status_code == 201, response.text
    assert response.json()["operator_id"] == "sales_a"
    db.refresh(customer)
    assert customer.last_followup_at > before_time
    assert customer.stage.value == "方案报价"
    assert customer.next_followup_at.isoformat() == next_date
    entry = db.scalar(select(AuditLog).where(AuditLog.id.not_like("audit-demo-%")))
    assert entry is not None and entry.source == "ai_skill"
    assert entry.action == "add_followup" and entry.target_id == customer.customer_id


@pytest.mark.parametrize("user_id,customer_id,code", [
    ("presales", "cust-001", 403),
    ("sales_a", "cust-002", 403),
    ("marketing", "cust-002", 403),
    ("sysadmin", "cust-001", 403),
    ("sales_a", "cust-004", 404),
])
def test_ai_disallowed_writes_leave_business_and_audit_unchanged(client, db, auth, user_id, customer_id, code):
    before = count(db, AuditLog), count(db, FollowupLog)
    response = client.post(
        f"/api/customers/{customer_id}/followups",
        headers={**auth(user_id), "X-Client-Source": "ai_skill"},
        json=followup_payload(),
    )
    assert response.status_code == code, response.text
    assert (count(db, AuditLog), count(db, FollowupLog)) == before


def test_presales_web_feedback_remains_allowed(client, db, auth):
    response = client.post("/api/customers/cust-001/followups", headers=auth("presales"), json=followup_payload())
    assert response.status_code == 201
    row = db.scalar(select(AuditLog).where(AuditLog.id.not_like("audit-demo-%")))
    assert row.source == "web" and row.actor_id == "presales"


@pytest.mark.parametrize("field,value", [
    ("followup_date", "2026-01-01T00:00:00"), ("next_plan", "AI不可写此字段"),
])
def test_ai_followup_rejects_non_whitelisted_fields(client, db, auth, field, value):
    before = count(db, AuditLog), count(db, FollowupLog)
    response = client.post(
        "/api/customers/cust-001/followups", headers={**auth("sales_a"), "X-Client-Source": "ai_skill"},
        json=followup_payload(**{field: value}),
    )
    assert response.status_code == 422
    assert (count(db, AuditLog), count(db, FollowupLog)) == before


def test_bad_source_and_validation_failure_produce_no_audit(client, db, auth):
    response = client.post("/api/customers", headers={**auth("sales_a"), "X-Client-Source": "spoof"}, json=customer_payload())
    assert response.status_code == 422
    assert client.post("/api/customers", headers=auth("sales_a"), json=customer_payload(contact_info="")).status_code == 422
    assert count(db, AuditLog) == TOTAL_AUDIT_LOGS


@pytest.mark.parametrize("operation", ["create", "update", "followup", "ai_create", "ai_update"])
def test_audit_insertion_failure_rolls_back_whole_business_transaction(db, monkeypatch, operation):
    def fail(*args, **kwargs):
        raise RuntimeError("audit storage unavailable")

    module = "backend.services.followups" if operation == "followup" else "backend.services.customer_write"
    monkeypatch.setattr(f"{module}.record_audit", fail)
    actor = db.get(User, "sales_a")
    original = db.get(Customer, "cust-001")
    old_name, old_time, old_remark = original.customer_name, original.last_followup_at, original.remark
    before = tuple(count(db, model) for model in (Customer, FollowupLog, AuditLog))
    with pytest.raises(RuntimeError, match="audit storage"):
        if operation in {"create", "ai_create"}:
            create_customer(db, actor, CustomerCreate(**customer_payload()),
                            source="ai_skill" if operation == "ai_create" else "web", confirmed=True)
        elif operation in {"update", "ai_update"}:
            update_customer(db, actor, original.customer_id, CustomerUpdate(customer_name="不应保留"),
                            source="ai_skill" if operation == "ai_update" else "web")
        else:
            add_followup(db, actor, original.customer_id, FollowupCreate(**followup_payload()), source="ai_skill")
    db.expire_all()
    original = db.get(Customer, "cust-001")
    assert (original.customer_name, original.last_followup_at, original.remark) == (old_name, old_time, old_remark)
    assert tuple(count(db, model) for model in (Customer, FollowupLog, AuditLog)) == before


def test_direct_service_rejects_invalid_source_before_mutation(db):
    actor = db.get(User, "sales_a")
    with pytest.raises(ValidationError):
        create_customer(db, actor, CustomerCreate(**customer_payload()), source="wrong")
    assert count(db, AuditLog) == TOTAL_AUDIT_LOGS
