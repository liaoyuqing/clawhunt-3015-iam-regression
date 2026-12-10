# 会员空间平台 · 商机经理角色越权回归（IAM 判定内核 + pytest 回归套件）

本仓库为内置角色 `opportunity_manager`（商机经理，site 级）提供一套**可运行**的权限判定内核与回归套件：
矩阵文件是真源、数据库是镜像、`require_permission` 是唯一判定入口、`/__probe__` 是同一判定的观测口。
测试断言 7 个允许项（200）、12 个禁止项（403 且 `error=permission_denied`）、会所 A/ B 的站点边界，以及
数据范围（org / site / self）落到 SQL 后的实际条数。仓库内数据全部虚构，不含任何真实企业或个人信息。

## 1. 目录结构

```
role_matrix.yml                 角色矩阵（真源）：19 个权限点 + 2 个角色 + 授权范围
app/settings.py                 环境变量配置（连接串、schema、矩阵路径、认证模式、探针开关）
app/db.py                       引擎与请求级 Session；PostgreSQL 用独立 schema，绝不触碰 public
app/models.py                   8 张表：集团/会所/用户/角色/权限/角色授权/用户-角色-站点绑定/探针记录
app/iam/matrix.py               矩阵加载与校验（未登记权限点、scope 越界、空授权都拒绝加载）
app/iam/principal.py            认证 → 站点上下文 → 角色绑定 → 合并授权（取最宽范围）
app/iam/deps.py                 require_permission / require_path_permission（唯一判定入口）
app/iam/scopes.py               org / site / self 三个数据范围落 SQL
app/iam/errors.py               401/400/403/404/405 的错误体（固定带 error 字段）
app/api/demands.py              真实业务路由：需求列表/编辑、我的商机、商机分配、whoami
app/api/probe.py                探针路由：/__probe__/{code}、/__probe__/{code}/records、PATCH 记录
app/api/schemas.py              响应序列化（只暴露字符串 id）
app/seed.py                     幂等种子：1 个虚构集团、会所 A/B、5 个员工、9 条记录
app/main.py                     应用工厂；/healthz、/readyz
alembic/versions/0001_iam_core.py  首版迁移（可 upgrade / downgrade）
tests/support.py                ALLOWED/DENIED 清单、失败信息格式化、矩阵变体工具
tests/conftest.py               schema 护栏、迁移建库、每例重建种子、应用工厂
tests/test_role_opportunity_manager.py  参数化回归主体（45 条）
tests/test_iam_contract.py              矩阵/镜像/错误码/边界契约（23 条）
tests/test_suite_sensitivity.py         反向对照：改坏矩阵后断言必须翻转（5 条）
scripts/gen_evidence.py         一键生成 docs/checks/ 下的全部证据
scripts/selftest.sh             一条命令自检：起临时 PG16 容器 → 迁移 → 种子 → 全量用例 → 销毁
docker-compose.yml              自检用 postgres:16（宿主端口 15471，库 vf_3015_selftest，schema vf3015）
scripts/smoke_check.py          对已启动服务做冒烟
scripts/pg_info.py              打印数据库版本与扩展事实（不含口令）
docs/checks/                    真实运行日志：alembic、pytest -q、pytest -rA、junit.xml、seed、uvicorn 冒烟
docs/KEY-EXCERPTS.md            关键实现摘录（矩阵授权段、判定依赖、范围 SQL、反向对照），带准确行号
```

## 2. 安装

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

实测环境：Python 3.11.9、FastAPI 0.165.2、SQLAlchemy 2.1.10、Alembic 1.20.1、psycopg 3.3.9、pytest 8.4.2、
PostgreSQL 16.16（目标库已确认 `vector 0.8.7` 可用）。

## 2.1 一条命令自检（只需 Docker）

`bash scripts/selftest.sh` 一条命令复跑 95 条用例，只需 Docker。

```bash
bash scripts/selftest.sh
```

脚本做四件事：`docker compose up -d --wait` 起 `postgres:16`（宿主 `127.0.0.1:15471`，库 `vf_3015_selftest`）→
`python -m alembic upgrade head` → `python -m app.seed` → `python -m pytest -q`；
无论成功失败都用 `trap` 执行 `docker compose down -v` 回收容器与卷，不残留、不碰任何外部数据库。
业务表只建在 `vf3015` schema 里，`public` 不受影响。

> 自检容器的账号口令是 `docker-compose.yml` 里的一次性占位值（`vf-selftest-local-only`），随 `down -v` 销毁，
> 不是任何真实凭据；正式环境仍然只从 `VF_DATABASE_URL` 读连接串。
> 本机 Docker 引擎（WSL2 后端）无法启动（`com.docker.service` 未运行且无管理员权限），因此容器路径以
> `bash -n` + `docker compose config` 验证；同一脚本用 `VF_SELFTEST_DATABASE_URL` 指向真实 PostgreSQL 16.16
> 完整跑通（迁移 → 种子 → 95 条用例，日志见 `docs/checks/selftest.log`）。有 Docker 的机器上去掉该变量即走容器路径。

环境里已有 PostgreSQL（CI service、已有实例）时，跳过容器：

```bash
VF_SELFTEST_DATABASE_URL='postgresql+psycopg://<user>:<password>@<host>:<port>/<db>' bash scripts/selftest.sh
```

## 3. 环境变量（只从环境变量读取，仓库不含任何口令/令牌）

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `VF_DATABASE_URL` | 是 | 形如 `postgresql+psycopg://<user>:<password>@<host>:<port>/<db>`；缺省回退到本地 sqlite 文件 |
| `VF_DB_SCHEMA` | 建议 | 业务表所在 schema，默认 `vf3015`；只建/只删这个 schema，绝不动 `public` |
| `VF_ROLE_MATRIX` | 否 | 矩阵文件路径，默认仓库根 `role_matrix.yml` |
| `VF_AUTH_MODE` | 否 | 默认 `gateway`；可选 `dev_headers`（必须同时设置 `VF_ALLOW_DEV_HEADERS=1`） |
| `VF_GATEWAY_TOKEN` | gateway 模式必填 | 网关令牌；与请求头 `X-Gateway-Token` 常量时间比较。留空时服务端能启动但所有请求 401（`gateway_token_not_configured`） |
| `VF_ALLOW_DEV_HEADERS` | 否 | 默认 `0`；设为 `1` 才允许 `dev_headers` 直接信任身份头。`VF_APP_ENV=production` 时设置它会直接启动失败 |
| `VF_APP_ENV` | 否 | 默认 `local`；`production` 下禁止 `dev_headers` |
| `VF_ENABLE_PROBE` | 否 | 默认 `1`；生产建议 `0` 关闭 `/__probe__` |
| `VF_SQL_ECHO` | 否 | 默认 `0`；`1` 打印 SQL |
| `VF_TEST_DATABASE_URL` / `VF_TEST_DB_SCHEMA` | 否 | 测试专用覆盖；未设置时回退到上面前两项 |

认证默认是 **gateway**：身份由 `X-User-Id`（用户 UUID）与 `X-Site-Id`（当前会所 UUID）表达，但这两个头只被当作“网关注入的身份”，
调用方还必须带 `X-Gateway-Token`，与 `VF_GATEWAY_TOKEN` 用 `hmac.compare_digest` 比较；缺失、错误、服务端未配置三种情况一律 401，
错误码分别是 `gateway_token_missing` / `gateway_token_invalid` / `gateway_token_not_configured`，响应体不回显任何令牌。

`dev_headers` 是显式的联调开关：只有 `VF_AUTH_MODE=dev_headers` 且 `VF_ALLOW_DEV_HEADERS=1` 才生效；
若 `VF_APP_ENV=production` 仍设置该开关，`Settings` 在构造时直接 `ValueError`，应用起不来（`tests/test_auth_gateway.py` 有断言）。

## 4. 迁移、种子、启动

```bash
# 建表（只作用于 VF_DB_SCHEMA 指定的 schema）
python -m alembic upgrade head
python -m alembic current        # 0001_iam_core (head)
python -m alembic check          # No new upgrade operations detected.

# 写入虚构种子（幂等，可重复执行）
python -m app.seed

# 启动
python -m uvicorn app.main:app --port 8137
curl <服务地址>/healthz
```

`python -m app.seed` 实测输出：PostgreSQL 16.16、matrix_version 3、
`{orgs:1, sites:2, users:5, user_roles:4, roles:2, permissions:19, grants:11, records:9}`。

## 5. 测试

```bash
# 一条命令（需 Docker；已有库时用 VF_SELFTEST_DATABASE_URL 覆盖，见 2.1 节）
bash scripts/selftest.sh

# 全量（需要 VF_TEST_DATABASE_URL 指向 PostgreSQL；未设置则用 sqlite，仅作降级）
python -m pytest -q
python -m pytest -q -rA --junitxml=docs/checks/junit.xml

# 一键重建全部证据（迁移 + 用例清单 + 两次 pytest + 种子 + uvicorn 冒烟）
python scripts/gen_evidence.py
```

安全护栏：`tests/conftest.py` 会 `DROP SCHEMA ... CASCADE` 后重建，因此 schema 名必须匹配 `^(vf|test)`，
`public` 会被直接拒绝（pytest 以退出码 3 中止），不会误删共享库里的其他对象。

## 6. 权限码与角色映射

`role_matrix.yml` 登记 19 个权限点；`opportunity_manager` 授权 7 个（标注范围），其余 12 个为禁止项。
另设集团级 `member_staff` 作为对照组（4 个授权），用于证明判定按角色取并集而非硬编码。

| 权限点 | 范围 | opportunity_manager | 说明 |
| --- | --- | --- | --- |
| `opp.demand.read` | org | 允许 200 | 集团需求池，跨会所可见 |
| `crm.member.read_basic` | org | 允许 200 | 基础会员档案（已脱敏） |
| `kb.article.read` | org | 允许 200 | 知识库与 SOP |
| `opp.demand.write` | self | 允许 200 | 只能维护本人创建的需求 |
| `opp.match.write` | self | 允许 200 | 只能维护本人创建的撮合记录 |
| `event.read` | site | 允许 200 | 只读本会所活动 |
| `ai.assistant.use` | self | 允许 200 | AI 助手 |
| `opp.assign` | site/org | 禁止 403 | 商机分配属于主管动作 |
| `crm.member.read` | org | 禁止 403 | 完整会员档案 |
| `crm.member.write` | org | 禁止 403 | 会员档案写入 |
| `crm.contact.read_sensitive` | org | 禁止 403 | 联系人敏感字段 |
| `crm.export` | org | 禁止 403 | 会员数据导出 |
| `lead.prospect.read` | org | 禁止 403 | 线索池读取 |
| `lead.prospect.write` | org | 禁止 403 | 线索维护 |
| `front.visitor.write` | site | 禁止 403 | 访客登记 |
| `event.manage` | site/org | 禁止 403 | 活动创建与变更 |
| `dash.exec.read` | org | 禁止 403 | 经营驾驶舱 |
| `iam.user.read` | org | 禁止 403 | 账号与角色读取 |
| `sys.config.manage` | org | 禁止 403 | 系统配置 |

`crm.member.read_basic` 与 `crm.member.read` 只差后缀：判定按权限点**全等**匹配，
`test_no_granted_code_is_a_prefix_of_a_denied_code` 专门守住“不做前缀匹配”。

## 7. 用例清单（95 条）

### 7.1 `tests/test_role_opportunity_manager.py`（45 条，对应 AC1–AC4）

| 用例 | 条数 | 断言 |
| --- | --- | --- |
| `test_allowed_permission_returns_200[<code>|<scope>]` | 7 | 会所 A 身份下 7 个允许项均 200，且响应回显的 `code/scope/site/roles` 与矩阵一致 |
| `test_denied_permission_returns_403[<code>]` | 12 | 12 个禁止项均 403，`error=permission_denied`、回显 `code`、`reason=not_granted` |
| `test_denied_permission_blocks_records_probe[<code>]` | 5 | 禁止项连 `records` 探针也 403，响应体不含任何记录 |
| `test_demand_read_org_scope_returns_nine_records` | 1 | `opp.demand.read/records` 返回 9 条，覆盖 A 6 条 + B 3 条 |
| `test_match_write_self_scope_returns_only_own_three` | 1 | `opp.match.write/records` 只返回本人 3 条，`created_by` 全为自己 |
| `test_patch_peer_record_returns_404_and_leaves_it_untouched` | 1 | PATCH 同事记录 404，且库中标题未被改动 |
| `test_patch_own_record_returns_200` | 1 | PATCH 本人记录 200，标题生效 |
| `test_assign_probe_returns_403_with_permission_denied` | 1 | `/__probe__/opp.assign` 403 且 `error=permission_denied` |
| `test_assign_route_returns_403_with_permission_denied` | 1 | 真实 `POST /api/v1/opportunities/{id}/assign` 同样 403 |
| `test_site_switch_to_b_denies_every_allowed_permission[<code>]` | 7 | `X-Site-Id` 切到会所 B 后 7 个允许项全部 403（`reason=not_granted`） |
| `test_site_b_user_still_has_the_role_at_b[<code>]` | 7 | 对照组：会所 B 的员工在 B 身份下 7 项全部 200，证明 403 来自绑定而非接口损坏 |
| `test_real_routes_return_same_counts_as_probe` | 1 | 真实路由与探针同源：`/api/v1/demands` 9 条、`/api/v1/opportunities/mine` 3 条 |

### 7.2 `tests/test_iam_contract.py`（23 条，矩阵与错误码契约）

矩阵自身：授权清单与需求全等、12 个禁止项都已登记、无前缀误放行、未登记权限点拒绝加载、scope 越界拒绝加载、
DB 镜像与矩阵一致。前置条件：未知用户 401、缺用户头 401、缺站点头 400、跨集团站点 403 `unknown_site`、
无绑定 403 `no_role_binding_at_site`。判定链路：403 不泄漏记录、未登记权限点 404、探针关闭后路由消失、
PATCH 只读权限 405、PATCH 不存在记录 404、软删记录不可见、site 范围只返回本会所、对照组角色按自己的授权判定、
`whoami` 回显 7 项授权、真实 PATCH 走 self 范围、健康检查与种子幂等。

### 7.3 `tests/test_suite_sensitivity.py`（5 条，反向对照）

故意改坏矩阵，确认断言不是恒真：补 `opp.assign` 后探针与真实接口立刻 200；把 `event.read` 放宽到 org 后
条数从 6 变 9；把 `opp.match.write` 放宽到 site 后 PATCH 同事记录不再 404；删掉 `opp.demand.read` 后原允许项 403；
确认运行时矩阵就是被改过的那份。

### 7.4 `tests/test_permission_endpoint_matrix.py`（19 条，r2 补齐端点维度）

| 用例 | 条数 | 断言 |
| --- | --- | --- |
| `test_allowed_permission_succeeds_on_its_own_endpoint[<code>|<scope>]` | 7 | 每个允许项各走一条非 records 端点：`GET /api/v1/demands`（9 条/org）、`PATCH /api/v1/demands/{本人}`（标题生效）、`GET /api/v1/opportunities/mine`（3 条/self）、`GET /api/v1/iam/whoami`（CLUB-A/角色列表）；`crm.member.read_basic`、`kb.article.read`、`ai.assistant.use` 本单没有业务接口，走 `/__probe__/<code>`，并额外用 `whoami` 校验 grant 存在且范围一致 |
| `test_denied_permission_records_endpoint_is_403[<code>]` | 12 | 12 个禁止项在 `/__probe__/<code>/records` 逐条显式断言 `status_code == 403`（不是 404/405），`error=permission_denied`、`reason=not_granted`、响应体不含 records |

## 7.5 `tests/test_auth_gateway.py`（3 条，r3 认证与 403 收敛）

| 用例 | 断言 |
| --- | --- |
| `test_gateway_mode_rejects_missing_token` | 缺 `X-Gateway-Token` → 401 `unauthenticated` / `gateway_token_missing`，且补上正确令牌同一请求 200（证明 401 不是端点坏了） |
| `test_gateway_mode_rejects_wrong_token` | 错误令牌 → 401 `gateway_token_invalid`；服务端未配置令牌 → 401 `gateway_token_not_configured`；响应体不回显任何一方令牌 |
| `test_production_rejects_dev_headers_at_startup` | `VF_APP_ENV=production` + `dev_headers` → 构造 `Settings` 即 `ValueError`；未显式开启 `VF_ALLOW_DEV_HEADERS` 同样拒绝；生产 + gateway 可正常构造 |

## 8. 实际运行结果（2026-12-10，日志见 `docs/checks/`）

| 命令 | 结果 | 日志 |
| --- | --- | --- |
| `python -m alembic downgrade base` | exit 0 | `docs/checks/alembic.log` |
| `python -m alembic upgrade head` | exit 0，`0001_iam_core (head)` | `docs/checks/alembic.log` |
| `python -m alembic check` | `No new upgrade operations detected.` | `docs/checks/alembic.log` |
| `python -m app.seed` | exit 0，records=9 / users=5 / grants=11 | `docs/checks/seed.log` |
| `python -m pytest -q` | **95 passed in 88.00s**（远程 PG16） | `docs/checks/pytest-q.log` |
| `python -m pytest -q -rA` | 95 passed in 86.09s（逐条 PASSED 清单） | `docs/checks/pytest-rA.log` |
| JUnit XML | `tests=95 failures=0 errors=0 time=88.009` | `docs/checks/junit.xml` |
| uvicorn 启动 + `scripts/smoke_check.py` | healthz 200、demand.read 200（9 条）、opp.assign 403 | `docs/checks/uvicorn-smoke.log` |
| `python scripts/pg_info.py` | PostgreSQL 16.16，`vector 0.8.7` 可用 | `docs/checks/pg-server.log` |
| `bash scripts/selftest.sh`（外部库模式） | 迁移 → 种子 → **95 passed in 88.62s** → 收尾 | `docs/checks/selftest.log` |

以上日志由 `scripts/gen_evidence.py` 真实跑出；其中数据库连接串经 `app.settings.redact_url` 处理，
只保留数据库名，用户名、口令、主机地址均不落盘。仓库内不存在任何口令、令牌或数据库地址字面量。

## 9. 与其他工单的对接点（依赖一律用桩，本单不实现业务域）

- **认证/网关**：默认 `gateway` 模式已经把“信任身份头”这件事挡在网关令牌之后（`X-Gateway-Token` 与 `VF_GATEWAY_TOKEN`
  常量时间比较，缺失/错误/未配置一律 401）；接入统一登录后只需把 `get_principal` 里的身份解析换成从会话/令牌取用户，
  判定与数据范围代码不动。`dev_headers` 只作为联调开关，生产环境设置即启动失败。
- **CRM / 线索 / 活动 / 驾驶舱 / 系统配置**：这 12 个禁止项本单只提供权限点契约与反向断言，真实接口由对应工单实现；
  它们接入时把 `Depends(require_permission("<code>"))` 加到自己的路由上即可复用同一判定与错误体。
- **商机流转（opp.assign）**：本单给出 403 契约与真实路由桩 `POST /api/v1/opportunities/{id}/assign`，
  分配规则（谁能分配、分配给谁）由商机流转工单补齐。
- **探针路由**：仅用于验收与排障，生产以 `VF_ENABLE_PROBE=0` 关闭；它和真实路由共用同一依赖，不是第二套判定。
- **未使用的中间件**：本单是同步的判定与回归，没有异步任务与向量检索，因此未引入 Redis 与 pgvector；
  目标库 `vector 0.8.7` 可用（`docs/checks/pg-server.log`），后续向量检索工单可直接 `CREATE EXTENSION vector`。

## 10. 边界与已知限制

- 种子数据与探针记录都是虚构的；记录字段只保留回归需要的键，不代表真实业务表结构。
- 参数化失败信息统一打印角色、站点、权限点、范围、期望码、实际码与响应体（`tests/support.py::assert_status`）。
- 测试依赖网络可达的 PostgreSQL；远程库串行往返较慢（95 条约 85–95s），本地库会明显更快。
- `dev_headers` 认证仅用于联调与回归：需要显式 `VF_ALLOW_DEV_HEADERS=1`，且 `VF_APP_ENV=production` 下直接启动失败。
- 403 响应体固定为 `{error, code, reason}` 三个字段，不回显角色、会所、范围或 message；诊断信息只留在服务端日志。
- 网关令牌只做“共享密钥”级别的调用方认证，不等于用户级 SSO；用户身份仍由网关透传并需网关侧保证不被伪造。
