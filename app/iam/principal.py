"""请求主体解析：认证（谁）→ 站点上下文（在哪）→ 角色绑定（凭什么）。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import IamSite, IamUser, IamUserRole
from .errors import PermissionDenied, SiteContextRequired, Unauthenticated
from .matrix import Grant, RoleMatrix, merge_grant

USER_HEADER = "X-User-Id"
SITE_HEADER = "X-Site-Id"
GATEWAY_HEADER = "X-Gateway-Token"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    display_name: str
    site_id: uuid.UUID
    site_code: str
    role_codes: tuple[str, ...]
    grants: Mapping[str, Grant]

    def grant(self, code: str) -> Grant | None:
        return self.grants.get(code)

    @property
    def permission_codes(self) -> tuple[str, ...]:
        return tuple(sorted(self.grants))


def _parse_uuid(raw: str | None, header: str) -> uuid.UUID:
    if not raw:
        raise Unauthenticated(f"missing header {header}")
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError) as exc:
        raise Unauthenticated(f"header {header} is not a uuid: {raw!r}") from exc


def resolve_principal(
    session: Session,
    matrix: RoleMatrix,
    user_id_raw: str | None,
    site_id_raw: str | None,
) -> Principal:
    """认证失败 401，站点不可用 403；任一步失败都不进入授权判定。"""
    user_id = _parse_uuid(user_id_raw, USER_HEADER)
    user = session.get(IamUser, user_id)
    if user is None or user.deleted_at is not None:
        raise Unauthenticated(f"unknown user: {user_id}")
    if user.status != "active":
        raise Unauthenticated(f"user is not active: {user_id}")
    if not site_id_raw:
        raise SiteContextRequired(f"missing header {SITE_HEADER}")
    site_id = _parse_uuid(site_id_raw, SITE_HEADER)
    site = session.get(IamSite, site_id)
    if site is None or site.deleted_at is not None or site.org_id != user.org_id:
        raise PermissionDenied(
            f"site {site_id} is not available to the user",
            reason="unknown_site",
            site_code=None,
        )
    bindings = session.scalars(
        select(IamUserRole).where(
            IamUserRole.user_id == user.id,
            IamUserRole.deleted_at.is_(None),
            (IamUserRole.site_id == site.id) | (IamUserRole.site_id.is_(None)),
        )
    ).all()
    role_codes = tuple(sorted({binding.role_code for binding in bindings}))
    grants: dict[str, Grant] = {}
    for role_code in role_codes:
        role = matrix.roles.get(role_code)
        if role is None:
            raise PermissionDenied(
                f"role {role_code} bound to user {user.employee_no} is not defined in the matrix",
                reason="role_not_in_matrix",
                roles=role_codes,
                site_code=site.code,
            )
        for grant in role.grants.values():
            merge_grant(grants, grant)
    return Principal(
        user_id=user.id,
        org_id=user.org_id,
        display_name=user.display_name,
        site_id=site.id,
        site_code=site.code,
        role_codes=role_codes,
        grants=MappingProxyType(grants),
    )
