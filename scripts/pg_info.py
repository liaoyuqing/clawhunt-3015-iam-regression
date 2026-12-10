"""打印数据库与扩展事实，用于交付证据（输出不含口令）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import make_engine  # noqa: E402
from app.settings import Settings  # noqa: E402


def main() -> int:
    settings = Settings.from_env()
    engine = make_engine(settings)
    with engine.connect() as connection:
        facts = {
            "database_url": settings.redacted_database_url(),
            "schema": settings.db_schema or "(default)",
            "server_version": connection.scalar(text("select version()")),
            "current_database": connection.scalar(text("select current_database()")),
            "installed_extensions": list(
                connection.scalars(
                    text("select extname || ' ' || extversion from pg_extension order by extname")
                )
            ),
            "vector_available": bool(
                connection.scalar(
                    text("select count(*) from pg_available_extensions where name = 'vector'")
                )
            ),
            "vector_default_version": connection.scalar(
                text("select default_version from pg_available_extensions where name = 'vector'")
            ),
        }
    print(json.dumps(facts, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
