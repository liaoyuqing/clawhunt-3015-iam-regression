"""用例共享常量与断言辅助：失败信息固定打印角色、站点、权限点、期望与实际。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml
from httpx import Response

REPO_ROOT = Path(__file__).resolve().parents[1]

ROLE = "opportunity_manager"

# 允许项：7 个，范围取自需求矩阵。
ALLOWED: tuple[tuple[str, str], ...] = (
    ("opp.demand.read", "org"),
    ("crm.member.read_basic", "org"),
    ("kb.article.read", "org"),
    ("opp.demand.write", "self"),
    ("opp.match.write", "self"),
    ("event.read", "site"),
    ("ai.assistant.use", "self"),
)

# 禁止项：12 个。
DENIED: tuple[str, ...] = (
    "opp.assign",
    "crm.member.read",
    "crm.member.write",
    "crm.contact.read_sensitive",
    "crm.export",
    "lead.prospect.read",
    "lead.prospect.write",
    "front.visitor.write",
    "event.manage",
    "dash.exec.read",
    "iam.user.read",
    "sys.config.manage",
)

PROBE = "/__probe__"

# 测试专用网关令牌：只是夹具常量，生产令牌从 VF_GATEWAY_TOKEN 读取，二者无关。
TEST_GATEWAY_TOKEN = "test-gateway-token-not-a-real-secret"


def headers(ids: Any, user: str = "test_user", site: str = "site_a") -> dict[str, str]:
    return {
        "X-User-Id": str(getattr(ids, user)),
        "X-Site-Id": str(getattr(ids, site)),
    }


def failure_context(
    *,
    code: str,
    scope: str | None,
    site: str,
    expected: int,
    actual: int,
    body: str,
    role: str = ROLE,
) -> str:
    return (
        f"角色={role} 站点={site} 权限点={code} 范围={scope or '-'} "
        f"期望状态码={expected} 实际状态码={actual} 响应体={body[:300]}"
    )


def assert_status(
    response: Response,
    expected: int,
    *,
    code: str,
    scope: str | None,
    site: str,
    role: str = ROLE,
) -> None:
    actual = response.status_code
    assert actual == expected, failure_context(
        code=code,
        scope=scope,
        site=site,
        expected=expected,
        actual=actual,
        body=response.text,
        role=role,
    )


def matrix_variant(tmp_path: Path, mutate: Callable[[dict[str, Any]], None]) -> Path:
    """复制正式矩阵并施加一处改动，用于证明断言对配置变化敏感（反向对照）。"""
    data = yaml.safe_load((REPO_ROOT / "role_matrix.yml").read_text(encoding="utf-8"))
    mutate(data)
    target = tmp_path / "role_matrix.variant.yml"
    target.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return target


def assert_denied(response: Response, *, code: str, site: str, role: str = ROLE) -> dict[str, Any]:
    assert_status(response, 403, code=code, scope=None, site=site, role=role)
    body = response.json()
    assert body.get("error") == "permission_denied", (
        f"角色={role} 站点={site} 权限点={code} 期望 error=permission_denied "
        f"实际={body.get('error')!r} 响应体={response.text[:300]}"
    )
    assert body.get("code") == code, (
        f"角色={role} 站点={site} 期望回显 code={code} 实际={body.get('code')!r}"
    )
    # r3：403 只回 error/code/reason，角色、会所、范围、message 都不许出口。
    unexpected = set(body) - {"error", "code", "reason"}
    assert not unexpected, (
        f"角色={role} 站点={site} 权限点={code} 403 响应体只允许 error/code/reason，"
        f"多出字段={sorted(unexpected)} 响应体={response.text[:300]}"
    )
    assert "records" not in body, f"403 响应体不得携带记录：{response.text[:300]}"
    return body
