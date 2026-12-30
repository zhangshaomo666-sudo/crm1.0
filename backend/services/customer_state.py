"""Apply customer invariants consistently to create, edit, and follow-up."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from backend.core.clock import normalize_utc, utc_now
from backend.core.errors import ForbiddenError, ValidationError
from backend.core.product_config import resolve_name
from backend.models import Customer, CustomerPaymentLog, User


def reserve_customer_write(session: Session, actor: User) -> None:
    # Serialize reads of the previous payment balance and original signed_at.
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    session.refresh(actor)
    if not actor.is_active:
        raise ForbiddenError("当前账号已停用")


def actual_followup_time(value: datetime | None, now: datetime) -> datetime:
    try:
        timestamp = normalize_utc(value) if value is not None else now
    except OverflowError as exc:
        raise ValidationError("跟进时间超出有效日期范围") from exc
    if timestamp > now:
        raise ValidationError("跟进时间不能晚于当前时间")
    return timestamp


def _resolve_for_write(product, kind: str, value: str, label: str, existing_value: str | None = None) -> str:
    enabled = product.items(kind)
    matched = next((item for item in enabled if value in (item.code, item.name)), None)
    if matched is not None:
        return matched.name
    if existing_value is not None:
        historical = next(
            (item for item in product.all_items(kind) if value in (item.code, item.name) and item.name == existing_value),
            None,
        )
        if historical is not None:
            return historical.name
    raise ValidationError(f"未配置或未启用的{label}")


def customer_state(product, changes: dict, customer: Customer | None = None) -> dict:
    linkage = product.rules.high_priority_linkage
    priorities = product.items("priority")
    high = resolve_name(priorities, linkage.priority_code, "优先级")
    default_priority = next((item.name for item in priorities if item.code == "medium"), priorities[0].name)
    default_stage = next(stage for stage in product.stages if stage.is_default)
    for field, kind in (("priority", "priority"), ("customer_type", "customer_type"), ("source_channel", "source_channel")):
        if field in changes:
            existing_val = getattr(customer, field) if customer is not None else None
            changes[field] = _resolve_for_write(
                product, kind, changes[field] or default_priority, field, existing_value=existing_val,
            )
    if "high_priority_note" in changes and changes["high_priority_note"] is not None:
        cleaned_note = str(changes["high_priority_note"]).strip()
        changes["high_priority_note"] = cleaned_note or None
    priority = changes.get("priority", customer.priority if customer else default_priority)
    stage = product.stage(changes.get("stage") or (customer.stage if customer else default_stage.name))
    if stage is None:
        raise ValidationError("销售阶段未配置")
    if "stage" in changes:
        changes["stage"] = stage.name
    if not product.features.enable_high_priority_tags:
        if changes.get("high_priority_tags") or changes.get("high_priority_note"):
            raise ValidationError("高优标签功能已关闭")
        if customer:
            changes.pop("high_priority_tags", None)
            changes.pop("high_priority_note", None)
    elif priority != high:
        downgraded = customer is not None and customer.priority == high and "priority" in changes
        if not downgraded and (changes.get("high_priority_tags") or changes.get("high_priority_note")):
            raise ValidationError("仅高优先级客户允许填写高优标签或备注")
        if customer is None or "priority" in changes:
            changes.update(high_priority_tags=[], high_priority_note=None)
    else:
        enabled_tags = product.items("high_priority_tag")
        all_tags = product.all_items("high_priority_tag")
        existing_tags = set(customer.high_priority_tags) if customer is not None else set()
        custom_tag = next((item.name for item in enabled_tags if item.code == linkage.custom_tag_code), None)
        if "high_priority_tags" in changes:
            resolved_tags = []
            for raw_tag in changes["high_priority_tags"]:
                matched = next((item for item in enabled_tags if raw_tag in (item.code, item.name)), None)
                if matched is None:
                    matched = next(
                        (item for item in all_tags if raw_tag in (item.code, item.name) and item.name in existing_tags),
                        None,
                    )
                if matched is None:
                    raise ValidationError("未配置或未启用的高优标签")
                resolved_tags.append(matched.name)
            changes["high_priority_tags"] = list(dict.fromkeys(resolved_tags))
        tags = changes.get("high_priority_tags", customer.high_priority_tags if customer else [])
        if not linkage.allow_custom_note and changes.get("high_priority_note"):
            raise ValidationError("当前模板未启用自定义备注")
        if custom_tag not in tags or not linkage.allow_custom_note:
            removed_custom = customer is not None and custom_tag in customer.high_priority_tags
            if changes.get("high_priority_note") and not removed_custom:
                raise ValidationError("请选择自定义标签后再填写内容")
            if "high_priority_tags" in changes:
                changes["high_priority_note"] = None

    statuses = product.sub_statuses(stage)
    if statuses:
        if changes.get("delivery_status"):
            changes["delivery_status"] = resolve_name(statuses, changes["delivery_status"], "子状态")
        elif customer is None or customer.stage != stage.name or "delivery_status" in changes:
            prior = customer.delivery_status if customer and customer.stage == stage.name else None
            changes["delivery_status"] = prior if prior in {item.name for item in statuses} else next(
                item.name for item in statuses if item.is_default)
    elif changes.get("delivery_status") is not None:
        raise ValidationError("当前阶段未启用子状态")
    elif product.features.enable_sub_statuses and (customer is None or "stage" in changes):
        changes["delivery_status"] = None
    else:
        changes.pop("delivery_status", None)

    if stage.auto_record_signed_at and (customer is None or customer.signed_at is None):
        changes["signed_at"] = utc_now()
    return changes


def record_payment_delta(session: Session, customer: Customer, previous: Decimal) -> None:
    delta = customer.received_amount - previous
    if delta:
        session.add(CustomerPaymentLog(customer_id=customer.customer_id, owner_id=customer.owner_id,
                                       delta_amount=delta, recorded_at=utc_now()))
