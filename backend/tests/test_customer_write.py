"""Exercise customer forms through the real HTTP authorization boundary."""

from decimal import Decimal

import pytest
from sqlalchemy import select

from backend.core.errors import ForbiddenError
from backend.models import Customer, User
from backend.schemas import CustomerCreate
from backend.services import create_customer


def new_payload(**overrides):
    data = {
        "customer_name": "表单联调测试客户", "customer_type": "项目",
        "contact_name": "测试联系人", "contact_info": "138****0123",
        "source_channel": "推荐", "stage": "需求沟通", "priority": "高",
    }
    data.update(overrides)
    return data


def own_customer(db, user_id="sales_a"):
    return db.scalar(select(Customer).where(Customer.owner_id == user_id))


def test_create_customer_sets_owner_and_audit_fields_server_side(client, db, auth):
    response = client.post("/api/customers", headers=auth("sales_a"), json=new_payload(estimated_amount="35.50"))
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["owner_id"] == data["created_by_id"] == "sales_a"
    assert data["department_id"] == db.get(User, "sales_a").department_id
    assert data["last_followup_at"] is None
    assert data["followup_logs"] == []
    assert Decimal(str(data["estimated_amount"])) == Decimal("35.50")
    assert data["permissions"] == {"can_edit": True, "can_followup": True, "can_view_amount": True, "can_assign": False}
    assert client.get(f"/api/customers/{data['customer_id']}", headers=auth("sales_b")).status_code == 404


@pytest.mark.parametrize("user_id", ["chairman", "presales", "sysadmin"])
def test_read_only_roles_cannot_create_customers(client, auth, user_id, request):
    if user_id == "chairman":
        request.getfixturevalue("legacy_chairman")
    assert client.post("/api/customers", headers=auth(user_id), json=new_payload()).status_code == 403
    assert client.get("/api/me", headers=auth(user_id)).json()["permissions"]["can_create_customer"] is False


def test_salesperson_cannot_assign_new_customer_to_someone_else(client, auth):
    response = client.post("/api/customers", headers=auth("sales_a"), json=new_payload(owner_id="sales_b"))
    assert response.status_code == 403


def test_manager_can_create_in_child_department_but_not_other_branch(client, auth, sales_subdepartment, outside_salesperson):
    response = client.post("/api/customers", headers=auth("sales_director"), json=new_payload(owner_id="sales_b"))
    assert response.status_code == 201, response.text
    assert response.json()["department_id"] == sales_subdepartment
    assert client.post("/api/customers", headers=auth("sales_director"), json=new_payload(owner_id=outside_salesperson)).status_code == 403


def test_company_leader_can_create_for_another_department(client, auth):
    response = client.post("/api/customers", headers=auth("ceo"), json=new_payload(owner_id="sales_b"))
    assert response.status_code == 201, response.text
    assert response.json()["owner_id"] == "sales_b"
    assert response.json()["department_id"] == "sales"


def test_marketing_can_edit_own_unassigned_lead_but_not_money(client, auth):
    response = client.post("/api/customers", headers=auth("marketing"), json=new_payload())
    assert response.status_code == 201, response.text
    created = response.json()
    assert "estimated_amount" not in created
    assert created["permissions"] == {"can_edit": True, "can_followup": False, "can_assign": False}
    customer_id = created["customer_id"]
    edited = client.patch(f"/api/customers/{customer_id}", headers=auth("marketing"), json={"remark": "补充线索来源"})
    assert edited.status_code == 200
    assert edited.json()["remark"] == "补充线索来源"
    assert client.patch(f"/api/customers/{customer_id}", headers=auth("marketing"), json={"estimated_amount": None}).status_code == 403
    assert client.post("/api/customers", headers=auth("marketing"), json=new_payload(estimated_amount="1")).status_code == 403


def test_assigned_marketing_lead_is_read_only(client, db, auth):
    customer = db.scalar(select(Customer).where(Customer.created_by_id == "marketing", Customer.owner_id != "marketing"))
    detail = client.get(f"/api/customers/{customer.customer_id}", headers=auth("marketing"))
    assert detail.status_code == 200
    assert detail.json()["permissions"]["can_edit"] is False
    assert client.patch(f"/api/customers/{customer.customer_id}", headers=auth("marketing"), json={"remark": "不应保存"}).status_code == 403


@pytest.mark.parametrize("forged", [
    {"customer_id": "chosen-id"}, {"created_by_id": "ceo"}, {"department_id": "root"},
    {"last_followup_at": "2026-01-01T00:00:00"}, {"collaborator_ids": ["sales_b"]},
])
def test_create_rejects_server_managed_fields(client, auth, forged):
    assert client.post("/api/customers", headers=auth("sales_a"), json=new_payload(**forged)).status_code == 422


@pytest.mark.parametrize("field,value", [
    ("owner_id", "sales_b"), ("created_by_id", "ceo"), ("department_id", "root"),
    ("last_followup_at", None), ("customer_name", None), ("estimated_amount", "0"),
])
def test_patch_rejects_managed_fields_null_required_fields_and_nonpositive_amount(client, db, auth, field, value):
    customer = own_customer(db)
    assert client.patch(f"/api/customers/{customer.customer_id}", headers=auth("sales_a"), json={field: value}).status_code == 422


def test_edit_updates_fields_without_modifying_followup_history(client, db, auth):
    customer = own_customer(db)
    previous_at = customer.last_followup_at
    response = client.patch(f"/api/customers/{customer.customer_id}", headers=auth("sales_a"), json={
        "stage": "方案报价", "priority": "中", "estimated_amount": None, "remark": "已核对",
    })
    assert response.status_code == 200, response.text
    assert response.json()["stage"] == "方案报价"
    assert response.json()["estimated_amount"] is None
    db.refresh(customer)
    assert customer.last_followup_at == previous_at


def test_support_assignment_is_validated_and_closes_cleanly(client, db, auth):
    customer = own_customer(db)
    path = f"/api/customers/{customer.customer_id}"
    assert client.patch(path, headers=auth("sales_a"), json={"need_support": True, "support_detail": ""}).status_code == 422
    assert client.patch(path, headers=auth("sales_a"), json={
        "need_support": True, "support_detail": "检查方案", "support_assignee_id": "sales_b",
    }).status_code == 422
    response = client.patch(path, headers=auth("sales_a"), json={
        "need_support": True, "support_detail": "检查方案", "support_assignee_id": "presales",
    })
    assert response.status_code == 200, response.text
    assert client.get(path, headers=auth("presales")).status_code == 200
    closed = client.patch(path, headers=auth("sales_a"), json={"need_support": False}).json()
    assert closed["support_detail"] is None
    assert closed["support_assignee_id"] is None
    assert client.get(path, headers=auth("presales")).status_code == 404


def test_visible_collaborator_and_read_only_roles_cannot_patch(client, db, auth, legacy_chairman):
    collaboration = next(
        customer for customer in db.scalars(select(Customer)).all()
        if customer.owner_id != "sales_a" and any(user.user_id == "sales_a" for user in customer.collaborators)
    )
    path = f"/api/customers/{collaboration.customer_id}"
    assert client.get(path, headers=auth("sales_a")).json()["permissions"]["can_edit"] is False
    assert client.patch(path, headers=auth("sales_a"), json={"remark": "不能编辑协作客户"}).status_code == 403
    assert client.patch(path, headers=auth("chairman"), json={"remark": "不能直接编辑"}).status_code == 403
    support_customer = db.scalar(select(Customer).where(Customer.support_assignee_id == "presales"))
    assert client.patch(f"/api/customers/{support_customer.customer_id}", headers=auth("presales"), json={"remark": "只能技术跟进"}).status_code == 403


def test_out_of_scope_patch_has_same_not_found_response(client, db, auth):
    payload = {"remark": "越权"}
    outsider = client.patch("/api/customers/cust-005", headers=auth("sales_a"), json=payload)
    missing = client.patch("/api/customers/unknown", headers=auth("sales_a"), json=payload)
    assert outsider.status_code == missing.status_code == 404
    assert outsider.json() == missing.json()


def test_direct_service_creation_cannot_bypass_role_check(db, legacy_chairman):
    with pytest.raises(ForbiddenError):
        create_customer(db, legacy_chairman, CustomerCreate(**new_payload()))
