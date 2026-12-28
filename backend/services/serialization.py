"""Business data exposed identically to Web, export and AI adapters."""

from decimal import Decimal

from backend.core.rbac import can_view_amount, customer_permissions
from backend.models.enums import BOARD_STAGES, SIGNED_STAGES


def serialize_customer(actor, customer) -> dict:
    fields = (
        "customer_id", "customer_name", "customer_type", "start_date", "created_at",
        "owner_id", "created_by_id", "department_id", "source_channel", "stage", "delivery_status",
        "priority", "high_priority_tags", "need_support", "last_followup_at", "next_followup_at",
    )
    result = {name: getattr(customer, name) for name in fields}
    result["board"] = next(board for board, stages in BOARD_STAGES.items() if customer.stage in stages)
    result["collaborator_ids"] = [user.user_id for user in customer.collaborators]
    result["permissions"] = customer_permissions(actor, customer)
    if can_view_amount(actor, customer):
        result.update({name: getattr(customer, name) for name in (
            "contact_name", "contact_info", "support_detail", "support_assignee_id", "remark",
            "high_priority_note", "estimated_amount", "contract_amount", "received_amount", "signed_at",
        )})
        if customer.stage in SIGNED_STAGES:
            contract = customer.contract_amount if customer.contract_amount is not None else customer.estimated_amount
            zero = Decimal("0.00")
            result["pending_amount"] = max(zero, (contract or zero) - (customer.received_amount or zero))
    return result


def serialize_followup(log) -> dict:
    record = {name: getattr(log, name) for name in (
        "log_id", "customer_id", "operator_id", "followup_date", "followup_method",
        "content", "result", "next_plan", "next_followup_at", "stage_after",
    )}
    record["followup_at"] = record["followup_date"]
    return record
