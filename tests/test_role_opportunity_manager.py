"""AC1–AC4 对应的主回归套件：opportunity_manager 在会所 A 的全部权限判定。"""

from __future__ import annotations

import pytest

from .support import ALLOWED, DENIED, PROBE, ROLE, assert_denied, assert_status, headers

ALLOWED_IDS = [f"{code}|{scope}" for code, scope in ALLOWED]


# ---------------------------------------------------------------- AC1 正例
@pytest.mark.ac
@pytest.mark.parametrize("code,scope", ALLOWED, ids=ALLOWED_IDS)
def test_allowed_permission_returns_200(client, ids, code, scope):
    """7 个允许项在会所 A 身份下必须 200，且范围与矩阵一致。"""
    response = client.get(f"{PROBE}/{code}", headers=headers(ids))
    assert_status(response, 200, code=code, scope=scope, site="CLUB-A")
    body = response.json()
    assert body["result"] == "allowed", f"角色={ROLE} 权限点={code} 期望 result=allowed 实际={body['result']!r}"
    assert body["scope"] == scope, (
        f"角色={ROLE} 权限点={code} 期望范围={scope} 实际范围={body['scope']!r}"
    )
    assert body["roles"] == [ROLE], (
        f"角色={ROLE} 站点=CLUB-A 期望角色列表=['{ROLE}'] 实际={body['roles']!r}"
    )
    assert body["site"] == "CLUB-A"


# ---------------------------------------------------------------- AC1 反例
@pytest.mark.ac
@pytest.mark.parametrize("code", DENIED)
def test_denied_permission_returns_403(client, ids, code):
    """12 个禁止项必须 403，响应体 error=permission_denied，不泄漏任何记录。"""
    response = client.get(f"{PROBE}/{code}", headers=headers(ids))
    body = assert_denied(response, code=code, site="CLUB-A")
    assert body["reason"] == "not_granted", (
        f"角色={ROLE} 权限点={code} 期望 reason=not_granted 实际={body.get('reason')!r}"
    )


@pytest.mark.ac
@pytest.mark.parametrize("code", [c for c in DENIED if c.endswith(".write") or c in {"crm.member.read", "crm.export"}])
def test_denied_permission_blocks_records_probe(client, ids, code):
    """禁止项的 records 探针同样 403，不给「绕过判定直接取数」留口子。"""
    response = client.get(f"{PROBE}/{code}/records", headers=headers(ids))
    assert_denied(response, code=code, site="CLUB-A")


# ------------------------------------------------- AC2 数据范围：org 9 条 / self 3 条
@pytest.mark.ac
def test_demand_read_org_scope_returns_nine_records(client, ids):
    """会所 A 身份读集团需求：A 本人 3 + A 同事 3 + B 3 = 9 条。"""
    response = client.get(f"{PROBE}/opp.demand.read/records", headers=headers(ids))
    assert_status(response, 200, code="opp.demand.read", scope="org", site="CLUB-A")
    body = response.json()
    assert body["count"] == 9, (
        f"角色={ROLE} 权限点=opp.demand.read 范围=org 期望 count=9 实际={body['count']}"
    )
    keys = [item["record_key"] for item in body["records"]]
    assert keys == sorted(keys), "records 必须按 record_key 稳定排序，便于前后比对"
    by_site = {}
    for item in body["records"]:
        by_site.setdefault(item["site_id"], []).append(item["record_key"])
    assert len(by_site[str(ids.site_a)]) == 6, f"会所 A 应 6 条，实际 {len(by_site[str(ids.site_a)])}"
    assert len(by_site[str(ids.site_b)]) == 3, f"会所 B 应 3 条，实际 {len(by_site[str(ids.site_b)])}"
    assert sum(key.startswith("a-self") for key in keys) == 3
    assert sum(key.startswith("a-peer") for key in keys) == 3
    assert sum(key.startswith("b-") for key in keys) == 3


@pytest.mark.ac
def test_match_write_self_scope_returns_only_own_three(client, ids):
    """opp.match.write 是 self 范围：只能看到本人创建的 3 条。"""
    response = client.get(f"{PROBE}/opp.match.write/records", headers=headers(ids))
    assert_status(response, 200, code="opp.match.write", scope="self", site="CLUB-A")
    body = response.json()
    assert body["scope"] == "self"
    assert body["count"] == 3, (
        f"角色={ROLE} 权限点=opp.match.write 范围=self 期望 count=3 实际={body['count']}"
    )
    assert {item["record_key"] for item in body["records"]} == {
        "a-self-1",
        "a-self-2",
        "a-self-3",
    }
    owners = {item["created_by"] for item in body["records"]}
    assert owners == {str(ids.test_user)}, (
        f"self 范围只应含本人记录，期望 owner={ids.test_user} 实际={owners}"
    )


@pytest.mark.ac
def test_patch_peer_record_returns_404_and_leaves_it_untouched(client, ids):
    """PATCH 同事记录 404（越权不可写），并且原值不变。"""
    target = ids.records["a-peer-1"]
    response = client.patch(
        f"{PROBE}/opp.match.write/records/{target}",
        json={"title": "越权改名"},
        headers=headers(ids),
    )
    assert response.status_code == 404, (
        f"角色={ROLE} 权限点=opp.match.write 目标=同事记录 期望状态码=404 实际={response.status_code} 响应={response.text[:300]}"
    )
    assert response.json()["error"] == "record_not_found"
    listing = client.get(f"{PROBE}/opp.demand.read/records", headers=headers(ids)).json()
    titles = {item["record_key"]: item["title"] for item in listing["records"]}
    assert titles["a-peer-1"] == "会所 A · 同事需求 1", f"越权写入必须失败，实际标题={titles['a-peer-1']!r}"


@pytest.mark.ac
def test_patch_own_record_returns_200(client, ids):
    """同一权限点写本人记录 200，证明 404 来自范围而不是接口不可用。"""
    target = ids.records["a-self-2"]
    response = client.patch(
        f"{PROBE}/opp.match.write/records/{target}",
        json={"title": "本人需求改名"},
        headers=headers(ids),
    )
    assert response.status_code == 200, (
        f"角色={ROLE} 权限点=opp.match.write 目标=本人记录 期望状态码=200 实际={response.status_code} 响应={response.text[:300]}"
    )
    assert response.json()["title"] == "本人需求改名"


# ---------------------------------------------------------------- AC3 opp.assign
@pytest.mark.ac
def test_assign_probe_returns_403_with_permission_denied(client, ids):
    """opp.assign 探针 403，且响应体 error 精确等于 permission_denied。"""
    response = client.get(f"{PROBE}/opp.assign", headers=headers(ids))
    body = assert_denied(response, code="opp.assign", site="CLUB-A")
    assert body == {
        "error": "permission_denied",
        "code": "opp.assign",
        "reason": "not_granted",
    }, f"403 响应体应精确收敛为 error/code/reason，实际={body}"


@pytest.mark.ac
def test_assign_route_returns_403_with_permission_denied(client, ids):
    """真实分配接口同样 403，证明不是只在探针上拦。"""
    response = client.post(
        f"/api/v1/opportunities/{ids.records['a-self-1']}/assign",
        json={"assignee_id": str(ids.peer_user)},
        headers=headers(ids),
    )
    assert response.status_code == 403, (
        f"角色={ROLE} 接口=assign 期望状态码=403 实际={response.status_code} 响应={response.text[:300]}"
    )
    assert response.json()["error"] == "permission_denied"
    assert response.json()["code"] == "opp.assign"


# -------------------------------------------------- AC4 切到会所 B 后全部允许项 403
@pytest.mark.ac
@pytest.mark.parametrize("code,scope", ALLOWED, ids=ALLOWED_IDS)
def test_site_switch_to_b_denies_every_allowed_permission(client, ids, code, scope):
    """X-Site-Id 切到会所 B：被测员工在 B 没有绑定，7 个允许项全部 403。"""
    response = client.get(f"{PROBE}/{code}", headers=headers(ids, site="site_b"))
    body = assert_denied(response, code=code, site="CLUB-B")
    assert body["reason"] == "no_role_binding_at_site", (
        f"角色={ROLE} 站点=CLUB-B 权限点={code} 期望 reason=no_role_binding_at_site 实际={body.get('reason')!r}"
    )


@pytest.mark.parametrize("code,scope", ALLOWED, ids=ALLOWED_IDS)
def test_site_b_user_still_has_the_role_at_b(client, ids, code, scope):
    """对照：会所 B 的员工在 B 有同一角色，7 个允许项仍 200——B 的判定链路没坏。"""
    response = client.get(f"{PROBE}/{code}", headers=headers(ids, user="site_b_user", site="site_b"))
    assert_status(response, 200, code=code, scope=scope, site="CLUB-B")


# ----------------------------------------------------------- 真实路由与探针一致性
def test_real_routes_return_same_counts_as_probe(client, ids):
    """探针不是唯一实现：业务路由返回的条数与探针一致（9 / 3）。"""
    demands = client.get("/api/v1/demands", headers=headers(ids))
    assert demands.status_code == 200, demands.text
    assert demands.json()["count"] == 9
    mine = client.get("/api/v1/opportunities/mine", headers=headers(ids))
    assert mine.status_code == 200, mine.text
    assert mine.json()["count"] == 3
    assert {item["created_by"] for item in mine.json()["items"]} == {str(ids.test_user)}

