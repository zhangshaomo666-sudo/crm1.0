from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.core.clock import normalize_utc
from backend.models import CustomerStage, CustomerType, Priority, SourceChannel


class CustomerFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    keyword: str | None = Field(default=None, max_length=200)
    customer_type: CustomerType | None = None
    stage: CustomerStage | None = None
    priority: Priority | None = None
    owner_id: str | None = Field(default=None, max_length=36)
    owner_name: str | None = Field(default=None, min_length=1, max_length=100)
    department_id: str | None = Field(default=None, max_length=36)
    source_channel: SourceChannel | None = None
    need_support: bool | None = None
    last_followup_from: datetime | None = None
    last_followup_to: datetime | None = None
    overdue: bool | None = None
    due_today: bool | None = None
    next_followup_on_or_before: date | None = None

    @model_validator(mode="after")
    def valid_date_range(self):
        if self.last_followup_from is not None and self.last_followup_to is not None:
            if normalize_utc(self.last_followup_from) > normalize_utc(self.last_followup_to):
                raise ValueError("最近跟进时间起点不能晚于终点")
        return self


class CustomerListQuery(CustomerFilters):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=200)
