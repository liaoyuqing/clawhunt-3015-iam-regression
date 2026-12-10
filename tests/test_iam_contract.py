"""矩阵、镜像与判定链路的契约测试：证明 403 来自授权判定，而不是 404/错误角色。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app import seed
from app.iam.matrix import MatrixConfigError, RoleMatrix
from app.models import IamRolePermission, ProbeRecord

from .support import ALLOWED, DENIED, PROBE, REPO_ROOT, ROLE, assert_denied, headers, matrix_variant

DENIED_SET = set(DENIED)


def _matrix() -> RoleMatrix:
    return RoleMatrix.load(REPO_ROOT / "role_matrix.yml")


# ------------------------------------------------------------------ 矩阵自身
def test_matrix_grants_match_the_required_allow_list():
    matrix = _matrix()
    role = matrix.roles[ROLE]
    assert role.level == "site", f"角色 {ROLE} 应为站点级，实际 level={role.level}"
    actual = {code: grant.scope for code, grant in role.grants.items()}
    assert actual == dict(ALLOWED), (
        f"角色={ROLE} 期望授权={dict(ALLOWED)} 实际授权={actual}"
    )


def test_every_denied_code_is_registered_but_not_granted():
    """13 个禁止项必须都登记在矩阵里：否则拿到的是 404 unknown_permission，掩盖了 403。"""
    matrix = _matrix()
    role = matrix.roles[ROLE]
    for code in DENIED:
        assert matrix.permission(code) is not None, f"禁止项 {code} 未登记，判定会退化成 404"
        assert code not in role.grants, f"禁止项 {code} 意外出现在 {ROLE} 的授权里"


def test_no_granted_code_is_a_prefix_of_a_denied_code():
    """crm.member.read_basic 已授权时，crm.member.read 不能靠前缀匹配放行。"""
    matrix = _matrix()
    granted = set(matrix.roles[ROLE].grants)
    for denied in DENIED:
        for allowed in granted:
            assert allowed != denied
            assert not denied.startswith(allowed + "."), f"{denied} 会被 {allowed} 的前缀匹配误放行"


def test_matrix_rejects_unregistered_grant(tmp_path):
    def mutate(data):
        data["roles"][ROLE]["grants"].append({"code": "opp.not_registered", "scope": "self"})

    path = matrix_variant(tmp_path, mutate)
    with pytest.raises(MatrixConfigError):
        RoleMatrix.load(path)


def test_matrix_rejects_scope_outside_permission_catalog(tmp_path):
    def mutate(data):
        for grant in data["roles"][ROLE]["grants"]:
            if grant["code"] == "opp.match.write":
                grant["scope"] = "site"

    path = matrix_variant(tmp_path, mutate)
    with pytest.raises(MatrixConfigError):
        RoleMatrix.load(path)


def test_db_mirror_matches_matrix(app):
    matrix = app.state.role_matrix
    with app.state.session_factory() as session:
        rows = session.execute(
            select(
                IamRolePermission.role_code,
                IamRolePermission.permission_code,
                IamRolePermission.scope,
            )
        ).all()
    actual = {(role, code, scope) for role, code, scope in rows}
    expected = {
        (role_code, grant.code, grant.scope)
        for role_code, role in matrix.roles.items()
        for grant in role.grants.values()
    }
    assert actual == expected, f"DB 镜像与矩阵不一致：多出={actual - expected} 缺失={expected - actual}"


# ------------------------------------------------------------ 身份与站点前置条件
def test_unknown_user_is_401(client, ids):
    response = client.get(
        f"{PROBE}/opp.demand.read",
        headers={"X-User-Id": str(uuid.uuid4()), "X-Site-Id": str(ids.site_a)},
    )
    assert response.status_code == 401, response.text
    assert response.json()["error"] == "unauthenticated"


def test_missing_user_header_is_401(client, ids):
    response = client.get(f"{PROBE}/opp.demand.read", headers={"X-Site-Id": str(ids.site_a)})
    assert response.status_code == 401, response.text
    assert response.json()["error"] == "unauthenticated"


def test_missing_site_header_is_400(client, ids):
    response = client.get(f"{PROBE}/opp.demand.read", headers={"X-User-Id": str(ids.test_user)})
    assert response.status_code == 400, response.text
    assert response.json()["error"] == "site_context_required"


def test_site_outside_the_org_is_403_unknown_site(client, ids):
    response = client.get(f"{PROBE}/opp.demand.read", headers=headers(ids, site="random_site"))
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["error"] == "permission_denied"
    assert body["reason"] == "unknown_site", f"期望 reason=unknown_site 实际={body.get('reason')!r}"
    assert set(body) == {"error", "reason"}, f"unknown_site 也只回 error/reason，实际={body}"


def test_user_without_any_binding_is_denied_with_reason(client, ids):
    response = client.get(f"{PROBE}/opp.demand.read", headers=headers(ids, user="outsider"))
    body = assert_denied(response, code="opp.demand.read", site="CLUB-A")
    assert body["reason"] == "no_role_binding_at_site"
    assert "roles" not in body, "没有任何绑定时不应回显角色列表"


def test_denied_body_does_not_leak_records(client, ids):
    response = client.get(f"{PROBE}/crm.member.read/records", headers=headers(ids))
    assert response.status_code == 403
    assert "records" not in response.json(), "403 响应体不应携带任何记录"


# ------------------------------------------------------------------ 判定链路细节
def test_unknown_permission_code_is_404_not_403(client, ids):
    response = client.get(f"{PROBE}/opp.definitely_not_registered", headers=headers(ids))
    assert response.status_code == 404, response.text
    assert response.json()["error"] == "unknown_permission"


def test_probe_route_can_be_disabled(app_factory, ids):
    application, custom_client = app_factory(enable_probe_route=False)
    assert application.state.settings.enable_probe_route is False
    response = custom_client.get(f"{PROBE}/opp.demand.read", headers=headers(ids))
    assert response.status_code == 404, "关闭探针后 /__probe__ 不应存在"
    assert custom_client.get("/healthz").json()["probe_route"] is False


def test_patch_probe_rejects_read_permissions_with_405(client, ids):
    response = client.patch(
        f"{PROBE}/opp.demand.read/records/{ids.records['a-self-1']}",
        json={"title": "不该生效"},
        headers=headers(ids),
    )
    assert response.status_code == 405, response.text
    assert response.json()["error"] == "probe_method_not_supported"


def test_patch_probe_rejects_unknown_record_with_404(client, ids):
    response = client.patch(
        f"{PROBE}/opp.match.write/records/{uuid.uuid4()}",
        json={"title": "不存在的记录"},
        headers=headers(ids),
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"] == "record_not_found"


def test_soft_deleted_record_is_not_visible(app, client, ids):
    with app.state.session_factory() as session:
        session.add(
            ProbeRecord(
                id=uuid.uuid4(),
                org_id=ids.org_id,
                site_id=ids.site_a,
                record_key="a-deleted-1",
                title="已删除需求（不应出现）",
                stage="open",
                amount_cents=1000,
                owner_id=ids.test_user,
                created_by=ids.test_user,
                deleted_at=datetime.now(timezone.utc),
            )
        )
        session.commit()
    body = client.get(f"{PROBE}/opp.demand.read/records", headers=headers(ids)).json()
    assert body["count"] == 9, f"软删记录不应计入，期望 9 实际 {body['count']}"
    assert all(item["record_key"] != "a-deleted-1" for item in body["records"])


def test_site_scope_returns_only_current_site(client, ids):
    body = client.get(f"{PROBE}/event.read/records", headers=headers(ids)).json()
    assert body["scope"] == "site"
    assert body["count"] == 6, f"event.read 在会所 A 应看到 A 的 6 条，实际 {body['count']}"
    assert {item["site_id"] for item in body["records"]} == {str(ids.site_a)}
    other = client.get(
        f"{PROBE}/event.read/records", headers=headers(ids, user="site_b_user", site="site_b")
    ).json()
    assert other["count"] == 3


def test_other_role_is_judged_by_its_own_grants(client, ids):
    """对照组：集团级 member_staff 拿不到 opp.demand.read，但能读基础会员档案。"""
    denied = client.get(f"{PROBE}/opp.demand.read", headers=headers(ids, user="staff_user"))
    body = assert_denied(denied, code="opp.demand.read", site="CLUB-A", role="member_staff")
    assert body == {
        "error": "permission_denied",
        "code": "opp.demand.read",
        "reason": "not_granted",
    }, f"对照组 403 也不回显角色，实际={body}"
    allowed = client.get(f"{PROBE}/crm.member.read_basic/records", headers=headers(ids, user="staff_user"))
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["count"] == 9


def test_whoami_lists_the_same_seven_grants(client, ids):
    response = client.get("/api/v1/iam/whoami", headers=headers(ids))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["roles"] == [ROLE]
    assert body["site_code"] == "CLUB-A"
    actual = {item["code"]: item["scope"] for item in body["grants"]}
    assert actual == dict(ALLOWED), f"whoami 授权与矩阵不一致：{actual}"


def test_real_write_route_enforces_self_scope(client, ids):
    """真实 PATCH /api/v1/demands/{id} 与探针同源：写同事记录 404，写本人 200。"""
    peer = client.patch(
        f"/api/v1/demands/{ids.records['a-peer-2']}",
        json={"title": "越权改名"},
        headers=headers(ids),
    )
    assert peer.status_code == 404, peer.text
    assert peer.json()["error"] == "record_not_found"
    own = client.patch(
        f"/api/v1/demands/{ids.records['a-self-3']}",
        json={"title": "本人需求 3（已更新）"},
        headers=headers(ids),
    )
    assert own.status_code == 200, own.text
    assert own.json()["title"] == "本人需求 3（已更新）"


def test_health_and_ready_endpoints(client):
    health = client.get("/healthz")
    assert health.status_code == 200, health.text
    assert health.json()["status"] == "ok"
    ready = client.get("/readyz")
    assert ready.status_code == 200, ready.text
    body = ready.json()
    assert body["status"] == "ready"
    assert body["records"] == 9 and body["users"] == 5 and body["sites"] == 2, body


def test_seed_is_idempotent(app):
    """重复 seed 不新增行：CLI 可反复执行。"""
    with app.state.session_factory() as session:
        first = seed.seed(session, app.state.role_matrix)
    with app.state.session_factory() as session:
        second = seed.seed(session, app.state.role_matrix)
    assert first == second, f"重复 seed 计数变化：{first} -> {second}"
    assert second["records"] == 9 and second["users"] == 5
