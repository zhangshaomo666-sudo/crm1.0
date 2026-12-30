"""Validate and redact configured fields; unconfigured keys remain stored but private."""

from datetime import date
from math import isfinite

from backend.core.errors import ForbiddenError, ValidationError


def checked_value(field, value):
    valid = False
    if field.type == "text":
        valid = isinstance(value, str) and len(value) <= 2000
        if valid and field.required:
            valid = bool(value.strip())
    elif field.type == "number":
        valid = type(value) in (int, float) and abs(value) <= 1e15 and isfinite(value)
    elif field.type == "boolean":
        valid = type(value) is bool
    elif field.type == "select":
        valid = value in field.options
    elif field.type == "date" and isinstance(value, str):
        try:
            valid = date.fromisoformat(value).isoformat() == value
        except ValueError:
            pass
    if not valid:
        raise ValidationError(f"自定义字段「{field.name}」格式无效")
    return value


def merge_extra_fields(product, existing, patch, mode, *, creating=False):
    definitions = {field.code: field for field in product.custom_fields}
    merged = dict(existing)
    for key, value in patch.items():
        field = definitions.get(key)
        if field is None:
            raise ValidationError("自定义字段未配置")
        if mode(field.field_group) != "plain":
            raise ForbiddenError(f"无权修改自定义字段「{field.name}」")
        if value is None:
            if field.required:
                raise ValidationError(f"请填写自定义字段「{field.name}」")
            merged.pop(key, None)
        else:
            merged[key] = checked_value(field, value)
    if creating:
        for field in definitions.values():
            if field.required and field.code not in merged:
                raise ValidationError(f"请填写自定义字段「{field.name}」")
    return merged
