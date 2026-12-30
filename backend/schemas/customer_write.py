"""Customer mutation inputs; ownership and audit fields are server-controlled."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.core.clock import utc_today


class CustomerBusinessFields(BaseModel):
    delivery_status: str | None = Field(default=None, max_length=100)
    high_priority_tags: list[str] = Field(default_factory=list, max_length=40)
    high_priority_note: str | None = Field(default=None, max_length=2000)
    contract_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    received_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    extra_fields: dict[str, str | bool | int | float | None] = Field(default_factory=dict, max_length=40)

    @field_validator("high_priority_note", mode="after")
    @classmethod
    def normalize_high_priority_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CustomerCreate(CustomerBusinessFields):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_name: str = Field(min_length=1, max_length=200)
    customer_type: str = Field(min_length=1, max_length=100)
    contact_name: str = Field(min_length=1, max_length=100)
    contact_info: str = Field(min_length=1, max_length=200)
    source_channel: str = Field(min_length=1, max_length=100)
    stage: str | None = Field(default=None, max_length=100)
    priority: str | None = Field(default=None, max_length=100)
    start_date: date = Field(default_factory=utc_today)
    last_followup_at: datetime | None = None
    owner_id: str | None = Field(default=None, min_length=1, max_length=36)
    estimated_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    need_support: bool = False
    support_detail: str | None = Field(default=None, max_length=10000)
    support_assignee_id: str | None = Field(default=None, max_length=36)
    next_followup_at: date | None = None
    remark: str | None = Field(default=None, max_length=10000)


class CustomerUpdate(CustomerBusinessFields):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_name: str | None = Field(default=None, min_length=1, max_length=200)
    customer_type: str | None = Field(default=None, max_length=100)
    contact_name: str | None = Field(default=None, min_length=1, max_length=100)
    contact_info: str | None = Field(default=None, min_length=1, max_length=200)
    source_channel: str | None = Field(default=None, max_length=100)
    stage: str | None = Field(default=None, max_length=100)
    priority: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    estimated_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    need_support: bool | None = None
    support_detail: str | None = Field(default=None, max_length=10000)
    support_assignee_id: str | None = Field(default=None, max_length=36)
    next_followup_at: date | None = None
    remark: str | None = Field(default=None, max_length=10000)

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        required_fields = {
            "customer_name", "customer_type", "contact_name", "contact_info",
            "source_channel", "stage", "priority", "start_date", "need_support",
        }
        for name in self.model_fields_set & required_fields:
            if getattr(self, name) is None:
                raise ValueError(f"{name} 不能为空")
        return self
