"""Customer creation and patch operations use the same row-level RBAC as reads."""

from decimal import Decimal

from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.errors import DuplicateCustomerError, ForbiddenError, ValidationError
from backend.core.rbac import (
    can_create_customer, can_edit_customer, can_edit_delivery, require_customer,
)
from backend.models import Customer, Role, User
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate
from backend.services.customers import get_customer_detail
from backend.services.audit import field_changes, record_audit, validate_source
from backend.services.customer_admin import check_duplicates
from backend.services.customer_state import actual_followup_time, customer_state, record_payment_delta, reserve_customer_write


def _owner_for_create(session: Session, actor: User, owner_id: str | None, source: str) -> User:
    if not can_create_customer(actor):
        raise ForbiddenError("当前角色不能新建客户")
    selected_id = owner_id or actor.user_id
    if (source == "ai_skill" or actor.role == Role.AI_EXPERT) and selected_id != actor.user_id:
        raise ForbiddenError("当前角色仅可为本人新建客户")
    owner = session.get(User, selected_id)
    if owner is None or not owner.is_active:
        raise ValidationError("负责人不存在或已停用")
    if owner.role not in {Role.COMPANY_LEADER, Role.AI_EXPERT}:
        raise ValidationError("负责人必须为总负责人或 AI 专家")
    return owner


def _support_fields(session: Session, values: dict) -> dict:
    if not values["need_support"]:
        return {"need_support": False, "support_detail": None, "support_assignee_id": None}
    detail = (values.get("support_detail") or "").strip()
    assignee_id = values.get("support_assignee_id")
    if not detail or not assignee_id:
        raise ValidationError("需要支持时必须填写支持说明并选择售前支持人员")
    assignee = session.get(User, assignee_id)
    if assignee is None or not assignee.is_active or assignee.role != Role.AI_GENERALIST:
        raise ValidationError("支持人员必须为启用的 AI 综合专家")
    return {"need_support": True, "support_detail": detail, "support_assignee_id": assignee_id}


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
        reserve_customer_write(session, actor)
        owner = _owner_for_create(session, actor, payload.owner_id, source)
        if source == "ai_skill":
            if not confirmed:
                raise ValidationError("AI 新建客户必须显式确认")
            _reject_duplicate(session, actor, name=payload.customer_name, phone=payload.contact_info)
        values = payload.model_dump(exclude={"owner_id"})
        created_at = utc_now()
        values["created_at"] = created_at
        values["last_followup_at"] = actual_followup_time(payload.last_followup_at, created_at)
        values.update(_support_fields(session, values))
        customer_state(values)
        customer = Customer(
            **values, owner_id=owner.user_id, created_by_id=actor.user_id,
            department_id=owner.department_id,
        )
        session.add(customer)
        session.flush()
        record_payment_delta(session, customer, Decimal("0.00"))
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
        reserve_customer_write(session, actor)
        customer = require_customer(session, actor, customer_id)
        delivery_only = set(changes) == {"delivery_status"} and changes["delivery_status"] is not None
        if not can_edit_customer(actor, customer) and not (delivery_only and can_edit_delivery(actor, customer)):
            raise ForbiddenError("当前客户为只读，不能编辑主档")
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
        customer_state(changes, customer)
        previous_amount = customer.received_amount
        differences = field_changes({name: getattr(customer, name) for name in changes}, changes)
        for name, value in changes.items():
            setattr(customer, name, value)
        record_payment_delta(session, customer, previous_amount)
        record_audit(session, actor, source=source, action="update_customer", customer=customer,
                     summary=("编辑客户档案（更新字段：" + "、".join(sorted(changes)) + "）")
                     if differences else "编辑客户档案（未变更字段）", changes=differences)
        session.commit()
        session.refresh(customer)
    except Exception:
        session.rollback()
        raise
    return _write_result(session, actor, customer, source, "update_customer", payload.model_fields_set)
