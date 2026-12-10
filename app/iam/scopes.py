"""数据范围落地：org 全集团、site 本会所、self 仅本人创建。"""

from __future__ import annotations

import uuid

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from ..models import ProbeRecord
from .matrix import SCOPE_SELF, SCOPE_SITE, Grant
from .principal import Principal


def scoped_query(principal: Principal, grant: Grant) -> Select[tuple[ProbeRecord]]:
    """org_id 恒等过滤在任何范围之前，跨集团数据不可能出现在结果里。"""
    statement = select(ProbeRecord).where(
        ProbeRecord.org_id == principal.org_id,
        ProbeRecord.deleted_at.is_(None),
    )
    if grant.scope == SCOPE_SITE:
        statement = statement.where(ProbeRecord.site_id == principal.site_id)
    elif grant.scope == SCOPE_SELF:
        statement = statement.where(ProbeRecord.created_by == principal.user_id)
    return statement


def list_records(session: Session, principal: Principal, grant: Grant) -> list[ProbeRecord]:
    statement = scoped_query(principal, grant).order_by(ProbeRecord.record_key)
    return list(session.scalars(statement))


def find_record(
    session: Session,
    principal: Principal,
    grant: Grant,
    record_id: uuid.UUID,
) -> ProbeRecord | None:
    statement = scoped_query(principal, grant).where(ProbeRecord.id == record_id)
    return session.scalar(statement)
