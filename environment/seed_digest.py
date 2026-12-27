# SPDX-License-Identifier: MIT
"""CSV stream formatting and deterministic SHA-256 digest helpers for seed=416814."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime
from typing import Any


def rows_to_csv_bytes(rows: list[tuple[Any, ...]]) -> bytes:
    """Serialize row tuples into PostgreSQL COPY-compatible UTF-8 CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for row in rows:
        formatted = []
        for val in row:
            if isinstance(val, bool):
                formatted.append("true" if val else "false")
            elif isinstance(val, datetime):
                formatted.append(val.isoformat())
            else:
                formatted.append(val)
        writer.writerow(formatted)
    return buf.getvalue().encode("utf-8")


def compute_dataset_sha256(conn: Any, seed: int = 416814) -> dict[str, Any]:
    """Compute deterministic SHA-256 digests across risk_rules_v1, device_events_v1, wallet_txns."""
    cur = conn.cursor()
    try:
        h_rules = hashlib.sha256()
        cur.execute(
            """
            SELECT rule_id, name, priority, action, score_delta, hard_stop, enabled, predicate_csv
            FROM risk_rules_v1
            ORDER BY rule_id ASC
            """
        )
        rule_rows = cur.fetchall()
        for row in rule_rows:
            h_rules.update((json.dumps(list(row), separators=(",", ":")) + "\n").encode("utf-8"))

        h_events = hashlib.sha256()
        cur.execute(
            """
            SELECT event_key, account_id, device_id, ip_subnet, risk_flag, edge_weight,
                   to_char(event_ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
            FROM device_events_v1
            ORDER BY event_key ASC
            """
        )
        ev_rows = cur.fetchall()
        for row in ev_rows:
            h_events.update((json.dumps(list(row), separators=(",", ":")) + "\n").encode("utf-8"))

        h_txns = hashlib.sha256()
        cur.execute(
            """
            SELECT txn_id, account_id, device_id, ip_subnet, amount_cents, currency,
                   channel, country, kyc_tier, account_age_days, is_new_device, is_vpn,
                   velocity_1h, velocity_24h, chargeback_count_90d, merchant_cat,
                   to_char(event_ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
            FROM wallet_txns
            ORDER BY txn_id ASC
            """
        )
        txn_rows = cur.fetchall()
        for row in txn_rows:
            h_txns.update((json.dumps(list(row), separators=(",", ":")) + "\n").encode("utf-8"))
    finally:
        cur.close()

    rules_sha = h_rules.hexdigest()
    events_sha = h_events.hexdigest()
    txns_sha = h_txns.hexdigest()
    combined = hashlib.sha256(f"{rules_sha}:{events_sha}:{txns_sha}".encode()).hexdigest()
    return {
        "seed": seed,
        "rule_count": len(rule_rows),
        "event_count": len(ev_rows),
        "txn_count": len(txn_rows),
        "rules_sha256": rules_sha,
        "events_sha256": events_sha,
        "txns_sha256": txns_sha,
        "combined_sha256": combined,
    }
