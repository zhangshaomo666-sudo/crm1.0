"""Append-only follow-up history and atomic master-record synchronization."""

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from backend.core.clock import normalize_utc, utc_now
from backend.core.errors import ForbiddenError, ValidationError
from backend.core.rbac import (
    require_customer,
    require_followup_permission,
    serialize_followup,
)
from backend.models import Customer, FollowupLog, Role, User
from backend.schemas import FollowupCreate
from backend.services.audit import field_changes, record_audit, validate_source


def add_followup(
    session: Session,
    actor: User,
    customer_id: str,
    payload: FollowupCreate,
    *,
    source: str = "web",
) -> dict:
    validate_source(source)
    if source == "ai_skill" and actor.role == Role.PRESALES_SUPPORT:
        raise ForbiddenError("售前支持不能通过 AI 写入跟进，请在 Web 端提交技术反馈")
    customer = require_customer(session, actor, customer_id)
    require_followup_permission(actor, customer)
    if source == "ai_skill":
        allowed = {"followup_method", "content", "result", "stage_after", "next_followup_at"}
        if payload.model_fields_set - allowed:
            raise ValidationError("AI 跟进仅允许内容、方式、结果、阶段及下次跟进日期")
    annotation_only = actor.role in {Role.DECISION_MAKER, Role.PRESALES_SUPPORT}
    if annotation_only and payload.stage_after is not None:
        raise ForbiddenError("当前角色只能补充批示或技术反馈，不能修改客户阶段")
    now = utc_now()
    occurred_at = normalize_utc(payload.followup_date) if payload.followup_date else now
    if occurred_at > now:
        raise ValidationError("跟进时间不能晚于当前时间")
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
        session.add(log)
        before = {"stage": customer.stage, "next_followup_at": customer.next_followup_at}
        # Backfilled history must not rewind current plans or stage. Technical
        # feedback and leadership annotations retain the owner's business plan.
        # The timestamp guard is in SQL so simultaneous writers cannot move it
        # backwards after reading the same earlier version of the customer.
        changes = {"last_followup_at": occurred_at}
        if not annotation_only:
            if payload.stage_after is not None:
                changes["stage"] = payload.stage_after
            if "next_followup_at" in payload.model_fields_set:
                changes["next_followup_at"] = payload.next_followup_at
        updated = session.execute(
            update(Customer).where(
                Customer.customer_id == customer_id,
                or_(Customer.last_followup_at.is_(None), Customer.last_followup_at <= occurred_at),
            ).values(**changes)
        )
        differences = field_changes(before, {name: value for name, value in changes.items() if name in before}) if updated.rowcount else []
        record_audit(session, actor, source=source, action="add_followup", customer=customer,
                     summary="新增跟进记录" + ("，更新阶段" if payload.stage_after is not None else "")
                     + ("，更新下次跟进日期" if "next_followup_at" in payload.model_fields_set else ""), changes=differences)
        session.commit()
        session.refresh(log)
    except Exception:
        session.rollback()
        raise
    return serialize_followup(log)
