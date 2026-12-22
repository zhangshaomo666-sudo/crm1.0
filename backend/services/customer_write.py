"""Customer creation and patch operations use the same row-level RBAC as reads."""

from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, ValidationError
from backend.core.rbac import (
    can_create_customer, can_edit_customer, department_scope, require_customer,
)
from backend.models import Customer, Role, User
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate
from backend.services.customers import get_customer_detail
from backend.services.audit import field_changes, record_audit, validate_source


def _owner_for_create(session: Session, actor: User, owner_id: str | None) -> User:
    if not can_create_customer(actor):
        raise ForbiddenError("当前角色不能新建客户")
    selected_id = owner_id or actor.user_id
    if actor.role in {Role.SALESPERSON, Role.MARKETING} and selected_id != actor.user_id:
        raise ForbiddenError("当前角色仅可为本人新建客户")
    owner = session.get(User, selected_id)
    if owner is None or not owner.is_active:
        raise ValidationError("负责人不存在或已停用")
    if owner.user_id != actor.user_id and owner.role not in {Role.SALESPERSON, Role.DEPARTMENT_MANAGER}:
        raise ValidationError("负责人必须为业务员或部门负责人")
    if actor.role == Role.DEPARTMENT_MANAGER and owner.department_id not in department_scope(session, actor.department_id):
        raise ForbiddenError("仅可选择本部门或子部门负责人")
    return owner


def _support_fields(session: Session, values: dict) -> dict:
    if not values["need_support"]:
        return {"need_support": False, "support_detail": None, "support_assignee_id": None}
    detail = (values.get("support_detail") or "").strip()
    assignee_id = values.get("support_assignee_id")
    if not detail or not assignee_id:
        raise ValidationError("需要支持时必须填写支持说明并选择售前支持人员")
    assignee = session.get(User, assignee_id)
    if assignee is None or not assignee.is_active or assignee.role != Role.PRESALES_SUPPORT:
        raise ValidationError("支持人员必须为启用的售前支持账号")
    return {"need_support": True, "support_detail": detail, "support_assignee_id": assignee_id}


def create_customer(session: Session, actor: User, payload: CustomerCreate, *, source: str = "web") -> dict:
    validate_source(source)
    owner = _owner_for_create(session, actor, payload.owner_id)
    if actor.role == Role.MARKETING and "estimated_amount" in payload.model_fields_set:
        raise ForbiddenError("市场角色不能填写预计成交金额")
    values = payload.model_dump(exclude={"owner_id"})
    values.update(_support_fields(session, values))
    customer = Customer(
        **values, owner_id=owner.user_id, created_by_id=actor.user_id,
        department_id=owner.department_id,
    )
    try:
        session.add(customer)
        session.flush()
        record_audit(session, actor, source=source, action="create_customer", customer=customer,
                     summary="新建客户档案")
        session.commit()
        session.refresh(customer)
    except Exception:
        session.rollback()
        raise
    return get_customer_detail(session, actor, customer.customer_id)


def update_customer(
    session: Session, actor: User, customer_id: str, payload: CustomerUpdate, *, source: str = "web"
) -> dict:
    validate_source(source)
    customer = require_customer(session, actor, customer_id)
    if not can_edit_customer(actor, customer):
        raise ForbiddenError("当前客户为只读，不能编辑主档")
    changes = payload.model_dump(exclude_unset=True)
    if actor.role == Role.MARKETING and "estimated_amount" in changes:
        raise ForbiddenError("市场角色不能修改预计成交金额")
    if set(changes) & {"need_support", "support_detail", "support_assignee_id"}:
        merged = {
            key: changes.get(key, getattr(customer, key))
            for key in ("need_support", "support_detail", "support_assignee_id")
        }
        changes.update(_support_fields(session, merged))
    try:
        differences = field_changes({name: getattr(customer, name) for name in changes}, changes)
        for name, value in changes.items():
            setattr(customer, name, value)
        record_audit(session, actor, source=source, action="update_customer", customer=customer,
                     summary=("编辑客户档案（更新字段：" + "、".join(sorted(changes)) + "）")
                     if differences else "编辑客户档案（未变更字段）", changes=differences)
        session.commit()
        session.refresh(customer)
    except Exception:
        session.rollback()
        raise
    return get_customer_detail(session, actor, customer.customer_id)
