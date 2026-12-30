"""Customer creation and patch operations use the same row-level RBAC as reads."""

from decimal import Decimal

from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.errors import DuplicateCustomerError, ForbiddenError, ValidationError
from backend.core.product_config import get_product
from backend.core.rbac import (
    can_assign_customer, can_create_customer, can_edit_customer, can_edit_delivery, department_ids,
    field_mode, permitted, require_customer, require_visible_after_write, restrict_department, role_policy,
)
from backend.models import Customer, User
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate
from backend.services.customers import get_customer_detail
from backend.services.audit import field_changes, record_audit, validate_source
from backend.services.customer_admin import check_duplicates
from backend.services.customer_state import actual_followup_time, customer_state, record_payment_delta, reserve_customer_write
from backend.services.custom_fields import merge_extra_fields
from backend.services.serialization import FIELD_GROUPS


def _owner_for_create(session: Session, actor: User, owner_id: str | None, source: str) -> User:
    if not can_create_customer(actor):
        raise ForbiddenError("当前角色不能新建客户")
    selected_id = owner_id or actor.user_id
    if (source == "ai_skill" or not can_assign_customer(actor)) and selected_id != actor.user_id:
        raise ForbiddenError("当前角色仅可为本人新建客户")
    owner = session.get(User, selected_id)
    if owner is None or not owner.is_active:
        raise ValidationError("负责人不存在或已停用")
    if not can_create_customer(owner):
        raise ValidationError("该账号的角色不能作为负责人")
    if restrict_department(actor, role_policy(actor)) and owner.department_id not in department_ids(actor):
        raise ForbiddenError("不能为权限范围外的部门建档")
    return owner


def _support_fields(session: Session, values: dict) -> dict:
    if not values["need_support"]:
        return {"need_support": False, "support_detail": None, "support_assignee_id": None}
    detail = (values.get("support_detail") or "").strip()
    assignee_id = values.get("support_assignee_id")
    if not detail or not assignee_id:
        raise ValidationError("需要支持时必须填写支持说明并选择售前支持人员")
    assignee = session.get(User, assignee_id)
    if assignee is None or not permitted(assignee, "support_assignee"):
        raise ValidationError("该账号的角色不能承担支持事项")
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


def _check_group_writes(product, changes, mode, *, creating=False):
    for group, fields in FIELD_GROUPS.items():
        provided = set(fields) & changes.keys()
        if creating:
            provided = {field for field in provided if changes[field] not in (None, 0, "")}
        if provided and mode(group) != "plain":
            raise ForbiddenError("当前角色无权修改该字段组")
    if not product.features.enable_payment_tracking and "received_amount" in changes:
        if not creating or changes["received_amount"]:
            raise ForbiddenError("回款跟踪已关闭")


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
        product = get_product(session)
        owner_record = Customer(owner_id=owner.user_id)
        mode = lambda group: field_mode(actor, group, owner_record)
        _check_group_writes(product, values, mode, creating=True)
        values["extra_fields"] = merge_extra_fields(product, {}, values["extra_fields"], mode, creating=True)
        created_at = utc_now()
        values["created_at"] = created_at
        values["last_followup_at"] = actual_followup_time(payload.last_followup_at, created_at)
        values.update(_support_fields(session, values))
        customer_state(product, values)
        customer = Customer(
            **values, owner_id=owner.user_id, created_by_id=actor.user_id,
            department_id=owner.department_id,
        )
        session.add(customer)
        require_visible_after_write(session, actor, customer)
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
        product = get_product(session)
        delivery_only = set(changes) == {"delivery_status"} and changes["delivery_status"] is not None
        if not can_edit_customer(actor, customer) and not (delivery_only and can_edit_delivery(actor, customer)):
            raise ForbiddenError("当前客户为只读，不能编辑主档")
        mode = lambda group: field_mode(actor, group, customer)
        _check_group_writes(product, changes, mode)
        if "extra_fields" in changes:
            changes["extra_fields"] = merge_extra_fields(product, customer.extra_fields, changes["extra_fields"], mode)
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
        customer_state(product, changes, customer)
        previous_amount = customer.received_amount
        differences = field_changes({name: getattr(customer, name) for name in changes}, changes)
        for name, value in changes.items():
            setattr(customer, name, value)
        if "stage" in changes:
            require_visible_after_write(session, actor, customer)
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
