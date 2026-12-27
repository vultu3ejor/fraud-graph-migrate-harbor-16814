# SPDX-License-Identifier: MIT
"""V2 schema expansion (JSON-AST rules + range-partitioned device graph edges) and dual-write."""

from __future__ import annotations

from datetime import datetime
from typing import Any


def expand_v2_schema(conn: Any) -> dict[str, Any]:
    """Expand V2 JSON-AST rules, partitioned graph edges, checkpoints, and shadow diff tables.

    Must remain idempotent and zero-downtime while V1 POST /api/v1/score stays online (HTTP 200).
    Must set v2_schema_ready=TRUE and dual_write_enabled=TRUE in migration_state and append an
    EXPAND_V2 row into migration_audit_log.
    """
    raise NotImplementedError("M2: expand_v2_schema is not yet implemented")


def dual_write_edge(
    conn: Any,
    *,
    source_event_id: int,
    event_key: str,
    account_id: str,
    device_id: str,
    ip_subnet: str,
    risk_flag: bool,
    edge_weight: int,
    event_ts: datetime,
) -> bool:
    """Idempotently dual-write one live device event into partitioned device_graph_edges_v2.

    Returns True if a new edge row was inserted, False if deduplicated via ON CONFLICT.
    """
    raise NotImplementedError("M2/M3: dual_write_edge is not yet implemented")


def fetch_v2_graph_features_single(
    conn: Any, account_id: str, device_id: str, ip_subnet: str
) -> dict[str, int]:
    """Query live device-graph signals strictly from range-partitioned device_graph_edges_v2."""
    raise NotImplementedError("M2: fetch_v2_graph_features_single is not yet implemented")
