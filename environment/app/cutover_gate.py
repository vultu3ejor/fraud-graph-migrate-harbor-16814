# SPDX-License-Identifier: MIT
"""Gated V1->V2 cutover (HTTP 409 on drift -> HTTP 200 on 0 drift) and reversible V1 rollback."""

from __future__ import annotations

from typing import Any


class CutoverBlockedError(RuntimeError):
    """Raised when cutover preconditions fail (drift > 0, latency breach, incomplete migration)."""

    def __init__(self, reason: str, details: dict[str, Any]) -> None:
        super().__init__(reason)
        self.reason = reason
        self.details = details


def attempt_cutover(
    conn: Any, *, reason: str = "verified_zero_drift", recheck: bool = True
) -> dict[str, Any]:
    """Atomically verify schema, rule count, backfill parity, and 0-drift shadow parity.

    If false_negatives > 0, decision_divergences > 0, or v2_p95_ms >= 60.0:
    append a CUTOVER_BLOCKED row to migration_audit_log, keep active_engine='v1', and raise
    CutoverBlockedError (mapped to HTTP 409 by risk_api).
    Otherwise flip active_engine='v2', append CUTOVER_V2 audit row, and return status dict.
    """
    raise NotImplementedError("M4: attempt_cutover is not yet implemented")


def rollback_to_v1(conn: Any, *, reason: str = "operator_rollback") -> dict[str, Any]:
    """Revert active_engine to 'v1' while preserving dual-write and appending ROLLBACK_V1 audit."""
    raise NotImplementedError("M4: rollback_to_v1 is not yet implemented")


def list_migration_audit(conn: Any) -> list[dict[str, Any]]:
    """Return append-only migration_audit_log rows ordered by audit_id ASC."""
    raise NotImplementedError("M4: list_migration_audit is not yet implemented")
