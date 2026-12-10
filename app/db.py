"""引擎与请求级 Session。PostgreSQL 走独立 schema，与共享库的 public 完全隔离。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator

from fastapi import Request
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .settings import Settings

_SCHEMA_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def is_postgres(url: str) -> bool:
    return url.startswith("postgresql")


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def connect_args_for(url: str, schema: str) -> dict[str, object]:
    """把 schema 钉进 search_path，迁移、建表、查询都只落在本单 schema。"""
    if is_postgres(url) and schema:
        return {
            "options": f"-csearch_path={schema},public",
            "connect_timeout": 10,
        }
    return {}


def make_engine(settings: Settings) -> Engine:
    url = settings.database_url
    kwargs: dict[str, object] = {
        "future": True,
        "pool_pre_ping": True,
        "echo": settings.sql_echo,
    }
    if is_postgres(url):
        kwargs["connect_args"] = connect_args_for(url, settings.db_schema)
    elif _is_sqlite(url) and ":///" in url:
        raw_path = url.split(":///", 1)[1]
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, **kwargs)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def ensure_database_schema(engine: Engine, schema: str) -> None:
    """只创建本单 schema；绝不创建/删除 public 下的任何对象。"""
    if not schema:
        return
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"invalid schema name: {schema!r}")
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))


def get_session(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session
