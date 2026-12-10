"""数据模型。业务表统一带 id/org_id/site_id/created_at/created_by/updated_at/deleted_at。"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampsMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class OrgScopedMixin:
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("iam_org.id"), nullable=False, index=True
    )


class IamOrg(TimestampsMixin, Base):
    __tablename__ = "iam_org"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class IamSite(OrgScopedMixin, TimestampsMixin, Base):
    __tablename__ = "iam_site"
    __table_args__ = (UniqueConstraint("org_id", "code"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")


class IamUser(OrgScopedMixin, TimestampsMixin, Base):
    __tablename__ = "iam_user"
    __table_args__ = (UniqueConstraint("org_id", "employee_no"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    employee_no: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")


class IamRole(TimestampsMixin, Base):
    """角色目录，与 role_matrix.yml 保持镜像；运行时授权以矩阵为准。"""

    __tablename__ = "iam_role"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class IamPermission(TimestampsMixin, Base):
    __tablename__ = "iam_permission"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class IamRolePermission(TimestampsMixin, Base):
    __tablename__ = "iam_role_permission"

    role_code: Mapped[str] = mapped_column(
        String(64), ForeignKey("iam_role.code"), primary_key=True
    )
    permission_code: Mapped[str] = mapped_column(
        String(64), ForeignKey("iam_permission.code"), primary_key=True
    )
    scope: Mapped[str] = mapped_column(String(8), nullable=False)


class IamUserRole(TimestampsMixin, Base):
    """站点级绑定 site_id 非空，集团级绑定 site_id 为空。"""

    __tablename__ = "iam_user_role"
    __table_args__ = (UniqueConstraint("user_id", "role_code", "site_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("iam_user.id"), nullable=False, index=True
    )
    role_code: Mapped[str] = mapped_column(
        String(64), ForeignKey("iam_role.code"), nullable=False
    )
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_site.id"), nullable=True, index=True
    )


class ProbeRecord(TimestampsMixin, OrgScopedMixin, Base):
    """探针记录：同一张表既承载「需求」也承载「撮合」，靠 record_key 前缀区分。"""

    __tablename__ = "probe_record"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    site_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("iam_site.id"), nullable=False, index=True
    )
    record_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    stage: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("iam_user.id"), nullable=False
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_user.id"), nullable=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("iam_user.id"), nullable=False
    )


Index("ix_iam_user_role_user_site", IamUserRole.user_id, IamUserRole.site_id)
