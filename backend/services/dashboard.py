"""SQL aggregates over exactly the same customer scope as list/detail queries."""

from calendar import monthrange
from datetime import date
from decimal import Decimal
import re

from sqlalchemy import Integer, and_, case, cast, func, or_, select
from sqlalchemy.orm import Session

from backend.core.clock import (
    BUSINESS_TIMEZONE_NAME,
    business_month_start_utc,
    business_range_utc,
    business_today,
    utc_now,
    utc_to_business_date,
)
from backend.core.product_config import get_product, resolve_name
from backend.core.rbac import can_view_amount, plain_field_condition, role_policy
from backend.core.errors import ValidationError
from backend.models import Customer, CustomerPaymentLog, Department, FollowupLog, User
from backend.schemas import CustomerFilters
from backend.services.customers import filtered_customers_statement, overdue_condition


def get_dashboard_summary(
    session: Session, actor: User, filters: CustomerFilters | None = None
) -> dict:
    product = get_product(session)
    # Authorization is deliberately applied before any count or group query.
    visible_ids = filtered_customers_statement(session, actor, filters).with_only_columns(
        Customer.customer_id
    ).subquery()
    in_scope = Customer.customer_id.in_(select(visible_ids.c.customer_id))
    now = utc_now()
    month_start = business_month_start_utc(now)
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
    finance = plain_field_condition(actor, "finance")
    amount = case((finance, Customer.estimated_amount))
    won = Customer.stage.in_([stage.name for stage in product.stages if stage.is_won])
    if product.rules.payment.count_paused_in_won_amount:
        paused = [stage.name for stage in product.stages if stage.is_paused]
        won = or_(won, and_(Customer.stage.in_(paused), Customer.signed_at.is_not(None)))
    payment_scope = won & finance
    effective_contract = Customer.contract_amount
    if product.rules.payment.fallback_to_estimated_amount:
        effective_contract = func.coalesce(effective_contract, Customer.estimated_amount)
    closed_amount = case((payment_scope, effective_contract))
    high = resolve_name(product.items("priority"), product.rules.high_priority_linkage.priority_code, "优先级")

    def amount_columns():
        return [
            func.coalesce(func.sum(amount), Decimal("0.00")).label("estimated_amount_total"),
            func.coalesce(func.sum(closed_amount), Decimal("0.00")).label("closed_amount_total"),
        ] if expose_amount else []

    aggregates = [
        func.count(Customer.customer_id).label("total_customers"),
        func.sum(case((Customer.last_followup_at.is_not(None), 1), else_=0)).label("total_followed_customers"),
        func.coalesce(func.sum(log_counts.c.monthly_followup_count), 0).label("monthly_followup_count"),
        func.sum(case(((Customer.priority == high) & Customer.stage.not_in(product.terminal_stages), 1), else_=0)).label("high_priority_count"),
        func.count(case((won, 1))).label("won_count"),
        func.count(case((Customer.stage.in_([stage.name for stage in product.stages if stage.is_lost]), 1))).label("lost_count"),
        func.sum(case((Customer.need_support.is_(True), 1), else_=0)).label("need_support_count"),
        func.sum(case((overdue_condition(product), 1), else_=0)).label("overdue_count"),
        *amount_columns(),
    ]
    payment_fields = ("received_amount_total", "pending_amount_total")
    with_payments = expose_amount and product.features.enable_payment_tracking
    if with_payments:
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
    for key, value in result.items():
        if value is None:
            result[key] = 0
    if with_payments:
        for field in payment_fields:
            result[field] = Decimal(result[field]).scaleb(-2)
        closed = result["closed_amount_total"]
        if product.dashboard.show_collection_rate:
            result["collection_rate"] = ((result["received_amount_total"] * 100 / closed).quantize(Decimal("0.01"))
                                         if closed else None)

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
    result["by_stage"] = [stages.get(stage.name, {"stage": stage.name, **empty_stage})
                          for stage in sorted(product.stages, key=lambda item: item.sort_order)]
    result["by_type"] = grouped(Customer.customer_type, "customer_type")
    result["by_owner"] = grouped(
        Customer.owner_id, "owner_id", User.name, "owner_name", User,
        User.user_id == Customer.owner_id,
    )
    policy = role_policy(actor)
    for row in result["by_owner"]:
        mode = policy.own_field_policy if row["owner_id"] == actor.user_id else policy.other_field_policy
        if mode.finance != "plain":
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
    today = business_today()
    if granularity not in {"week", "month", "quarter", "year"}:
        raise ValidationError("granularity 仅支持 week、month、quarter、year")
    iso_year, iso_week, _ = today.isocalendar()
    defaults = {"week": f"{iso_year:04d}-W{iso_week:02d}", "month": today.isoformat()[:7],
                "quarter": f"{today.year:04d}-Q{(today.month - 1) // 3 + 1}", "year": f"{today.year:04d}"}
    period = defaults[granularity] if period is None else period
    patterns = {"week": r"[0-9]{4}-W[0-9]{2}", "month": r"[0-9]{4}-[0-9]{2}",
                "quarter": r"[0-9]{4}-Q[1-4]", "year": r"[0-9]{4}"}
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
        if granularity == "quarter":
            end_month = int(period[-1]) * 3
            return period, [date(year, month, 1) for month in range(end_month - 2, end_month + 1)], date(
                year, end_month, monthrange(year, end_month)[1])
        return period, [date(year, month, 1) for month in range(1, 13)], date(year, 12, 31)
    except ValueError as exc:
        raise ValidationError("周期格式或日期无效：周 YYYY-Www、月 YYYY-MM、季 YYYY-Qn、年 YYYY") from exc


def get_growth_trends(session: Session, actor: User, granularity: str, filters: CustomerFilters | None = None,
                      *, period: str | None = None) -> dict:
    """Attribute payments to the recorded owner and signatures to the current owner."""
    product = get_product(session)
    if granularity not in product.dashboard.trend_granularities:
        raise ValidationError("当前模板未启用该趋势粒度")
    selected, periods, last_day = _growth_calendar(granularity, period)
    start, end = business_range_utc(periods[0], last_day)
    scope = filtered_customers_statement(session, actor, filters).where(
        plain_field_condition(actor, "finance")).with_only_columns(Customer.customer_id)

    def empty_point(day):
        return {"period": day, "signed_count": 0, "signed_amount": Decimal("0.00"),
                "received_amount": Decimal("0.00")}

    owners = session.execute(select(User.user_id, User.name).join(Customer, Customer.owner_id == User.user_id)
                             .where(Customer.customer_id.in_(scope)).distinct())
    people = {owner_id: {"owner_id": owner_id, "owner_name": name, "periods": {}} for owner_id, name in owners}

    def point(owner_id, name, timestamp):
        day = utc_to_business_date(timestamp)
        if granularity in {"year", "quarter"}:
            day = day.replace(day=1)
        person = people.setdefault(owner_id, {"owner_id": owner_id, "owner_name": name, "periods": {}})
        return person["periods"].setdefault(day, empty_point(day))

    expected = Customer.estimated_amount if product.rules.payment.fallback_to_estimated_amount else 0
    signed = select(Customer.owner_id, User.name, Customer.signed_at,
                    func.coalesce(Customer.contract_amount, expected, 0)
                    ).join(User, User.user_id == Customer.owner_id).where(
                        Customer.customer_id.in_(scope), Customer.signed_at.between(start, end))
    for owner, name, signed_at, amount in session.execute(signed):
        bucket = point(owner, name, signed_at)
        bucket["signed_count"] += 1
        bucket["signed_amount"] += amount

    payments = select(CustomerPaymentLog.owner_id, User.name, CustomerPaymentLog.recorded_at,
                      CustomerPaymentLog.delta_amount).join(User, User.user_id == CustomerPaymentLog.owner_id).where(
                          CustomerPaymentLog.customer_id.in_(scope), CustomerPaymentLog.recorded_at.between(start, end))
    if role_policy(actor).other_field_policy.finance != "plain":
        payments = payments.where(CustomerPaymentLog.owner_id == actor.user_id)
    if product.features.enable_payment_tracking:
        for owner, name, recorded_at, amount in session.execute(payments):
            point(owner, name, recorded_at)["received_amount"] += amount

    items = []
    for _, person in sorted(people.items()):
        values = person.pop("periods")
        person["points"] = [values.get(day, empty_point(day)) for day in periods]
        if not product.features.enable_payment_tracking:
            for entry in person["points"]:
                entry.pop("received_amount")
        items.append(person)
    return {"granularity": granularity, "period": selected, "timezone": BUSINESS_TIMEZONE_NAME, "periods": periods, "items": items}
