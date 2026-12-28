"""Validated CRM tool inputs shared by CLI and MCP."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.models import CustomerStage, CustomerType, FollowupMethod, FollowupResult, Priority
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate


class DateRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self):
        if self.start > self.end:
            raise ValueError("date_range.start 不能晚于 end")
        return self


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    user_id: str | None = Field(default=None, max_length=36)


class PageInput(ToolInput):
    limit: int = Field(default=15, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class RecentInput(PageInput):
    days: int = Field(default=7, ge=1, le=3650)
    customer_type: CustomerType | None = None
    priority: Priority | None = None


class SearchInput(PageInput):
    keyword: str | None = Field(default=None, max_length=200)
    stage: CustomerStage | None = None
    owner_name: str | None = Field(default=None, max_length=100)
    need_support: bool | None = None


class DetailInput(ToolInput):
    customer_id: str | None = Field(default=None, min_length=1, max_length=36)
    customer_name: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def single_selector(self):
        if (self.customer_id is None) == (self.customer_name is None):
            raise ValueError("请且仅请提供 customer_id 或 customer_name")
        return self


class OverdueInput(PageInput):
    days_overdue: int = Field(default=1, ge=1, le=3650)


class PipelineInput(ToolInput):
    dimension: Literal["owner", "stage", "type"] = "stage"
    date_range: DateRange | None = None


class AddFollowupInput(DetailInput):
    """Only append fields are exposed; audit fields and deletion are absent."""

    content: str = Field(min_length=1, max_length=10000)
    followup_method: FollowupMethod
    result: FollowupResult
    stage_after: CustomerStage | None = None
    next_followup_at: date | None = None
    followup_at: datetime | None = None


class CreateCustomerInput(ToolInput):
    customer: CustomerCreate
    confirm: Literal[True]


class UpdateCustomerInput(ToolInput):
    customer_id: str = Field(min_length=1, max_length=36)
    changes: CustomerUpdate
