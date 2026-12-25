from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from backend.core.errors import AuthenticationError, InactiveUserError
from backend.core.identity import require_ai_user, require_demo_user
from backend.models import User


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


DbSession = Annotated[Session, Depends(get_session)]
ClientSource = Annotated[Literal["web", "ai_skill"], Header(alias="X-Client-Source")]
DemoUserId = Annotated[str | None, Header(alias="X-User-Id")]


def resolve_user(request: Request, session: Session, source: str, user_id: str | None, *, forbid_inactive=False) -> User:
    settings = request.app.state.settings
    try:
        if source == "ai_skill":
            tokens = request.headers.getlist("X-Demo-Switch-Token")
            return require_ai_user(session, settings, user_id, tokens[0] if len(tokens) == 1 else None)
        return require_demo_user(session, settings, user_id)
    except AuthenticationError as exc:
        status = 403 if forbid_inactive and source == "ai_skill" and isinstance(exc, InactiveUserError) else 401
        raise HTTPException(status_code=status, detail=str(exc)) from exc


def get_current_user(request: Request, session: DbSession, source: ClientSource = "web",
                     user_id: DemoUserId = None) -> User:
    return resolve_user(request, session, source, user_id)


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_customer_writer(request: Request, session: DbSession, source: ClientSource = "web",
                        user_id: DemoUserId = None) -> User:
    return resolve_user(request, session, source, user_id, forbid_inactive=True)


CustomerWriter = Annotated[User, Depends(get_customer_writer)]
