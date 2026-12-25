"""Atomic audit snapshots, field-level diffs, and shared authorized queries."""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
import json

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.core.clock import normalize_utc
from backend.core.errors import ForbiddenError, ValidationError
from backend.core.rbac import can_view_audit_logs
from backend.models import AuditLog, Customer, Role, User


FIELD_LABELS = {
    "customer_name": "客户名称", "customer_type": "客户类型", "contact_name": "联系人",
    "contact_info": "联系方式", "source_channel": "来源渠道", "stage": "阶段",
    "priority": "优先级", "start_date": "建档日期", "estimated_amount": "预计金额",
    "need_support": "需要支持", "support_detail": "支持事项", "support_assignee_id": "支持人员",
    "next_followup_at": "下次跟进日期", "remark": "备注", "owner_id": "负责人",
    "collaborator_ids": "协作人",
}


def json_value(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    return value


def field_changes(before: dict, after: dict) -> list[dict]:
    changes = []
    for field, value in after.items():
        if before.get(field) == value:
            continue
        old, new = json_value(before.get(field)), json_value(value)
        if old != new:
            changes.append({"field": field, "label": FIELD_LABELS.get(field, field), "old": old, "new": new})
    return changes


def validate_source(source: str) -> None:
    if source not in {"web", "ai_skill"}:
        raise ValidationError("source 仅支持 web 或 ai_skill")


def record_audit(
    session: Session, actor: User, *, source: str, action: str,
    customer: Customer, summary: str, changes: list[dict] | None = None,
) -> None:
    validate_source(source)
    session.add(AuditLog(
        actor_id=actor.user_id, actor_name=actor.name,
        source=source, action=action, target_type="customer",
        target_id=customer.customer_id, target_name=customer.customer_name,
        summary=summary, changes_json=json.dumps(changes or [], ensure_ascii=False, default=json_value),
        switch_token_id=session.info.get("switch_token_id") if source == "ai_skill" else None,
    ))


def audit_statement(session: Session, actor: User, *, source=None, action=None, keyword=None):
    if not can_view_audit_logs(actor):
        raise ForbiddenError("当前角色无审计日志查看权限")
    statement = select(AuditLog)
    if source is not None:
        validate_source(source)
        statement = statement.where(AuditLog.source == source)
    if action:
        statement = statement.where(AuditLog.action == action)
    if keyword and keyword.strip():
        word = keyword.strip()
        statement = statement.where(or_(
            AuditLog.actor_name.contains(word, autoescape=True),
            AuditLog.target_name.contains(word, autoescape=True),
            AuditLog.summary.contains(word, autoescape=True),
        ))
    return statement


def serialize_audit(record: AuditLog, actor: User) -> dict:
    fields = ("id", "created_at", "actor_id", "actor_name", "source", "action",
              "target_type", "target_id", "target_name", "summary")
    result = {name: getattr(record, name) for name in fields}
    if record.switch_token_id is not None:
        result["switch_token_id"] = record.switch_token_id
    if record.target_type == "demo_switch_token":
        result["authentication_method"] = "demo-switch-pin"
        result["target_user_id"] = record.actor_id
    try:
        changes = json.loads(record.changes_json or "[]")
        if not isinstance(changes, list):
            changes = []
    except (ValueError, TypeError):
        changes = []
    if actor.role == Role.SYSTEM_ADMIN:
        changes = [dict(change, old="权限受限", new="权限受限")
                   if change.get("field") in {"estimated_amount", "contact_info", "contact_name", "remark", "support_detail"}
                   else change for change in changes if isinstance(change, dict)]
    result["changes"] = changes
    result["changes_json"] = json.dumps(changes, ensure_ascii=False)
    return result


def list_audit_logs(
    session: Session, actor: User, *, offset: int = 0, limit: int = 20,
    source: str | None = None, action: str | None = None, keyword: str | None = None,
    created_from: datetime | None = None, created_to: datetime | None = None,
) -> dict:
    statement = audit_statement(session, actor, source=source, action=action, keyword=keyword)
    if offset < 0 or not 1 <= limit <= 200:
        raise ValidationError("offset 不能小于 0，limit 必须在 1 到 200 之间")
    try:
        start = normalize_utc(created_from) if created_from is not None else None
        end = normalize_utc(created_to) if created_to is not None else None
    except OverflowError as exc:
        raise ValidationError("审计时间超出 UTC 支持范围") from exc
    if start is not None and end is not None and start > end:
        raise ValidationError("审计开始时间不能晚于结束时间")
    if start is not None:
        statement = statement.where(AuditLog.created_at >= start)
    if end is not None:
        statement = statement.where(AuditLog.created_at <= end)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    records = session.scalars(statement.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [serialize_audit(record, actor) for record in records],
            "total": total, "offset": offset, "limit": limit}
