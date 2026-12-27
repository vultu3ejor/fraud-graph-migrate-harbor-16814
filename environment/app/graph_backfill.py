# SPDX-License-Identifier: MIT
"""Crash-resumable cursor-checkpointed backfill from device_events_v1 to device_graph_edges_v2."""

from __future__ import annotations

from typing import Any


class BackfillCrashError(RuntimeError):
    """Deterministic simulated worker crash raised after committing a checkpointed chunk."""


def run_backfill(
    conn: Any,
    *,
    job_id: str = "default_backfill",
    chunk_size: int = 1000,
    crash_after_chunks: int | None = None,
) -> dict[str, Any]:
    """Copy device_events_v1 into partitioned device_graph_edges_v2 in checkpointed keyset chunks.

    Each chunk commits edge rows (ON CONFLICT DO NOTHING) and advances backfill_checkpoints
    atomically. If crash_after_chunks is set, raises BackfillCrashError after committing that
    many chunks so the next call with the same job_id resumes from last_event_id with 0 duplicates.
    """
    raise NotImplementedError("M3: run_backfill is not yet implemented")


def get_backfill_status(conn: Any, job_id: str = "default_backfill") -> dict[str, Any]:
    """Return current checkpoint cursor, row counts, and duplicate check for job_id."""
    raise NotImplementedError("M3: get_backfill_status is not yet implemented")


def verify_edge_parity(conn: Any) -> dict[str, Any]:
    """Verify V2 partitioned graph contains every V1 event_key with zero duplicate keys."""
    raise NotImplementedError("M3: verify_edge_parity is not yet implemented")
