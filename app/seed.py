"""种子数据：1 个虚构集团、会所 A/B、5 个虚构员工、9 条探针记录。"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.orm import Session

from .iam.matrix import RoleMatrix
from .models import (
    IamOrg,
    IamPermission,
    IamRole,
    IamRolePermission,
    IamSite,
    IamUser,
    IamUserRole,
    ProbeRecord,
)

_NAMESPACE = uuid.UUID("4b1d9c0e-7a2f-5b3c-9d41-0c5e6f7a8b90")

ORG_KEY = "main"
SITE_A_KEY = "club-a"
SITE_B_KEY = "club-b"
ROLE_OPPORTUNITY_MANAGER = "opportunity_manager"
ROLE_MEMBER_STAFF = "member_staff"

ORG_CODE = "ORG-MAIN"
ORG_NAME = "会员空间平台（虚构集团）"

USER_SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "test",
        "employee_no": "E-1001",
        "display_name": "商机测试员（虚构）",
        "binding": (ROLE_OPPORTUNITY_MANAGER, SITE_A_KEY),
    },
    {
        "key": "peer",
        "employee_no": "E-1002",
        "display_name": "同会所同事（虚构）",
        "binding": (ROLE_OPPORTUNITY_MANAGER, SITE_A_KEY),
    },
    {
        "key": "site_b",
        "employee_no": "E-1003",
        "display_name": "会所 B 商机经理（虚构）",
        "binding": (ROLE_OPPORTUNITY_MANAGER, SITE_B_KEY),
    },
    {
        "key": "staff",
        "employee_no": "E-1004",
        "display_name": "会员专员（虚构）",
        "binding": (ROLE_MEMBER_STAFF, None),
    },
    {
        "key": "outsider",
        "employee_no": "E-1005",
        "display_name": "未授权员工（虚构）",
        "binding": None,
    },
)

RECORD_SPECS: tuple[dict[str, Any], ...] = (
    {"key": "a-self-1", "site": SITE_A_KEY, "owner": "test", "title": "会所 A · 本人需求 1", "amount_cents": 120000},
    {"key": "a-self-2", "site": SITE_A_KEY, "owner": "test", "title": "会所 A · 本人需求 2", "amount_cents": 240000},
    {"key": "a-self-3", "site": SITE_A_KEY, "owner": "test", "title": "会所 A · 本人需求 3", "amount_cents": 360000},
    {"key": "a-peer-1", "site": SITE_A_KEY, "owner": "peer", "title": "会所 A · 同事需求 1", "amount_cents": 150000},
    {"key": "a-peer-2", "site": SITE_A_KEY, "owner": "peer", "title": "会所 A · 同事需求 2", "amount_cents": 260000},
    {"key": "a-peer-3", "site": SITE_A_KEY, "owner": "peer", "title": "会所 A · 同事需求 3", "amount_cents": 370000},
    {"key": "b-1", "site": SITE_B_KEY, "owner": "site_b", "title": "会所 B · 需求 1", "amount_cents": 180000},
    {"key": "b-2", "site": SITE_B_KEY, "owner": "site_b", "title": "会所 B · 需求 2", "amount_cents": 280000},
    {"key": "b-3", "site": SITE_B_KEY, "owner": "site_b", "title": "会所 B · 需求 3", "amount_cents": 380000},
)

SITE_SPECS: tuple[tuple[str, str, str], ...] = (
    (SITE_A_KEY, "CLUB-A", "会所 A（虚构）"),
    (SITE_B_KEY, "CLUB-B", "会所 B（虚构）"),
)

TABLE_ORDER: tuple[type, ...] = (
    ProbeRecord,
    IamUserRole,
    IamRolePermission,
    IamUser,
    IamSite,
    IamRole,
    IamPermission,
    IamOrg,
)


def stable_id(kind: str, key: str) -> uuid.UUID:
    """确定性 id：测试无需查库即可拼出站点/用户/记录主键。"""
    return uuid.uuid5(_NAMESPACE, f"{kind}:{key}")


def org_id() -> uuid.UUID:
    return stable_id("org", ORG_KEY)


def site_id(key: str) -> uuid.UUID:
    return stable_id("site", key)


def user_id(employee_no: str) -> uuid.UUID:
    return stable_id("user", employee_no)


def record_id(key: str) -> uuid.UUID:
    return stable_id("probe_record", key)


def binding_id(employee_no: str, role_code: str, site_key: str | None) -> uuid.UUID:
    return stable_id("user_role", f"{employee_no}:{role_code}:{site_key or 'org'}")


def _insert_rows(session: Session, rows: list[tuple[type, list[dict[str, Any]]]]) -> None:
    """每张表一条多值 INSERT，避免逐行往返（远程库上这是主要的耗时来源）。"""
    for model, items in rows:
        if items:
            session.execute(insert(model), items)


def _build_rows(matrix: RoleMatrix) -> list[tuple[type, list[dict[str, Any]]]]:
    org = {"id": org_id(), "code": ORG_CODE, "name": ORG_NAME}
    sites = [
        {
            "id": site_id(key),
            "org_id": org_id(),
            "code": code,
            "name": name,
            "timezone": "Asia/Shanghai",
        }
        for key, code, name in SITE_SPECS
    ]
    roles = [
        {
            "code": code,
            "name": role.name,
            "level": role.level,
            "description": role.description,
            "builtin": True,
        }
        for code, role in matrix.roles.items()
    ]
    permissions = [
        {
            "code": code,
            "domain": permission.domain,
            "action": permission.action,
            "description": permission.description,
        }
        for code, permission in matrix.permissions.items()
    ]
    grants = [
        {"role_code": code, "permission_code": grant.code, "scope": grant.scope}
        for code, role in matrix.roles.items()
        for grant in role.grants.values()
    ]
    users = [
        {
            "id": user_id(spec["employee_no"]),
            "org_id": org_id(),
            "employee_no": spec["employee_no"],
            "display_name": spec["display_name"],
            "status": "active",
        }
        for spec in USER_SPECS
    ]
    user_roles = []
    for spec in USER_SPECS:
        binding = spec["binding"]
        if binding is None:
            continue
        role_code, site_key = binding
        user_roles.append(
            {
                "id": binding_id(spec["employee_no"], role_code, site_key),
                "user_id": user_id(spec["employee_no"]),
                "role_code": role_code,
                "site_id": site_id(site_key) if site_key else None,
            }
        )
    owners = {spec["key"]: user_id(spec["employee_no"]) for spec in USER_SPECS}
    records = [
        {
            "id": record_id(spec["key"]),
            "org_id": org_id(),
            "site_id": site_id(spec["site"]),
            "record_key": spec["key"],
            "title": spec["title"],
            "stage": "open",
            "amount_cents": spec["amount_cents"],
            "owner_id": owners[spec["owner"]],
            "created_by": owners[spec["owner"]],
        }
        for spec in RECORD_SPECS
    ]
    return [
        (IamOrg, [org]),
        (IamSite, sites),
        (IamRole, roles),
        (IamPermission, permissions),
        (IamRolePermission, grants),
        (IamUser, users),
        (IamUserRole, user_roles),
        (ProbeRecord, records),
    ]


def _truncate_all(session: Session) -> None:
    """清空本单 8 张表；PostgreSQL 用一条 TRUNCATE，SQLite 回退逐表 DELETE。"""
    bind = session.get_bind()
    names = ", ".join(model.__tablename__ for model in TABLE_ORDER)
    if bind.dialect.name == "postgresql":
        session.execute(text(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE"))
        return
    for model in TABLE_ORDER:
        session.execute(delete(model))


def _fresh(session: Session, matrix: RoleMatrix) -> None:
    _insert_rows(session, _build_rows(matrix))
    session.flush()


def _sync_matrix(session: Session, matrix: RoleMatrix) -> None:
    """CLI 重复执行时把矩阵镜像追平（增量 upsert）。"""
    for code, permission in matrix.permissions.items():
        row = session.get(IamPermission, code)
        if row is None:
            session.add(
                IamPermission(
                    code=code,
                    domain=permission.domain,
                    action=permission.action,
                    description=permission.description,
                )
            )
        else:
            row.domain = permission.domain
            row.action = permission.action
            row.description = permission.description
    for code, role in matrix.roles.items():
        row = session.get(IamRole, code)
        if row is None:
            session.add(
                IamRole(
                    code=code,
                    name=role.name,
                    level=role.level,
                    description=role.description,
                )
            )
        else:
            row.name = role.name
            row.level = role.level
            row.description = role.description
    session.flush()
    session.execute(delete(IamRolePermission))
    _insert_rows(
        session,
        [
            (
                IamRolePermission,
                [
                    {"role_code": code, "permission_code": grant.code, "scope": grant.scope}
                    for code, role in matrix.roles.items()
                    for grant in role.grants.values()
                ],
            )
        ],
    )
    session.flush()


def _top_up(session: Session, matrix: RoleMatrix) -> None:
    """库非空时补齐缺行并追平矩阵，保证 seed 可重复执行。"""
    existing_sites = set(session.scalars(select(IamSite.id)))
    missing_sites = [
        {"id": site_id(key), "org_id": org_id(), "code": code, "name": name, "timezone": "Asia/Shanghai"}
        for key, code, name in SITE_SPECS
        if site_id(key) not in existing_sites
    ]
    _insert_rows(session, [(IamSite, missing_sites)])
    _sync_matrix(session, matrix)
    existing_users = set(session.scalars(select(IamUser.id)))
    missing_users = [
        {
            "id": user_id(spec["employee_no"]),
            "org_id": org_id(),
            "employee_no": spec["employee_no"],
            "display_name": spec["display_name"],
            "status": "active",
        }
        for spec in USER_SPECS
        if user_id(spec["employee_no"]) not in existing_users
    ]
    _insert_rows(session, [(IamUser, missing_users)])
    existing_bindings = set(session.scalars(select(IamUserRole.id)))
    missing_bindings = []
    for spec in USER_SPECS:
        binding = spec["binding"]
        if binding is None:
            continue
        role_code, site_key = binding
        key = binding_id(spec["employee_no"], role_code, site_key)
        if key in existing_bindings:
            continue
        missing_bindings.append(
            {
                "id": key,
                "user_id": user_id(spec["employee_no"]),
                "role_code": role_code,
                "site_id": site_id(site_key) if site_key else None,
            }
        )
    _insert_rows(session, [(IamUserRole, missing_bindings)])
    existing_records = set(session.scalars(select(ProbeRecord.id)))
    owners = {spec["key"]: user_id(spec["employee_no"]) for spec in USER_SPECS}
    missing_records = [
        {
            "id": record_id(spec["key"]),
            "org_id": org_id(),
            "site_id": site_id(spec["site"]),
            "record_key": spec["key"],
            "title": spec["title"],
            "stage": "open",
            "amount_cents": spec["amount_cents"],
            "owner_id": owners[spec["owner"]],
            "created_by": owners[spec["owner"]],
        }
        for spec in RECORD_SPECS
        if record_id(spec["key"]) not in existing_records
    ]
    _insert_rows(session, [(ProbeRecord, missing_records)])
    session.flush()


def seed(session: Session, matrix: RoleMatrix) -> dict[str, int]:
    """幂等种子：空库一次批量写入，非空库只补缺。"""
    if session.get(IamOrg, org_id()) is None:
        _fresh(session, matrix)
    else:
        _top_up(session, matrix)
    session.commit()
    return counts(session)


def reset(session: Session, matrix: RoleMatrix, with_counts: bool = False) -> dict[str, int]:
    """重建种子：一条 TRUNCATE + 每表一条 INSERT；只动本单 schema 内的对象。"""
    _truncate_all(session)
    _fresh(session, matrix)
    session.commit()
    return counts(session) if with_counts else {}


def counts(session: Session) -> dict[str, int]:
    """一次查询取全部计数，避免 8 次往返。"""
    labels = {
        "orgs": IamOrg,
        "sites": IamSite,
        "users": IamUser,
        "user_roles": IamUserRole,
        "roles": IamRole,
        "permissions": IamPermission,
        "grants": IamRolePermission,
        "records": ProbeRecord,
    }
    statement = select(
        *[
            select(func.count()).select_from(model).scalar_subquery().label(name)
            for name, model in labels.items()
        ]
    )
    row = session.execute(statement).one()
    return {name: int(value) for name, value in zip(labels, row)}


def main() -> int:
    from .db import ensure_database_schema, make_engine, make_session_factory
    from .settings import Settings

    settings = Settings.from_env()
    engine = make_engine(settings)
    ensure_database_schema(engine, settings.db_schema)
    matrix = RoleMatrix.load(settings.role_matrix_path)
    factory = make_session_factory(engine)
    with factory() as session:
        report = seed(session, matrix)
        server_version = (
            session.scalar(text("select version()"))
            if engine.dialect.name == "postgresql"
            else f"sqlite {session.scalar(text('select sqlite_version()'))}"
        )
        extensions = []
        if engine.dialect.name == "postgresql":
            extensions = list(
                session.scalars(
                    text("select extname || ' ' || extversion from pg_extension order by extname")
                )
            )
    print(
        json.dumps(
            {
                "database": settings.redacted_database_url(),
                "schema": settings.db_schema or "(default)",
                "server_version": server_version,
                "extensions": extensions,
                "matrix_version": matrix.version,
                "counts": report,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
