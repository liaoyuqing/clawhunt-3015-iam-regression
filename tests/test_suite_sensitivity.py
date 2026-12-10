"""反向对照：故意改坏矩阵，确认断言真的在看授权判定，而不是恒真。"""

from __future__ import annotations

import pytest

from .support import ALLOWED, PROBE, ROLE, assert_denied, headers, matrix_variant


def _grants(data):
    return data["roles"][ROLE]["grants"]


def _set_scope(data, code, scope):
    for grant in data["permissions"]:
        if grant["code"] == code and scope not in grant["allowed_scopes"]:
            grant["allowed_scopes"].append(scope)
    for grant in _grants(data):
        if grant["code"] == code:
            grant["scope"] = scope


def test_granting_opp_assign_flips_both_probe_and_real_route(app_factory, ids, tmp_path):
    """补一条 opp.assign 授权后，同一个身份立刻 200：说明 403 是判定结果，不是接口缺省拒绝。"""

    def mutate(data):
        _grants(data).append({"code": "opp.assign", "scope": "site"})

    application, custom = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    assert application.state.role_matrix.roles[ROLE].grants["opp.assign"].scope == "site"
    probe = custom.get(f"{PROBE}/opp.assign", headers=headers(ids))
    assert probe.status_code == 200, probe.text
    real = custom.post(
        f"/api/v1/opportunities/{ids.records['a-self-1']}/assign",
        json={"assignee_id": str(ids.peer_user)},
        headers=headers(ids),
    )
    assert real.status_code == 200, real.text
    assert real.json()["stage"] == "assigned"


def test_broadening_event_read_to_org_changes_the_record_set(app_factory, ids, tmp_path):
    """把 event.read 从 site 放宽到 org，条数应从 6 变 9：证明条数断言跟着范围走。"""

    def mutate(data):
        _set_scope(data, "event.read", "org")

    _, custom = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    body = custom.get(f"{PROBE}/event.read/records", headers=headers(ids)).json()
    assert body["scope"] == "org"
    assert body["count"] == 9, f"放宽到 org 后应看到 9 条，实际 {body['count']}"


def test_broadening_match_write_to_site_lets_peer_record_be_patched(app_factory, ids, tmp_path):
    """把 opp.match.write 放宽到 site，PATCH 同事记录不再 404：证明 self 范围真的在拦。"""

    def mutate(data):
        _set_scope(data, "opp.match.write", "site")

    _, custom = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    response = custom.patch(
        f"{PROBE}/opp.match.write/records/{ids.records['a-peer-1']}",
        json={"title": "放宽后可以改同事记录"},
        headers=headers(ids),
    )
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "放宽后可以改同事记录"


def test_removing_demand_read_makes_the_allow_case_fail(app_factory, ids, tmp_path):
    """删掉 opp.demand.read 授权，原来 200 的用例必须 403：允许项断言同样不是恒真。"""

    def mutate(data):
        data["roles"][ROLE]["grants"] = [
            grant for grant in _grants(data) if grant["code"] != "opp.demand.read"
        ]

    _, custom = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    response = custom.get(f"{PROBE}/opp.demand.read", headers=headers(ids))
    body = assert_denied(response, code="opp.demand.read", site="CLUB-A")
    assert body["reason"] == "not_granted"
    whoami = custom.get("/api/v1/iam/whoami", headers=headers(ids)).json()
    assert {item["code"] for item in whoami["grants"]} == {code for code, _ in ALLOWED} - {"opp.demand.read"}


def test_tampered_matrix_is_the_one_actually_loaded(app_factory, ids, tmp_path):
    """whoami 直读运行时矩阵：改动确实进了应用状态，而不是只改了文件。"""

    def mutate(data):
        _grants(data).append({"code": "opp.assign", "scope": "org"})

    application, _ = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    assert set(application.state.role_matrix.roles[ROLE].grants) == {code for code, _ in ALLOWED} | {
        "opp.assign"
    }
