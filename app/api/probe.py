"""权限探针。仅在 VF_ENABLE_PROBE=1 时挂载，生产默认关闭。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_session
from ..iam.deps import PermissionContext, require_path_permission
from ..iam.errors import ProbeMethodNotAllowed, RecordNotFound
from ..iam.scopes import find_record, list_records
from .schemas import record_payload

router = APIRouter(prefix="/__probe__", tags=["probe"])


class ProbeRecordPatch(BaseModel):
    title: str = Field(min_length=1, max_length=120)


@router.get("/{code}")
def probe_permission(code: str, ctx: PermissionContext = Depends(require_path_permission())) -> dict[str, Any]:
    """返回该角色在当前站点对该权限点的判定结果（未命中时由依赖抛 403）。"""
    return {
        "code": ctx.grant.code,
        "scope": ctx.grant.scope,
        "site": ctx.principal.site_code,
        "roles": list(ctx.principal.role_codes),
        "user": str(ctx.principal.user_id),
        "result": "allowed",
    }


@router.get("/{code}/records")
def probe_records(
    code: str,
    ctx: PermissionContext = Depends(require_path_permission()),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list_records(session, ctx.principal, ctx.grant)
    return {
        "code": ctx.grant.code,
        "scope": ctx.grant.scope,
        "site": ctx.principal.site_code,
        "count": len(rows),
        "records": [record_payload(row) for row in rows],
    }


@router.patch("/{code}/records/{record_id}")
def probe_update_record(
    code: str,
    record_id: uuid.UUID,
    payload: ProbeRecordPatch,
    request: Request,
    ctx: PermissionContext = Depends(require_path_permission()),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """写探针：范围外的记录一律 404（不区分「不存在」与「无权」，避免探测）。"""
    permission = request.app.state.role_matrix.permission(code)
    if permission is None or not permission.writable:
        raise ProbeMethodNotAllowed(
            f"probe PATCH only supports write permissions, {code} is {permission.action if permission else 'unknown'}",
            code=code,
        )
    row = find_record(session, ctx.principal, ctx.grant, record_id)
    if row is None:
        raise RecordNotFound(
            f"record {record_id} is not visible to user {ctx.principal.user_id} at site {ctx.principal.site_code}",
            code=code,
            site_code=ctx.principal.site_code,
        )
    row.title = payload.title
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return record_payload(row)
