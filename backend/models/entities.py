"""SQLAlchemy entities. Business authorization belongs to core.rbac."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.clock import utc_now
from backend.core.database import Base
from backend.models.enums import (
    CustomerStage,
    CustomerType,
    DeliveryStatus,
    FollowupMethod,
    FollowupResult,
    Priority,
    Role,
    SourceChannel,
)


def enum_type(enum_class: type, name: str) -> SAEnum:
    return SAEnum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


def new_id() -> str:
    return str(uuid4())


customer_collaborators = Table(
    "customer_collaborators",
    Base.metadata,
    Column(
        "customer_id",
        ForeignKey("customers.customer_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id",
        ForeignKey("users.user_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Index("ix_customer_collaborators_user_id", "user_id"),
)


class Department(Base):
    __tablename__ = "departments"

    department_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("departments.department_id"), index=True
    )

    parent: Mapped[Department | None] = relationship(
        remote_side="Department.department_id", back_populates="children"
    )
    children: Mapped[list[Department]] = relationship(back_populates="parent")
    users: Mapped[list[User]] = relationship(back_populates="department")


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    job_title: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(enum_type(Role, "user_role"), index=True)
    department_id: Mapped[str] = mapped_column(
        ForeignKey("departments.department_id"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    department: Mapped[Department] = relationship(back_populates="users")
    collaborated_customers: Mapped[list[Customer]] = relationship(
        secondary=customer_collaborators, back_populates="collaborators"
    )


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(
            "estimated_amount IS NULL OR estimated_amount > 0",
            name="ck_customer_positive_estimated_amount",
        ),
        CheckConstraint(
            "need_support = 0 OR "
            "(support_detail IS NOT NULL AND length(trim(support_detail)) > 0)",
            name="ck_customer_support_detail",
        ),
        Index("ix_customers_support_assignment", "need_support", "support_assignee_id"),
    )

    customer_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_name: Mapped[str] = mapped_column(String(200), index=True)
    customer_type: Mapped[CustomerType] = mapped_column(
        enum_type(CustomerType, "customer_type"), index=True
    )
    contact_name: Mapped[str] = mapped_column(String(100))
    contact_info: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date, default=lambda: utc_now().date())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), index=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), index=True)
    department_id: Mapped[str] = mapped_column(
        ForeignKey("departments.department_id"), index=True
    )
    source_channel: Mapped[SourceChannel] = mapped_column(
        enum_type(SourceChannel, "source_channel"), index=True
    )
    stage: Mapped[CustomerStage] = mapped_column(
        enum_type(CustomerStage, "customer_stage"), index=True
    )
    priority: Mapped[Priority] = mapped_column(enum_type(Priority, "customer_priority"))
    estimated_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    delivery_status: Mapped[DeliveryStatus | None] = mapped_column(enum_type(DeliveryStatus, "delivery_status"))
    high_priority_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    high_priority_note: Mapped[str | None] = mapped_column(Text)
    contract_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    signed_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    received_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    need_support: Mapped[bool] = mapped_column(Boolean, default=False)
    support_detail: Mapped[str | None] = mapped_column(Text)
    support_assignee_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    last_followup_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    next_followup_at: Mapped[date | None] = mapped_column(Date, index=True)
    remark: Mapped[str | None] = mapped_column(Text)

    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    created_by: Mapped[User] = relationship(foreign_keys=[created_by_id])
    department: Mapped[Department] = relationship()
    support_assignee: Mapped[User | None] = relationship(foreign_keys=[support_assignee_id])
    collaborators: Mapped[list[User]] = relationship(
        secondary=customer_collaborators, back_populates="collaborated_customers"
    )
    followup_logs: Mapped[list[FollowupLog]] = relationship(
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="desc(FollowupLog.followup_date)",
    )


class FollowupLog(Base):
    __tablename__ = "followup_logs"
    __table_args__ = (Index("ix_followup_customer_date", "customer_id", "followup_date"),)

    log_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id", ondelete="CASCADE")
    )
    operator_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), index=True)
    followup_date: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    followup_method: Mapped[FollowupMethod] = mapped_column(
        enum_type(FollowupMethod, "followup_method")
    )
    content: Mapped[str] = mapped_column(Text)
    result: Mapped[FollowupResult] = mapped_column(enum_type(FollowupResult, "followup_result"))
    next_plan: Mapped[str | None] = mapped_column(String(500))
    next_followup_at: Mapped[date | None] = mapped_column(Date)
    # Preserve historical stage labels even if they no longer exist on the master.
    stage_after: Mapped[str | None] = mapped_column(String(24))

    customer: Mapped[Customer] = relationship(back_populates="followup_logs")
    operator: Mapped[User] = relationship()


class CustomerPaymentLog(Base):
    __tablename__ = "customer_payment_logs"
    __table_args__ = (Index("ix_payment_owner_date", "owner_id", "recorded_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    delta_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
