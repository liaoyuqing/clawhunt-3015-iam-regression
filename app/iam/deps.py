"""FastAPI 授权依赖：require_permission（固定权限点）与 require_path_permission（探针用）。"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..db import get_session
from .errors import PermissionDenied, UnknownPermission, Unauthenticated
from .matrix import Grant
from .principal import (
    GATEWAY_HEADER,
    SITE_HEADER,
    USER_HEADER,
    Principal,
    resolve_principal,
)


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


def _verify_gateway_token(request: Request) -> None:
    """网关模式：身份头之外必须带 X-Gateway-Token，与配置值常量时间比较。

    服务端未配置令牌时一律 401（不因“没配就放行”退化成公开接口）；错误码只说明
    缺令牌 / 令牌不符 / 服务端未配置，不回显任何一方令牌内容。
    """
    settings = request.app.state.settings
    expected = settings.gateway_token
    presented = request.headers.get(GATEWAY_HEADER, "")
    if not expected:
        raise Unauthenticated(
            "gateway token is not configured on the server",
            reason="gateway_token_not_configured",
        )
    if not presented:
        raise Unauthenticated(
            f"missing header {GATEWAY_HEADER}",
            reason="gateway_token_missing",
        )
    if not hmac.compare_digest(presented, expected):
        raise Unauthenticated(
            f"header {GATEWAY_HEADER} does not match the configured gateway token",
            reason="gateway_token_invalid",
        )


def get_principal(
    request: Request,
    session: Session = Depends(get_session),
) -> Principal:
    settings = request.app.state.settings
    if settings.auth_mode == "gateway":
        _verify_gateway_token(request)
    elif settings.auth_mode == "dev_headers":
        # 双保险：配置层已要求 VF_ALLOW_DEV_HEADERS=1，这里再拒一次绕过配置构造的应用。
        if not settings.allow_dev_headers:
            raise Unauthenticated(
                "identity headers are disabled: dev_headers requires VF_ALLOW_DEV_HEADERS=1"
            )
    else:
        raise Unauthenticated(
            f"unsupported auth_mode: {settings.auth_mode!r}"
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
