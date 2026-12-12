from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CreatedRecord:
    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class User(CreatedRecord, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("btrim(username) <> ''", name="ck_users_username_not_blank"),
        CheckConstraint("btrim(email) <> ''", name="ck_users_email_not_blank"),
        CheckConstraint("role IN ('customer', 'admin')", name="ck_users_role"),
        CheckConstraint("status IN ('active', 'locked')", name="ck_users_status"),
        CheckConstraint("auth_version >= 1", name="ck_users_auth_version"),
        Index(
            "uq_users_username_normalized", text("lower(btrim(username))"), unique=True
        ),
        Index("uq_users_email_normalized", text("lower(btrim(email))"), unique=True),
    )

    username: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(254))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), server_default="customer")
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    auth_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Plan(CreatedRecord, Base):
    __tablename__ = "plans"
    __table_args__ = (
        UniqueConstraint("code", name="uq_plans_code"),
        CheckConstraint("max_devices >= 1", name="ck_plans_max_devices"),
        CheckConstraint("max_accounts >= 0", name="ck_plans_max_accounts"),
        CheckConstraint("max_workers >= 0", name="ck_plans_max_workers"),
        CheckConstraint(
            "device_limit_policy IN ('reject_new', 'replace_oldest')",
            name="ck_plans_device_limit_policy",
        ),
        CheckConstraint(
            """jsonb_typeof(feature_flags) = 'object'
            AND NOT jsonb_path_exists(feature_flags, '$.* ? (@.type() != "boolean")')""",
            name="ck_plans_feature_flags",
        ),
    )

    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    max_devices: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    max_accounts: Mapped[int] = mapped_column(Integer)
    max_workers: Mapped[int] = mapped_column(Integer)
    device_limit_policy: Mapped[str] = mapped_column(
        String(24), server_default="reject_new"
    )
    feature_flags: Mapped[dict[str, bool]] = mapped_column(
        MutableDict.as_mutable(JSONB), server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Subscription(CreatedRecord, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint("expires_at > starts_at", name="ck_subscriptions_expiry"),
        Index(
            "uq_subscriptions_open_user",
            "user_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_subscriptions_user")
    )
    plan_id: Mapped[UUID] = mapped_column(
        ForeignKey("plans.id", name="fk_subscriptions_plan")
    )
    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Device(CreatedRecord, Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_devices_id_user"),
        Index(
            "uq_devices_registered_user_hwid",
            "user_id",
            "hwid_digest",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_devices_user")
    )
    hwid_digest: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(128))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Session(CreatedRecord, Base):
    __tablename__ = "sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["device_id", "user_id"],
            ["devices.id", "devices.user_id"],
            name="fk_sessions_device_user",
        ),
        UniqueConstraint("refresh_token_hash", name="uq_sessions_refresh_token_hash"),
        CheckConstraint("auth_version >= 1", name="ck_sessions_auth_version"),
        CheckConstraint("expires_at > created_at", name="ck_sessions_expiry"),
        CheckConstraint(
            "lease_expires_at >= created_at AND lease_expires_at <= expires_at",
            name="ck_sessions_lease",
        ),
        Index(
            "uq_sessions_unrevoked_device",
            "device_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid)
    device_id: Mapped[UUID] = mapped_column(Uuid)
    auth_version: Mapped[int] = mapped_column(Integer)
    refresh_token_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(64))


class ActivityLog(CreatedRecord, Base):
    __tablename__ = "activity_logs"
    __table_args__ = (
        CheckConstraint(
            "result IN ('success', 'failure')", name="ck_activity_logs_result"
        ),
        CheckConstraint(
            "jsonb_typeof(metadata) = 'object'", name="ck_activity_logs_metadata"
        ),
        Index("ix_activity_logs_subject_created_at", "subject_user_id", "created_at"),
    )

    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", name="fk_activity_logs_actor")
    )
    subject_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", name="fk_activity_logs_subject")
    )
    device_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("devices.id", name="fk_activity_logs_device")
    )
    session_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sessions.id", name="fk_activity_logs_session")
    )
    event_type: Mapped[str] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(16))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    # DeclarativeBase reserves the Python attribute name "metadata".
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", MutableDict.as_mutable(JSONB), server_default=text("'{}'::jsonb")
    )
