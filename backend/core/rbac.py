"""Evaluate template permissions without changing authentication or AI transport rules."""

from sqlalchemy import and_, false, or_, select, true
from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, NotFoundError
from backend.core.product_config import product_for, get_product
from backend.models import Customer


def role_policy(actor):
    if actor.is_active:
        return next((role for role in product_for(actor).roles if role.code == actor.role), None)
    return None


def permitted(actor, action):
    role = role_policy(actor)
    return bool(role and action in role.permissions)


def can_assign_customer(actor):
    return permitted(actor, "assign_web")


def can_view_audit_logs(actor):
    return permitted(actor, "audit_logs_read")


def can_create_customer(actor):
    return permitted(actor, "read") and permitted(actor, "create")


def require_export(actor):
    if not product_for(actor).features.enable_export or not permitted(actor, "export"):
        raise ForbiddenError("当前配置或角色无导出权限")


def department_ids(actor):
    ids = {actor.department_id}
    items = product_for(actor).items("department")
    while children := {item.code for item in items if item.parent_code in ids} - ids:
        ids.update(children)
    return ids


def restrict_department(actor, policy):
    return policy.row_scope == "department" or (
        product_for(actor).features.enable_department_isolation and not policy.company_wide
    )


def row_condition(actor, policy, product):
    condition = true()
    if restrict_department(actor, policy):
        condition = Customer.department_id.in_(department_ids(actor))
    if policy.row_scope == "owner_or_collab":
        ownership = Customer.owner_id == actor.user_id
        if product.features.enable_collaborators:
            ownership = or_(ownership, Customer.collaborators.any(user_id=actor.user_id))
        return and_(condition, ownership)
    if policy.row_scope == "stage_gated":
        entries = [stage.name for stage in product.stages if stage.code in policy.visible_from_stages]
        matches = Customer.stage.in_(entries)
        if policy.include_paused_if_won:
            paused = [stage.name for stage in product.stages if stage.is_paused]
            matches = or_(matches, and_(Customer.stage.in_(paused), Customer.signed_at.is_not(None)))
        return and_(condition, matches)
    return condition


def field_mode(actor, group, customer):
    role = role_policy(actor)
    if role is None or "read" not in role.permissions:
        return "hidden"
    if group == "public":
        return "plain"
    fields = role.own_field_policy if customer.owner_id == actor.user_id else role.other_field_policy
    return getattr(fields, group)


def plain_field_condition(actor, group):
    role = role_policy(actor)
    if role is None or "read" not in role.permissions:
        return false()
    own = getattr(role.own_field_policy, group) == "plain"
    other = getattr(role.other_field_policy, group) == "plain"
    if own == other:
        return true() if own else false()
    return Customer.owner_id == actor.user_id if own else Customer.owner_id != actor.user_id


def can_view_amount(actor, customer=None):
    if customer is not None:
        return field_mode(actor, "finance", customer) == "plain"
    role = role_policy(actor)
    return bool(role and "read" in role.permissions and (
        role.own_field_policy.finance == "plain" or role.other_field_policy.finance == "plain"))


def can_edit_customer(actor, customer):
    return permitted(actor, "update") or (customer.owner_id == actor.user_id and permitted(actor, "update_own"))


def can_edit_delivery(actor, customer):
    product = product_for(actor)
    return permitted(actor, "sub_status_update") and bool(product.sub_statuses(product.stage(customer.stage)))


def customer_permissions(actor, customer):
    permissions = {
        "can_edit": can_edit_customer(actor, customer),
        "can_followup": permitted(actor, "followup_write") or (
            customer.owner_id == actor.user_id and permitted(actor, "followup_write_own")),
        "can_assign": can_assign_customer(actor),
    }
    if can_edit_delivery(actor, customer):
        permissions["can_edit_delivery"] = True
    if can_view_amount(actor, customer):
        permissions["can_view_amount"] = True
    return permissions


def visible_customers_statement(session: Session, actor):
    policy = role_policy(actor)
    if policy is None or "read" not in policy.permissions:
        raise ForbiddenError("当前角色无业务数据访问权限")
    return select(Customer).where(row_condition(actor, policy, get_product(session)))


def require_customer(session: Session, actor, customer_id):
    customer = session.scalar(visible_customers_statement(session, actor).where(Customer.customer_id == customer_id))
    if customer is None:
        raise NotFoundError("未找到可见客户")
    return customer


def require_visible_after_write(session, actor, customer):
    # Check configurable stage and ownership scope before committing so a
    # successful mutation always has an authorized result.
    session.flush()
    require_customer(session, actor, customer.customer_id)


def require_followup_permission(actor, customer):
    if not customer_permissions(actor, customer)["can_followup"]:
        raise ForbiddenError("当前客户为只读，无权新增跟进")
