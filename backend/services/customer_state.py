"""Apply customer invariants consistently to create, edit, and follow-up."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from backend.core.clock import normalize_utc, utc_now
from backend.core.errors import ForbiddenError, ValidationError
from backend.models import Customer, CustomerPaymentLog, CustomerStage, DeliveryStatus, HighPriorityTag, Priority, User
from backend.models.enums import SIGNED_STAGES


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


def customer_state(changes: dict, customer: Customer | None = None) -> dict:
    priority = changes.get("priority", customer.priority if customer else Priority.MEDIUM)
    stage = changes.get("stage", customer.stage if customer else CustomerStage.INITIAL_CONTACT)
    if priority != Priority.HIGH:
        downgraded = customer is not None and customer.priority == Priority.HIGH and "priority" in changes
        if not downgraded and (changes.get("high_priority_tags") or changes.get("high_priority_note")):
            raise ValidationError("仅高优先级客户允许填写高优标签或备注")
        if customer is None or "priority" in changes:
            changes.update(high_priority_tags=[], high_priority_note=None)
    else:
        if "high_priority_tags" in changes:
            changes["high_priority_tags"] = list(dict.fromkeys(changes["high_priority_tags"]))
        tags = changes.get("high_priority_tags", customer.high_priority_tags if customer else [])
        if HighPriorityTag.CUSTOM not in tags:
            removed_custom = customer is not None and HighPriorityTag.CUSTOM in customer.high_priority_tags
            if changes.get("high_priority_note") and not removed_custom:
                raise ValidationError("请选择自定义标签后再填写内容")
            if "high_priority_tags" in changes:
                changes["high_priority_note"] = None

    if stage == CustomerStage.DELIVERY:
        if not changes.get("delivery_status") and (customer is None or customer.stage != stage):
            changes["delivery_status"] = DeliveryStatus.IN_PROGRESS
        elif "delivery_status" in changes and changes["delivery_status"] is None:
            changes["delivery_status"] = customer.delivery_status or DeliveryStatus.IN_PROGRESS
    elif changes.get("delivery_status") is not None and not (customer and customer.stage == CustomerStage.DELIVERY and "stage" in changes):
        raise ValidationError("交付状态仅适用于 FDE交付客户")
    elif customer is None or "stage" in changes:
        changes["delivery_status"] = None

    if stage in SIGNED_STAGES and (customer is None or customer.signed_at is None):
        changes["signed_at"] = utc_now()
    return changes


def record_payment_delta(session: Session, customer: Customer, previous: Decimal) -> None:
    delta = customer.received_amount - previous
    if delta:
        session.add(CustomerPaymentLog(customer_id=customer.customer_id, owner_id=customer.owner_id,
                                       delta_amount=delta, recorded_at=utc_now()))
