"""一键生成交付证据：迁移、用例清单、测试、种子、服务冒烟。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "docs" / "checks"
PY = sys.executable

# 以文件方式运行时 sys.path[0] 是 scripts/，这里显式把仓库根放在最前面，
# 避免 PYTHONPATH 里其他工单的同名包被误导入。
sys.path.insert(0, str(ROOT))

from app.settings import redact_url  # noqa: E402  (需在 sys.path 调整之后导入)


def write(name: str, text: str) -> Path:
    CHECKS.mkdir(parents=True, exist_ok=True)
    target = CHECKS / name
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {target.relative_to(ROOT)} ({len(text)} chars)")
    return target


def run(args: list[str], *, env: dict[str, str] | None = None) -> tuple[int, str]:
    proc = subprocess.run(
        [PY, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, output


def migrations(env: dict[str, str]) -> None:
    lines = []
    for args in (
        ["-m", "alembic", "downgrade", "base"],
        ["-m", "alembic", "upgrade", "head"],
        ["-m", "alembic", "current"],
        ["-m", "alembic", "check"],
    ):
        code, output = run(args, env=env)
        lines.append(f"$ python {' '.join(args)}   # exit={code}\n{output}")
    write("alembic.log", "\n".join(lines))


def test_runs(env: dict[str, str]) -> None:
    code, output = run(["-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], env=env)
    write("pytest-collect.log", f"$ python -m pytest --collect-only -q   # exit={code}\n{output}")

    code, output = run(
        [
            "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "--junitxml=docs/checks/junit.xml",
        ],
        env=env,
    )
    write("pytest-q.log", f"$ python -m pytest -q   # exit={code}\n{output}")

    code, output = run(
        ["-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "--durations=10"],
        env=env,
    )
    write("pytest-rA.log", f"$ python -m pytest -q -rA   # exit={code}\n{output}")


def pg_facts(env: dict[str, str]) -> None:
    code, output = run(["scripts/pg_info.py"], env=env)
    write("pg-server.log", f"$ python scripts/pg_info.py   # exit={code}\n{output}")


def seed_run(env: dict[str, str]) -> None:
    code, output = run(["-m", "app.seed"], env=env)
    write("seed.log", f"$ python -m app.seed   # exit={code}\n{output}")


def uvicorn_smoke(env: dict[str, str]) -> None:
    import httpx

    port = os.getenv("VF_SMOKE_PORT", "8137")
    # 冒烟走身份头联调形态：必须显式打开 dev_headers。生产默认 gateway，需额外 X-Gateway-Token。
    server_env = {**env, "VF_AUTH_MODE": "dev_headers", "VF_ALLOW_DEV_HEADERS": "1"}
    server = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=server_env,
    )
    base_url = f"http://127.0.0.1:{port}"
    ready = False
    for _ in range(40):
        try:
            if httpx.get(f"{base_url}/healthz", timeout=2).status_code == 200:
                ready = True
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    smoke_code, smoke_output = run(
        ["scripts/smoke_check.py"], env={**server_env, "VF_BASE_URL": base_url}
    )
    server.terminate()
    try:
        server_output = server.communicate(timeout=15)[0]
    except subprocess.TimeoutExpired:
        server.kill()
        server_output = server.communicate()[0]
    write(
        "uvicorn-smoke.log",
        "## uvicorn 启动日志\n"
        + (server_output or "")
        + f"\n## python scripts/smoke_check.py   # exit={smoke_code} ready={ready}\n"
        + smoke_output,
    )
    if not ready or smoke_code != 0:
        raise SystemExit(f"冒烟失败：ready={ready} smoke_exit={smoke_code}")


def main() -> int:
    env = os.environ.copy()
    # 子进程统一用 UTF-8 输出：否则 Windows 控制台编码会让中文日志变成乱码
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PYTHONUTF8"] = "1"
    if not env.get("VF_DATABASE_URL"):
        raise SystemExit("请先导出 VF_DATABASE_URL（本套件的证据在 PostgreSQL 上生成）")
    env.setdefault("VF_TEST_DATABASE_URL", env["VF_DATABASE_URL"])
    env.setdefault("VF_TEST_DB_SCHEMA", env.get("VF_DB_SCHEMA") or "vf3015")
    print(
        json.dumps(
            {"python": PY, "database": redact_url(env["VF_DATABASE_URL"])},
            ensure_ascii=False,
        )
    )
    migrations(env)
    pg_facts(env)
    seed_run(env)
    test_runs(env)
    uvicorn_smoke(env)
    print("证据生成完成：docs/checks/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
