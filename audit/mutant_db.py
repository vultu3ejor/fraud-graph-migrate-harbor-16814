# SPDX-License-Identifier: MIT
"""PostgreSQL 16 template-DB cloning helpers for isolated fast mutation workers."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

TEMPLATE_DB = "fraud_graph_mut_tpl"
_DB_ADMIN_LOCK = threading.Lock()


def replace_db_name(db_url: str, new_db: str) -> str:
    parsed = urlparse(db_url)
    return urlunparse(parsed._replace(path=f"/{new_db}"))


def _admin_connect(base_url: str) -> Any:
    import pg8000.dbapi as pg_dbapi

    parsed = urlparse(base_url)
    conn = pg_dbapi.connect(
        user=parsed.username or "fraudlab",
        password=parsed.password or "fraudlab_offline_dev",
        host=parsed.hostname or "db",
        port=parsed.port or 5432,
        database=(parsed.path or "/fraud_graph").lstrip("/"),
    )
    conn.autocommit = True
    return conn


def _drop_db(cur: Any, name: str) -> None:
    cur.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = %s AND pid <> pg_backend_pid()",
        (name,),
    )
    cur.execute(f"DROP DATABASE IF EXISTS {name}")


def prepare_seed_template(base_url: str, oracle_env: Path) -> None:
    """Create and seed TEMPLATE_DB once with deterministic seed=416814 dataset."""
    with _DB_ADMIN_LOCK:
        conn = _admin_connect(base_url)
        cur = conn.cursor()
        try:
            _drop_db(cur, TEMPLATE_DB)
            cur.execute(f"CREATE DATABASE {TEMPLATE_DB}")
        finally:
            cur.close()
            conn.close()

    env = os.environ.copy()
    env["PYTHONPATH"] = str(oracle_env)
    env["DATABASE_URL"] = replace_db_name(base_url, TEMPLATE_DB)
    seed_code = (
        "from app.db import get_pool; from seed_fraud import SEED, seed_database; "
        "ctx = get_pool().connection(); conn = ctx.__enter__(); "
        "seed_database(conn, seed=SEED, reset=True, compute_hash=False); "
        "ctx.__exit__(None, None, None)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", seed_code], env=env, capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed seeding template DB:\n{proc.stdout}\n{proc.stderr}")


def clone_worker_db(base_url: str, db_name: str) -> None:
    """Clone TEMPLATE_DB into an isolated worker DB via PostgreSQL TEMPLATE."""
    with _DB_ADMIN_LOCK:
        conn = _admin_connect(base_url)
        cur = conn.cursor()
        try:
            _drop_db(cur, db_name)
            cur.execute(f"CREATE DATABASE {db_name} TEMPLATE {TEMPLATE_DB}")
        finally:
            cur.close()
            conn.close()


def cleanup_worker_dbs(base_url: str, db_names: list[str]) -> None:
    """Terminate active backends and drop temporary mutation databases."""
    with _DB_ADMIN_LOCK:
        conn = _admin_connect(base_url)
        cur = conn.cursor()
        try:
            for name in [*db_names, TEMPLATE_DB]:
                _drop_db(cur, name)
        finally:
            cur.close()
            conn.close()
