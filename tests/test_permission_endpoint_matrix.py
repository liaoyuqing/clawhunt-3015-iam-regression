"""r2 补齐：7 个允许项各走一条非 records 的端点，12 个禁止项在 records 端点必须 403。

评委意见：原套件里 /records 只覆盖 5 个允许项，且没有逐条证明 12 个禁止项在 records 端点的状态码。
本文件只补测试，不改实现。
"""

from __future__ import annotations

import pytest

from .support import ALLOWED, DENIED, PROBE, ROLE, assert_status, headers

ALLOWED_IDS = [f"{code}|{scope}" for code, scope in ALLOWED]

# 本交付已实现的真实业务端点（其余 3 个权限点在本单没有业务接口，属 CRM / 知识库 / AI 工单）。
REAL_ENDPOINTS: dict[str, str] = {
    "opp.demand.read": "GET /api/v1/demands",
    "opp.demand.write": "PATCH /api/v1/demands/{self_record}",
    "opp.match.write": "GET /api/v1/opportunities/mine",
    "event.read": "GET /api/v1/iam/whoami",
}

# 退化到权限端点的 3 个；用例里额外用 whoami 证明授权确实生效（而不是端点缺省放行）。
PROBE_ONLY = {"crm.member.read_basic", "kb.article.read", "ai.assistant.use"}


def _call_real_endpoint(client, ids, code: str):
    if code == "opp.demand.read":
        return client.get("/api/v1/demands", headers=headers(ids))
    if code == "opp.demand.write":
        return client.patch(
            f"/api/v1/demands/{ids.records['a-self-1']}",
            json={"title": "r2 真实端点：本人需求"},
            headers=headers(ids),
        )
    if code == "opp.match.write":
        return client.get("/api/v1/opportunities/mine", headers=headers(ids))
    if code == "event.read":
        return client.get("/api/v1/iam/whoami", headers=headers(ids))
    raise AssertionError(f"{code} 没有真实业务端点，应走权限端点")


@pytest.mark.ac
@pytest.mark.parametrize("code,scope", ALLOWED, ids=ALLOWED_IDS)
def test_allowed_permission_succeeds_on_its_own_endpoint(client, ids, code, scope):
    """7 个允许项各自至少一条非 records 端点正向用例：4 条真实业务路由 + 3 条权限端点。"""
    if code in REAL_ENDPOINTS:
        response = _call_real_endpoint(client, ids, code)
        route = REAL_ENDPOINTS[code]
    else:
        response = client.get(f"{PROBE}/{code}", headers=headers(ids))
        route = f"GET {PROBE}/{code}"

    assert_status(response, 200, code=code, scope=scope, site="CLUB-A")
    body = response.json()

    # 端点各自的语义断言：不能只看状态码。
    if code == "opp.demand.read":
        assert body["count"] == 9, (
            f"角色={ROLE} 端点={route} 期望 count=9 实际={body['count']}"
        )
        assert body["scope"] == "org"
    elif code == "opp.demand.write":
        assert body["title"] == "r2 真实端点：本人需求", (
            f"角色={ROLE} 端点={route} 期望本人记录被改 实际 title={body.get('title')!r}"
        )
        assert body["id"] == str(ids.records["a-self-1"])
    elif code == "opp.match.write":
        assert body["count"] == 3, (
            f"角色={ROLE} 端点={route} 期望本人 3 条 实际={body['count']}"
        )
        assert body["scope"] == "self"
    elif code == "event.read":
        assert body["site_code"] == "CLUB-A"
        assert body["roles"] == [ROLE]
    else:
        assert body["result"] == "allowed", (
            f"角色={ROLE} 权限点={code} 端点={route} 期望 result=allowed 实际={body.get('result')!r}"
        )
        assert body["scope"] == scope
        # 权限端点是 200，但授权必须真的在生效：whoami 里能看到这条 grant。
        whoami = client.get("/api/v1/iam/whoami", headers=headers(ids))
        assert_status(whoami, 200, code="event.read", scope="site", site="CLUB-A")
        grants = {item["code"]: item["scope"] for item in whoami.json()["grants"]}
        assert grants.get(code) == scope, (
            f"角色={ROLE} 站点=CLUB-A 期望 whoami 中 {code}={scope} 实际={grants.get(code)!r}"
        )


@pytest.mark.ac
@pytest.mark.parametrize("code", DENIED)
def test_denied_permission_records_endpoint_is_403(client, ids, code):
    """12 个禁止项在 /records 端点逐条必须是 403，而不是 404/405 之类的「看起来被拒」。"""
    response = client.get(f"{PROBE}/{code}/records", headers=headers(ids))
    actual = response.status_code
    assert actual == 403, (
        f"角色={ROLE} 站点=CLUB-A 权限点={code} 端点=GET {PROBE}/{code}/records "
        f"期望状态码=403（权限判定先于记录查找）实际状态码={actual} 响应体={response.text[:300]}"
    )
    body = response.json()
    assert body.get("error") == "permission_denied", (
        f"角色={ROLE} 权限点={code} 期望 error=permission_denied 实际={body.get('error')!r}"
    )
    assert body.get("code") == code
    assert body.get("reason") == "not_granted", (
        f"角色={ROLE} 权限点={code} 期望 reason=not_granted 实际={body.get('reason')!r}"
    )
    assert "records" not in body, "403 响应体不得携带任何记录"

