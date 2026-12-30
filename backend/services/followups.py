"""Append-only follow-up history and atomic master-record synchronization."""

from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.errors import ForbiddenError, ValidationError
from backend.core.product_config import get_product
from backend.core.rbac import (
    require_customer,
    require_followup_permission,
    require_visible_after_write,
    can_edit_customer,
)
from backend.models import FollowupLog, User
from backend.schemas import FollowupCreate
from backend.services.audit import field_changes, record_audit, validate_source
from backend.services.customer_state import actual_followup_time, customer_state, reserve_customer_write
from backend.services.serialization import serialize_followup


def add_followup(
    session: Session,
    actor: User,
    customer_id: str,
    payload: FollowupCreate,
    *,
    source: str = "web",
) -> dict:
    validate_source(source)
    if source == "ai_skill":
        allowed = {"followup_method", "content", "result", "stage_after", "next_followup_at", "followup_at"}
        if payload.model_fields_set - allowed:
            raise ValidationError("AI 跟进仅允许内容、方式、结果、阶段、本次跟进时间及下次跟进日期")
    occurred_at = actual_followup_time(payload.followup_at or payload.followup_date, utc_now())
    log = FollowupLog(
        customer_id=customer_id,
        operator_id=actor.user_id,
        followup_date=occurred_at,
        followup_method=payload.followup_method,
        content=payload.content,
        result=payload.result,
        next_plan=payload.next_plan,
        next_followup_at=payload.next_followup_at,
        stage_after=payload.stage_after,
    )
    try:
        reserve_customer_write(session, actor)
        customer = require_customer(session, actor, customer_id)
        require_followup_permission(actor, customer)
        product = get_product(session)
        annotation_only = not can_edit_customer(actor, customer)
        if payload.stage_after is not None:
            if annotation_only:
                raise ForbiddenError("当前角色不能修改客户销售阶段")
            stage = product.stage(payload.stage_after)
            if stage is None:
                raise ValidationError("销售阶段未配置")
            log.stage_after = stage.name
        session.add(log)
        changes = {}
        if customer.last_followup_at is None or occurred_at >= customer.last_followup_at:
            changes["last_followup_at"] = occurred_at
            if payload.stage_after is not None:
                changes["stage"] = log.stage_after
            if not annotation_only and "next_followup_at" in payload.model_fields_set:
                changes["next_followup_at"] = payload.next_followup_at
            if "stage" in changes:
                customer_state(product, changes, customer)
        differences = field_changes({name: getattr(customer, name) for name in changes}, changes)
        for name, value in changes.items():
            setattr(customer, name, value)
        if "stage" in changes:
            require_visible_after_write(session, actor, customer)
        record_audit(session, actor, source=source, action="add_followup", customer=customer,
                     summary="新增跟进记录", changes=differences)
        session.commit()
        session.refresh(log)
    except Exception:
        session.rollback()
        raise
    return serialize_followup(log)
