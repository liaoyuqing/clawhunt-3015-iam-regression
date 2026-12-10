"""真实业务路由：矩阵在代码里以 require_permission 声明，探针只是同一判定的观测口。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_session
from ..iam.deps import PermissionContext, require_permission
from ..iam.errors import RecordNotFound
from ..iam.scopes import find_record, list_records
from .schemas import record_payload

router = APIRouter(prefix="/api/v1", tags=["opportunity"])


class DemandPatch(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class AssignRequest(BaseModel):
    assignee_id: uuid.UUID


@router.get("/demands")
def list_demands(
    ctx: PermissionContext = Depends(require_permission("opp.demand.read")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list_records(session, ctx.principal, ctx.grant)
    return {
        "count": len(rows),
        "scope": ctx.grant.scope,
        "items": [record_payload(row) for row in rows],
    }


@router.patch("/demands/{record_id}")
def update_demand(
    record_id: uuid.UUID,
    payload: DemandPatch,
    ctx: PermissionContext = Depends(require_permission("opp.demand.write")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = find_record(session, ctx.principal, ctx.grant, record_id)
    if row is None:
        raise RecordNotFound(
            f"demand {record_id} is not editable by user {ctx.principal.user_id}",
            code="opp.demand.write",
            site_code=ctx.principal.site_code,
        )
    row.title = payload.title
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return record_payload(row)


@router.get("/opportunities/mine")
def my_opportunities(
    ctx: PermissionContext = Depends(require_permission("opp.match.write")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    rows = list_records(session, ctx.principal, ctx.grant)
    return {
        "count": len(rows),
        "scope": ctx.grant.scope,
        "items": [record_payload(row) for row in rows],
    }


@router.post("/opportunities/{record_id}/assign")
def assign_opportunity(
    record_id: uuid.UUID,
    payload: AssignRequest,
    ctx: PermissionContext = Depends(require_permission("opp.assign")),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = find_record(session, ctx.principal, ctx.grant, record_id)
    if row is None:
        raise RecordNotFound(
            f"opportunity {record_id} is not visible for assignment",
            code="opp.assign",
            site_code=ctx.principal.site_code,
        )
    row.assigned_to = payload.assignee_id
    row.stage = "assigned"
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return {"id": str(row.id), "assigned_to": str(row.assigned_to), "stage": row.stage}


@router.get("/iam/whoami")
def whoami(ctx: PermissionContext = Depends(require_permission("event.read"))) -> dict[str, Any]:
    """排障入口：返回当前站点生效的角色与权限范围（不含任何凭据）。"""
    principal = ctx.principal
    return {
        "user_id": str(principal.user_id),
        "org_id": str(principal.org_id),
        "site_id": str(principal.site_id),
        "site_code": principal.site_code,
        "roles": list(principal.role_codes),
        "grants": [
            {"code": grant.code, "scope": grant.scope}
            for grant in sorted(principal.grants.values(), key=lambda item: item.code)
        ],
    }
