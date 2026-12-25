"""Customer creation and patch operations use the same row-level RBAC as reads."""

from sqlalchemy.orm import Session

from backend.core.errors import DuplicateCustomerError, ForbiddenError, ValidationError
from backend.core.rbac import (
    can_create_customer, can_edit_customer, department_scope, require_customer,
)
from backend.models import Customer, Role, User
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate
from backend.services.customers import get_customer_detail
from backend.services.audit import field_changes, record_audit, validate_source
from backend.services.customer_admin import check_duplicates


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


def _lock_ai_write(session: Session, actor: User) -> None:
    # SQLite must reserve the writer lock before reading names or old values.
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    session.refresh(actor)
    if not actor.is_active:
        raise ForbiddenError("当前账号已停用")


def _reject_duplicate(session: Session, actor: User, **criteria) -> None:
    matches = check_duplicates(session, actor, **criteria)
    if matches["items"] or matches["has_hidden_match"]:
        raise DuplicateCustomerError("检测到重复客户名称或联系方式，请核对现有档案")


def _write_result(session: Session, actor: User, customer: Customer, source: str, action: str, fields) -> dict:
    result = get_customer_detail(session, actor, customer.customer_id)
    if source == "ai_skill":
        result["write_confirmation"] = {
            "action": action, "customer_id": customer.customer_id,
            "actor_id": actor.user_id, "fields": sorted(fields),
        }
    return result


def create_customer(
    session: Session, actor: User, payload: CustomerCreate, *, source: str = "web", confirmed: bool = False
) -> dict:
    validate_source(source)
    try:
        if source == "ai_skill":
            _lock_ai_write(session, actor)
            if actor.role == Role.MARKETING:
                raise ForbiddenError("市场角色只能在 Web 端为本人新建线索")
        owner = _owner_for_create(session, actor, payload.owner_id)
        if source == "ai_skill":
            if not confirmed:
                raise ValidationError("AI 新建客户必须显式确认")
            _reject_duplicate(session, actor, name=payload.customer_name, phone=payload.contact_info)
        if actor.role == Role.MARKETING and "estimated_amount" in payload.model_fields_set:
            raise ForbiddenError("市场角色不能填写预计成交金额")
        values = payload.model_dump(exclude={"owner_id"})
        values.update(_support_fields(session, values))
        customer = Customer(
            **values, owner_id=owner.user_id, created_by_id=actor.user_id,
            department_id=owner.department_id,
        )
        session.add(customer)
        session.flush()
        differences = field_changes({}, {**values, "owner_id": owner.user_id}) if source == "ai_skill" else None
        record_audit(session, actor, source=source, action="create_customer", customer=customer,
                     summary="新建客户档案", changes=differences)
        session.commit()
        session.refresh(customer)
    except Exception:
        session.rollback()
        raise
    return _write_result(session, actor, customer, source, "create_customer", payload.model_fields_set)


def update_customer(
    session: Session, actor: User, customer_id: str, payload: CustomerUpdate, *, source: str = "web"
) -> dict:
    validate_source(source)
    changes = payload.model_dump(exclude_unset=True)
    try:
        if source == "ai_skill":
            _lock_ai_write(session, actor)
            if not can_create_customer(actor):
                raise ForbiddenError("当前角色不能编辑客户主档")
        customer = require_customer(session, actor, customer_id)
        if not can_edit_customer(actor, customer):
            raise ForbiddenError("当前客户为只读，不能编辑主档")
        if actor.role == Role.MARKETING and "estimated_amount" in changes:
            raise ForbiddenError("市场角色不能修改预计成交金额")
        if source == "ai_skill":
            if not changes:
                raise ValidationError("请提供至少一个可编辑字段")
            duplicate_fields = {
                key: changes[field] for key, field in (("name", "customer_name"), ("phone", "contact_info"))
                if field in changes and changes[field] != getattr(customer, field)
            }
            if duplicate_fields:
                _reject_duplicate(session, actor, exclude_id=customer_id, **duplicate_fields)
        if set(changes) & {"need_support", "support_detail", "support_assignee_id"}:
            merged = {
                key: changes.get(key, getattr(customer, key))
                for key in ("need_support", "support_detail", "support_assignee_id")
            }
            changes.update(_support_fields(session, merged))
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
    return _write_result(session, actor, customer, source, "update_customer", payload.model_fields_set)
