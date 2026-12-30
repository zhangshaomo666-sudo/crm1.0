"""Duplicate signals and controlled ownership/collaboration mutations."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, ValidationError
from backend.core.product_config import get_product
from backend.core.rbac import (can_assign_customer, can_create_customer, department_ids, field_mode, permitted,
                               require_customer, require_visible_after_write, restrict_department,
                               role_policy, visible_customers_statement)
from backend.models import Customer, User
from backend.schemas.assignment import CustomerAssignment
from backend.services.audit import field_changes, record_audit, validate_source
from backend.services.customers import get_customer_detail
from backend.services.serialization import serialize_customer
from backend.services.customer_state import reserve_customer_write


def normalize_name(value: str | None) -> str:
    return (value or "").strip().casefold()


def normalize_phone(value: str | None) -> str:
    value = re.sub(r"[\s\-()（）]", "", value or "")
    return value[3:] if value.startswith("+86") else value


def check_duplicates(session: Session, actor: User, *, name=None, phone=None, exclude_id=None) -> dict:
    # Scope evaluation rejects roles with no customer access before doing any
    # global comparison. Only a boolean is returned for hidden matches.
    scope = visible_customers_statement(session, actor)
    if exclude_id:
        require_customer(session, actor, exclude_id)
    normalized_name, normalized_phone = normalize_name(name), normalize_phone(phone)
    if not normalized_name and not normalized_phone:
        return {"items": [], "has_hidden_match": False, "message": ""}
    visible_ids = set(session.scalars(scope.with_only_columns(Customer.customer_id)))
    matches, hidden = [], False
    for customer in session.scalars(select(Customer)):
        if customer.customer_id == exclude_id:
            continue
        fields = []
        if normalized_name and normalize_name(customer.customer_name) == normalized_name:
            fields.append("name")
        if normalized_phone and normalize_phone(customer.contact_info) == normalized_phone:
            fields.append("phone")
        if not fields:
            continue
        visible = customer.customer_id in visible_ids
        plain_contact = field_mode(actor, "contact", customer) == "plain"
        if not visible or (fields == ["phone"] and not plain_contact):
            hidden = True
            continue
        safe = serialize_customer(actor, customer)
        matches.append({"id": customer.customer_id, "name": customer.customer_name,
                        "phone": safe.get("contact_info"), "owner_name": customer.owner.name,
                        "stage": customer.stage, "match_fields": fields if plain_contact else ["name"]})
    return {"items": matches, "has_hidden_match": hidden,
            "message": "检测到疑似同名/同号客户，位于其他权限范围，建议联系主管确认" if hidden else ""}


def update_assignment(session: Session, actor: User, customer_id: str, payload: CustomerAssignment, *, source="web") -> dict:
    validate_source(source)
    if source == "ai_skill":
        raise ForbiddenError("AI 不允许配置负责人或协作人")
    if not can_assign_customer(actor):
        raise ForbiddenError("当前角色无负责人或协作人配置权限")
    reserve_customer_write(session, actor)
    customer = require_customer(session, actor, customer_id)
    if payload.collaborator_ids is not None and not get_product(session).features.enable_collaborators:
        raise ForbiddenError("协作人功能已关闭")

    def valid_user(user_id: str) -> User:
        user = session.get(User, user_id)
        if user is None or not permitted(user, "read"):
            raise ValidationError("负责人和协作人必须为启用的业务账号")
        if restrict_department(actor, role_policy(actor)) and user.department_id not in department_ids(actor):
            raise ForbiddenError("不能分派给权限范围外的部门")
        return user

    new_owner = valid_user(payload.owner_id) if payload.owner_id is not None else customer.owner
    if not can_create_customer(new_owner):
        raise ValidationError("该账号的角色只能参与协作，不能作为负责人")
    new_collaborators = [valid_user(value) for value in payload.collaborator_ids] if payload.collaborator_ids is not None else list(customer.collaborators)
    if new_owner.user_id in {value.user_id for value in new_collaborators}:
        raise ValidationError("负责人无需重复加入协作人")

    def name(user):
        return f"{user.name} ({user.user_id})"
    before = {"owner_id": name(customer.owner), "collaborator_ids": sorted(name(user) for user in customer.collaborators)}
    after = {"owner_id": name(new_owner), "collaborator_ids": sorted(name(user) for user in new_collaborators)}
    differences = field_changes(before, after)
    try:
        customer.owner_id = new_owner.user_id
        customer.department_id = new_owner.department_id
        customer.collaborators = new_collaborators
        require_visible_after_write(session, actor, customer)
        record_audit(session, actor, source=source, action="update_assignment", customer=customer,
                     summary="配置负责人及协作人" if differences else "配置负责人及协作人（未变更）", changes=differences)
        session.commit()
        session.refresh(customer)
    except Exception:
        session.rollback()
        raise
    return get_customer_detail(session, actor, customer.customer_id)
