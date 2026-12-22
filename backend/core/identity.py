"""One demo identity check shared by HTTP, CLI, and MCP adapters."""

from sqlalchemy.orm import Session

from backend.core.config import Settings
from backend.core.errors import AuthenticationError
from backend.models import User


def require_demo_user(session: Session, settings: Settings, user_id: str | None) -> User:
    if not settings.demo_auth_enabled:
        raise AuthenticationError("演示身份认证未开启")
    if not user_id or not user_id.strip():
        raise AuthenticationError("请提供有效的演示用户 ID")
    user = session.get(User, user_id.strip())
    if user is None or not user.is_active:
        raise AuthenticationError("无效或已停用的演示身份")
    return user
