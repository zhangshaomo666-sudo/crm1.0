"""SQL aggregates over exactly the same customer scope as list/detail queries."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.rbac import can_view_amount
from backend.models import Customer, Department, FollowupLog, Priority, Role, User
from backend.schemas import CustomerFilters
from backend.models.enums import TERMINAL_STAGES
from backend.services.customers import filtered_customers_statement, overdue_condition


def get_dashboard_summary(
    session: Session, actor: User, filters: CustomerFilters | None = None
) -> dict:
    # Authorization is deliberately applied before any count or group query.
    visible_ids = filtered_customers_statement(session, actor, filters).with_only_columns(
        Customer.customer_id
    ).subquery()
    in_scope = Customer.customer_id.in_(select(visible_ids.c.customer_id))
    now = utc_now()
    month_start = datetime(now.year, now.month, 1)
    monthly = (FollowupLog.followup_date >= month_start) & (FollowupLog.followup_date <= now)
    log_counts = (
        select(
            FollowupLog.customer_id,
            func.count(FollowupLog.log_id).label("followup_count"),
            func.sum(case((monthly, 1), else_=0)).label("monthly_followup_count"),
        )
        .group_by(FollowupLog.customer_id)
        .subquery()
    )
    expose_amount = can_view_amount(actor)
    amount = Customer.estimated_amount
    # Collaboration grants visibility, but the PRD limits a salesperson's
    # monetary fields to customers they own. Keep those rows out of totals too.
    if actor.role == Role.SALESPERSON:
        amount = case((Customer.owner_id == actor.user_id, amount), else_=None)

    def amount_columns():
        return [func.coalesce(func.sum(amount), Decimal("0.00")).label("estimated_amount_total")] if expose_amount else []

    aggregates = [
        func.count(Customer.customer_id).label("total_customers"),
        func.sum(case((Customer.last_followup_at.is_not(None), 1), else_=0)).label("total_followed_customers"),
        func.coalesce(func.sum(log_counts.c.monthly_followup_count), 0).label("monthly_followup_count"),
        func.sum(case(((Customer.priority == Priority.HIGH) & Customer.stage.not_in(TERMINAL_STAGES), 1), else_=0)).label("high_priority_count"),
        func.sum(case((Customer.need_support.is_(True), 1), else_=0)).label("need_support_count"),
        func.sum(case((overdue_condition(), 1), else_=0)).label("overdue_count"),
        *amount_columns(),
    ]
    row = session.execute(
        select(*aggregates).select_from(Customer)
        .outerjoin(log_counts, log_counts.c.customer_id == Customer.customer_id)
        .where(in_scope)
    ).mappings().one()
    result = dict(row)
    for key, value in result.items():
        if value is None:
            result[key] = Decimal("0.00") if key == "estimated_amount_total" else 0

    def grouped(dimension, label: str, name=None, name_label: str | None = None, table=None, join=None):
        columns = [
            dimension.label(label),
            func.count(Customer.customer_id).label("customer_count"),
            func.coalesce(func.sum(log_counts.c.followup_count), 0).label("followup_count"),
            func.coalesce(func.sum(log_counts.c.monthly_followup_count), 0).label("monthly_followup_count"),
            *amount_columns(),
        ]
        group_by = [dimension]
        if name is not None:
            columns.insert(1, name.label(name_label))
            group_by.append(name)
        statement = select(*columns).select_from(Customer).outerjoin(
            log_counts, log_counts.c.customer_id == Customer.customer_id
        )
        if table is not None:
            statement = statement.join(table, join)
        return [dict(item) for item in session.execute(
            statement.where(in_scope).group_by(*group_by).order_by(dimension)
        ).mappings().all()]

    result["by_stage"] = grouped(Customer.stage, "stage")
    result["by_type"] = grouped(Customer.customer_type, "customer_type")
    result["by_owner"] = grouped(
        Customer.owner_id, "owner_id", User.name, "owner_name", User,
        User.user_id == Customer.owner_id,
    )
    result["by_department"] = grouped(
        Customer.department_id, "department_id", Department.name, "department_name",
        Department, Department.department_id == Customer.department_id,
    )
    # Channel counts contain no contact or monetary fields and use the caller's
    # own scope, including the self-entered leads of a marketing account.
    result["by_source_channel"] = [dict(item) for item in session.execute(
        select(Customer.source_channel, func.count(Customer.customer_id).label("customer_count"))
        .where(in_scope).group_by(Customer.source_channel).order_by(Customer.source_channel)
    ).mappings().all()]
    return result
