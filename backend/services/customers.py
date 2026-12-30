"""Customer queries always start with the common RBAC scope."""

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.core.clock import business_today, normalize_utc
from backend.core.errors import NotFoundError, ValidationError
from backend.core.product_config import get_product, product_for, resolve_name
from backend.core.rbac import (
    require_customer,
    field_mode,
    plain_field_condition,
    visible_customers_statement,
)
from backend.models import Customer, FollowupLog, User
from backend.schemas import CustomerFilters
from backend.services.serialization import serialize_customer, serialize_followup


def customer_order(product):
    column = Customer.created_at if product.rules.default_sort == "created_desc" else Customer.last_followup_at
    return column.desc(), Customer.customer_id.desc()


def overdue_condition(product):
    return (
        Customer.next_followup_at < business_today()
    ) & Customer.stage.not_in(product.terminal_stages)


def due_today_condition(product):
    return (
        Customer.next_followup_at == business_today()
    ) & Customer.stage.not_in(product.terminal_stages)


def filtered_customers_statement(
    session: Session,
    actor: User,
    filters: CustomerFilters | None = None,
):
    """Apply every supplied criterion inside the common authorized scope."""
    filters = filters or CustomerFilters()
    product = get_product(session)
    statement = visible_customers_statement(session, actor)
    options = {"customer_type": product.all_items("customer_type"), "priority": product.all_items("priority"),
               "stage": product.stages, "high_priority_tags": product.all_items("high_priority_tag")}
    for field in (*options, "owner_id", "delivery_status"):
        values = getattr(filters, field)
        if values and len(values) > 1 and not product.rules.allow_multi_select_filters:
            raise ValidationError("当前模板仅支持单值筛选")
    for field in ("customer_type", "stage", "priority", "owner_id"):
        value = getattr(filters, field)
        if value:
            if field in options:
                value = [resolve_name(options[field], entry, field) for entry in value]
            statement = statement.where(getattr(Customer, field).in_(value))
    for field in ("department_id", "need_support"):
        value = getattr(filters, field)
        if value is not None:
            statement = statement.where(getattr(Customer, field) == value)
    if filters.source_channel is not None:
        source = resolve_name(product.all_items("source_channel"), filters.source_channel, "来源")
        statement = statement.where(Customer.source_channel == source)
    if filters.board is not None:
        pool = next((item for item in product.pools if filters.board in (item.code, item.name)), None)
        if pool is None:
            raise ValidationError("客户板块未配置")
        statement = statement.where(Customer.stage.in_([stage.name for stage in product.stages if stage.code in pool.stage_codes]))
    if filters.delivery_status:
        matches = []
        for entry in filters.delivery_status:
            matched = [
                (stage.name, option.name) for stage in product.stages for option in product.sub_statuses(stage)
                if entry in (option.code, option.name, f"{stage.code}:{option.code}")
            ]
            if not matched:
                raise ValidationError("子状态未配置或未启用")
            matches.extend(matched)
        unique_matches = list(dict.fromkeys(matches))
        statement = statement.where(or_(*((Customer.stage == stage) & (Customer.delivery_status == name) for stage, name in unique_matches)))
    if filters.high_priority_tags:
        if not product.features.enable_high_priority_tags:
            raise ValidationError("高优标签功能已关闭")
        values = [resolve_name(options["high_priority_tags"], value, "高优标签") for value in filters.high_priority_tags]
        tags = func.json_each(Customer.high_priority_tags).table_valued("value")
        statement = statement.where(exists(select(1).select_from(tags).where(tags.c.value.in_(values))))
    if filters.owner_name is not None:
        statement = statement.where(Customer.owner.has(User.name == filters.owner_name))
    if filters.keyword:
        contact_match = plain_field_condition(actor, "contact") & Customer.contact_name.contains(filters.keyword, autoescape=True)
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
            overdue_condition(product).is_(True)
            if filters.overdue else overdue_condition(product).is_not(True)
        )
    if filters.due_today is not None:
        statement = statement.where(
            due_today_condition(product).is_(True)
            if filters.due_today else due_today_condition(product).is_not(True)
        )
    if filters.next_followup_on_or_before is not None:
        statement = statement.where(Customer.next_followup_at <= filters.next_followup_on_or_before)
    return statement


def customer_overdue_days(customer: Customer) -> int:
    if customer.next_followup_at is None or customer.stage in product_for(customer).terminal_stages:
        return 0
    return max((business_today() - customer.next_followup_at).days, 0)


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
    product = get_product(session)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    scope = statement.subquery()
    counts = session.execute(select(
        func.coalesce(func.sum(case((
            (scope.c.next_followup_at < business_today()) & scope.c.stage.not_in(product.terminal_stages), 1
        ), else_=0)), 0),
        func.coalesce(func.sum(case((scope.c.need_support.is_(True), 1), else_=0)), 0),
    )).one()
    rows = session.scalars(
        statement.options(selectinload(Customer.collaborators))
        .order_by(*customer_order(product))
        .offset(offset).limit(limit)
    ).all()
    # Fetch one latest log per page customer in a single query. Limiting in SQL
    # avoids loading entire histories or running one query for every list row.
    history_ids = [row.customer_id for row in rows if field_mode(actor, "notes", row) == "plain"]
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
    visible_scope = visible_customers_statement(session, actor).subquery()
    stage_count_rows = session.execute(
        select(visible_scope.c.stage, func.count(visible_scope.c.customer_id))
        .group_by(visible_scope.c.stage)
    ).all()
    stage_counts = {stage_name: int(cnt) for stage_name, cnt in stage_count_rows}
    stage_to_pool = {stage.name: product.pool_for(stage).code for stage in product.stages}
    board_counts = {pool.code: 0 for pool in product.pools}
    for stage_name, cnt in stage_counts.items():
        if pool_code := stage_to_pool.get(stage_name):
            board_counts[pool_code] += cnt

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
        "board_counts": board_counts,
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
    if field_mode(actor, "notes", customer) != "plain":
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
