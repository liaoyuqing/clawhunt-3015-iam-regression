"""FastAPI 授权依赖：require_permission（固定权限点）与 require_path_permission（探针用）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..db import get_session
from .errors import PermissionDenied, UnknownPermission, Unauthenticated
from .matrix import Grant
from .principal import SITE_HEADER, USER_HEADER, Principal, resolve_principal


@dataclass(frozen=True)
class PermissionContext:
    principal: Principal
    grant: Grant


def permission_context(principal: Principal, code: str) -> PermissionContext:
    """唯一的判定入口：命中返回范围，未命中 403 并带角色/站点诊断。"""
    grant = principal.grants.get(code)
    if grant is not None:
        return PermissionContext(principal=principal, grant=grant)
    reason = "no_role_binding_at_site" if not principal.role_codes else "not_granted"
    roles = ", ".join(principal.role_codes) or "none"
    raise PermissionDenied(
        f"role(s) {roles} at site {principal.site_code} are not granted {code}",
        reason=reason,
        code=code,
        roles=principal.role_codes,
        site_code=principal.site_code,
    )


def get_principal(
    request: Request,
    session: Session = Depends(get_session),
) -> Principal:
    settings = request.app.state.settings
    if settings.auth_mode != "dev_headers":
        raise Unauthenticated(
            f"identity headers are disabled (auth_mode={settings.auth_mode})"
        )
    return resolve_principal(
        session,
        request.app.state.role_matrix,
        request.headers.get(USER_HEADER),
        request.headers.get(SITE_HEADER),
    )


def require_permission(code: str) -> Callable[..., PermissionContext]:
    """业务路由使用：依赖声明式地钉死一个权限点。"""

    def dependency(principal: Principal = Depends(get_principal)) -> PermissionContext:
        return permission_context(principal, code)

    return dependency


def require_path_permission(param: str = "code") -> Callable[..., PermissionContext]:
    """探针路由使用：权限点来自路径参数，先查矩阵登记再判定授权。"""

    def dependency(
        request: Request,
        principal: Principal = Depends(get_principal),
    ) -> PermissionContext:
        code = request.path_params.get(param)
        if not isinstance(code, str) or request.app.state.role_matrix.permission(code) is None:
            raise UnknownPermission(
                f"permission code is not registered in the matrix: {code!r}",
                code=str(code),
            )
        return permission_context(principal, code)

    return dependency
