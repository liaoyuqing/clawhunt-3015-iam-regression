"""role_matrix.yml 加载与校验。矩阵是授权真源，加载失败即拒绝启动。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

import yaml

SCOPE_ORG = "org"
SCOPE_SITE = "site"
SCOPE_SELF = "self"
SCOPES: tuple[str, ...] = (SCOPE_SELF, SCOPE_SITE, SCOPE_ORG)
SCOPE_RANK: Mapping[str, int] = {SCOPE_SELF: 1, SCOPE_SITE: 2, SCOPE_ORG: 3}
ROLE_LEVELS: tuple[str, ...] = ("org", "site")

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,3}$")
_ROLE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class MatrixConfigError(ValueError):
    """矩阵配置错误：语法、缺字段、未登记权限点或范围越界。"""


@dataclass(frozen=True)
class PermissionDef:
    code: str
    domain: str
    action: str
    description: str
    allowed_scopes: tuple[str, ...]

    @property
    def writable(self) -> bool:
        return self.action == "write"


@dataclass(frozen=True)
class Grant:
    code: str
    scope: str


@dataclass(frozen=True)
class RoleDef:
    code: str
    name: str
    level: str
    description: str
    grants: Mapping[str, Grant]


@dataclass(frozen=True)
class RoleMatrix:
    version: int
    roles: Mapping[str, RoleDef]
    permissions: Mapping[str, PermissionDef]

    def role(self, code: str) -> RoleDef:
        try:
            return self.roles[code]
        except KeyError as exc:
            raise MatrixConfigError(f"role not defined in matrix: {code}") from exc

    def permission(self, code: str) -> PermissionDef | None:
        return self.permissions.get(code)

    def grants_for(self, role_codes: tuple[str, ...]) -> dict[str, Grant]:
        """多个角色取并集，同一权限点取最宽范围（org > site > self）。"""
        merged: dict[str, Grant] = {}
        for role_code in role_codes:
            for grant in self.role(role_code).grants.values():
                merge_grant(merged, grant)
        return merged

    @classmethod
    def load(cls, path: Path) -> "RoleMatrix":
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise MatrixConfigError(f"role matrix not found: {path}") from exc
        except yaml.YAMLError as exc:
            raise MatrixConfigError(f"role matrix is not valid YAML: {path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise MatrixConfigError("role matrix root must be a mapping")
        version = raw.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise MatrixConfigError("role matrix requires an integer version >= 1")
        permissions = _parse_permissions(raw.get("permissions"))
        roles = _parse_roles(raw.get("roles"), permissions)
        return cls(
            version=version,
            roles=MappingProxyType(roles),
            permissions=MappingProxyType(permissions),
        )


def merge_grant(target: dict[str, Grant], grant: Grant) -> None:
    current = target.get(grant.code)
    if current is None or SCOPE_RANK[grant.scope] > SCOPE_RANK[current.scope]:
        target[grant.code] = grant


def _parse_permissions(raw: Any) -> dict[str, PermissionDef]:
    if not isinstance(raw, list) or not raw:
        raise MatrixConfigError("permissions must be a non-empty list")
    parsed: dict[str, PermissionDef] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise MatrixConfigError(f"permission entry must be a mapping: {item!r}")
        code = str(item.get("code", ""))
        if not _CODE_RE.match(code):
            raise MatrixConfigError(f"invalid permission code: {code!r}")
        if code in parsed:
            raise MatrixConfigError(f"duplicate permission code: {code}")
        scopes = item.get("allowed_scopes")
        if not isinstance(scopes, list) or not scopes:
            raise MatrixConfigError(f"permission {code} requires allowed_scopes")
        unknown = [s for s in scopes if s not in SCOPES]
        if unknown:
            raise MatrixConfigError(f"permission {code} has unknown scopes: {unknown}")
        action = str(item.get("action", ""))
        if not action:
            raise MatrixConfigError(f"permission {code} requires action")
        parsed[code] = PermissionDef(
            code=code,
            domain=str(item.get("domain", "")),
            action=action,
            description=str(item.get("description", "")),
            allowed_scopes=tuple(str(s) for s in scopes),
        )
    return parsed


def _parse_roles(raw: Any, permissions: Mapping[str, PermissionDef]) -> dict[str, RoleDef]:
    if not isinstance(raw, dict) or not raw:
        raise MatrixConfigError("roles must be a non-empty mapping")
    parsed: dict[str, RoleDef] = {}
    for code, item in raw.items():
        code = str(code)
        if not _ROLE_RE.match(code):
            raise MatrixConfigError(f"invalid role code: {code!r}")
        if not isinstance(item, dict):
            raise MatrixConfigError(f"role {code} must be a mapping")
        level = str(item.get("level", ""))
        if level not in ROLE_LEVELS:
            raise MatrixConfigError(f"role {code} has invalid level: {level!r}")
        grants: dict[str, Grant] = {}
        raw_grants = item.get("grants") or []
        if not isinstance(raw_grants, list):
            raise MatrixConfigError(f"role {code} grants must be a list")
        for entry in raw_grants:
            if not isinstance(entry, dict):
                raise MatrixConfigError(f"role {code} grant must be a mapping: {entry!r}")
            perm_code = str(entry.get("code", ""))
            scope = str(entry.get("scope", ""))
            permission = permissions.get(perm_code)
            if permission is None:
                raise MatrixConfigError(
                    f"role {code} grants unregistered permission: {perm_code!r}"
                )
            if scope not in SCOPES:
                raise MatrixConfigError(f"role {code} grant {perm_code} has invalid scope: {scope!r}")
            if scope not in permission.allowed_scopes:
                raise MatrixConfigError(
                    f"role {code} grant {perm_code} uses scope {scope!r}, "
                    f"allowed {list(permission.allowed_scopes)}"
                )
            if perm_code in grants:
                raise MatrixConfigError(f"role {code} grants {perm_code} twice")
            grants[perm_code] = Grant(code=perm_code, scope=scope)
        if not grants:
            raise MatrixConfigError(f"role {code} has no grants")
        parsed[code] = RoleDef(
            code=code,
            name=str(item.get("name", code)),
            level=level,
            description=str(item.get("description", "")),
            grants=MappingProxyType(grants),
        )
    return parsed
