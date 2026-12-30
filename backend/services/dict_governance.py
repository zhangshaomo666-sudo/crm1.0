"""Dictionary filter options, soft enable/disable, and transactional batch migration."""

import json

from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from backend.core.errors import ForbiddenError, NotFoundError, ValidationError
from backend.core.product_config import get_product
from backend.core.rbac import visible_customers_statement
from backend.models import AuditLog, Customer, User
from backend.models.configuration import CrmDictItem
from backend.services.audit import json_value, validate_source
from backend.services.customer_state import reserve_customer_write

MANAGED_DICTS = ("customer_type", "priority", "high_priority_tag", "source_channel", "department")
REQUIRED_DICTS = {"department", "customer_type", "priority", "source_channel"}
DICT_LABELS = {
    "customer_type": "客户类型",
    "priority": "优先级",
    "high_priority_tag": "高优标签",
    "source_channel": "来源渠道",
    "department": "部门",
}


def require_dict_admin(actor: User, source: str) -> None:
    validate_source(source)
    if not actor.is_active or actor.role != "company_leader" or source != "web":
        raise ForbiddenError("仅总负责人可在网页端管理字典配置")


def _reference_counts(session: Session, scope_subquery) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {kind: {} for kind in MANAGED_DICTS}
    for kind, column in (
        ("customer_type", scope_subquery.c.customer_type),
        ("priority", scope_subquery.c.priority),
        ("source_channel", scope_subquery.c.source_channel),
        ("department", scope_subquery.c.department_id),
    ):
        rows = session.execute(
            select(column, func.count(scope_subquery.c.customer_id))
            .where(column.is_not(None))
            .group_by(column)
        ).all()
        counts[kind] = {str(key): int(total) for key, total in rows if key is not None}

    tags_table = func.json_each(scope_subquery.c.high_priority_tags).table_valued("value")
    tag_rows = session.execute(
        select(tags_table.c.value, func.count(func.distinct(scope_subquery.c.customer_id)))
        .select_from(scope_subquery.join(tags_table, literal(True)))
        .where(scope_subquery.c.high_priority_tags.is_not(None))
        .group_by(tags_table.c.value)
    ).all()
    counts["high_priority_tag"] = {str(key): int(total) for key, total in tag_rows if key is not None}
    return counts


def _item_ref_count(counts: dict[str, dict[str, int]], dict_type: str, item) -> int:
    key = item.code if dict_type == "department" else item.name
    return counts.get(dict_type, {}).get(key, 0)


def _protection_reason(product, dict_type: str, item) -> str | None:
    if not item.enabled:
        return None
    linkage = product.rules.high_priority_linkage
    if dict_type == "priority" and item.code == linkage.priority_code:
        return "高优先级联动核心项，不可停用"
    if (
        dict_type == "high_priority_tag"
        and product.features.enable_high_priority_tags
        and linkage.allow_custom_note
        and item.code == linkage.custom_tag_code
    ):
        return "自定义备注联动核心项，不可停用"
    enabled_items = product.items(dict_type)
    if dict_type in REQUIRED_DICTS and len(enabled_items) <= 1:
        return "该字典至少须保留 1 个启用项"
    if dict_type == "department" and any(other.parent_code == item.code for other in enabled_items):
        return "存在启用中的下级部门，不可停用"
    return None


def filter_options(session: Session, actor: User) -> dict:
    """Return enabled dict items plus disabled items still referenced in actor's visible scope."""
    product = get_product(session)
    scope = visible_customers_statement(session, actor).subquery()
    counts = _reference_counts(session, scope)
    result = {}
    for kind in MANAGED_DICTS:
        if kind == "high_priority_tag" and not product.features.enable_high_priority_tags:
            result[kind] = []
            continue
        entries = []
        for item in product.all_items(kind):
            ref_count = _item_ref_count(counts, kind, item)
            if item.enabled or ref_count > 0:
                entries.append({
                    "code": item.code,
                    "name": item.name,
                    "parent_code": item.parent_code,
                    "sort_order": item.sort_order,
                    "enabled": bool(item.enabled),
                    "reference_count": ref_count,
                })
        result[kind] = entries
    return {"dicts": result}


def admin_dict_items(session: Session, actor: User, *, source: str = "web") -> dict:
    require_dict_admin(actor, source)
    product = get_product(session)
    full_scope = select(Customer).subquery()
    counts = _reference_counts(session, full_scope)
    groups = []
    for kind in MANAGED_DICTS:
        items = [
            {
                "dict_type": kind,
                "code": item.code,
                "name": item.name,
                "parent_code": item.parent_code,
                "sort_order": item.sort_order,
                "enabled": bool(item.enabled),
                "reference_count": _item_ref_count(counts, kind, item),
                "protected_reason": _protection_reason(product, kind, item),
            }
            for item in product.all_items(kind)
        ]
        groups.append({"dict_type": kind, "label": DICT_LABELS[kind], "items": items})
    return {"dicts": groups}


def toggle_dict_item_status(
    session: Session,
    actor: User,
    dict_type: str,
    code: str,
    enabled: bool,
    *,
    source: str = "web",
) -> dict:
    require_dict_admin(actor, source)
    if dict_type not in MANAGED_DICTS:
        raise ValidationError("不支持管理该字典类型")
    try:
        reserve_customer_write(session, actor)
        product = get_product(session)
        row = session.scalar(
            select(CrmDictItem).where(CrmDictItem.dict_type == dict_type, CrmDictItem.code == code)
        )
        if row is None:
            raise NotFoundError("字典项不存在")
        before_enabled = bool(row.enabled)
        if not enabled and before_enabled:
            model_item = next((entry for entry in product.all_items(dict_type) if entry.code == code), None)
            if reason := _protection_reason(product, dict_type, model_item):
                raise ValidationError(reason)
        row.enabled = enabled
        session.flush()
        session.info.pop("crm_product", None)
        try:
            get_product(session)
        except Exception as exc:
            raise ValidationError(f"字典约束校验未通过：{exc}") from exc
        if before_enabled != enabled:
            state_label = "启用" if enabled else "停用"
            changes = [
                {"field": "dict_type", "label": "字典类型", "old": DICT_LABELS[dict_type], "new": DICT_LABELS[dict_type]},
                {"field": "code", "label": "选项代码", "old": row.code, "new": row.code},
                {"field": "name", "label": "选项名称", "old": row.name, "new": row.name},
                {"field": "enabled", "label": "启用状态", "old": before_enabled, "new": enabled},
            ]
            session.add(AuditLog(
                actor_id=actor.user_id,
                actor_name=actor.name,
                source=source,
                action="toggle_dict_item",
                target_type="dict_item",
                target_id=f"{dict_type}:{row.code}"[:36],
                target_name=f"{row.name} ({row.code})",
                summary=f"{state_label}字典项：{DICT_LABELS[dict_type]} / {row.name}",
                changes_json=json.dumps(changes, ensure_ascii=False, default=json_value),
                switch_token_id=None,
            ))
        session.commit()
    except Exception:
        session.rollback()
        session.info.pop("crm_product", None)
        raise
    return {"dict_type": dict_type, "code": row.code, "name": row.name, "enabled": bool(row.enabled)}


def migrate_dict_item(
    session: Session,
    actor: User,
    dict_type: str,
    source_code: str,
    target_code: str,
    *,
    source: str = "web",
) -> dict:
    require_dict_admin(actor, source)
    if dict_type not in MANAGED_DICTS:
        raise ValidationError("不支持迁移该字典类型")
    if source_code == target_code:
        raise ValidationError("目标选项不能与原选项相同")
    try:
        reserve_customer_write(session, actor)
        product = get_product(session)
        all_items = product.all_items(dict_type)
        source_item = next((entry for entry in all_items if entry.code == source_code), None)
        if source_item is None:
            raise NotFoundError("原字典项不存在")
        target_item = next((entry for entry in all_items if entry.code == target_code and entry.enabled), None)
        if target_item is None:
            raise ValidationError("目标选项必须为同字典下启用中的项")

        linkage = product.rules.high_priority_linkage
        affected_ids: list[str] = []

        if dict_type in {"customer_type", "source_channel"}:
            column = getattr(Customer, dict_type)
            rows = session.scalars(
                select(Customer).where(column == source_item.name).order_by(Customer.customer_id)
            ).all()
            for customer in rows:
                setattr(customer, dict_type, target_item.name)
                affected_ids.append(customer.customer_id)
        elif dict_type == "priority":
            rows = session.scalars(
                select(Customer).where(Customer.priority == source_item.name).order_by(Customer.customer_id)
            ).all()
            clears_high = source_item.code == linkage.priority_code and target_item.code != linkage.priority_code
            for customer in rows:
                customer.priority = target_item.name
                if clears_high:
                    customer.high_priority_tags = []
                    customer.high_priority_note = None
                affected_ids.append(customer.customer_id)
        elif dict_type == "high_priority_tag":
            rows = session.scalars(
                select(Customer).where(Customer.high_priority_tags.is_not(None)).order_by(Customer.customer_id)
            ).all()
            custom_name = next((entry.name for entry in all_items if entry.code == linkage.custom_tag_code), None)
            for customer in rows:
                tags = list(customer.high_priority_tags or [])
                if source_item.name not in tags:
                    continue
                replaced = list(dict.fromkeys(target_item.name if tag == source_item.name else tag for tag in tags))
                customer.high_priority_tags = replaced
                if custom_name and custom_name not in replaced:
                    customer.high_priority_note = None
                affected_ids.append(customer.customer_id)
        elif dict_type == "department":
            rows = session.scalars(
                select(Customer).where(Customer.department_id == source_item.code).order_by(Customer.customer_id)
            ).all()
            for customer in rows:
                customer.department_id = target_item.code
                affected_ids.append(customer.customer_id)

        if not affected_ids:
            raise ValidationError("当前没有引用该字典项的客户记录")

        changes = [
            {"field": "dict_type", "label": "字典类型", "old": DICT_LABELS[dict_type], "new": DICT_LABELS[dict_type]},
            {"field": "code", "label": "字典项代码", "old": source_item.code, "new": target_item.code},
            {"field": "name", "label": "字典项名称", "old": source_item.name, "new": target_item.name},
            {"field": "affected_count", "label": "影响客户数", "old": 0, "new": len(affected_ids)},
            {"field": "affected_customer_ids", "label": "影响客户编号", "old": [], "new": affected_ids},
        ]
        session.add(AuditLog(
            actor_id=actor.user_id,
            actor_name=actor.name,
            source=source,
            action="migrate_dict_item",
            target_type="dict_item",
            target_id=f"{dict_type}:{source_item.code}"[:36],
            target_name=f"{source_item.name} → {target_item.name}",
            summary=f"批量迁移字典项（{DICT_LABELS[dict_type]}：{source_item.name} → {target_item.name}，影响 {len(affected_ids)} 位客户）",
            changes_json=json.dumps(changes, ensure_ascii=False, default=json_value),
            switch_token_id=None,
        ))
        session.commit()
    except Exception:
        session.rollback()
        raise

    return {
        "dict_type": dict_type,
        "source_code": source_item.code,
        "source_name": source_item.name,
        "target_code": target_item.code,
        "target_name": target_item.name,
        "affected_count": len(affected_ids),
        "affected_customer_ids": affected_ids,
    }
