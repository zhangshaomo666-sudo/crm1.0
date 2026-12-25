"""Issue and revoke CRM switch tokens in the same transaction as their audits."""

from datetime import UTC, timedelta
from hmac import compare_digest
from secrets import token_urlsafe

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.config import Settings
from backend.core.errors import ForbiddenError, NotFoundError, ValidationError
from backend.core.identity import SWITCH_TOKEN_PATTERN, switch_token_digest
from backend.models import AuditLog, DemoSwitchToken, User


ISSUER = "demo-switch-pin"


def require_switch_pin(settings: Settings, pin: str | None) -> None:
    configured = settings.demo_switch_pin.get_secret_value()
    if (not settings.demo_auth_enabled or not configured.strip() or not pin
            or not compare_digest(configured.encode("utf-8"), pin.encode("utf-8"))):
        raise ForbiddenError("短时令牌管理未启用或凭据无效")


def record_switch_audit(session: Session, record: DemoSwitchToken, action: str) -> None:
    # The shared PIN has no personal user ID. The target anchors the legacy
    # actor foreign key; the snapshot explicitly attributes the event to PIN auth.
    session.add(AuditLog(
        actor_id=record.target_user_id, actor_name="演示令牌管理员（共享 PIN）",
        source="web", action=action, target_type="demo_switch_token",
        target_id=record.id, target_name=record.id, switch_token_id=record.id,
        summary="签发短时身份令牌" if action == "issue_switch_token" else "吊销短时身份令牌",
    ))


def issue_switch_token(session: Session, settings: Settings, target_user_id: str,
                       reason: str, ttl_minutes: int | None) -> dict:
    if SWITCH_TOKEN_PATTERN.search(reason):
        raise ValidationError("签发说明不能包含令牌")
    target = session.get(User, target_user_id)
    if target is None or not target.is_active:
        raise ForbiddenError("目标账号不存在或已停用")
    ttl = settings.demo_switch_ttl_minutes if ttl_minutes is None else ttl_minutes
    if not 1 <= ttl <= 60:
        raise ValidationError("令牌有效期须为 1 至 60 分钟")
    token = "tok_" + token_urlsafe(32)
    now = utc_now()
    record = DemoSwitchToken(
        token_hash=switch_token_digest(token), target_user_id=target.user_id, issued_by=ISSUER,
        reason=reason, created_at=now, expires_at=now + timedelta(minutes=ttl),
    )
    try:
        session.add(record)
        session.flush()
        record_switch_audit(session, record, "issue_switch_token")
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"token": token, "token_id": record.id, "target_user_id": record.target_user_id,
            "expires_at": record.expires_at.replace(tzinfo=UTC)}


def revoke_switch_token(session: Session, *, token_id: str | None, token: str | None) -> dict:
    if token_id is None:
        if not token or not SWITCH_TOKEN_PATTERN.fullmatch(token):
            raise NotFoundError("未找到短时令牌")
        match = DemoSwitchToken.token_hash == switch_token_digest(token)
    else:
        match = DemoSwitchToken.id == token_id
    record = session.scalar(select(DemoSwitchToken).where(match))
    if record is None:
        raise NotFoundError("未找到短时令牌")
    try:
        changed = session.execute(
            update(DemoSwitchToken).where(DemoSwitchToken.id == record.id, DemoSwitchToken.revoked_at.is_(None))
            .values(revoked_at=utc_now())
        ).rowcount
        if changed:
            record_switch_audit(session, record, "revoke_switch_token")
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(record)
    return {"token_id": record.id, "revoked_at": record.revoked_at.replace(tzinfo=UTC)}
