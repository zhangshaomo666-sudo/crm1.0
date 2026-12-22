from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from backend.core.errors import AuthenticationError
from backend.core.identity import require_demo_user
from backend.models import User


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


DbSession = Annotated[Session, Depends(get_session)]


def get_current_user(
    request: Request,
    session: DbSession,
    user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> User:
    try:
        # HTTP still requires its header explicitly; only the local AI adapters
        # support the configured default identity.
        return require_demo_user(session, request.app.state.settings, user_id)
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


CurrentUser = Annotated[User, Depends(get_current_user)]
ClientSource = Annotated[Literal["web", "ai_skill"], Header(alias="X-Client-Source")]
