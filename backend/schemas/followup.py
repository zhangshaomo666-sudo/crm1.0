from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.models import FollowupMethod, FollowupResult


class FollowupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    followup_date: datetime | None = None
    followup_at: datetime | None = None
    followup_method: FollowupMethod
    content: str = Field(min_length=1, max_length=10000)
    result: FollowupResult
    next_plan: str | None = Field(default=None, max_length=500)
    next_followup_at: date | None = None
    stage_after: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def one_timestamp(self):
        if {"followup_date", "followup_at"} <= self.model_fields_set:
            raise ValueError("followup_at 与旧字段 followup_date 只能使用一个")
        return self
