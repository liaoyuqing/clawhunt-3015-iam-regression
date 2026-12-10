# 关键实现摘录（行号与仓库当前 HEAD 一致）

本文件只做定位与摘录，不重复完整源码。所有行号对应仓库当前提交，可直接 `sed -n '23,36p' app/iam/deps.py` 核对。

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

## 3. 判定入口（`app/iam/deps.py:23-36`，14 行）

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

## 4. 业务路由的声明式依赖（`app/iam/deps.py:56-62`，7 行）

```python
def require_permission(code: str) -> Callable[..., PermissionContext]:
    """业务路由使用：依赖声明式地钉死一个权限点。"""

    def dependency(principal: Principal = Depends(get_principal)) -> PermissionContext:
        return permission_context(principal, code)

    return dependency
```

## 5. 探针路径的权限点（`app/iam/deps.py:65-80`，16 行）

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

## 行号速查

| 内容 | 位置 | 行数 |
| --- | --- | --- |
| opportunity_manager 的 7 条授权 | `role_matrix.yml:26-38` | 13 |
| 禁止项登记代表 | `role_matrix.yml:9,12,15,17,22` | 5 |
| permission_context | `app/iam/deps.py:23-36` | 14 |
| require_permission | `app/iam/deps.py:56-62` | 7 |
| require_path_permission | `app/iam/deps.py:65-80` | 16 |
| org/site/self SQL | `app/iam/scopes.py:15-25` | 11 |
| 反向对照 | `tests/test_suite_sensitivity.py:23-39,70-80` | 28 |
| **合计** | | **94** |
