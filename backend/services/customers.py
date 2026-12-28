"""Customer queries always start with the common RBAC scope."""

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.core.clock import normalize_utc, utc_today
from backend.core.errors import NotFoundError, ValidationError
from backend.core.rbac import (
    require_customer,
    can_view_amount,
    visible_customers_statement,
)
from backend.models import Customer, FollowupLog, Role, User
from backend.models.enums import BOARD_STAGES, TERMINAL_STAGES
from backend.schemas import CustomerFilters
from backend.services.serialization import serialize_customer, serialize_followup


CUSTOMER_ORDER = (Customer.last_followup_at.desc(), Customer.customer_id.desc())


def overdue_condition():
    return (
        Customer.next_followup_at < utc_today()
    ) & Customer.stage.not_in(TERMINAL_STAGES)


def due_today_condition():
    return (
        Customer.next_followup_at == utc_today()
    ) & Customer.stage.not_in(TERMINAL_STAGES)


def filtered_customers_statement(
    session: Session,
    actor: User,
    filters: CustomerFilters | None = None,
):
    """Apply every supplied criterion inside the common authorized scope."""
    filters = filters or CustomerFilters()
    statement = visible_customers_statement(session, actor)
    for field in ("customer_type", "stage", "priority", "owner_id"):
        value = getattr(filters, field)
        if value:
            statement = statement.where(getattr(Customer, field).in_(value))
    for field in ("department_id", "source_channel", "need_support", "delivery_status"):
        value = getattr(filters, field)
        if value is not None:
            statement = statement.where(getattr(Customer, field) == value)
    if filters.board is not None:
        statement = statement.where(Customer.stage.in_(BOARD_STAGES[filters.board]))
    if filters.high_priority_tags:
        tags = func.json_each(Customer.high_priority_tags).table_valued("value")
        statement = statement.where(exists(select(1).select_from(tags).where(tags.c.value.in_(filters.high_priority_tags))))
    if filters.owner_name is not None:
        statement = statement.where(Customer.owner.has(User.name == filters.owner_name))
    if filters.keyword:
        contact_match = Customer.contact_name.contains(filters.keyword, autoescape=True)
        if actor.role == Role.AI_EXPERT:
            contact_match = (Customer.owner_id == actor.user_id) & contact_match
        statement = statement.where(or_(Customer.customer_name.contains(filters.keyword, autoescape=True), contact_match))
    if filters.last_followup_from is not None:
        statement = statement.where(
            Customer.last_followup_at >= normalize_utc(filters.last_followup_from)
        )
    if filters.last_followup_to is not None:
        statement = statement.where(
            Customer.last_followup_at <= normalize_utc(filters.last_followup_to)
        )
    # IS NOT TRUE includes rows with no next-followup date for the false filter.
    if filters.overdue is not None:
        statement = statement.where(
            overdue_condition().is_(True)
            if filters.overdue else overdue_condition().is_not(True)
        )
    if filters.due_today is not None:
        statement = statement.where(
            due_today_condition().is_(True)
            if filters.due_today else due_today_condition().is_not(True)
        )
    if filters.next_followup_on_or_before is not None:
        statement = statement.where(Customer.next_followup_at <= filters.next_followup_on_or_before)
    return statement


def customer_overdue_days(customer: Customer) -> int:
    if customer.next_followup_at is None or customer.stage in TERMINAL_STAGES:
        return 0
    return max((utc_today() - customer.next_followup_at).days, 0)


def list_customers(
    session: Session,
    actor: User,
    filters: CustomerFilters | None = None,
    offset: int = 0,
    limit: int = 50,
) -> dict:
    if offset < 0 or not 1 <= limit <= 200:
        raise ValidationError("offset 不能小于 0，limit 必须在 1 到 200 之间")
    statement = filtered_customers_statement(session, actor, filters)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    scope = statement.subquery()
    counts = session.execute(select(
        func.coalesce(func.sum(case((
            (scope.c.next_followup_at < utc_today()) & scope.c.stage.not_in(TERMINAL_STAGES), 1
        ), else_=0)), 0),
        func.coalesce(func.sum(case((scope.c.need_support.is_(True), 1), else_=0)), 0),
    )).one()
    rows = session.scalars(
        statement.options(selectinload(Customer.collaborators))
        .order_by(*CUSTOMER_ORDER)
        .offset(offset).limit(limit)
    ).all()
    # Fetch one latest log per page customer in a single query. Limiting in SQL
    # avoids loading entire histories or running one query for every list row.
    history_ids = [row.customer_id for row in rows if can_view_amount(actor, row)]
    ranked_logs = select(
        FollowupLog.log_id,
        func.row_number().over(
            partition_by=FollowupLog.customer_id,
            order_by=(FollowupLog.followup_date.desc(), FollowupLog.log_id.desc()),
        ).label("position"),
    ).where(FollowupLog.customer_id.in_(history_ids)).subquery()
    latest = {
        log.customer_id: serialize_followup(log)
        for log in session.scalars(
            select(FollowupLog).join(ranked_logs, ranked_logs.c.log_id == FollowupLog.log_id)
            .where(ranked_logs.c.position == 1)
        ).all()
    } if history_ids else {}
    items = []
    for customer in rows:
        item = serialize_customer(actor, customer)
        item["latest_followup"] = latest.get(customer.customer_id)
        item["overdue_days"] = customer_overdue_days(customer)
        items.append(item)
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
        "summary": {"total_customers": total, "overdue_count": int(counts[0]), "need_support_count": int(counts[1])},
    }


def get_customer_detail(
    session: Session,
    actor: User,
    customer_id: str | None = None,
    *,
    customer_name: str | None = None,
    history_limit: int | None = None,
) -> dict:
    if bool(customer_id) == bool(customer_name):
        raise ValidationError("请且仅请提供 customer_id 或 customer_name")
    if history_limit is not None and not 1 <= history_limit <= 200:
        raise ValidationError("history_limit 必须在 1 到 200 之间")
    if customer_id:
        customer = require_customer(session, actor, customer_id)
    else:
        matches = session.scalars(
            visible_customers_statement(session, actor)
            .where(Customer.customer_name == customer_name).limit(2)
        ).all()
        if not matches:
            raise NotFoundError("未找到可见客户")
        if len(matches) > 1:
            raise ValidationError("存在多个同名可见客户，请使用 customer_id 查询")
        customer = matches[0]
    result = serialize_customer(actor, customer)
    result["overdue_days"] = customer_overdue_days(customer)
    if not can_view_amount(actor, customer):
        result["followup_logs"] = []
        return result
    statement = (
        select(FollowupLog)
        .where(FollowupLog.customer_id == customer.customer_id)
        .order_by(FollowupLog.followup_date.desc(), FollowupLog.log_id.desc())
    )
    if history_limit is not None:
        statement = statement.limit(history_limit)
    logs = session.scalars(statement).all()
    result["followup_logs"] = [serialize_followup(log) for log in logs]
    return result
