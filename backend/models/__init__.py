"""Public model imports for services, seeds, and future MCP adapters."""

from backend.models.entities import Customer, CustomerPaymentLog, Department, FollowupLog, User, customer_collaborators
from backend.models.audit import AuditLog
from backend.models.demo_switch import DemoSwitchToken
from backend.models.configuration import AppSettings, CrmPool, CrmStage, CrmDictItem, RolePolicy
from backend.models.enums import (
    CustomerStage,
    CustomerType,
    Board, DeliveryStatus, HighPriorityTag,
    FollowupMethod,
    FollowupResult,
    Priority,
    Role,
    SourceChannel,
)

__all__ = [
    "Customer", "Department", "FollowupLog", "User", "customer_collaborators",
    "CustomerStage", "CustomerType", "FollowupMethod", "FollowupResult", "Priority",
    "Role", "SourceChannel", "AuditLog", "DemoSwitchToken", "CustomerPaymentLog",
    "Board", "DeliveryStatus", "HighPriorityTag",
]
