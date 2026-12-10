"""运行配置。所有连接信息与凭据只从环境变量读取，仓库与本模块不含任何口令字面量。"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = REPO_ROOT / "var" / "iam_local.db"


def _as_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _as_path(name: str, default: Path) -> Path:
    raw = os.getenv(name)
    return Path(raw).expanduser() if raw else default


_CREDENTIALS_RE = re.compile(r"//(?P<user>[^:/@]*):[^@]*@")
_HOST_RE = re.compile(r"@[^/?#]+/(?P<database>[A-Za-z0-9_.\-]+)")


def redact_url(url: str) -> str:
    """日志里只保留数据库名：用户名、口令、主机地址全部脱敏。"""
    url = _CREDENTIALS_RE.sub(lambda m: f"//{m.group('user')}:***@", url)
    return _HOST_RE.sub(lambda m: f"@<db-host>/{m.group('database')}", url)


@dataclass(frozen=True)
class Settings:
    database_url: str
    db_schema: str = ""
    role_matrix_path: Path = REPO_ROOT / "role_matrix.yml"
    auth_mode: str = "dev_headers"
    enable_probe_route: bool = True
    app_env: str = "local"
    sql_echo: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        """VF_DATABASE_URL / VF_DB_SCHEMA / VF_ROLE_MATRIX / VF_AUTH_MODE / VF_ENABLE_PROBE。"""
        return cls(
            database_url=os.getenv("VF_DATABASE_URL")
            or f"sqlite+pysqlite:///{DEFAULT_SQLITE_PATH.as_posix()}",
            db_schema=os.getenv("VF_DB_SCHEMA", "").strip(),
            role_matrix_path=_as_path("VF_ROLE_MATRIX", REPO_ROOT / "role_matrix.yml"),
            auth_mode=os.getenv("VF_AUTH_MODE", "dev_headers").strip(),
            enable_probe_route=_as_bool("VF_ENABLE_PROBE", True),
            app_env=os.getenv("VF_APP_ENV", "local").strip(),
            sql_echo=_as_bool("VF_SQL_ECHO", False),
        )

    def redacted_database_url(self) -> str:
        return redact_url(self.database_url)
