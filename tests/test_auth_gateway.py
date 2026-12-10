"""r3：认证默认收敛到网关模式，403 响应体不再泄露角色/会所/范围。"""

from __future__ import annotations

import pytest

from app.settings import Settings

from .support import PROBE, TEST_GATEWAY_TOKEN, assert_status, headers


def test_gateway_mode_rejects_missing_token(app_factory, ids):
    """默认 gateway 模式下只有身份头、没有 X-Gateway-Token：401，且正确令牌可 200。"""
    _, gateway = app_factory(
        auth_mode="gateway",
        allow_dev_headers=False,
        gateway_token=TEST_GATEWAY_TOKEN,
    )
    response = gateway.get(f"{PROBE}/opp.demand.read", headers=headers(ids))
    assert response.status_code == 401, (
        f"网关模式缺 X-Gateway-Token 期望 401 实际={response.status_code} 响应体={response.text[:300]}"
    )
    body = response.json()
    assert body["error"] == "unauthenticated"
    assert body["reason"] == "gateway_token_missing"

    # 正向对照：补上正确令牌后同一请求 200，证明 401 来自令牌校验而不是接口故障。
    ok = gateway.get(
        f"{PROBE}/opp.demand.read",
        headers={**headers(ids), "X-Gateway-Token": TEST_GATEWAY_TOKEN},
    )
    assert_status(ok, 200, code="opp.demand.read", scope="org", site="CLUB-A")


def test_gateway_mode_rejects_wrong_token(app_factory, ids):
    """错误令牌 401；服务端未配置令牌同样 401，且响应体不回显任何一方令牌。"""
    _, gateway = app_factory(
        auth_mode="gateway",
        allow_dev_headers=False,
        gateway_token=TEST_GATEWAY_TOKEN,
    )
    wrong = "wrong-" + TEST_GATEWAY_TOKEN
    response = gateway.get(
        f"{PROBE}/opp.demand.read",
        headers={**headers(ids), "X-Gateway-Token": wrong},
    )
    assert response.status_code == 401, (
        f"错误网关令牌期望 401 实际={response.status_code} 响应体={response.text[:300]}"
    )
    body = response.json()
    assert body["reason"] == "gateway_token_invalid"
    assert wrong not in response.text and TEST_GATEWAY_TOKEN not in response.text, (
        f"401 响应体不得回显任何令牌：{response.text[:300]}"
    )

    # 服务端没有配置 VF_GATEWAY_TOKEN 时不能“无令牌即放行”，而是 401。
    _, unconfigured = app_factory(
        auth_mode="gateway",
        allow_dev_headers=False,
        gateway_token="",
    )
    missing_config = unconfigured.get(
        f"{PROBE}/opp.demand.read",
        headers={**headers(ids), "X-Gateway-Token": TEST_GATEWAY_TOKEN},
    )
    assert missing_config.status_code == 401
    assert missing_config.json()["reason"] == "gateway_token_not_configured"


def test_production_rejects_dev_headers_at_startup():
    """production 不允许信任身份头：构造配置即失败；dev_headers 必须显式开启。"""
    with pytest.raises(ValueError) as excinfo:
        Settings(
            database_url="sqlite+pysqlite://",
            app_env="production",
            auth_mode="dev_headers",
            allow_dev_headers=True,
        )
    assert "production" in str(excinfo.value), (
        f"启动失败信息应说明生产禁用 dev_headers，实际={excinfo.value}"
    )

    # 未显式开启 VF_ALLOW_DEV_HEADERS 时同样拒绝，防止默认退化成信任头部。
    with pytest.raises(ValueError):
        Settings(database_url="sqlite+pysqlite://", auth_mode="dev_headers")

    # 生产 + 网关模式是允许的形态。
    production = Settings(
        database_url="sqlite+pysqlite://",
        app_env="production",
        auth_mode="gateway",
        gateway_token="gateway-token-from-env",
    )
    assert production.auth_mode == "gateway" and production.allow_dev_headers is False
