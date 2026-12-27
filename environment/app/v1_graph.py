# SPDX-License-Identifier: MIT
"""V1 flat device_events_v1 graph queries and scoring_audit_log persistence."""

from __future__ import annotations

import json
from typing import Any


def fetch_v1_graph_features_single(
    conn: Any, account_id: str, device_id: str, ip_subnet: str
) -> dict[str, int]:
    """Compute live device-graph signals directly from flat device_events_v1."""
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT
                COUNT(DISTINCT account_id),
                COUNT(DISTINCT account_id) FILTER (WHERE risk_flag OR edge_weight >= 50)
            FROM device_events_v1
            WHERE device_id = %s
            """,
            (device_id,),
        )
        dev_row = cur.fetchone()
        cur.execute(
            "SELECT COUNT(DISTINCT device_id) FROM device_events_v1 WHERE account_id = %s",
            (account_id,),
        )
        acct_row = cur.fetchone()
        cur.execute(
            "SELECT COUNT(DISTINCT account_id) FROM device_events_v1 WHERE ip_subnet = %s",
            (ip_subnet,),
        )
        ip_row = cur.fetchone()
        return {
            "device_shared_accounts": int(dev_row[0] or 0),
            "device_high_risk_hops": int(dev_row[1] or 0),
            "account_device_count": int(acct_row[0] or 0),
            "ip_subnet_accounts": int(ip_row[0] or 0),
        }
    finally:
        cur.close()


def preload_v1_graph_stats(conn: Any) -> dict[str, dict[str, Any]]:
    """Batch pre-aggregate device_events_v1 graph metrics for 25k-txn shadow parity checks."""
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT
                device_id,
                COUNT(DISTINCT account_id),
                COUNT(DISTINCT account_id) FILTER (WHERE risk_flag OR edge_weight >= 50)
            FROM device_events_v1
            GROUP BY device_id
            """
        )
        by_device = {row[0]: (int(row[1]), int(row[2])) for row in cur.fetchall()}

        cur.execute(
            "SELECT account_id, COUNT(DISTINCT device_id) FROM device_events_v1 GROUP BY account_id"
        )
        by_account = {row[0]: int(row[1]) for row in cur.fetchall()}

        cur.execute(
            "SELECT ip_subnet, COUNT(DISTINCT account_id) FROM device_events_v1 GROUP BY ip_subnet"
        )
        by_ip = {row[0]: int(row[1]) for row in cur.fetchall()}
        return {"device": by_device, "account": by_account, "ip": by_ip}
    finally:
        cur.close()


def record_scoring_audit(
    conn: Any,
    *,
    txn_id: str,
    engine_version: str,
    decision: Any,
    latency_us: int,
    scored_at: Any,
) -> None:
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO scoring_audit_log (
                txn_id, engine_version, decision, risk_score, matched_rules, latency_us, scored_at
            ) VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
            """,
            (
                txn_id,
                engine_version,
                decision.decision,
                decision.risk_score,
                json.dumps(decision.matched_rules),
                int(latency_us),
                scored_at,
            ),
        )
    finally:
        cur.close()
