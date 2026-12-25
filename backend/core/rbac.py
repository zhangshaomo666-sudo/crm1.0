import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, NotFoundError
from backend.models import Customer, Department, Role, User
from backend.models.enums import TERMINAL_STAGES


COMPANY_ROLES = {Role.DECISION_MAKER, Role.COMPANY_LEADER}
AMOUNT_ROLES = COMPANY_ROLES | {Role.DEPARTMENT_MANAGER, Role.SALESPERSON}
CREATE_ROLES = {Role.COMPANY_LEADER, Role.DEPARTMENT_MANAGER, Role.SALESPERSON, Role.MARKETING}
AUDIT_ROLES = COMPANY_ROLES | {Role.SYSTEM_ADMIN}
ASSIGNMENT_ROLES = AUDIT_ROLES | {Role.DEPARTMENT_MANAGER}


def can_assign_customer(actor: User) -> bool:
    return actor.is_active and actor.role in ASSIGNMENT_ROLES


def can_view_audit_logs(actor: User) -> bool:
    return actor.is_active and actor.role in AUDIT_ROLES


def can_create_customer(actor: User) -> bool:
    return actor.is_active and actor.role in CREATE_ROLES


def can_edit_customer(actor: User, customer: Customer) -> bool:
    """Evaluate operations for an already authorized customer row."""
    if not actor.is_active:
        return False
    if actor.role in {Role.COMPANY_LEADER, Role.DEPARTMENT_MANAGER}:
        return True
    if actor.role == Role.SALESPERSON:
        return customer.owner_id == actor.user_id
    if actor.role == Role.MARKETING:
        return customer.created_by_id == actor.user_id and customer.owner_id == actor.user_id
    return False


def customer_permissions(actor: User, customer: Customer) -> dict:
    can_followup = actor.is_active and (
        actor.role in COMPANY_ROLES | {Role.DEPARTMENT_MANAGER}
        or actor.role == Role.SALESPERSON and customer.owner_id == actor.user_id
        or actor.role == Role.PRESALES_SUPPORT and _active_support_assignment(actor, customer)
    )
    permissions = {"can_edit": can_edit_customer(actor, customer), "can_followup": can_followup,
                   "can_assign": can_assign_customer(actor)}
    # Unauthorized business payloads omit monetary fields altogether, including
    # monetary capability keys, preserving the existing transport contract.
    if can_view_amount(actor, customer):
        permissions["can_view_amount"] = True
    return permissions


def _active_support_assignment(actor: User, customer: Customer) -> bool:
    return customer.need_support and customer.support_assignee_id == actor.user_id and customer.stage not in TERMINAL_STAGES


def _ensure_business_access(actor: User) -> None:
    if not actor.is_active or actor.role == Role.SYSTEM_ADMIN:
        raise ForbiddenError("当前账号无业务数据访问权限")


def department_scope(session: Session, department_id: str) -> set[str]:
    """Expand only downward; a visited set also tolerates malformed cycles."""
    rows = session.execute(select(Department.department_id, Department.parent_id)).all()
    visible = {department_id}
    while True:
        children = {row.department_id for row in rows if row.parent_id in visible}
        if children.issubset(visible):
            return visible
        visible.update(children)


def visible_customers_statement(session: Session, actor: User):
    """The only customer scope builder; filters always narrow this statement."""
    _ensure_business_access(actor)
    statement = select(Customer)
    if actor.role in COMPANY_ROLES:
        return statement
    if actor.role == Role.DEPARTMENT_MANAGER:
        return statement.where(
            Customer.department_id.in_(department_scope(session, actor.department_id))
        )
    if actor.role == Role.SALESPERSON:
        return statement.where(
            or_(
                Customer.owner_id == actor.user_id,
                Customer.collaborators.any(User.user_id == actor.user_id),
            )
        )
    if actor.role == Role.PRESALES_SUPPORT:
        return statement.where(
            Customer.need_support.is_(True),
            Customer.support_assignee_id == actor.user_id,
            Customer.stage.not_in(TERMINAL_STAGES),
        )
    if actor.role == Role.MARKETING:
        return statement.where(Customer.created_by_id == actor.user_id)
    raise ForbiddenError("当前角色无业务数据访问权限")


def require_customer(session: Session, actor: User, customer_id: str) -> Customer:
    customer = session.scalar(
        visible_customers_statement(session, actor).where(Customer.customer_id == customer_id)
    )
    if customer is None:
        # Same response for a missing customer and a customer outside the caller's scope.
        raise NotFoundError("未找到可见客户")
    return customer


def require_followup_permission(actor: User, customer: Customer) -> None:
    _ensure_business_access(actor)
    if actor.role == Role.MARKETING:
        raise ForbiddenError("市场/运营角色不能新增跟进")
    # Callers must obtain the customer through require_customer first. Recheck the
    # personally scoped roles so adapters cannot accidentally bypass that boundary.
    if actor.role == Role.SALESPERSON and customer.owner_id != actor.user_id:
        raise ForbiddenError("无权为此客户新增跟进")
    if actor.role == Role.PRESALES_SUPPORT and not _active_support_assignment(actor, customer):
        raise ForbiddenError("仅可为指派给本人且进行中的支持客户新增技术反馈")


def can_view_amount(actor: User, customer: Customer | None = None) -> bool:
    if not actor.is_active or actor.role not in AMOUNT_ROLES:
        return False
    if actor.role == Role.SALESPERSON and customer is not None:
        return customer.owner_id == actor.user_id
    return True


def _mask_contact(value: str) -> str:
    value = re.sub(r"(?<!\d)(1\d{2})\d{4}(\d{4})(?!\d)", r"\1****\2", value)
    if "@" in value:
        return re.sub(r"([^\s@])[^\s@]*(@[^\s@]+)", r"\1***\2", value)
    if "****" not in value:
        return value[:2] + "***" if value else ""
    return value


def serialize_customer(actor: User, customer: Customer) -> dict:
    fields = (
        "customer_id", "customer_name", "customer_type", "contact_name", "contact_info",
        "start_date", "owner_id", "created_by_id", "department_id", "source_channel",
        "stage", "priority", "need_support", "support_detail", "support_assignee_id",
        "last_followup_at", "next_followup_at", "remark",
    )
    result = {name: getattr(customer, name) for name in fields}
    result["collaborator_ids"] = [user.user_id for user in customer.collaborators]
    result["permissions"] = customer_permissions(actor, customer)
    if actor.role in {Role.PRESALES_SUPPORT, Role.MARKETING}:
        result["contact_info"] = _mask_contact(customer.contact_info)
    if can_view_amount(actor, customer):
        result["estimated_amount"] = customer.estimated_amount
    return result


def serialize_followup(log) -> dict:
    return {
        name: getattr(log, name)
        for name in (
            "log_id", "customer_id", "operator_id", "followup_date", "followup_method",
            "content", "result", "next_plan", "next_followup_at", "stage_after",
        )
    }
