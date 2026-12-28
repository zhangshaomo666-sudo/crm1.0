"""SQL aggregates over exactly the same customer scope as list/detail queries."""

from calendar import monthrange
from datetime import date, datetime, time
from decimal import Decimal
import re

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session

from backend.core.clock import utc_now
from backend.core.rbac import can_view_amount
from backend.core.errors import ValidationError
from backend.models import Customer, CustomerPaymentLog, CustomerStage, Department, FollowupLog, Priority, Role, User
from backend.schemas import CustomerFilters
from backend.models.enums import SIGNED_STAGES, TERMINAL_STAGES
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
    signed = Customer.stage.in_(SIGNED_STAGES)
    effective_contract = func.coalesce(Customer.contract_amount, Customer.estimated_amount)
    closed_amount = case((signed, effective_contract))
    payment_scope = signed
    if actor.role == Role.AI_EXPERT:
        own_customer = Customer.owner_id == actor.user_id
        amount = case((own_customer, amount))
        closed_amount = case((own_customer, closed_amount))
        payment_scope = signed & own_customer

    def amount_columns():
        return [
            func.coalesce(func.sum(amount), Decimal("0.00")).label("estimated_amount_total"),
            func.coalesce(func.sum(closed_amount), Decimal("0.00")).label("closed_amount_total"),
        ] if expose_amount else []

    aggregates = [
        func.count(Customer.customer_id).label("total_customers"),
        func.sum(case((Customer.last_followup_at.is_not(None), 1), else_=0)).label("total_followed_customers"),
        func.coalesce(func.sum(log_counts.c.monthly_followup_count), 0).label("monthly_followup_count"),
        func.sum(case(((Customer.priority == Priority.HIGH) & Customer.stage.not_in(TERMINAL_STAGES), 1), else_=0)).label("high_priority_count"),
        func.sum(case((Customer.need_support.is_(True), 1), else_=0)).label("need_support_count"),
        func.sum(case((overdue_condition(), 1), else_=0)).label("overdue_count"),
        *amount_columns(),
    ]
    payment_fields = ("received_amount_total", "pending_amount_total")
    if expose_amount:
        # SQLite may store NUMERIC amounts as floats. Sum integer hundredths,
        # and clamp each customer's balance before summing it.
        contract_cents = cast(func.round(func.coalesce(effective_contract, 0) * 100), Integer)
        received_cents = cast(func.round(func.coalesce(Customer.received_amount, 0) * 100), Integer)
        for field, cents in zip(payment_fields, (received_cents, func.max(0, contract_cents - received_cents))):
            aggregates.append(func.coalesce(func.sum(case((payment_scope, cents))), 0).label(field))

    row = session.execute(
        select(*aggregates).select_from(Customer)
        .outerjoin(log_counts, log_counts.c.customer_id == Customer.customer_id)
        .where(in_scope)
    ).mappings().one()
    result = dict(row)
    if expose_amount:
        for field in payment_fields:
            result[field] = Decimal(result[field]).scaleb(-2)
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

    stages = {item["stage"]: item for item in grouped(Customer.stage, "stage")}
    empty_stage = {"customer_count": 0, "followup_count": 0, "monthly_followup_count": 0}
    if expose_amount:
        empty_stage.update(estimated_amount_total=Decimal("0.00"), closed_amount_total=Decimal("0.00"))
    result["by_stage"] = [stages.get(stage, {"stage": stage, **empty_stage}) for stage in CustomerStage]
    result["by_type"] = grouped(Customer.customer_type, "customer_type")
    result["by_owner"] = grouped(
        Customer.owner_id, "owner_id", User.name, "owner_name", User,
        User.user_id == Customer.owner_id,
    )
    if actor.role == Role.AI_EXPERT:
        for row in result["by_owner"]:
            if row["owner_id"] != actor.user_id:
                row.pop("estimated_amount_total", None)
                row.pop("closed_amount_total", None)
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


def _growth_calendar(granularity: str, period: str | None) -> tuple[str, list[date], date]:
    today = utc_now().date()
    if granularity not in {"week", "month", "year"}:
        raise ValidationError("granularity 仅支持 week、month、year")
    iso_year, iso_week, _ = today.isocalendar()
    defaults = {"week": f"{iso_year:04d}-W{iso_week:02d}", "month": today.isoformat()[:7], "year": f"{today.year:04d}"}
    period = defaults[granularity] if period is None else period
    patterns = {"week": r"[0-9]{4}-W[0-9]{2}", "month": r"[0-9]{4}-[0-9]{2}", "year": r"[0-9]{4}"}
    try:
        if not re.fullmatch(patterns[granularity], period):
            raise ValueError
        year = int(period[:4])
        if granularity == "week":
            days = [date.fromisocalendar(year, int(period[-2:]), day) for day in range(1, 8)]
            return period, days, days[-1]
        if granularity == "month":
            month = int(period[-2:])
            days = [date(year, month, day) for day in range(1, monthrange(year, month)[1] + 1)]
            return period, days, days[-1]
        return period, [date(year, month, 1) for month in range(1, 13)], date(year, 12, 31)
    except ValueError as exc:
        raise ValidationError("周期格式或日期无效：周 YYYY-Www、月 YYYY-MM、年 YYYY") from exc


def get_growth_trends(session: Session, actor: User, granularity: str, filters: CustomerFilters | None = None,
                      *, period: str | None = None) -> dict:
    """Attribute payments to the recorded owner and signatures to the current owner."""
    selected, periods, last_day = _growth_calendar(granularity, period)
    start = datetime.combine(periods[0], time.min)
    end = datetime.combine(last_day, time.max)
    scope = filtered_customers_statement(session, actor, filters).with_only_columns(Customer.customer_id)
    if actor.role == Role.AI_EXPERT:
        scope = scope.where(Customer.owner_id == actor.user_id)

    def empty_point(day):
        return {"period": day, "signed_count": 0, "signed_amount": Decimal("0.00"),
                "received_amount": Decimal("0.00")}

    owners = session.execute(select(User.user_id, User.name).join(Customer, Customer.owner_id == User.user_id)
                             .where(Customer.customer_id.in_(scope)).distinct())
    people = {owner_id: {"owner_id": owner_id, "owner_name": name, "periods": {}} for owner_id, name in owners}

    def point(owner_id, name, timestamp):
        day = timestamp.date()
        if granularity == "year":
            day = day.replace(day=1)
        person = people.setdefault(owner_id, {"owner_id": owner_id, "owner_name": name, "periods": {}})
        return person["periods"].setdefault(day, empty_point(day))

    signed = select(Customer.owner_id, User.name, Customer.signed_at,
                    func.coalesce(Customer.contract_amount, Customer.estimated_amount, 0)
                    ).join(User, User.user_id == Customer.owner_id).where(
                        Customer.customer_id.in_(scope), Customer.signed_at.between(start, end))
    for owner, name, signed_at, amount in session.execute(signed):
        bucket = point(owner, name, signed_at)
        bucket["signed_count"] += 1
        bucket["signed_amount"] += amount

    payments = select(CustomerPaymentLog.owner_id, User.name, CustomerPaymentLog.recorded_at,
                      CustomerPaymentLog.delta_amount).join(User, User.user_id == CustomerPaymentLog.owner_id).where(
                          CustomerPaymentLog.customer_id.in_(scope), CustomerPaymentLog.recorded_at.between(start, end))
    if actor.role == Role.AI_EXPERT:
        payments = payments.where(CustomerPaymentLog.owner_id == actor.user_id)
    for owner, name, recorded_at, amount in session.execute(payments):
        point(owner, name, recorded_at)["received_amount"] += amount

    items = []
    for _, person in sorted(people.items()):
        values = person.pop("periods")
        person["points"] = [values.get(day, empty_point(day)) for day in periods]
        items.append(person)
    return {"granularity": granularity, "period": selected, "timezone": "UTC", "periods": periods, "items": items}
