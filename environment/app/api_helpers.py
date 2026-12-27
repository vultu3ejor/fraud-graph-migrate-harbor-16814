# SPDX-License-Identifier: MIT
"""Database state readers and request feature helpers for risk_api."""

from __future__ import annotations

from typing import Any

from app.schemas import ScoreRequest


def read_migration_state(conn: Any) -> dict[str, Any]:
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT active_engine, v2_schema_ready, dual_write_enabled, last_shadow_run_id
            FROM migration_state
            WHERE state_id = 1
            """
        )
        row = cur.fetchone()
        if row is None:
            return {
                "active_engine": "v1",
                "v2_schema_ready": False,
                "dual_write_enabled": False,
                "last_shadow_run_id": None,
            }
        return {
            "active_engine": row[0],
            "v2_schema_ready": bool(row[1]),
            "dual_write_enabled": bool(row[2]),
            "last_shadow_run_id": row[3],
        }
    finally:
        cur.close()


def upsert_v1_device_event(conn: Any, req: ScoreRequest, event_key: str, ev_ts: Any) -> int:
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO device_events_v1 (
                event_key, account_id, device_id, ip_subnet, risk_flag, edge_weight, event_ts
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_key) DO NOTHING
            RETURNING event_id
            """,
            (
                event_key,
                req.account_id,
                req.device_id,
                req.ip_subnet,
                req.risk_flag,
                req.edge_weight,
                ev_ts,
            ),
        )
        row = cur.fetchone()
        if row is not None:
            return int(row[0])
        cur.execute("SELECT event_id FROM device_events_v1 WHERE event_key = %s", (event_key,))
        existing = cur.fetchone()
        return int(existing[0])
    finally:
        cur.close()


def build_base_features(req: ScoreRequest) -> dict[str, Any]:
    return {
        "amount_cents": req.amount_cents,
        "currency": req.currency,
        "channel": req.channel,
        "country": req.country,
        "kyc_tier": req.kyc_tier,
        "account_age_days": req.account_age_days,
        "is_new_device": req.is_new_device,
        "is_vpn": req.is_vpn,
        "velocity_1h": req.velocity_1h,
        "velocity_24h": req.velocity_24h,
        "chargeback_count_90d": req.chargeback_count_90d,
        "merchant_cat": req.merchant_cat,
    }
