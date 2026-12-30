"""Exercise v2 board transitions, visibility, and financial accounting via HTTP."""

from datetime import datetime, timedelta
from decimal import Decimal
from contextlib import closing
import sqlite3

import pytest
from sqlalchemy import select

from backend.models import Customer, CustomerPaymentLog, User
from backend.core.config import Settings
from backend.core.clock import business_today, utc_now
from backend.core.database import create_db_engine, create_tables


def payload(**changes):
    return {"customer_name": "润石交付项目", "customer_type": "B端", "contact_name": "徐工",
            "contact_info": "test@example.invalid", "source_channel": "推荐", **changes}


def test_board_lifecycle_from_create_followup_and_patch(client, auth):
    headers = auth("sales_a")
    created = client.post("/api/customers", headers=headers, json=payload()).json()
    key = created["customer_id"]
    path = f"/api/customers/{key}"
    assert created["board"] == "opportunity" and created["signed_at"] is None
    followup = client.post(path + "/followups", headers=headers, json={
        "content": "签约后交付", "followup_method": "电话", "result": "成交", "stage_after": "FDE交付",
    })
    assert followup.status_code == 201, followup.text
    moved = client.get(path, headers=headers).json()
    assert moved["board"] == "delivery" and moved["delivery_status"] == "正在交付"
    signed_at = moved["signed_at"]
    assert signed_at
    updated = client.patch(path, headers=auth("generalist"), json={"delivery_status": "交付完成"})
    assert updated.status_code == 200 and updated.json()["delivery_status"] == "交付完成"
    for status, expected in (("正在交付", 0), ("交付完成", 1)):
        result = client.get("/api/customers", headers=headers, params={
            "board": "delivery", "delivery_status": status, "keyword": created["customer_name"],
        }).json()
        assert result["total"] == expected
    hold = client.patch(path, headers=headers, json={"stage": "搁置"}).json()
    assert hold["board"] == "on_hold" and hold["signed_at"] == signed_at and hold["delivery_status"] is None
    assert client.get(path, headers=auth("generalist")).status_code == 200
    signed = client.patch(path, headers=headers, json={"stage": "签署协议"}).json()
    assert signed["board"] == "opportunity" and signed["signed_at"] == signed_at
    assert client.patch(path, headers=headers, json={"stage": "流失"}).status_code == 422


def test_latest_followup_sort_and_multi_filter_intersection(client, db, auth):
    first, second = (db.get(Customer, f"cust-{i:03d}") for i in (1, 2))
    first.last_followup_at = second.last_followup_at = datetime(2027, 1, 1)
    first.created_at = datetime(2027, 1, 1)
    first.high_priority_tags = ["特殊重点"]
    second.high_priority_tags = ["快速成交"]
    second.priority = "高"
    db.commit()
    response = client.get("/api/customers", headers=auth("ceo"), params=[
        ("board", "opportunity"), ("owner_id", "sales_a,sales_b"), ("customer_type", "代理商,渠道"),
        ("stage", "谈判跟进"), ("stage", "需求沟通"), ("priority", "高,低"),
        ("high_priority_tags", "特殊重点"), ("high_priority_tags", "快速成交"), ("limit", 200),
    ])
    assert response.status_code == 200, response.text
    rows = response.json()["items"]
    assert [row["customer_id"] for row in rows[:2]] == [second.customer_id, first.customer_id]
    assert {row["customer_id"] for row in rows} >= {first.customer_id, second.customer_id}
    assert all(row["owner_id"] in {"sales_a", "sales_b"} and row["customer_type"] in {"代理商", "渠道"}
               and row["stage"] in {"谈判跟进", "需求沟通"} and row["priority"] in {"高", "低"}
               and set(row["high_priority_tags"]) & {"特殊重点", "快速成交"} for row in rows)


def test_high_priority_downgrade_clears_fields_and_audits_them(client, auth):
    path = "/api/customers/cust-001"
    headers = auth("sales_a")
    assert client.patch(path, headers=headers, json={
        "high_priority_tags": ["快速成交", "快速成交", "金额重大", "自定义"], "high_priority_note": "下周签约",
    }).json()["high_priority_tags"] == ["快速成交", "金额重大", "自定义"]
    row = client.patch(path, headers=headers, json={"priority": "低"}).json()
    assert row["high_priority_tags"] == [] and row["high_priority_note"] is None
    assert client.patch(path, headers=headers, json={"high_priority_note": "不可写"}).status_code == 422
    assert client.patch(path, headers=headers, json={"priority": "高", "high_priority_tags": ["未知标签"]}).status_code == 422
    assert client.post("/api/customers", headers=headers, json=payload(high_priority_tags=["快速成交"])).status_code == 422
    audit = client.get("/api/audit-logs?action=update_customer", headers=auth("ceo")).json()["items"][0]
    assert {entry["field"] for entry in audit["changes"]} == {"priority", "high_priority_tags", "high_priority_note"}


@pytest.mark.parametrize("expert,own", [("sales_a", "cust-001"), ("sales_b", "cust-002"),
                                       ("sales_c", "cust-004"), ("sales_d", "cust-010")])
def test_each_expert_shares_catalogue_and_cannot_read_or_modify_private_fields(client, auth, expert, own):
    headers = auth(expert)
    assert client.get("/api/customers", headers=headers).json()["total"] == 150
    assert "contact_info" in client.get("/api/customers/" + own, headers=headers).json()
    foreign = "cust-002" if expert == "sales_a" else "cust-001"
    path = "/api/customers/" + foreign
    row = client.get(path, headers=headers).json()
    assert {"customer_name", "customer_type", "priority", "high_priority_tags", "board", "created_at"} <= row.keys()
    assert not {"estimated_amount", "contract_amount", "received_amount", "contact_info", "contact_name",
                "remark", "support_detail", "high_priority_note"} & row.keys()
    assert not row["followup_logs"]
    assert client.patch(path, headers=headers, json={"stage": "FDE交付"}).status_code == 403
    assert client.get("/api/audit-logs", headers=headers).status_code == 403
    trends = client.get("/api/dashboard/growth-trends", headers=headers).json()
    assert trends["items"] and {item["owner_id"] for item in trends["items"]} == {expert}


def test_generalist_reads_full_signed_and_post_signature_hold_but_has_limited_writes(client, auth):
    headers = auth("generalist")
    for key in ("cust-005", "cust-008", "cust-009"):
        path = "/api/customers/" + key
        row = client.get(path, headers=headers).json()
        assert row["signed_at"] and row["contact_info"] and row["followup_logs"]
        assert {"contract_amount", "estimated_amount", "received_amount"} <= row.keys()
        assert client.patch(path, headers=headers, json={"contract_amount": "20"}).status_code == 403
    for key in ("cust-001", "cust-013"):
        assert client.get("/api/customers/" + key, headers=headers).status_code == 404
    assert client.patch("/api/customers/cust-008", headers=headers, json={"delivery_status": "交付完成"}).status_code == 403
    assert client.post("/api/customers/cust-005/followups", headers={**headers, "X-Client-Source": "ai_skill"},
                       json={"content": "交付联调", "followup_method": "电话", "result": "需再跟进"}).status_code == 201
    assert client.get("/api/audit-logs", headers=headers).status_code == 403


@pytest.mark.parametrize("grain", ["week", "month", "year"])
def test_growth_uses_real_payment_deltas_and_signed_amounts(client, db, auth, grain):
    headers = auth("ceo")
    affected = client.post("/api/customers", headers=headers, json=payload(
        stage="签署协议", contract_amount="40", received_amount="10", estimated_amount="55",
    )).json()
    key = affected["customer_id"]
    path = f"/api/customers/{key}"
    assert client.patch(path, headers=headers, json={"received_amount": "28.50"}).status_code == 200
    assert client.patch(path, headers=headers, json={"received_amount": "25.00"}).status_code == 200
    assert client.patch(path, headers=headers, json={"received_amount": "25.00"}).status_code == 200
    payments = db.scalars(select(CustomerPaymentLog).where(CustomerPaymentLog.customer_id == key)
                          .order_by(CustomerPaymentLog.recorded_at)).all()
    assert [row.delta_amount for row in payments] == [Decimal("10"), Decimal("18.50"), Decimal("-3.50")]
    filters = {"keyword": affected["customer_name"]}
    result = client.get("/api/dashboard/growth-trends", headers=headers, params={**filters, "granularity": grain})
    assert result.status_code == 200, result.text
    summary = client.get("/api/dashboard/summary", headers=headers, params=filters).json()
    assert len(summary["by_stage"]) == 7
    assert Decimal(str(summary["estimated_amount_total"])) == 55
    assert Decimal(str(summary["closed_amount_total"])) == 40
    data = result.json()
    assert data["granularity"] == grain and data["timezone"] == "Asia/Shanghai"
    today = business_today()
    year, week, _ = today.isocalendar()
    assert data["period"] == {"week": f"{year}-W{week:02d}", "month": str(today)[:7], "year": str(today.year)}[grain]
    points = data["items"][0]["points"]
    assert data["items"][0]["owner_id"] == "ceo"
    assert sum(row["signed_count"] for row in points) == 1
    assert sum(Decimal(str(row["signed_amount"])) for row in points) == 40
    assert sum(Decimal(str(row["received_amount"])) for row in points) == 25
    assert client.patch(path, headers=headers, json={"stage": "搁置"}).status_code == 200
    paused = client.get("/api/dashboard/summary", headers=headers, params=filters).json()
    assert Decimal(str(paused["closed_amount_total"])) == 40
    assert Decimal(str(paused["pending_amount_total"])) == 15


def test_ai_cannot_assign_or_forge_system_fields_and_no_delete_routes(client, auth):
    path = "/api/customers/cust-001"
    ai = {**auth("ceo"), "X-Client-Source": "ai_skill", "X-Confirm-Create": "true"}
    assert client.patch(path + "/assignment", headers=ai, json={"owner_id": "sales_b"}).status_code == 403
    assert client.post("/api/customers", headers=ai, json=payload(owner_id="sales_b")).status_code == 403
    for key in ("owner_id", "created_by_id", "department_id", "created_at", "signed_at", "last_followup_at"):
        assert client.patch(path, headers=ai, json={key: "forged"}).status_code == 422
    assert client.delete(path, headers=auth("ceo")).status_code == 405
    for route in client.get("/openapi.json").json()["paths"].values():
        assert "delete" not in route


def test_payment_history_is_immutable_after_transfer_and_scoped_to_recording_owner(client, auth):
    headers = auth("ceo")
    created = client.post("/api/customers", headers=headers, json=payload(
        owner_id="sales_a", stage="签署协议", estimated_amount="30", received_amount="10",
    )).json()
    path = "/api/customers/" + created["customer_id"]
    assert client.patch(path + "/assignment", headers=headers, json={"owner_id": "sales_b"}).status_code == 200
    assert client.patch(path, headers=auth("sales_b"), json={"received_amount": "15"}).status_code == 200
    filters = {"keyword": created["customer_name"], "granularity": "week"}
    def trend(user):
        result = client.get("/api/dashboard/growth-trends", headers=auth(user), params=filters).json()["items"]
        return {row["owner_id"]: sum(Decimal(str(point["received_amount"])) for point in row["points"])
                for row in result}
    assert trend("ceo") == {"sales_a": Decimal("10"), "sales_b": Decimal("5")}
    assert trend("sales_a") == {}
    assert trend("sales_b") == {"sales_b": Decimal("5")}
    summary = client.get("/api/dashboard/summary", headers=headers, params={"keyword": created["customer_name"]}).json()
    assert Decimal(str(summary["closed_amount_total"])) == 30  # forecast fallback


def test_payment_summary_clamps_each_contract_and_respects_role_and_filters(client, auth):
    fields = ("closed_amount_total", "received_amount_total", "pending_amount_total")
    customers = [
        ("签约", "sales_a", "签署协议", "140.75", "100.10", "20.03"),
        ("超额", "sales_b", "FDE交付", "50.55", None, "100.99"),
        ("未回款", "sales_c", "FDE交付", "10.05", None, "0"),
        ("金额未录", "sales_d", "签署协议", None, None, "2.05"),
        ("早期商机", "sales_a", "谈判跟进", "120", None, "55"),
        ("签后搁置", "sales_d", "签署协议", "80", "70", "40"),
    ]
    for name, owner, stage, estimate, contract, received in customers:
        response = client.post("/api/customers", headers=auth("ceo"), json=payload(
            customer_name=f"回款口径{name}", owner_id=owner, stage=stage,
            estimated_amount=estimate, contract_amount=contract, received_amount=received,
        ))
        assert response.status_code == 201, response.text
        if name == "签后搁置":
            path = "/api/customers/" + response.json()["customer_id"]
            assert client.patch(path, headers=auth("ceo"), json={"stage": "搁置"}).status_code == 200

    def summary(user, **filters):
        response = client.get("/api/dashboard/summary", headers=auth(user),
                              params={"keyword": "回款口径", **filters})
        assert response.status_code == 200, response.text
        data = response.json()
        return data["total_customers"], tuple(Decimal(str(data[field])) for field in fields)

    for user, count, amounts in [
        ("ceo", 6, ("230.70", "163.07", "120.12")),
        ("guo", 6, ("230.70", "163.07", "120.12")),
        ("generalist", 5, ("230.70", "163.07", "120.12")),
        ("sales_a", 6, ("100.10", "20.03", "80.07")),
        ("sales_b", 6, ("50.55", "100.99", "0")),
        ("sales_c", 6, ("10.05", "0", "10.05")),
        ("sales_d", 6, ("70", "42.05", "30")),
    ]:
        assert summary(user) == (count, tuple(map(Decimal, amounts)))
    assert summary("ceo", board="delivery") == (2, (Decimal("60.60"), Decimal("100.99"), Decimal("10.05")))
    assert summary("sales_a", owner_id="sales_b") == (1, (0, 0, 0))
    assert summary("generalist", board="on_hold") == (1, (70, 40, 30))
    assert summary("ceo", keyword="没有匹配的客户") == (0, (0, 0, 0))


def test_pending_amount_is_derived_and_omitted_from_redacted_or_unsigned_rows(client, auth):
    headers = auth("sales_a")
    created = client.post("/api/customers", headers=headers, json=payload(
        stage="签署协议", estimated_amount="40.10", received_amount="10.03",
    ))
    assert created.status_code == 201, created.text
    key = created.json()["customer_id"]
    path = f"/api/customers/{key}"
    assert Decimal(str(created.json()["pending_amount"])) == Decimal("30.07")
    assert client.patch(path + "/assignment", headers=auth("ceo"),
                        json={"collaborator_ids": ["sales_b"]}).status_code == 200

    def records(user):
        detail = client.get(path, headers=auth(user))
        listing = client.get("/api/customers", headers=auth(user), params={"keyword": payload()["customer_name"]})
        assert detail.status_code == listing.status_code == 200
        assert listing.json()["total"] == 1
        return detail.json(), listing.json()["items"][0]

    amount_fields = {"pending_amount", "received_amount", "contract_amount", "estimated_amount"}
    for user in ("ceo", "guo", "generalist", "sales_a"):
        for record in records(user):
            assert amount_fields <= record.keys()
            assert Decimal(str(record["pending_amount"])) == Decimal("30.07")
    for user in ("sales_b", "sales_c", "sales_d"):
        for record in records(user):
            assert not amount_fields & record.keys()
    assert client.patch(path, headers=headers, json={"pending_amount": "10"}).status_code == 422
    assert client.post("/api/customers", headers=headers, json=payload(pending_amount="10")).status_code == 422
    for stage, received, expected in (("FDE交付", "39.99", Decimal("0.11")), ("FDE交付", "41", 0), ("搁置", "41", 0)):
        update = client.patch(path, headers=headers, json={"stage": stage, "received_amount": received})
        assert update.status_code == 200, update.text
        for record in (update.json(), *records("generalist")):
            if expected is None:
                assert "pending_amount" not in record
            else:
                assert Decimal(str(record["pending_amount"])) == expected


def test_payment_and_audit_are_atomic(client, db, auth, monkeypatch):
    customer = db.get(Customer, "cust-001")
    expected = customer.received_amount
    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit unavailable")
    monkeypatch.setattr("backend.services.customer_write.record_audit", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        client.patch("/api/customers/cust-001", headers=auth("sales_a"), json={"received_amount": "1"})
    db.expire_all()
    assert customer.received_amount == expected
    assert db.scalar(select(CustomerPaymentLog).where(CustomerPaymentLog.customer_id == "cust-001")) is None


def test_v1_migration_keeps_followup_audit_and_token_history(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE departments (department_id TEXT PRIMARY KEY, name TEXT, parent_id TEXT);
            CREATE TABLE users (user_id TEXT PRIMARY KEY, name TEXT, job_title TEXT, role TEXT, department_id TEXT, is_active INT);
            CREATE TABLE customers (customer_id TEXT PRIMARY KEY, customer_name TEXT, customer_type TEXT, contact_name TEXT,
                contact_info TEXT, start_date TEXT, owner_id TEXT, created_by_id TEXT, department_id TEXT, source_channel TEXT,
                stage TEXT, priority TEXT, estimated_amount DECIMAL, need_support INT, support_detail TEXT,
                support_assignee_id TEXT, last_followup_at TEXT, next_followup_at TEXT, remark TEXT);
            CREATE TABLE followup_logs (log_id TEXT PRIMARY KEY, customer_id TEXT, operator_id TEXT, followup_date TEXT,
                followup_method TEXT, content TEXT, result TEXT, next_plan TEXT, next_followup_at TEXT, stage_after TEXT);
            CREATE TABLE audit_logs (id TEXT PRIMARY KEY, actor_id TEXT REFERENCES users(user_id), changes_json TEXT);
            CREATE TABLE demo_switch_tokens (id TEXT PRIMARY KEY, target_user_id TEXT REFERENCES users(user_id), token_hash TEXT);
            INSERT INTO departments VALUES ('tech','原支持部',NULL),('sales','销售部',NULL);
            INSERT INTO users VALUES ('sysadmin','旧运维','系统管理员','system_admin','tech',1),
                                     ('sales_a','旧业务员','业务员','salesperson','sales',1);
            INSERT INTO customers VALUES ('old','历史客户','项目','联系人','demo@example.invalid','2026-12-01',
               'sales_a','sales_a','sales','推荐','成交','高',30,0,NULL,NULL,NULL,NULL,'旧备注');
            INSERT INTO followup_logs VALUES ('f','old','sales_a','2026-12-05 08:00:00','电话','已签约','成交',NULL,NULL,'成交');
            INSERT INTO audit_logs VALUES ('audit-old','sysadmin','[]');
            INSERT INTO demo_switch_tokens VALUES ('token-old','sysadmin','test-digest-placeholder');
        """)
    settings = Settings(database_url="sqlite:///" + path.as_posix(), host="127.0.0.1", port=8000, _env_file=None)
    engine = create_db_engine(settings)
    try:
        create_tables(engine)
        create_tables(engine)
    finally:
        engine.dispose()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT customer_type,stage,delivery_status,signed_at FROM customers WHERE customer_id='old'").fetchone() == (
            "B端", "FDE交付", "交付完成", "2026-12-05 08:00:00",
        )
        assert db.execute("SELECT stage_after,content FROM followup_logs WHERE log_id='f'").fetchone() == ("成交", "已签约")
        assert db.execute("SELECT actor_id,changes_json FROM audit_logs WHERE id='audit-old'").fetchone() == ("sysadmin", "[]")
        assert db.execute("SELECT target_user_id,token_hash FROM demo_switch_tokens WHERE id='token-old'").fetchone() == (
            "sysadmin", "test-digest-placeholder",
        )
        assert db.execute("SELECT is_active FROM users WHERE user_id='sysadmin'").fetchone() == (0,)
        assert db.execute("SELECT created_at=last_followup_at FROM customers WHERE customer_id='old'").fetchone() == (1,)


def test_custom_label_is_cleared_when_removed(client, auth):
    path = "/api/customers/cust-001"
    headers = auth("sales_a")
    saved = client.patch(path, headers=headers, json={
        "high_priority_tags": ["快速成交", "金额重大", "行业示范", "特殊重点", "自定义"],
        "high_priority_note": "定制里的备注",
    }).json()
    assert len(saved["high_priority_tags"]) == 5 and saved["high_priority_note"] == "定制里的备注"
    cleared = client.patch(path, headers=headers, json={"high_priority_tags": ["快速成交"]}).json()
    assert cleared["high_priority_tags"] == ["快速成交"] and cleared["high_priority_note"] is None
    assert client.patch(path, headers=headers, json={
        "high_priority_tags": ["快速成交"], "high_priority_note": "未选择自定义",
    }).status_code == 422


def test_created_timestamp_and_followup_timeline_are_independent(client, auth):
    headers = auth("sales_a")
    before = utc_now()
    response = client.post("/api/customers", headers=headers, json=payload(last_followup_at="2026-07-01T09:00:00+08:00"))
    assert response.status_code == 201, response.text
    record = response.json()
    created_at = record["created_at"]
    assert before <= datetime.fromisoformat(created_at) <= utc_now()
    assert record["last_followup_at"] == "2026-07-01T01:00:00"
    path = "/api/customers/" + record["customer_id"]
    assert client.patch(path, headers=headers, json={"created_at": "2026-07-01T00:00:00Z"}).status_code == 422
    delivery = client.patch(path, headers=headers, json={"stage": "FDE交付"}).json()
    assert delivery["last_followup_at"] == record["last_followup_at"] and delivery["created_at"] == created_at
    followup = {"content": "补录记录", "result": "需再跟进", "followup_method": "电话"}
    log = client.post(path + "/followups", headers={**headers, "X-Client-Source": "ai_skill"},
                      json={**followup, "followup_at": "2026-06-30T18:00:00Z"}).json()
    assert log["followup_at"] == log["followup_date"] == "2026-06-30T18:00:00"
    fetched = client.get(path, headers=headers).json()
    assert fetched["last_followup_at"] == record["last_followup_at"]
    future = (utc_now() + timedelta(days=1)).isoformat()
    assert client.post(path + "/followups", headers=headers, json={**followup, "followup_at": future}).status_code == 422
    current = client.post(path + "/followups", headers=headers, json=followup).json()
    fetched = client.get(path, headers=headers).json()
    assert fetched["last_followup_at"] == current["followup_at"] and fetched["created_at"] == created_at


def test_existing_v2_repairs_are_idempotent(client, db):
    customer = db.get(Customer, "cust-001")
    created_at = customer.created_at
    customer.last_followup_at = None
    customer.high_priority_tags = ["金额重大"]
    customer.high_priority_note = "历史高优说明"
    db.get(User, "generalist").name = "旧占位姓名"
    db.commit()
    create_tables(client.app.state.engine)
    create_tables(client.app.state.engine)
    db.expire_all()
    assert customer.last_followup_at == created_at == customer.created_at
    assert customer.high_priority_tags == ["金额重大", "自定义"]
    assert customer.high_priority_note == "历史高优说明"
    people = client.get("/api/users").json()
    generalist = next(user for user in people if user["user_id"] == "generalist")
    assert generalist["name"] == generalist["job_title"] == "AI综合专家"


@pytest.mark.parametrize(("grain", "period", "count", "first", "last"), [
    ("week", "2020-W01", 7, "2019-12-30", "2020-01-05"),
    ("month", "2024-02", 29, "2024-02-01", "2024-02-29"),
    ("month", "2025-01", 31, "2025-01-01", "2025-01-31"),
    ("year", "2024", 12, "2024-01-01", "2024-12-01"),
    ("quarter", "2024-Q2", 3, "2024-04-01", "2024-06-01"),
])
def test_growth_returns_complete_zero_filled_selected_period(client, auth, grain, period, count, first, last):
    response = client.get("/api/dashboard/growth-trends", headers=auth("sales_a"),
                          params={"granularity": grain, "period": period})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["period"] == period and len(data["periods"]) == count
    assert data["periods"][0] == first and data["periods"][-1] == last
    person, = data["items"]
    assert person["owner_id"] == "sales_a" and [point["period"] for point in person["points"]] == data["periods"]
    assert all(point["signed_count"] == point["signed_amount"] == point["received_amount"] == 0
               for point in person["points"])


@pytest.mark.parametrize(("grain", "period"), [("week", "2025-W53"), ("month", "2025-13"),
                                             ("year", "2024-01"), ("quarter", "2024")])
def test_growth_rejects_invalid_period_or_removed_granularity(client, auth, grain, period):
    assert client.get("/api/dashboard/growth-trends", headers=auth("ceo"),
                      params={"granularity": grain, "period": period}).status_code == 422


def test_delivery_status_multi_select_board_counts_and_no_store_headers(client, auth):
    ceo = auth("ceo")
    generalist = auth("generalist")

    # Verify Cache-Control: no-store on list, summary, trends, departments, and config
    for path in ("/api/customers", "/api/dashboard/summary", "/api/dashboard/growth-trends", "/api/departments", "/api/meta/config"):
        resp = client.get(path, headers=ceo)
        assert resp.status_code == 200, (path, resp.text)
        assert resp.headers.get("cache-control") == "no-store", path

    # Create two delivery customers with distinct sub-statuses
    c1 = client.post("/api/customers", headers=ceo, json=payload(
        customer_name="多选子状态甲", stage="delivery", delivery_status="in_progress", owner_id="sales_a",
    ))
    c2 = client.post("/api/customers", headers=ceo, json=payload(
        customer_name="多选子状态乙", stage="delivery", delivery_status="complete", owner_id="sales_a",
    ))
    assert c1.status_code == 201 and c2.status_code == 201

    # Single, comma-separated, repeated, and stage-qualified delivery_status queries
    single = client.get("/api/customers", headers=ceo, params={"keyword": "多选子状态", "delivery_status": "in_progress"}).json()
    assert single["total"] == 1 and single["items"][0]["delivery_status"] == "正在交付"

    comma = client.get("/api/customers", headers=ceo, params={"keyword": "多选子状态", "delivery_status": "in_progress,complete"}).json()
    assert comma["total"] == 2

    qualified = client.get("/api/customers", headers=ceo, params=[
        ("keyword", "多选子状态"), ("delivery_status", "delivery:in_progress"), ("delivery_status", "delivery:complete"),
    ]).json()
    assert qualified["total"] == 2

    # Unknown sub-status rejected with 422
    assert client.get("/api/customers", headers=ceo, params={"delivery_status": "nonexistent"}).status_code == 422

    # board_counts reflects real-time RBAC scope and updates immediately on stage transitions
    ceo_before = client.get("/api/customers", headers=ceo, params={"board": "delivery"}).json()["board_counts"]
    gen_before = client.get("/api/customers", headers=generalist, params={"board": "delivery"}).json()["board_counts"]
    assert sum(ceo_before.values()) > sum(gen_before.values())
    assert ceo_before["delivery"] == gen_before["delivery"]

    # Move c1 from delivery -> on_hold (paused) and verify board_counts shifts immediately
    moved = client.patch(f"/api/customers/{c1.json()['customer_id']}", headers=ceo, json={"stage": "paused"})
    assert moved.status_code == 200, moved.text
    ceo_after = client.get("/api/customers", headers=ceo, params={"board": "delivery"}).json()["board_counts"]
    gen_after = client.get("/api/customers", headers=generalist, params={"board": "delivery"}).json()["board_counts"]
    assert ceo_after["delivery"] == ceo_before["delivery"] - 1
    assert ceo_after["on_hold"] == ceo_before["on_hold"] + 1
    # generalist has include_paused_if_won=True, and c1 was signed upon entering delivery
    assert gen_after["delivery"] == gen_before["delivery"] - 1
    assert gen_after["on_hold"] == gen_before["on_hold"] + 1


def test_dict_governance_rbac_soft_toggle_filter_options_and_batch_migration(client, db, auth):
    ceo = auth("ceo")
    ceo_ai = {**ceo, "X-Client-Source": "ai_skill"}

    # 1. RBAC: only company_leader on web can manage dicts
    for hdr in (ceo_ai, auth("sales_a"), auth("generalist")):
        assert client.get("/api/admin/dicts", headers=hdr).status_code == 403
        assert client.patch("/api/admin/dicts/customer_type/channel/status", headers=hdr, json={"enabled": False}).status_code == 403
        assert client.post("/api/admin/dicts/migrate", headers=hdr, json={
            "dict_type": "customer_type", "source_code": "channel", "target_code": "business",
        }).status_code == 403

    # 2. high_priority_note trim + empty-string normalization
    c_note = client.post("/api/customers", headers=ceo, json=payload(
        customer_name="备注归一化样本", priority="high",
        high_priority_tags=["fast", "special", "custom"], high_priority_note="  重点关注  ",
    ))
    assert c_note.status_code == 201, c_note.text
    assert c_note.json()["high_priority_note"] == "重点关注"
    c_note_id = c_note.json()["customer_id"]

    cleared_blank = client.patch(f"/api/customers/{c_note_id}", headers=ceo, json={"high_priority_note": "   "})
    assert cleared_blank.status_code == 200 and cleared_blank.json()["high_priority_note"] is None

    # 3. Core linkage items are protected from disabling
    assert client.patch("/api/admin/dicts/priority/high/status", headers=ceo, json={"enabled": False}).status_code == 422
    assert client.patch("/api/admin/dicts/high_priority_tag/custom/status", headers=ceo, json={"enabled": False}).status_code == 422

    # 4. Soft-disable high_priority_tag/special: hidden in /meta/config & blocked on new select,
    #    preserved on existing customer edit, and visible in filter-options while referenced
    dis_tag = client.patch("/api/admin/dicts/high_priority_tag/special/status", headers=ceo, json={"enabled": False})
    assert dis_tag.status_code == 200 and dis_tag.json()["enabled"] is False

    meta_tags = {item["code"] for item in client.get("/api/meta/config", headers=ceo).json()["dicts"]["high_priority_tag"]}
    assert "special" not in meta_tags

    # Newly selecting disabled tag fails with 422
    bad_new = client.post("/api/customers", headers=ceo, json=payload(
        customer_name="禁用标签新客户", priority="high", high_priority_tags=["special"],
    ))
    assert bad_new.status_code == 422

    # Editing existing customer that already holds disabled tag preserves it
    kept = client.patch(f"/api/customers/{c_note_id}", headers=ceo, json={
        "high_priority_tags": ["快速成交", "特殊重点", "自定义"], "remark": "保留停用标签",
    })
    assert kept.status_code == 200 and "特殊重点" in kept.json()["high_priority_tags"]

    # filter-options includes disabled tag while ref_count >= 1, and list filter works
    f_opts = client.get("/api/customers/filter-options", headers=ceo)
    assert f_opts.status_code == 200 and f_opts.headers.get("cache-control") == "no-store"
    special_opt = next(item for item in f_opts.json()["dicts"]["high_priority_tag"] if item["code"] == "special")
    assert special_opt["enabled"] is False and special_opt["reference_count"] >= 1
    filtered = client.get("/api/customers", headers=ceo, params={"keyword": "备注归一化样本", "high_priority_tags": "special"})
    assert filtered.status_code == 200 and filtered.json()["total"] == 1

    # 5. Batch migrate special -> fast (deduplicates on c_note which already had fast + special)
    mig = client.post("/api/admin/dicts/migrate", headers=ceo, json={
        "dict_type": "high_priority_tag", "source_code": "special", "target_code": "fast",
    })
    assert mig.status_code == 200, mig.text
    assert mig.json()["affected_count"] >= 1 and c_note_id in mig.json()["affected_customer_ids"]

    detail_after = client.get(f"/api/customers/{c_note_id}", headers=ceo).json()
    assert detail_after["high_priority_tags"] == ["快速成交", "自定义"]

    # After migration, disabled special has 0 refs and disappears from filter-options automatically
    f_opts_after = client.get("/api/customers/filter-options", headers=ceo).json()["dicts"]["high_priority_tag"]
    assert all(item["code"] != "special" for item in f_opts_after)

    # 6. Verify audit logs recorded both toggle_dict_item and migrate_dict_item
    logs = client.get("/api/audit-logs", headers=ceo, params={"limit": 50}).json()["items"]
    actions = {row["action"] for row in logs}
    assert {"toggle_dict_item", "migrate_dict_item"} <= actions
    mig_log = next(row for row in logs if row["action"] == "migrate_dict_item")
    assert mig_log["actor_id"] == "ceo" and mig_log["target_type"] == "dict_item"
    change_map = {entry["field"]: entry for entry in mig_log["changes"]}
    assert change_map["code"] == {"field": "code", "label": "字典项代码", "old": "special", "new": "fast"}
    assert change_map["affected_count"]["new"] == mig.json()["affected_count"]


