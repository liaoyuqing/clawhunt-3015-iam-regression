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


AUTH_MODES = ("gateway", "dev_headers")
PRODUCTION_ENVS = {"production", "prod"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    db_schema: str = ""
    role_matrix_path: Path = REPO_ROOT / "role_matrix.yml"
    # 默认只能走网关：请求必须同时带 X-Gateway-Token，与 VF_GATEWAY_TOKEN 常量时间比较。
    auth_mode: str = "gateway"
    gateway_token: str = ""
    # 直接信任 X-User-Id 的联调模式必须显式开启，且不允许出现在 production。
    allow_dev_headers: bool = False
    enable_probe_route: bool = True
    app_env: str = "local"
    sql_echo: bool = False

    def __post_init__(self) -> None:
        if self.auth_mode not in AUTH_MODES:
            raise ValueError(
                f"VF_AUTH_MODE 只能是 {AUTH_MODES}，实际为 {self.auth_mode!r}"
            )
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

    @classmethod
    def from_env(cls) -> "Settings":
        """VF_DATABASE_URL / VF_DB_SCHEMA / VF_ROLE_MATRIX / VF_AUTH_MODE / VF_GATEWAY_TOKEN /
        VF_ALLOW_DEV_HEADERS / VF_ENABLE_PROBE / VF_APP_ENV。"""
        return cls(
            database_url=os.getenv("VF_DATABASE_URL")
            or f"sqlite+pysqlite:///{DEFAULT_SQLITE_PATH.as_posix()}",
            db_schema=os.getenv("VF_DB_SCHEMA", "").strip(),
            role_matrix_path=_as_path("VF_ROLE_MATRIX", REPO_ROOT / "role_matrix.yml"),
            auth_mode=os.getenv("VF_AUTH_MODE", "gateway").strip(),
            gateway_token=os.getenv("VF_GATEWAY_TOKEN", "").strip(),
            allow_dev_headers=_as_bool("VF_ALLOW_DEV_HEADERS", False),
            enable_probe_route=_as_bool("VF_ENABLE_PROBE", True),
            app_env=os.getenv("VF_APP_ENV", "local").strip(),
            sql_echo=_as_bool("VF_SQL_ECHO", False),
        )

    def redacted_database_url(self) -> str:
        return redact_url(self.database_url)
