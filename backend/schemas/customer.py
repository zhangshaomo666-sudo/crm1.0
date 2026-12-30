from datetime import date, datetime
from typing import Annotated, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from backend.core.clock import normalize_utc


def split_values(value):
    if value is None:
        return None
    values = value if isinstance(value, (list, tuple)) else [value]
    return list(dict.fromkeys(part.strip() for item in values for part in str(
        item.value if hasattr(item, "value") else item).split(",")))


T = TypeVar("T")
MultiValue = Annotated[list[T] | None, BeforeValidator(split_values)]
ConfiguredValue = Annotated[str, Field(min_length=1, max_length=100)]


class CustomerFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    keyword: str | None = Field(default=None, max_length=200)
    customer_type: MultiValue[ConfiguredValue] = None
    stage: MultiValue[ConfiguredValue] = None
    priority: MultiValue[ConfiguredValue] = None
    owner_id: MultiValue[Annotated[str, Field(min_length=1, max_length=36)]] = None
    high_priority_tags: MultiValue[ConfiguredValue] = None
    board: ConfiguredValue | None = None
    delivery_status: MultiValue[ConfiguredValue] = None
    owner_name: str | None = Field(default=None, min_length=1, max_length=100)
    department_id: str | None = Field(default=None, max_length=36)
    source_channel: ConfiguredValue | None = None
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


class GrowthQuery(CustomerFilters):
    granularity: Literal["week", "month", "quarter", "year"] = "month"
    period: str | None = Field(default=None, max_length=8, description="ISO 周 YYYY-Www、月 YYYY-MM 或年 YYYY")
