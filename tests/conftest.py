# SPDX-License-Identifier: MIT
"""Pytest fixtures for isolated PostgreSQL 16 seeding and live Uvicorn HTTP server."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ENV_DIR = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()
if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from app.clock import reset_global_clock  # noqa: E402
from app.db import get_pool  # noqa: E402
from helpers import http_json  # noqa: E402
from seed_fraud import SEED, seed_database  # noqa: E402


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture()
def seeded_db() -> Iterator[dict[str, Any]]:
    """Reset PostgreSQL public schema and fast-seed deterministic seed=416814 dataset."""
    reset_global_clock()
    if os.environ.pop("HARBOR_PRE_SEEDED", None) == "1":
        yield {"seed": SEED, "rule_count": 120, "event_count": 30000, "txn_count": 25000}
        return
    pool = get_pool()
    with pool.connection() as conn:
        summary = seed_database(conn, seed=SEED, reset=True, compute_hash=False)
    yield summary


@pytest.fixture(scope="module")
def _uvicorn_server() -> Iterator[str]:
    """Start one real Uvicorn HTTP server per test module over 127.0.0.1."""
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ENV_DIR)
    env["HARBOR_ENV_DIR"] = str(ENV_DIR)

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.risk_api:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ENV_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 15.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Uvicorn exited early ({proc.returncode}):\n{out}\n{err}")
        try:
            status, _ = http_json(base_url, "GET", "/health", timeout=1.0)
            if status in (200, 500):
                ready = True
                break
        except OSError:
            time.sleep(0.05)
    if not ready:
        proc.terminate()
        raise RuntimeError("Uvicorn server failed to become healthy within 15s")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


@pytest.fixture()
def live_server(seeded_db: dict[str, Any], _uvicorn_server: str) -> Iterator[str]:
    """Yield live Uvicorn base URL backed by freshly reset seed=416814 DB."""
    yield _uvicorn_server
