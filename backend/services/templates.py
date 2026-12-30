"""Plan and apply template changes in the same transaction as vocabulary migrations."""

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.orm import Session

from backend.core.product_config import get_product
from backend.models import AppSettings, CrmDictItem, CrmPool, CrmStage, Customer, Department, RolePolicy, User


CONFIG_SECTIONS = {"pools": CrmPool, "stages": CrmStage, "roles": RolePolicy}


def _rename_values(session, column, names):
    changes = {old: new for old, new in names.items() if old != new}
    if changes:
        session.execute(update(Customer).where(column.in_(changes)).values(
            {column: case(changes, value=column)}), execution_options={"synchronize_session": False})


def apply_product(session: Session, template, stage_map=None, *, dry_run=False):
    stage_map = stage_map or {}
    current = get_product(session) if session.scalar(select(AppSettings.template_code)) else None
    old_stages = {stage.name: stage for stage in current.stages} if current else {}
    target_codes = {stage.code: stage for stage in template.stages}
    explicit = {}
    for old, new in stage_map.items():
        old_stage = current.stage(old) if current else None
        target = template.stage(new)
        if old_stage is None or target is None or old_stage.name in explicit:
            raise ValueError("阶段映射必须使用唯一的现有阶段及有效目标阶段（代码或名称）")
        explicit[old_stage.name] = target
    stage_changes = {}
    stage_targets = {}
    for name, count in session.execute(select(Customer.stage, func.count()).group_by(Customer.stage)):
        old = old_stages.get(name)
        target = explicit.get(name) or (target_codes.get(old.code) if old else template.stage(name))
        if target is None:
            raise ValueError(f"阶段「{name}」仍有 {count} 个客户，必须提供 --stage-map")
        stage_targets[name] = target
        if name != target.name:
            stage_changes[name] = (target.name, count)

    dictionary_changes = {}
    for kind in ("customer_type", "priority", "source_channel"):
        values = session.scalars(select(getattr(Customer, kind)).distinct()).all()
        previous = {item.name: item.code for item in current.items(kind)} if current else {}
        targets = {item.code: item.name for item in template.items(kind)}
        renames = {}
        for name in values:
            new_name = targets.get(previous.get(name)) if name in previous else next(
                (item.name for item in template.items(kind) if name == item.name), None)
            if new_name is None:
                raise ValueError(f"字典 {kind} 的「{name}」仍有业务数据")
            renames[name] = new_name
        dictionary_changes[kind] = renames
    role_codes = {role.code for role in template.roles}
    missing_roles = set(session.scalars(select(User.role).where(User.is_active.is_(True)).distinct())) - role_codes
    if missing_roles:
        raise ValueError("模板未定义启用账号所使用的角色：" + "、".join(sorted(missing_roles)))
    departments = template.items("department")
    used_departments = set(session.scalars(select(User.department_id).where(User.is_active.is_(True)).distinct()))
    used_departments.update(session.scalars(select(Customer.department_id).distinct()))
    if used_departments - {item.code for item in departments}:
        raise ValueError("模板缺少仍由启用账号使用的部门")

    report = {"from": current.template_code if current else None, "to": template.template_code,
              "customers": session.scalar(select(func.count()).select_from(Customer)),
              "stages": [{"old": old, "new": new, "customers": count} for old, (new, count) in stage_changes.items()],
              "stage_codes_added": sorted(target_codes.keys() - {stage.code for stage in old_stages.values()}),
              "stage_codes_removed": sorted({stage.code for stage in old_stages.values()} - target_codes.keys()),
              "features_changed": {key: {"old": before, "new": after}
                                   for key, after in template.features.model_dump().items()
                                   if (before := getattr(current.features, key, None) if current else None) != after},
              "dry_run": dry_run}
    if dry_run:
        return report
    if current and template.features.enable_sub_statuses:
        for name, target in stage_targets.items():
            statuses = template.sub_statuses(target)
            if not statuses:
                continue  # Keep the old value in storage if this template hides it.
            old = old_stages.get(name)
            previous = {item.name: item.code for item in old.sub_statuses} if old else {}
            target_names = {item.code: item.name for item in statuses}
            mapping = {old: target_names[code] for old, code in previous.items() if code in target_names}
            mapping.update({item.name: item.name for item in statuses})
            default = next(item.name for item in statuses if item.is_default)
            session.execute(update(Customer).where(Customer.stage == name).values(
                delivery_status=case(mapping, value=Customer.delivery_status, else_=default)
            ), execution_options={"synchronize_session": False})
    _rename_values(session, Customer.stage, {old: new for old, (new, _) in stage_changes.items()})
    for field, changes in dictionary_changes.items():
        _rename_values(session, getattr(Customer, field), changes)
    if current:
        old_tags = {item.code: item.name for item in current.items("high_priority_tag")}
        new_tags = {item.code: item.name for item in template.items("high_priority_tag")}
        tags = {old: new_tags[code] for code, old in old_tags.items() if code in new_tags and old != new_tags[code]}
        if tags:
            for customer in session.scalars(select(Customer)):
                if any(tag in tags for tag in customer.high_priority_tags):
                    customer.high_priority_tags = [tags.get(tag, tag) for tag in customer.high_priority_tags]

    for model in (AppSettings, CrmDictItem, *CONFIG_SECTIONS.values()):
        session.execute(delete(model))
    data = template.model_dump()
    for key, model in CONFIG_SECTIONS.items():
        session.add_all(model(**item) for item in data.pop(key))
    for kind, items in data.pop("dicts").items():
        session.add_all(CrmDictItem(dict_type=kind, **item) for item in items)
    session.add(AppSettings(**data))
    for item in departments:
        row = session.get(Department, item.code)
        if row is None:
            session.add(Department(department_id=item.code, name=item.name))
        else:
            row.name = item.name
    session.flush()
    for item in departments:
        session.get(Department, item.code).parent_id = item.parent_code
    session.info.pop("crm_product", None)
    return report
