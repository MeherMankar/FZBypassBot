"""
API key store — SQLite or PostgreSQL-backed, managed via bot commands.

Each key has:
  - key        : random secret string (vex_<24 url-safe bytes>)
  - label      : human-readable name (e.g. "my_downloader_bot")
  - created_at : unix timestamp
  - expires_at : unix timestamp or None (never expires)
  - last_used  : unix timestamp of most recent successful API call

Thread-safe: all writes go through a threading.Lock so the HTTP server
threads and the asyncio thread can both call these functions safely.
"""
from __future__ import annotations

import secrets
import threading
import time
from contextlib import closing
from typing import Optional

from VexoraBypassBot.core.storage import (
    connect_database,
    get_database_path,
    get_placeholder,
    uses_postgres,
)

_DB_PATH = None if uses_postgres() else get_database_path()
_PLACEHOLDER = get_placeholder()
_lock = threading.Lock()


def _connect():
    return connect_database(_DB_PATH)


def _init_db() -> None:
    with _lock, closing(_connect()) as con:
        if uses_postgres():
            con.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    key        TEXT PRIMARY KEY,
                    label      TEXT NOT NULL DEFAULT '',
                    created_at BIGINT NOT NULL,
                    expires_at BIGINT,
                    last_used  BIGINT
                )
            """)
        else:
            con.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    key        TEXT PRIMARY KEY,
                    label      TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER,
                    last_used  INTEGER
                )
            """)
        con.commit()


_init_db()


def seed_key_from_env() -> None:
    """
    If VEXORABYPASSBOT_SEED_API_KEY is set, ensure it exists in the database.
    Useful for Render/Koyeb deployments where SQLite resets on redeploy —
    set this env var to the same key Mov4u uses so it auto-provisions.
    """
    import os as _os
    seed = _os.environ.get("VEXORABYPASSBOT_SEED_API_KEY", "").strip()
    if not seed:
        return
    with _lock, closing(_connect()) as con:
        existing = con.execute(
            f"SELECT 1 FROM api_keys WHERE key = {_PLACEHOLDER}", (seed,)
        ).fetchone()
        if not existing:
            con.execute(
                "INSERT INTO api_keys (key, label, created_at, expires_at) "
                f"VALUES ({', '.join([_PLACEHOLDER] * 4)})",
                (seed, "seed_key", int(time.time()), None),
            )
            con.commit()
            from VexoraBypassBot import LOGGER
            LOGGER.info("api_keys: seeded key from VEXORABYPASSBOT_SEED_API_KEY")


# ── Write operations ───────────────────────────────────────────────────────────

def create_key(label: str, expires_in_days: Optional[int] = None) -> str:
    """Generate a new API key and persist it. Returns the key string."""
    key = "vex_" + secrets.token_urlsafe(24)
    now = int(time.time())
    expires_at = now + expires_in_days * 86400 if expires_in_days else None
    with _lock, closing(_connect()) as con:
        con.execute(
            "INSERT INTO api_keys (key, label, created_at, expires_at) "
            f"VALUES ({', '.join([_PLACEHOLDER] * 4)})",
            (key, label.strip(), now, expires_at),
        )
        con.commit()
    return key


def revoke_key(key_or_label: str) -> bool:
    """Delete a key by its key string or label. Returns True if deleted."""
    with _lock, closing(_connect()) as con:
        cur = con.execute(
            f"DELETE FROM api_keys WHERE key = {_PLACEHOLDER} OR label = {_PLACEHOLDER}",
            (key_or_label, key_or_label),
        )
        con.commit()
        return cur.rowcount > 0


def extend_key(key_or_label: str, days: int) -> bool:
    """
    Extend expiry of a key by N days from now (or from current expiry
    if it hasn't expired yet, whichever is later).
    Returns True if the key was found and updated.
    """
    now = int(time.time())
    with _lock, closing(_connect()) as con:
        row = con.execute(
            "SELECT key, expires_at FROM api_keys "
            f"WHERE key = {_PLACEHOLDER} OR label = {_PLACEHOLDER}",
            (key_or_label, key_or_label),
        ).fetchone()
        if not row:
            return False
        base = max(now, row["expires_at"] or now)
        new_expiry = base + days * 86400
        con.execute(
            f"UPDATE api_keys SET expires_at = {_PLACEHOLDER} "
            f"WHERE key = {_PLACEHOLDER}",
            (new_expiry, row["key"]),
        )
        con.commit()
        return True


def touch_key(key: str) -> None:
    """Update last_used timestamp — called on each successful API request."""
    with _lock, closing(_connect()) as con:
        con.execute(
            f"UPDATE api_keys SET last_used = {_PLACEHOLDER} "
            f"WHERE key = {_PLACEHOLDER}",
            (int(time.time()), key),
        )
        con.commit()


# ── Read operations ────────────────────────────────────────────────────────────

def validate_key(key: str) -> bool:
    """
    Return True if the key exists and has not expired.
    Also updates last_used on success.
    """
    if not key:
        return False
    with _lock, closing(_connect()) as con:
        row = con.execute(
            f"SELECT key, expires_at FROM api_keys WHERE key = {_PLACEHOLDER}",
            (key,),
        ).fetchone()
    if not row:
        return False
    exp = row["expires_at"]
    if exp is not None and int(time.time()) > exp:
        return False
    touch_key(key)
    return True


def list_keys() -> list[dict]:
    """Return all keys as a list of dicts (sorted newest first)."""
    with _lock, closing(_connect()) as con:
        rows = con.execute(
            "SELECT key, label, created_at, expires_at, last_used "
            "FROM api_keys ORDER BY created_at DESC"
        ).fetchall()
    now = int(time.time())
    result = []
    for r in rows:
        exp = r["expires_at"]
        if exp is None:
            status = "active"
            expires_str = "never"
        elif now > exp:
            status = "expired"
            expires_str = _fmt_ts(exp)
        else:
            status = "active"
            remaining = exp - now
            expires_str = f"in {_fmt_duration(remaining)} ({_fmt_ts(exp)})"
        result.append({
            "key":        r["key"],
            "label":      r["label"],
            "created_at": r["created_at"],
            "expires_at": r["expires_at"],
            "last_used":  r["last_used"],
            "status":     status,
            "expires_str": expires_str,
        })
    return result


# ── Formatting helpers ─────────────────────────────────────────────────────────

def _fmt_ts(ts: int) -> str:
    import datetime
    return datetime.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M UTC")


def _fmt_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"
