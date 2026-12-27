# SPDX-License-Identifier: MIT
"""Thread-safe pg8000 PostgreSQL 16 connection pool and SQL script helpers."""

from __future__ import annotations

import os
import queue
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pg8000.dbapi as pg_dbapi

from app.clock import get_clock

DEFAULT_DATABASE_URL = "postgresql://fraudlab:fraudlab_offline_dev@db:5432/fraud_graph"
SCHEMA_V1_PATH = Path(__file__).resolve().parent.parent / "db" / "schema_v1.sql"


def get_database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def _parse_dsn(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    return {
        "user": parsed.username or "fraudlab",
        "password": parsed.password or "fraudlab_offline_dev",
        "host": parsed.hostname or "db",
        "port": parsed.port or 5432,
        "database": (parsed.path or "/fraud_graph").lstrip("/"),
    }


def open_connection(database_url: str | None = None) -> Any:
    params = _parse_dsn(database_url or get_database_url())
    conn = pg_dbapi.connect(**params)
    conn.autocommit = False
    return conn


class ConnectionPool:
    """Bounded thread-safe connection pool backed by pg8000.dbapi."""

    def __init__(self, database_url: str | None = None, max_size: int = 32) -> None:
        self._url = database_url or get_database_url()
        self._max_size = max_size
        self._pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=max_size)
        self._lock = threading.Lock()
        self._created = 0

    def _acquire(self) -> Any:
        try:
            conn = self._pool.get_nowait()
            try:
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchone()
                cur.close()
                conn.rollback()
                return conn
            except Exception:
                self._discard(conn)
        except queue.Empty:
            pass

        with self._lock:
            if self._created < self._max_size:
                self._created += 1
                return open_connection(self._url)
        return self._pool.get(timeout=30.0)

    def _discard(self, conn: Any) -> None:
        with self._lock:
            self._created = max(0, self._created - 1)
        with suppress(Exception):
            conn.close()

    def _release(self, conn: Any, broken: bool = False) -> None:
        if broken:
            self._discard(conn)
            return
        try:
            conn.rollback()
            self._pool.put_nowait(conn)
        except Exception:
            self._discard(conn)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        conn = self._acquire()
        broken = False
        try:
            yield conn
        except Exception:
            try:
                conn.rollback()
            except Exception:
                broken = True
            raise
        finally:
            self._release(conn, broken=broken)

    def close_all(self) -> None:
        while True:
            try:
                conn = self._pool.get_nowait()
            except queue.Empty:
                break
            self._discard(conn)


_POOL_LOCK = threading.Lock()
_GLOBAL_POOL: ConnectionPool | None = None
_GLOBAL_POOL_URL: str | None = None


def get_pool(database_url: str | None = None) -> ConnectionPool:
    global _GLOBAL_POOL, _GLOBAL_POOL_URL
    url = database_url or get_database_url()
    with _POOL_LOCK:
        if _GLOBAL_POOL is None or url != _GLOBAL_POOL_URL:
            if _GLOBAL_POOL is not None:
                _GLOBAL_POOL.close_all()
            _GLOBAL_POOL = ConnectionPool(database_url=url, max_size=32)
            _GLOBAL_POOL_URL = url
        return _GLOBAL_POOL


def split_sql_statements(sql_text: str) -> list[str]:
    """Split SQL text into top-level statements while preserving $$ dollar-quoted blocks."""
    statements: list[str] = []
    buf: list[str] = []
    in_single = False
    in_dollar = False
    i = 0
    n = len(sql_text)
    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""
        if not in_single and not in_dollar and ch == "-" and nxt == "-":
            while i < n and sql_text[i] != "\n":
                i += 1
            continue
        if not in_single and ch == "$" and nxt == "$":
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        if not in_dollar and ch == "'":
            if in_single and nxt == "'":
                buf.append("''")
                i += 2
                continue
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_dollar and ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def execute_sql_script(conn: Any, sql_text: str) -> None:
    cur = conn.cursor()
    try:
        for stmt in split_sql_statements(sql_text):
            cur.execute(stmt)
    finally:
        cur.close()


def init_v1_schema(conn: Any) -> None:
    """Create V1 tables and initialize single-row migration_state if absent."""
    execute_sql_script(conn, SCHEMA_V1_PATH.read_text(encoding="utf-8"))
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO migration_state (
                state_id, active_engine, v2_schema_ready, dual_write_enabled,
                last_shadow_run_id, updated_at
            ) VALUES (1, 'v1', FALSE, FALSE, NULL, %s)
            ON CONFLICT (state_id) DO NOTHING
            """,
            (get_clock().now(),),
        )
    finally:
        cur.close()
    conn.commit()


def reset_database(conn: Any) -> None:
    """Drop and recreate public schema cleanly, then apply V1 baseline DDL."""
    cur = conn.cursor()
    try:
        cur.execute("DROP SCHEMA public CASCADE")
        cur.execute("CREATE SCHEMA public")
    finally:
        cur.close()
    conn.commit()
    init_v1_schema(conn)
