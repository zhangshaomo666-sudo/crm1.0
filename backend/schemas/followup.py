from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.models import CustomerStage, FollowupMethod, FollowupResult


class FollowupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    followup_date: datetime | None = None
    followup_method: FollowupMethod
    content: str = Field(min_length=1, max_length=10000)
    result: FollowupResult
    next_plan: str | None = Field(default=None, max_length=500)
    next_followup_at: date | None = None
    stage_after: CustomerStage | None = None
