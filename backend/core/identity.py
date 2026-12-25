"""One demo identity check shared by HTTP, CLI, and MCP adapters."""

import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.config import Settings
from backend.core.errors import AuthenticationError, ForbiddenError, InactiveUserError
from backend.models import DemoSwitchToken, User


SWITCH_TOKEN_PATTERN = re.compile(r"tok_[A-Za-z0-9_-]{43}")


def switch_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def require_demo_user(session: Session, settings: Settings, user_id: str | None) -> User:
    if not settings.demo_auth_enabled:
        raise AuthenticationError("演示身份认证未开启")
    if not user_id or not user_id.strip():
        raise AuthenticationError("请提供有效的演示用户 ID")
    user = session.get(User, user_id.strip())
    if user is None:
        raise AuthenticationError("无效或已停用的演示身份")
    if not user.is_active:
        raise InactiveUserError("无效或已停用的演示身份")
    return user


def require_ai_user(session: Session, settings: Settings, user_id: str | None, token: str | None) -> User:
    """Authorize non-default AI identities, then apply normal demo identity checks."""
    if not settings.demo_auth_enabled or not user_id or not user_id.strip():
        return require_demo_user(session, settings, user_id)
    selected = user_id.strip()
    session.info.pop("switch_token_id", None)
    if selected == settings.ai_default_user_id or (not settings.ai_role_switch_strict and not token):
        return require_demo_user(session, settings, selected)
    if user_id != selected or not token or not SWITCH_TOKEN_PATTERN.fullmatch(token):
        raise ForbiddenError("非默认 AI 身份需要有效的短时切换令牌")
    record = session.scalar(select(DemoSwitchToken).where(
        DemoSwitchToken.token_hash == switch_token_digest(token),
        DemoSwitchToken.target_user_id == selected,
        DemoSwitchToken.revoked_at.is_(None),
        DemoSwitchToken.expires_at > utc_now(),
    ))
    user = session.get(User, selected) if record is not None else None
    if user is None or not user.is_active:
        raise ForbiddenError("短时切换令牌无效、已过期、已吊销或与目标账号不匹配")
    session.info["switch_token_id"] = record.id
    return user
