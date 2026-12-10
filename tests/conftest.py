"""测试夹具：迁移建库、逐用例重置种子、应用与会话工厂。"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE_URL = f"sqlite+pysqlite:///{(REPO_ROOT / 'var' / 'test_iam.db').as_posix()}"

# 允许显式指定测试库；未指定时回退到本地 SQLite 文件，便于没有 PG 的环境快速跑。
TEST_URL = os.getenv("VF_TEST_DATABASE_URL") or os.getenv("VF_DATABASE_URL") or DEFAULT_SQLITE_URL
TEST_SCHEMA = (
    os.getenv("VF_TEST_DB_SCHEMA")
    or os.getenv("VF_DB_SCHEMA")
    or ("vf3015" if TEST_URL.startswith("postgresql") else "")
)

_SAFE_SCHEMA = re.compile(r"^(vf|test)[a-z0-9_]*$")

os.environ["VF_DATABASE_URL"] = TEST_URL
if TEST_SCHEMA:
    os.environ["VF_DB_SCHEMA"] = TEST_SCHEMA
else:
    os.environ.pop("VF_DB_SCHEMA", None)

from app import seed  # noqa: E402
from tests.support import TEST_GATEWAY_TOKEN  # noqa: E402
from app.db import make_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.settings import Settings  # noqa: E402


def _guard_schema() -> None:
    """只在专用 schema 上跑：用例会 DROP SCHEMA，绝不允许落到 public 或生产 schema。"""
    if not TEST_SCHEMA:
        return
    if TEST_SCHEMA in {"public", "dazi_test16"} or not _SAFE_SCHEMA.match(TEST_SCHEMA):
        pytest.exit(
            f"拒绝在 schema {TEST_SCHEMA!r} 上运行：本套件会重建该 schema，"
            "schema 名必须以 vf/test 开头（例如 vf3015）。",
            returncode=3,
        )


def _run_migrations() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        database_url=TEST_URL,
        db_schema=TEST_SCHEMA,
        role_matrix_path=REPO_ROOT / "role_matrix.yml",
        # 测试显式打开联调模式；生产默认是 gateway，需额外 X-Gateway-Token。
        auth_mode="dev_headers",
        allow_dev_headers=True,
        gateway_token=TEST_GATEWAY_TOKEN,
        enable_probe_route=True,
    )


@pytest.fixture(scope="session")
def engine(settings: Settings) -> Iterator[Engine]:
    _guard_schema()
    engine = make_engine(settings)
    if TEST_SCHEMA:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE'))
            connection.execute(text(f'CREATE SCHEMA "{TEST_SCHEMA}"'))
        _run_migrations()
    else:
        from app.models import Base

        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app(settings: Settings, engine: Engine):
    # 复用同一连接池：远程库上每个新引擎都要重新建连，既慢又容易触发连接超时
    application = create_app(settings, engine=engine)
    yield application


@pytest.fixture(scope="session")
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def fresh_seed(app) -> Iterator[None]:
    """每个用例从同一份种子开始，避免先后顺序影响计数。"""
    with app.state.session_factory() as session:
        seed.reset(session, app.state.role_matrix)
    yield


@pytest.fixture()
def app_factory(settings: Settings, engine: Engine) -> Iterator[Callable[..., tuple]]:
    """按需构造带临时矩阵/关闭探针的应用，用于反向对照与配置校验。"""
    created = []

    def _make(
        matrix_path: Path | None = None,
        enable_probe_route: bool = True,
        auth_mode: str = "dev_headers",
        gateway_token: str | None = None,
        app_env: str | None = None,
        allow_dev_headers: bool | None = None,
    ) -> tuple:
        custom = replace(
            settings,
            role_matrix_path=matrix_path or settings.role_matrix_path,
            enable_probe_route=enable_probe_route,
            auth_mode=auth_mode,
            gateway_token=settings.gateway_token if gateway_token is None else gateway_token,
            app_env=settings.app_env if app_env is None else app_env,
            allow_dev_headers=(
                settings.allow_dev_headers if allow_dev_headers is None else allow_dev_headers
            ),
        )
        application = create_app(custom, engine=engine)
        with application.state.session_factory() as session:
            seed.reset(session, application.state.role_matrix)
        test_client = TestClient(application)
        created.append((application, test_client))
        return application, test_client

    yield _make
    for application, test_client in created:
        test_client.close()


@pytest.fixture()
def ids() -> SimpleNamespace:
    return SimpleNamespace(
        org_id=seed.org_id(),
        site_a=seed.site_id(seed.SITE_A_KEY),
        site_b=seed.site_id(seed.SITE_B_KEY),
        test_user=seed.user_id("E-1001"),
        peer_user=seed.user_id("E-1002"),
        site_b_user=seed.user_id("E-1003"),
        staff_user=seed.user_id("E-1004"),
        outsider=seed.user_id("E-1005"),
        records={
            key: seed.record_id(key)
            for key in (
                "a-self-1",
                "a-self-2",
                "a-self-3",
                "a-peer-1",
                "a-peer-2",
                "a-peer-3",
                "b-1",
                "b-2",
                "b-3",
            )
        },
        random_site=uuid.uuid4(),
    )
