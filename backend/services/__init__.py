"""Transport-independent services shared by HTTP and future MCP adapters."""

from backend.services.customers import get_customer_detail, list_customers
from backend.services.dashboard import get_dashboard_summary
from backend.services.followups import add_followup
from backend.services.customer_write import create_customer, update_customer
from backend.services.audit import list_audit_logs
from backend.services.ai_queries import (
    get_overdue_followups,
    get_pipeline_summary,
    list_recent_customers,
    search_customers,
)

__all__ = [
    "list_customers", "get_customer_detail", "add_followup", "get_dashboard_summary",
    "list_recent_customers", "search_customers", "get_overdue_followups", "get_pipeline_summary",
    "create_customer", "update_customer", "list_audit_logs",
]
