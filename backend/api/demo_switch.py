"""PIN-authenticated operator endpoints, separate from business identity."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from backend.api.dependencies import DbSession
from backend.services.demo_switch import issue_switch_token, require_switch_pin, revoke_switch_token


router = APIRouter(prefix="/api/demo/switch-tokens", tags=["演示身份令牌"])


class IssueSwitchToken(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_user_id: str = Field(min_length=1, max_length=36)
    reason: str = Field(min_length=1, max_length=500)
    ttl_minutes: int | None = Field(default=None, ge=1, le=60)


class RevokeSwitchToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token_id: UUID | None = None
    token: SecretStr | None = None

    @model_validator(mode="after")
    def exactly_one_selector(self):
        if (self.token_id is None) == (self.token is None):
            raise ValueError("须指定 token_id 或 token 其中之一")
        return self


def check_operator(request: Request) -> None:
    pins = request.headers.getlist("X-Demo-Switch-Pin")
    require_switch_pin(request.app.state.settings, pins[0] if len(pins) == 1 else None)


@router.post("", status_code=201, dependencies=[Depends(check_operator)])
def issue(request: Request, response: Response, session: DbSession, payload: IssueSwitchToken):
    response.headers["Cache-Control"] = "no-store"
    return issue_switch_token(session, request.app.state.settings, payload.target_user_id, payload.reason, payload.ttl_minutes)


@router.post("/revoke", dependencies=[Depends(check_operator)])
def revoke(response: Response, session: DbSession, payload: RevokeSwitchToken):
    response.headers["Cache-Control"] = "no-store"
    return revoke_switch_token(session, token_id=str(payload.token_id) if payload.token_id else None,
                               token=payload.token.get_secret_value() if payload.token is not None else None)
