"""The v2 permission matrix and common row scope."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, NotFoundError
from backend.models import Customer, CustomerStage, Role, User
from backend.models.enums import SIGNED_STAGES


def can_assign_customer(actor: User) -> bool:
    return actor.is_active and actor.role == Role.COMPANY_LEADER


def can_view_audit_logs(actor: User) -> bool:
    return can_assign_customer(actor)


def can_create_customer(actor: User) -> bool:
    return actor.is_active and actor.role in {Role.COMPANY_LEADER, Role.AI_EXPERT}


def generalist_scope():
    return or_(Customer.stage.in_(SIGNED_STAGES),
               and_(Customer.stage == CustomerStage.ON_HOLD, Customer.signed_at.is_not(None)))


def generalist_can_read(customer: Customer) -> bool:
    return customer.stage in SIGNED_STAGES or (customer.stage == CustomerStage.ON_HOLD and customer.signed_at is not None)


def can_edit_customer(actor: User, customer: Customer) -> bool:
    return actor.is_active and (actor.role == Role.COMPANY_LEADER
                               or actor.role == Role.AI_EXPERT and customer.owner_id == actor.user_id)


def can_edit_delivery(actor: User, customer: Customer) -> bool:
    return actor.is_active and actor.role == Role.AI_GENERALIST and customer.stage == CustomerStage.DELIVERY


def can_view_amount(actor: User, customer: Customer | None = None) -> bool:
    if not actor.is_active:
        return False
    if actor.role == Role.AI_EXPERT:
        return customer is None or customer.owner_id == actor.user_id
    return actor.role == Role.COMPANY_LEADER or (actor.role == Role.AI_GENERALIST
                                               and (customer is None or generalist_can_read(customer)))


def customer_permissions(actor: User, customer: Customer) -> dict:
    editable = can_edit_customer(actor, customer)
    permissions = {"can_edit": editable, "can_followup": editable or (actor.is_active and actor.role == Role.AI_GENERALIST
                                                                     and generalist_can_read(customer)),
                   "can_assign": can_assign_customer(actor)}
    if can_edit_delivery(actor, customer):
        permissions["can_edit_delivery"] = True
    if can_view_amount(actor, customer):
        permissions["can_view_amount"] = True
    return permissions


def visible_customers_statement(session: Session, actor: User):
    """Authorization precedes every board, filter and page."""
    if not actor.is_active:
        raise ForbiddenError("当前账号无业务数据访问权限")
    statement = select(Customer)
    if actor.role in {Role.COMPANY_LEADER, Role.AI_EXPERT}:
        return statement
    if actor.role == Role.AI_GENERALIST:
        return statement.where(generalist_scope())
    raise ForbiddenError("当前角色无业务数据访问权限")


def require_customer(session: Session, actor: User, customer_id: str) -> Customer:
    customer = session.scalar(visible_customers_statement(session, actor).where(Customer.customer_id == customer_id))
    if customer is None:
        raise NotFoundError("未找到可见客户")
    return customer


def require_followup_permission(actor: User, customer: Customer) -> None:
    if not customer_permissions(actor, customer)["can_followup"]:
        raise ForbiddenError("当前客户为只读，无权新增跟进")
