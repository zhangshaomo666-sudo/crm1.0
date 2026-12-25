"""Exercise row isolation, field visibility, and follow-up linkage end to end."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.core.config import Settings
from backend.core.errors import ForbiddenError, NotFoundError
from backend.main import create_app
from backend.models import Customer, CustomerStage, Department, FollowupLog, Role, User
from backend.schemas import CustomerFilters, FollowupCreate
from backend.seed_data import seed_database
from backend.services import add_followup, get_customer_detail, get_dashboard_summary, list_customers


def _all_customers(db):
    return list(db.scalars(select(Customer)).all())


def _ids(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == len(body["items"])
    return {item["customer_id"] for item in body["items"]}


def _no_amount_fields(value):
    if isinstance(value, dict):
        assert not any("amount" in key.lower() for key in value), value
        for item in value.values():
            _no_amount_fields(item)
    elif isinstance(value, list):
        for item in value:
            _no_amount_fields(item)


def _followup_payload(**overrides):
    payload = {
        "followup_method": "电话",
        "content": "测试跟进：确认演示时间与需求清单。",
        "result": "需再跟进",
        "next_plan": "发送演示邀请",
    }
    payload.update(overrides)
    return payload


def _own_customer(db, user_id="sales_a"):
    return db.scalars(select(Customer).where(Customer.owner_id == user_id)).first()


def test_seed_covers_roles_categories_and_is_idempotent(db):
    users = list(db.scalars(select(User)).all())
    customers = _all_customers(db)
    assert {user.role for user in users} == set(Role) - {Role.DECISION_MAKER}
    assert len(users) == 7 and len(customers) == 150
    assert {customer.customer_type.value for customer in customers} == {"代理", "项目", "C端"}
    assert db.scalar(select(func.count()).select_from(FollowupLog)) >= 30
    counts_before = tuple(
        db.scalar(select(func.count()).select_from(model))
        for model in (User, Department, Customer, FollowupLog)
    )
    first = customers[0]
    first.remark = "用户编辑的备注不可被重复初始化覆盖"
    db.commit()
    seed_database(db)
    db.commit()
    counts_after = tuple(
        db.scalar(select(func.count()).select_from(model))
        for model in (User, Department, Customer, FollowupLog)
    )
    assert counts_after == counts_before
    db.refresh(first)
    assert first.remark == "用户编辑的备注不可被重复初始化覆盖"


@pytest.mark.parametrize("user_id", [None, "", "unknown-user"])
def test_business_endpoints_require_valid_identity(client, user_id):
    headers = {} if user_id is None else {"X-User-Id": user_id}
    for path in ("/api/me", "/api/customers", "/api/dashboard/summary"):
        assert client.get(path, headers=headers).status_code == 401


def test_disabled_user_cannot_access_customer_data(client, db, auth):
    db.get(User, "sales_a").is_active = False
    db.commit()
    assert client.get("/api/customers", params={"limit": 200}, headers=auth("sales_a")).status_code == 401


@pytest.mark.parametrize("user_id", ["chairman", "ceo"])
def test_company_roles_can_read_all_customers(client, db, auth, user_id, request):
    if user_id == "chairman":
        request.getfixturevalue("legacy_chairman")
    expected = {customer.customer_id for customer in _all_customers(db)}
    assert _ids(client.get("/api/customers", params={"limit": 200}, headers=auth(user_id))) == expected


def test_department_manager_sees_descendants_but_not_other_departments(client, db, auth, sales_subdepartment):
    manager = db.get(User, "sales_director")
    departments = list(db.scalars(select(Department)).all())
    allowed = {manager.department_id}
    while True:
        expanded = allowed | {
            department.department_id
            for department in departments
            if department.parent_id in allowed
        }
        if expanded == allowed:
            break
        allowed = expanded
    customers = _all_customers(db)
    expected = {customer.customer_id for customer in customers if customer.department_id in allowed}
    assert any(customer.department_id != manager.department_id for customer in customers if customer.customer_id in expected)
    assert len(expected) < len(customers)
    assert _ids(client.get("/api/customers", params={"limit": 200}, headers=auth("sales_director"))) == expected
    outsider = next(customer for customer in customers if customer.customer_id not in expected)
    assert client.get(f"/api/customers/{outsider.customer_id}", headers=auth("sales_director")).status_code == 404


@pytest.mark.parametrize("user_id", ["sales_a", "sales_b"])
def test_salesperson_only_sees_owned_or_collaborated_customers(client, db, auth, user_id):
    customers = _all_customers(db)
    expected = {
        customer.customer_id
        for customer in customers
        if customer.owner_id == user_id or any(user.user_id == user_id for user in customer.collaborators)
    }
    assert expected
    assert len(expected) < len(customers)
    assert _ids(client.get("/api/customers", params={"limit": 200}, headers=auth(user_id))) == expected
    outsider = next(customer for customer in customers if customer.customer_id not in expected)
    assert client.get(f"/api/customers/{outsider.customer_id}", headers=auth(user_id)).status_code == 404
    filtered = _ids(client.get("/api/customers", params={"owner_id": outsider.owner_id, "limit": 200}, headers=auth(user_id)))
    assert filtered <= expected
    assert outsider.customer_id not in filtered


def test_sales_collaboration_does_not_reveal_amount_or_grant_write(client, db, auth):
    customer = next(
        customer for customer in _all_customers(db)
        if customer.owner_id != "sales_a" and any(user.user_id == "sales_a" for user in customer.collaborators)
    )
    response = client.get(f"/api/customers/{customer.customer_id}", headers=auth("sales_a"))
    assert response.status_code == 200
    assert "estimated_amount" not in response.json()
    listed = client.get("/api/customers", params={"limit": 200}, headers=auth("sales_a")).json()["items"]
    row = next(item for item in listed if item["customer_id"] == customer.customer_id)
    assert "estimated_amount" not in row
    assert client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"), json=_followup_payload(),
    ).status_code == 403


def test_presales_only_sees_active_assigned_support_customers(client, db, auth):
    customers = _all_customers(db)
    expected = {
        customer.customer_id for customer in customers
        if customer.need_support and customer.support_assignee_id == "presales"
    }
    assert expected
    response = client.get("/api/customers", params={"limit": 200}, headers=auth("presales"))
    assert _ids(response) == expected
    _no_amount_fields(response.json())
    outsider = next(customer for customer in customers if customer.customer_id not in expected)
    assert client.get(f"/api/customers/{outsider.customer_id}", headers=auth("presales")).status_code == 404
    for customer in customers:
        if customer.customer_id in expected:
            detail = client.get(f"/api/customers/{customer.customer_id}", headers=auth("presales"))
            assert detail.status_code == 200
            _no_amount_fields(detail.json())
            assert "*" in detail.json()["contact_info"]


def test_presales_contact_information_is_masked_server_side(client, db, auth):
    customer = db.scalars(select(Customer).where(
        Customer.need_support.is_(True), Customer.support_assignee_id == "presales",
    )).first()
    customer.contact_info = "13800000000"
    db.commit()
    response = client.get(f"/api/customers/{customer.customer_id}", headers=auth("presales"))
    assert response.status_code == 200
    assert response.json()["contact_info"] == "138****0000"


def test_support_access_is_removed_when_request_is_closed(client, db, auth):
    customer = db.scalars(select(Customer).where(
        Customer.need_support.is_(True), Customer.support_assignee_id == "presales",
    )).first()
    customer.need_support = False
    db.commit()
    assert client.get(f"/api/customers/{customer.customer_id}", headers=auth("presales")).status_code == 404


@pytest.mark.parametrize("stage", ["成交", "搁置", "流失"])
def test_terminal_stage_revokes_support_scope_even_with_assignee_retained(client, auth, stage):
    path = "/api/customers/cust-001"
    support_headers = auth("presales")
    assert client.get(path, headers=support_headers).status_code == 200
    updated = client.patch(path, headers=auth("sales_a"), json={"stage": stage})
    assert updated.status_code == 200 and updated.json()["support_assignee_id"] == "presales"
    assert client.get(path, headers=support_headers).status_code == 404
    assert "cust-001" not in _ids(client.get("/api/customers?limit=200", headers=support_headers))
    assert "cust-001" not in client.get("/api/customers/export", headers=support_headers).text
    payload = _followup_payload()
    assert client.post(path + "/followups", headers=support_headers, json=payload).status_code == 404
    assert client.post(path + "/followups", headers={**support_headers, "X-Client-Source": "ai_skill"},
                       json=payload).status_code == 403


def test_marketing_sees_only_own_leads_with_no_amount_or_write_permission(client, db, auth):
    expected = {customer.customer_id for customer in _all_customers(db) if customer.created_by_id == "marketing"}
    assert expected
    response = client.get("/api/customers", params={"limit": 200}, headers=auth("marketing"))
    assert _ids(response) == expected
    _no_amount_fields(response.json())
    customer_id = next(iter(expected))
    detail = client.get(f"/api/customers/{customer_id}", headers=auth("marketing"))
    assert detail.status_code == 200
    _no_amount_fields(detail.json())
    assert client.post(
        f"/api/customers/{customer_id}/followups",
        headers=auth("marketing"), json=_followup_payload(),
    ).status_code == 403


@pytest.mark.parametrize("path", ["/api/customers", "/api/customers/cust-001", "/api/dashboard/summary"])
def test_system_admin_has_no_business_data_access(client, auth, path):
    assert client.get(path, headers=auth("sysadmin")).status_code == 403


@pytest.mark.parametrize("user_id", ["chairman", "ceo", "sales_director", "sales_a", "sales_b", "presales", "marketing"])
def test_dashboard_uses_same_visibility_scope_as_customer_list(client, db, auth, user_id, request):
    if user_id == "chairman":
        request.getfixturevalue("legacy_chairman")
    listed = client.get("/api/customers", params={"limit": 200}, headers=auth(user_id))
    visible_ids = _ids(listed)
    response = client.get("/api/dashboard/summary", headers=auth(user_id))
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["total_customers"] == len(visible_ids)
    if user_id in {"presales", "marketing"}:
        _no_amount_fields(summary)
    else:
        customers = [customer for customer in _all_customers(db) if customer.customer_id in visible_ids]
        visible_amount = sum(
            (customer.estimated_amount or Decimal("0"))
            for customer in customers
            if user_id not in {"sales_a", "sales_b"} or customer.owner_id == user_id
        )
        assert Decimal(str(summary["estimated_amount_total"])) == visible_amount


def test_new_followup_updates_customer_timestamp_stage_and_plan(client, db, auth):
    customer = _own_customer(db)
    customer_id = customer.customer_id
    previous_time = customer.last_followup_at
    previous_count = db.scalar(select(func.count()).select_from(FollowupLog).where(FollowupLog.customer_id == customer_id))
    followup_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
    assert previous_time < followup_time
    next_date = followup_time.date() + timedelta(days=3)
    response = client.post(
        f"/api/customers/{customer_id}/followups",
        headers=auth("sales_a"),
        json=_followup_payload(
            followup_date=followup_time.isoformat(),
            next_followup_at=next_date.isoformat(),
            stage_after="方案报价",
        ),
    )
    assert response.status_code == 201, response.text
    assert response.json()["operator_id"] == "sales_a"
    db.expire_all()
    refreshed = db.get(Customer, customer_id)
    assert refreshed.last_followup_at == followup_time
    assert refreshed.next_followup_at == next_date
    assert refreshed.stage == CustomerStage.PROPOSAL
    assert db.scalar(select(func.count()).select_from(FollowupLog).where(FollowupLog.customer_id == customer_id)) == previous_count + 1
    detail = client.get(f"/api/customers/{customer_id}", headers=auth("sales_a")).json()
    assert detail["followup_logs"][0]["log_id"] == response.json()["log_id"]


def test_backdated_followup_does_not_move_customer_state_backwards(client, db, auth):
    customer = _own_customer(db)
    original_state = (customer.last_followup_at, customer.next_followup_at, customer.stage)
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"),
        json=_followup_payload(
            followup_date=(customer.last_followup_at - timedelta(days=30)).isoformat(),
            next_followup_at=(datetime.now(timezone.utc).date() - timedelta(days=20)).isoformat(),
            stage_after="初次接触",
        ),
    )
    assert response.status_code == 201, response.text
    db.refresh(customer)
    assert (customer.last_followup_at, customer.next_followup_at, customer.stage) == original_state


def test_followup_default_time_is_generated_and_omitted_next_date_is_preserved(client, db, auth):
    customer = _own_customer(db)
    original_date = customer.next_followup_at
    original_time = customer.last_followup_at
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"), json=_followup_payload(),
    )
    assert response.status_code == 201, response.text
    db.refresh(customer)
    assert customer.last_followup_at > original_time
    assert customer.next_followup_at == original_date


def test_followup_explicit_null_clears_next_date(client, db, auth):
    customer = _own_customer(db)
    assert customer.next_followup_at is not None
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"), json=_followup_payload(next_followup_at=None),
    )
    assert response.status_code == 201, response.text
    db.refresh(customer)
    assert customer.next_followup_at is None


def test_cannot_spoof_followup_operator(client, db, auth):
    customer = _own_customer(db)
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"), json=_followup_payload(operator_id="ceo"),
    )
    assert response.status_code == 422


def test_presales_can_add_technical_feedback_to_assigned_customer(client, db, auth):
    customer = db.scalars(select(Customer).where(
        Customer.need_support.is_(True), Customer.support_assignee_id == "presales",
    )).first()
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("presales"),
        json=_followup_payload(content="技术反馈：已核对部署环境，待补充接口清单。"),
    )
    assert response.status_code == 201, response.text
    assert response.json()["operator_id"] == "presales"


def test_presales_cannot_advance_customer_stage(client, db, auth):
    customer = db.scalars(select(Customer).where(
        Customer.need_support.is_(True), Customer.support_assignee_id == "presales",
    )).first()
    original_stage = customer.stage
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("presales"), json=_followup_payload(stage_after="成交"),
    )
    assert response.status_code == 403
    db.refresh(customer)
    assert customer.stage == original_stage


def test_presales_suggested_next_date_does_not_edit_customer_plan(client, db, auth):
    customer = db.scalars(select(Customer).where(
        Customer.need_support.is_(True), Customer.support_assignee_id == "presales",
    )).first()
    original_date = customer.next_followup_at
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("presales"),
        json=_followup_payload(next_followup_at=(datetime.now(timezone.utc).date() + timedelta(days=90)).isoformat()),
    )
    assert response.status_code == 201, response.text
    db.refresh(customer)
    assert customer.next_followup_at == original_date


def test_future_followup_is_rejected_without_inserting_history(client, db, auth):
    customer = _own_customer(db)
    previous_count = db.scalar(select(func.count()).select_from(FollowupLog))
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("sales_a"),
        json=_followup_payload(followup_date=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat()),
    )
    assert response.status_code == 422
    assert db.scalar(select(func.count()).select_from(FollowupLog)) == previous_count


def test_overdue_filter_excludes_terminal_customers(client, db, auth):
    today = datetime.now(timezone.utc).date()
    customers = _all_customers(db)
    terminal = {"成交", "搁置", "流失"}
    expected = {
        customer.customer_id for customer in customers
        if customer.next_followup_at is not None
        and customer.next_followup_at < today
        and customer.stage.value not in terminal
    }
    assert expected
    assert any(customer.stage.value in terminal and customer.next_followup_at < today for customer in customers if customer.next_followup_at)
    assert _ids(client.get("/api/customers", params={"overdue": True, "limit": 200}, headers=auth("ceo"))) == expected


def test_customer_list_pagination_preserves_total(client, db, auth):
    response = client.get("/api/customers", params={"offset": 2, "limit": 3}, headers=auth("ceo"))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == len(_all_customers(db))
    assert len(body["items"]) == 3
    assert body["offset"] == 2
    assert body["limit"] == 3


@pytest.mark.parametrize("params", [{"limit": 0}, {"offset": -1}, {"customer_type": "未知类型"}, {"priority": "未知优先级"}])
def test_invalid_list_parameters_are_rejected(client, auth, params):
    assert client.get("/api/customers", params=params, headers=auth("sales_a")).status_code == 422


def test_direct_services_reuse_customer_scope_and_field_permissions(db):
    salesperson = db.get(User, "sales_a")
    support = db.get(User, "presales")
    expected = {
        customer.customer_id for customer in _all_customers(db)
        if customer.owner_id == salesperson.user_id
        or any(user.user_id == salesperson.user_id for user in customer.collaborators)
    }
    listed = list_customers(db, salesperson, CustomerFilters(), limit=200)
    assert listed["total"] == len(expected)
    assert {customer["customer_id"] for customer in listed["items"]} == expected
    outsider = next(customer for customer in _all_customers(db) if customer.customer_id not in expected)
    with pytest.raises(NotFoundError):
        get_customer_detail(db, salesperson, outsider.customer_id)
    support_list = list_customers(db, support)
    assert support_list["items"]
    for row in support_list["items"]:
        detail = get_customer_detail(db, support, row["customer_id"])
        _no_amount_fields(detail)
    summary = get_dashboard_summary(db, support)
    assert summary["total_customers"] == support_list["total"]
    _no_amount_fields(summary)


def test_direct_followup_service_checks_scope_and_assigns_operator(db):
    actor = db.get(User, "sales_a")
    own = _own_customer(db)
    collaborator = next(
        customer for customer in _all_customers(db)
        if customer.owner_id != actor.user_id
        and any(user.user_id == actor.user_id for user in customer.collaborators)
    )
    payload = FollowupCreate(**_followup_payload())
    original_count = db.scalar(select(func.count()).select_from(FollowupLog))
    with pytest.raises(ForbiddenError):
        add_followup(db, actor, collaborator.customer_id, payload)
    assert db.scalar(select(func.count()).select_from(FollowupLog)) == original_count
    log = add_followup(db, actor, own.customer_id, payload)
    assert log["operator_id"] == actor.user_id
    assert log["customer_id"] == own.customer_id
    db.refresh(own)
    assert own.last_followup_at == log["followup_date"]


@pytest.mark.parametrize("operation", ["list", "detail", "followup", "summary"])
def test_direct_services_deny_system_admin_business_access(db, operation):
    actor = db.get(User, "sysadmin")
    customer = _all_customers(db)[0]
    with pytest.raises(ForbiddenError):
        if operation == "list":
            list_customers(db, actor)
        elif operation == "detail":
            get_customer_detail(db, actor, customer.customer_id)
        elif operation == "followup":
            add_followup(db, actor, customer.customer_id, FollowupCreate(**_followup_payload()))
        else:
            get_dashboard_summary(db, actor)


def test_demo_identity_endpoints_are_disabled_when_configured():
    app = create_app(Settings(
        database_url="sqlite://", host="127.0.0.1", port=8000,
        demo_auth_enabled=False, _env_file=None,
    ))
    with TestClient(app) as disabled_client:
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        assert disabled_client.get("/api/users").status_code == 403
        for path in ("/api/me", "/api/customers", "/api/dashboard/summary"):
            assert disabled_client.get(path, headers={"X-User-Id": "chairman"}).status_code == 401


def test_inverted_followup_filter_date_range_is_rejected(client, auth):
    response = client.get(
        "/api/customers", headers=auth("ceo"),
        params={
            "last_followup_from": "2026-12-23T00:00:00Z",
            "last_followup_to": "2026-12-22T00:00:00Z",
        },
    )
    assert response.status_code == 422


def test_chairman_annotations_cannot_change_customer_stage(client, db, auth, legacy_chairman):
    customer = _own_customer(db)
    original_stage = customer.stage
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("chairman"), json=_followup_payload(stage_after="成交"),
    )
    assert response.status_code == 403
    db.refresh(customer)
    assert customer.stage == original_stage


def test_chairman_can_annotate_without_changing_owner_followup_plan(client, db, auth, legacy_chairman):
    customer = _own_customer(db)
    original_date = customer.next_followup_at
    original_time = customer.last_followup_at
    suggested_date = datetime.now(timezone.utc).date() + timedelta(days=90)
    response = client.post(
        f"/api/customers/{customer.customer_id}/followups",
        headers=auth("chairman"),
        json=_followup_payload(content="领导批示：请评估高层支持安排。", next_followup_at=suggested_date.isoformat()),
    )
    assert response.status_code == 201, response.text
    assert response.json()["operator_id"] == "chairman"
    assert response.json()["next_followup_at"] == suggested_date.isoformat()
    db.refresh(customer)
    assert customer.next_followup_at == original_date
    assert customer.last_followup_at > original_time
