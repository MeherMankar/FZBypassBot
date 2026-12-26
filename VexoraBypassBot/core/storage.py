"""Shared database configuration and connection helpers."""
from __future__ import annotations

import os
import sqlite3
import shutil
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def get_database_url() -> str:
    """Return the configured PostgreSQL URL, if one is set."""
    return (
        os.environ.get("NEON_DATABASE_URL", "").strip()
        or os.environ.get("DATABASE_URL", "").strip()
    )


def uses_postgres() -> bool:
    """Whether the configured database URL selects PostgreSQL."""
    url = get_database_url()
    return url.startswith(("postgres://", "postgresql://"))


def get_database_path() -> Path:
    """Return the shared SQLite path, independent of the process working directory."""
    configured_path = os.environ.get("VEXORABYPASSBOT_DB_PATH", "").strip()
    path = (
        Path(configured_path).expanduser()
        if configured_path
        else _PROJECT_ROOT / "api_keys.db"
    )
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_placeholder() -> str:
    """Return the query placeholder for the configured database backend."""
    return "%s" if uses_postgres() else "?"


def connect_database(sqlite_path: Path | None = None) -> Any:
    """Open the configured PostgreSQL or SQLite database."""
    database_url = get_database_url()
    if database_url:
        if not database_url.startswith(("postgres://", "postgresql://")):
            raise ValueError(
                "NEON_DATABASE_URL/DATABASE_URL must use postgres:// or postgresql://"
            )
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(database_url, row_factory=dict_row)

    path = sqlite_path or get_database_path()
    connection = sqlite3.connect(path, check_same_thread=False, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        quick_check = connection.execute("PRAGMA quick_check").fetchone()
        if quick_check and str(quick_check[0]).lower() != "ok":
            raise sqlite3.DatabaseError(f"SQLite quick_check failed: {quick_check[0]}")
    except sqlite3.DatabaseError:
        connection.close()
        backup = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}.bak"
        )
        if path.exists():
            shutil.copy2(path, backup)
            path.unlink()
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{path}{suffix}")
            if sidecar.exists():
                sidecar.unlink()
        connection = sqlite3.connect(path, check_same_thread=False, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
    return connection
