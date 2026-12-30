"""Shared AI query use-cases; no transport or identity-selection logic."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from backend.core.clock import business_range_utc, business_today, utc_now
from backend.core.errors import ValidationError
from backend.models import User
from backend.schemas import CustomerFilters
from backend.services.customers import list_customers
from backend.services.dashboard import get_dashboard_summary

if TYPE_CHECKING:
    from backend.schemas.ai_tools import DateRange


def list_recent_customers(
    session: Session,
    actor: User,
    days: int = 7,
    customer_type: str | None = None,
    priority: str | None = None,
    limit: int = 15,
    offset: int = 0,
) -> dict:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
        raise ValidationError("days 必须在 1 到 3650 之间")
    now = utc_now()
    filters = CustomerFilters(
        customer_type=customer_type,
        priority=priority,
        last_followup_from=now - timedelta(days=days),
        last_followup_to=now,
    )
    result = list_customers(session, actor, filters, offset, limit)
    result["period"] = {"start": filters.last_followup_from, "end": now}
    return result


def search_customers(
    session: Session,
    actor: User,
    keyword: str | None = None,
    stage: str | None = None,
    owner_name: str | None = None,
    need_support: bool | None = None,
    limit: int = 15,
    offset: int = 0,
) -> dict:
    return list_customers(
        session, actor,
        CustomerFilters(
            keyword=keyword, stage=stage, owner_name=owner_name, need_support=need_support,
        ),
        offset, limit,
    )


def get_overdue_followups(
    session: Session,
    actor: User,
    days_overdue: int = 1,
    limit: int = 15,
    offset: int = 0,
) -> dict:
    if isinstance(days_overdue, bool) or not isinstance(days_overdue, int) or not 1 <= days_overdue <= 3650:
        raise ValidationError("days_overdue 必须在 1 到 3650 之间")
    return list_customers(
        session, actor,
        CustomerFilters(
            overdue=True,
            next_followup_on_or_before=business_today() - timedelta(days=days_overdue),
        ),
        offset, limit,
    )


def get_pipeline_summary(
    session: Session,
    actor: User,
    dimension: str = "stage",
    date_range: DateRange | None = None,
) -> dict:
    if dimension not in {"owner", "stage", "type"}:
        raise ValidationError("dimension 仅支持 owner、stage 或 type")
    filters = None
    if date_range is not None:
        if date_range.start > date_range.end:
            raise ValidationError("date_range.start 不能晚于 end")
        start_utc, end_utc = business_range_utc(date_range.start, date_range.end)
        filters = CustomerFilters(
            last_followup_from=start_utc,
            last_followup_to=end_utc,
        )
    summary = get_dashboard_summary(session, actor, filters)
    result = {
        "dimension": dimension,
        "items": summary[f"by_{dimension}"],
        "total_customers": summary["total_customers"],
        "date_range": (
            {"start": date_range.start, "end": date_range.end}
            if date_range is not None else None
        ),
        "date_basis": "last_followup_at",
    }
    for field in ("estimated_amount_total", "closed_amount_total", "received_amount_total", "pending_amount_total",
                  "collection_rate", "won_count", "lost_count"):
        if field in summary:
            result[field] = summary[field]
    return result
