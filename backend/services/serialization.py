"""Business data exposed identically to Web, export and AI adapters."""

from decimal import Decimal

from backend.core.product_config import product_for
from backend.core.rbac import customer_permissions, field_mode

FIELD_GROUPS = {
    "contact": ("contact_name", "contact_info"),
    "finance": ("estimated_amount", "contract_amount", "received_amount", "signed_at"),
    "notes": ("support_detail", "support_assignee_id", "remark", "high_priority_note"),
}
MASKED = "••••"


def serialize_customer(actor, customer) -> dict:
    fields = (
        "customer_id", "customer_name", "customer_type", "start_date", "created_at",
        "owner_id", "created_by_id", "department_id", "source_channel", "stage", "delivery_status",
        "priority", "high_priority_tags", "need_support", "last_followup_at", "next_followup_at",
    )
    result = {name: getattr(customer, name) for name in fields}
    product = product_for(actor)
    stage = product.stage(customer.stage)
    pool = product.pool_for(stage)
    result["board"] = pool.code
    result["stage_code"] = stage.code
    if result["delivery_status"] not in {item.name for item in product.sub_statuses(stage)}:
        result["delivery_status"] = None
    if not product.features.enable_high_priority_tags:
        result["high_priority_tags"] = []
    result["collaborator_ids"] = [user.user_id for user in customer.collaborators] if product.features.enable_collaborators else []
    result["permissions"] = customer_permissions(actor, customer)
    modes = {group: field_mode(actor, group, customer) for group in FIELD_GROUPS}
    for group, names in FIELD_GROUPS.items():
        if modes[group] != "hidden":
            for name in names:
                if name == "received_amount" and not product.features.enable_payment_tracking:
                    continue
                if name == "high_priority_note" and not product.features.enable_high_priority_tags:
                    continue
                result[name] = getattr(customer, name) if modes[group] == "plain" else MASKED
    if modes["finance"] == "plain" and product.features.enable_payment_tracking and product.counts_as_won(stage, customer.signed_at):
        contract = customer.contract_amount
        if contract is None and product.rules.payment.fallback_to_estimated_amount:
            contract = customer.estimated_amount
        zero = Decimal("0.00")
        result["pending_amount"] = max(zero, (contract or zero) - (customer.received_amount or zero))
    extra = customer.extra_fields
    result["extra_fields"] = {
        field.code: extra[field.code] if modes.get(field.field_group, "plain") == "plain" else MASKED
        for field in product.custom_fields if field.code in extra and modes.get(field.field_group, "plain") != "hidden"
    }
    return result


def serialize_followup(log) -> dict:
    record = {name: getattr(log, name) for name in (
        "log_id", "customer_id", "operator_id", "followup_date", "followup_method",
        "content", "result", "next_plan", "next_followup_at", "stage_after",
    )}
    record["followup_at"] = record["followup_date"]
    return record
