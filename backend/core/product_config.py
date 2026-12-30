"""Load the active template from SQLite and resolve stable codes or legacy labels."""

from functools import lru_cache
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import object_session
import yaml

from backend.core.errors import ValidationError
from backend.models.configuration import AppSettings, CrmDictItem, CrmPool, CrmStage, RolePolicy
from backend.schemas.template import ProductTemplate

DEFAULT_TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "ai_solution.yaml"


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("YAML 包含重复键")
        return result


def _unique_json(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 包含重复键")
    return result


def read_template(path: Path) -> ProductTemplate:
    if path.stat().st_size > 256_000:
        raise ValueError("模板过大")
    source = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(source, object_pairs_hook=_unique_json)
    elif path.suffix.lower() in {".yaml", ".yml"}:
        data = yaml.load(source, Loader=UniqueLoader)
    else:
        raise ValueError("模板仅接受 .yaml、.yml 或 .json")
    return ProductTemplate.model_validate(data)


@lru_cache(maxsize=1)
def default_template():
    return read_template(DEFAULT_TEMPLATE)


def get_product(session) -> ProductTemplate:
    if "crm_product" in session.info:
        return session.info["crm_product"]
    settings = session.scalars(select(AppSettings)).one()

    def rows(model, *exclude):
        return [{column.name: getattr(row, column.name) for column in model.__table__.columns
                 if column.name not in exclude} for row in session.scalars(select(model))]

    values = {column.name: getattr(settings, column.name) for column in AppSettings.__table__.columns}
    dictionaries = {}
    for row in rows(CrmDictItem):
        dictionaries.setdefault(row.pop("dict_type"), []).append(row)
    product = ProductTemplate.model_validate({**values, "dicts": dictionaries, "pools": rows(CrmPool),
                                               "stages": rows(CrmStage), "roles": rows(RolePolicy)})
    session.info["crm_product"] = product
    return product


def product_for(record):
    session = object_session(record)
    return get_product(session) if session is not None else default_template()


def resolve_name(items, value, label):
    item = next((item for item in items if value in (item.code, item.name)), None)
    if item is None:
        raise ValidationError(f"未配置或未启用的{label}")
    return item.name
