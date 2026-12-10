# 关键实现摘录（行号与仓库当前 HEAD 一致）

本文件只做定位与摘录，不重复完整源码。所有行号对应仓库当前提交，可直接 `sed -n '23,36p' app/iam/deps.py` 核对。

当前套件共 95 条：`tests/test_role_opportunity_manager.py` 45 条、`tests/test_iam_contract.py` 23 条、`tests/test_suite_sensitivity.py` 5 条、`tests/test_permission_endpoint_matrix.py` 19 条（r2 端点维度，见 §7）、`tests/test_auth_gateway.py` 3 条（r3 网关认证与 403 收敛，见 §8）。

## 1. 角色矩阵：opportunity_manager 的 7 条授权（`role_matrix.yml:26-38`，13 行）

```yaml
roles:
  opportunity_manager:
    name: 商机经理
    level: site
    description: 会所级商机角色，可读集团需求与基础会员信息，只能改自己名下的需求与撮合记录
    grants:
      - {code: opp.demand.read, scope: org}
      - {code: crm.member.read_basic, scope: org}
      - {code: kb.article.read, scope: org}
      - {code: opp.demand.write, scope: self}
      - {code: opp.match.write, scope: self}
      - {code: event.read, scope: site}
      - {code: ai.assistant.use, scope: self}
```

7 条授权的范围分别是：org 3 条（需求读、基础会员读、知识库读）、self 3 条（需求写、撮合写、AI 助手）、site 1 条（活动读）。

## 2. 12 个禁止项在矩阵里的登记（代表 5 条，`role_matrix.yml` 单行）

19 个权限点全部登记在 `role_matrix.yml:6-24`；禁止项同样登记（否则探针返回 404 而不是 403），但不在任何角色的 grants 里：

| 行号 | 权限点 | 允许范围 |
| --- | --- | --- |
| `role_matrix.yml:9` | `opp.assign` | site / org（登记了范围，但未授权给本角色） |
| `role_matrix.yml:12` | `crm.member.write` | org |
| `role_matrix.yml:15` | `lead.prospect.read` | org |
| `role_matrix.yml:17` | `front.visitor.write` | site |
| `role_matrix.yml:22` | `sys.config.manage` | org |

关键点：`allowed_scopes` 描述“这个权限点本身可以按什么范围使用”，是否授予由 `roles.*.grants` 决定；两者分离，禁止项不会因为“范围合法”而被放行。

## 3. 判定入口（`app/iam/deps.py:30-43`，14 行）

```python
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
```

## 4. 业务路由的声明式依赖（`app/iam/deps.py:97-103`，7 行）

```python
def require_permission(code: str) -> Callable[..., PermissionContext]:
    """业务路由使用：依赖声明式地钉死一个权限点。"""

    def dependency(principal: Principal = Depends(get_principal)) -> PermissionContext:
        return permission_context(principal, code)

    return dependency
```

## 5. 探针路径的权限点（`app/iam/deps.py:106-121`，16 行）

```python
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
```

未登记返回 404（`UnknownPermission`），已登记未授权返回 403；探针与业务路由共用 `permission_context`，不是第二套判定。

## 6. 范围落 SQL（`app/iam/scopes.py:15-25`，11 行）

```python
def scoped_query(principal: Principal, grant: Grant) -> Select[tuple[ProbeRecord]]:
    """org_id 恒等过滤在任何范围之前，跨集团数据不可能出现在结果里。"""
    statement = select(ProbeRecord).where(
        ProbeRecord.org_id == principal.org_id,
        ProbeRecord.deleted_at.is_(None),
    )
    if grant.scope == SCOPE_SITE:
        statement = statement.where(ProbeRecord.site_id == principal.site_id)
    elif grant.scope == SCOPE_SELF:
        statement = statement.where(ProbeRecord.created_by == principal.user_id)
    return statement
```

org 不追加条件（仅集团过滤）；self 用 `created_by` 而不是 `owner_id`，因为“本人名下”的判据是创建者。

## 7. 反向对照（`tests/test_suite_sensitivity.py:23-39` + `:70-80`，28 行）

```python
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
```

```python
def test_removing_demand_read_makes_the_allow_case_fail(app_factory, ids, tmp_path):
    """删掉 opp.demand.read 授权，原来 200 的用例必须 403：允许项断言同样不是恒真。"""

    def mutate(data):
        data["roles"][ROLE]["grants"] = [
            grant for grant in _grants(data) if grant["code"] != "opp.demand.read"
        ]

    _, custom = app_factory(matrix_path=matrix_variant(tmp_path, mutate))
    response = custom.get(f"{PROBE}/opp.demand.read", headers=headers(ids))
    body = assert_denied(response, code="opp.demand.read", site="CLUB-A")
```

加上另外 3 条（`event.read` 放宽到 org 后 6→9 条、`opp.match.write` 放宽到 site 后 PATCH 同事记录 200、运行时矩阵即篡改版），
共 5 条反向对照，保证 7 个允许项与 12 个禁止项的断言都在看判定结果。

## 7. 端点维度：允许项走各自端点、禁止项在 records 端点必须 403

r2 之前，`/records` 只覆盖 5 个允许项，且没有逐条证明 12 个禁止项在 `/records` 上的状态码。本节对应新增的 `tests/test_permission_endpoint_matrix.py`（19 条）。

允许项（`tests/test_permission_endpoint_matrix.py:44-54`，11 行）：4 个有业务路由的权限点走真实端点，另 3 个走权限端点：

```python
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
```

禁止项（`tests/test_permission_endpoint_matrix.py:90-99`，10 行）：显式钉死 403，失败信息里带权限点与实际码，防止 404/405 冒充“被拒”：

```python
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
```

映射表 `REAL_ENDPOINTS`（`:16-21`）只登记 4 个有业务接口的权限点；`crm.member.read_basic`、`kb.article.read`、`ai.assistant.use` 在本单没有业务路由（属 CRM / 知识库 / AI 工单），走权限端点，并额外用 `whoami` 证明这条 grant 真的生效（`:81-87`）。

## 8. 认证默认与 403 收敛（r3）

网关令牌校验（`app/iam/deps.py:46-69`，24 行）：缺失 / 不匹配 / 服务端未配置三种情况都抛 401，且不把任何一方令牌写进响应。

```python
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
```

403 响应体收敛（`app/iam/errors.py:59-66`，8 行）：只回 error / code / reason。

```python
    def to_body(self) -> dict[str, object]:
        """只回 error / code / reason；roles、site、message 一律不出口。"""
        body: dict[str, object] = {"error": self.error_code}
        if self.code is not None:
            body["code"] = self.code
        if self.reason is not None:
            body["reason"] = self.reason
        return body
```

生产禁用联调模式（`app/settings.py:59-68`，10 行）：`VF_APP_ENV=production` 与 `VF_ALLOW_DEV_HEADERS=1` 同时出现即启动失败。

```python
        if self.allow_dev_headers and self.app_env.strip().lower() in PRODUCTION_ENVS:
            raise ValueError(
                "VF_ALLOW_DEV_HEADERS=1 与 VF_APP_ENV=production 不能同时设置："
                "生产环境禁止信任 X-User-Id 头，请改回 gateway 模式并配置 VF_GATEWAY_TOKEN"
            )
        if self.auth_mode == "dev_headers" and not self.allow_dev_headers:
            raise ValueError(
                "auth_mode=dev_headers 必须显式设置 VF_ALLOW_DEV_HEADERS=1；"
                "该模式只用于联调/测试，生产请用默认的 gateway 模式"
            )
```

## 行号速查

| 内容 | 位置 | 行数 |
| --- | --- | --- |
| opportunity_manager 的 7 条授权 | `role_matrix.yml:26-38` | 13 |
| 禁止项登记代表 | `role_matrix.yml:9,12,15,17,22` | 5 |
| permission_context | `app/iam/deps.py:30-43` | 14 |
| require_permission | `app/iam/deps.py:97-103` | 7 |
| require_path_permission | `app/iam/deps.py:106-121` | 16 |
| org/site/self SQL | `app/iam/scopes.py:15-25` | 11 |
| 反向对照 | `tests/test_suite_sensitivity.py:23-39,70-80` | 28 |
| 网关令牌校验 | `app/iam/deps.py:46-69` | 24 |
| 403 响应体 | `app/iam/errors.py:59-66` | 8 |
| 生产禁用 dev_headers | `app/settings.py:59-68` | 10 |
| 端点维度（允许项） | `tests/test_permission_endpoint_matrix.py:44-54` | 11 |
| 端点维度（禁止项 403） | `tests/test_permission_endpoint_matrix.py:90-99` | 10 |
| **合计** | | **157** |
