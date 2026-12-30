"""Persist the active product template separately from operational settings."""

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class AppSettings(Base):
    __tablename__ = "app_settings"
    template_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    template_name: Mapped[str]
    version: Mapped[str]
    branding: Mapped[dict] = mapped_column(JSON)
    features: Mapped[dict] = mapped_column(JSON)
    rules: Mapped[dict] = mapped_column(JSON)
    dashboard: Mapped[dict] = mapped_column(JSON)
    custom_fields: Mapped[list] = mapped_column(JSON)
    ai_redlines: Mapped[dict] = mapped_column(JSON)


class CrmPool(Base):
    __tablename__ = "crm_pools"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str]
    sort_order: Mapped[int]
    stage_codes: Mapped[list] = mapped_column(JSON)
    enable_sub_status: Mapped[bool]


class CrmStage(Base):
    __tablename__ = "crm_stages"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str]
    sort_order: Mapped[int]
    is_default: Mapped[bool]
    is_won: Mapped[bool]
    auto_record_signed_at: Mapped[bool]
    is_paused: Mapped[bool]
    is_lost: Mapped[bool]
    overdue_exempt: Mapped[bool]
    sub_statuses: Mapped[list] = mapped_column(JSON)


class CrmDictItem(Base):
    __tablename__ = "crm_dict_items"
    dict_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str]
    parent_code: Mapped[str | None]
    sort_order: Mapped[int]
    enabled: Mapped[bool]


class RolePolicy(Base):
    __tablename__ = "role_policies"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str]
    row_scope: Mapped[str]
    company_wide: Mapped[bool]
    visible_from_stages: Mapped[list] = mapped_column(JSON)
    include_paused_if_won: Mapped[bool]
    own_field_policy: Mapped[dict] = mapped_column(JSON)
    other_field_policy: Mapped[dict] = mapped_column(JSON)
    permissions: Mapped[list] = mapped_column(JSON)
    sort_order: Mapped[int]
