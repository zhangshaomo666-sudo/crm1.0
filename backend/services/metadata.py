"""Expose product vocabulary with only the requesting account's policy."""

from backend.core.product_config import get_product
from backend.core.rbac import role_policy


def configuration(session, actor):
    product = get_product(session)
    data = product.model_dump(exclude={"roles"})
    data["pools"].sort(key=lambda pool: pool["sort_order"])
    data["stages"].sort(key=lambda stage: stage["sort_order"])
    if not product.features.enable_sub_statuses:
        for pool in data["pools"]:
            pool["enable_sub_status"] = False
    for stage in data["stages"]:
        stage["sub_statuses"] = [item.model_dump() for item in product.sub_statuses(product.stage(stage["code"]))]
    data["dicts"] = {kind: [item.model_dump() for item in product.items(kind)] for kind in product.dicts}
    data["role_labels"] = [{"code": role.code, "name": role.name} for role in sorted(product.roles, key=lambda role: role.sort_order)]
    role = role_policy(actor)
    data["role"] = role.model_dump() if role else None
    return data


def tool_schema(session, actor):
    data = configuration(session, actor)
    return {key: data[key] for key in ("template_code", "version", "branding", "features", "rules", "dashboard",
                                        "pools", "stages", "dicts", "role", "custom_fields", "ai_redlines")}
