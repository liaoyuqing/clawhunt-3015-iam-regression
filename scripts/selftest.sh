#!/usr/bin/env bash
# 一条命令自检：起临时 PG16 容器 → Alembic 迁移 → 种子 → 跑全部 73 条用例 → 销毁容器。
# 用法：bash scripts/selftest.sh   （只需本机有 Docker，不读写任何外部数据库）
# 若已有可用的 PostgreSQL（例如 CI 里的 service 容器），设置 VF_SELFTEST_DATABASE_URL 即可跳过容器。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if command -v python3 >/dev/null 2>&1; then
  PYTHON="${PYTHON:-python3}"
else
  PYTHON="${PYTHON:-python}"
fi

export VF_SELFTEST_PG_PORT="${VF_SELFTEST_PG_PORT:-15471}"
export VF_SELFTEST_PG_USER="${VF_SELFTEST_PG_USER:-vf_selftest}"
export VF_SELFTEST_PG_PASSWORD="${VF_SELFTEST_PG_PASSWORD:-vf-selftest-local-only}"
export VF_SELFTEST_PG_DB="${VF_SELFTEST_PG_DB:-vf_3015_selftest}"
SCHEMA="${VF_DB_SCHEMA:-vf3015}"
STARTED=0

cleanup() {
  if [ "$STARTED" = "1" ]; then
    docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [ -n "${VF_SELFTEST_DATABASE_URL:-}" ]; then
  echo "==> 0/4 复用外部 PostgreSQL（跳过容器）"
  export VF_DATABASE_URL="$VF_SELFTEST_DATABASE_URL"
else
  echo "==> 0/4 启动 PostgreSQL 16 容器（127.0.0.1:${VF_SELFTEST_PG_PORT}）"
  docker compose up -d --wait
  STARTED=1
  export VF_DATABASE_URL="postgresql+psycopg://${VF_SELFTEST_PG_USER}:${VF_SELFTEST_PG_PASSWORD}@127.0.0.1:${VF_SELFTEST_PG_PORT}/${VF_SELFTEST_PG_DB}"
fi

export VF_DB_SCHEMA="$SCHEMA"
export VF_TEST_DATABASE_URL="$VF_DATABASE_URL"
export VF_TEST_DB_SCHEMA="$SCHEMA"

echo "==> 1/4 Alembic 迁移到 head"
"$PYTHON" -m alembic upgrade head

echo "==> 2/4 灌入虚构种子数据"
"$PYTHON" -m app.seed

echo "==> 3/4 运行 pytest"
"$PYTHON" -m pytest -q

echo "==> 4/4 自检通过；临时容器在退出时销毁"
