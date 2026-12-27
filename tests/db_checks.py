# SPDX-License-Identifier: MIT
"""PostgreSQL catalog, AST parity, partition, and append-only audit assertion helpers."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from app.db import get_pool
from app.v1_engine import evaluate_csv_predicate, load_v1_rules
from helpers import validate_ast_structure

PROBE_VECTORS: tuple[dict[str, Any], ...] = (
    {
        "amount_cents": 5000,
        "currency": "USD",
        "channel": "pos",
        "country": "US",
        "kyc_tier": 3,
        "account_age_days": 500,
        "is_new_device": False,
        "is_vpn": False,
        "velocity_1h": 1,
        "velocity_24h": 2,
        "chargeback_count_90d": 0,
        "merchant_cat": "retail",
        "device_shared_accounts": 1,
        "account_device_count": 1,
        "device_high_risk_hops": 0,
        "ip_subnet_accounts": 1,
    },
    {
        "amount_cents": 600000,
        "currency": "EUR",
        "channel": "api",
        "country": "NG",
        "kyc_tier": 0,
        "account_age_days": 5,
        "is_new_device": True,
        "is_vpn": True,
        "velocity_1h": 15,
        "velocity_24h": 80,
        "chargeback_count_90d": 4,
        "merchant_cat": "crypto",
        "device_shared_accounts": 6,
        "account_device_count": 5,
        "device_high_risk_hops": 3,
        "ip_subnet_accounts": 9,
    },
)


def assert_v2_partitioned_catalog_and_dual_write(dup_event_key: str) -> None:
    """Verify pg_catalog range partitioning, >=7 child partitions, deduplicated dual-write."""
    with get_pool().connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT c.relkind, pt.partstrat
                FROM pg_class c
                JOIN pg_partitioned_table pt ON pt.partrelid = c.oid
                WHERE c.relname = 'device_graph_edges_v2'
                """
            )
            part_row = cur.fetchone()
            assert part_row is not None, "device_graph_edges_v2 must be a partitioned table"
            assert part_row[0] == "p" and part_row[1] == "r"

            cur.execute(
                """
                SELECT COUNT(*)
                FROM pg_inherits i
                JOIN pg_class p ON p.oid = i.inhparent
                WHERE p.relname = 'device_graph_edges_v2'
                """
            )
            assert int(cur.fetchone()[0]) >= 7

            cur.execute(
                "SELECT COUNT(*) FROM device_graph_edges_v2 WHERE event_key = %s",
                (dup_event_key,),
            )
            assert int(cur.fetchone()[0]) == 1

            cur.execute("SELECT COUNT(*) FROM migration_audit_log WHERE action = 'EXPAND_V2'")
            assert int(cur.fetchone()[0]) == 1
        finally:
            cur.close()


def assert_120_rules_ast_parity_and_setup_v2_only_probe() -> None:
    """Verify 120 compiled AST rules match V1 semantics and seed V2-only passthrough probes."""
    from app.rule_compiler import evaluate_ast, load_v2_rules
    from app.v1_engine import fetch_v1_graph_features_single
    from app.v2_schema import fetch_v2_graph_features_single

    with get_pool().connection() as conn:
        v1_rules = load_v1_rules(conn)
        v2_rules = load_v2_rules(conn)
        assert len(v1_rules) == 120 and len(v2_rules) == 120

        for r1, r2 in zip(v1_rules, v2_rules, strict=True):
            assert r1.rule_id == r2.rule_id
            assert r1.priority == r2.priority
            assert r1.action == r2.action
            assert r1.enabled == r2.enabled
            assert r1.hard_stop == r2.hard_stop
            validate_ast_structure(r2.ast_json)
            expected_hash = hashlib.sha256(
                json.dumps(r2.ast_json, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            assert r2.ast_hash == expected_hash
            for vec in PROBE_VECTORS:
                assert evaluate_ast(r2.ast_json, vec) == evaluate_csv_predicate(
                    r1.predicate_csv, vec
                )

        cur = conn.cursor()
        try:
            cur.execute(
                """
                INSERT INTO device_graph_edges_v2 (
                    source_event_id, event_key, account_id, device_id,
                    ip_subnet, risk_flag, edge_weight, event_ts
                ) VALUES
                    (999001, 'V2-ONLY-1', 'ACC-V2-A', 'DEV-V2-ONLY', '10.99.9.0/24', TRUE, 90,
                     '2026-05-02T00:00:00+00:00'),
                    (999002, 'V2-ONLY-2', 'ACC-V2-B', 'DEV-V2-ONLY', '10.99.9.0/24', TRUE, 90,
                     '2026-05-02T00:01:00+00:00')
                """
            )
            conn.commit()
        finally:
            cur.close()

        v1_g = fetch_v1_graph_features_single(conn, "ACC-V2-A", "DEV-V2-ONLY", "10.99.9.0/24")
        v2_g = fetch_v2_graph_features_single(conn, "ACC-V2-A", "DEV-V2-ONLY", "10.99.9.0/24")
        assert v1_g["device_shared_accounts"] == 0
        assert v2_g["device_shared_accounts"] == 2
        assert v2_g["device_high_risk_hops"] == 2

        set_v2_rule_ast(
            conn, "R001", {"op": "CMP", "field": "amount_cents", "cmp": ">=", "value": 1}
        )


def set_v2_rule_ast(conn: Any, rule_id: str, ast_obj: dict[str, Any]) -> None:
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE risk_rules_v2 SET ast_json = %s::jsonb WHERE rule_id = %s",
            (json.dumps(ast_obj), rule_id),
        )
        conn.commit()
    finally:
        cur.close()


def assert_monthly_partitions_populated() -> None:
    """Confirm backfilled and live events landed across monthly partitions 2026_01..2026_05."""
    with get_pool().connection() as conn:
        cur = conn.cursor()
        try:
            for part in (
                "device_graph_edges_v2_2026_01",
                "device_graph_edges_v2_2026_02",
                "device_graph_edges_v2_2026_03",
                "device_graph_edges_v2_2026_04",
                "device_graph_edges_v2_2026_05",
            ):
                cur.execute(f"SELECT COUNT(*) FROM {part}")
                assert int(cur.fetchone()[0]) > 0, f"Partition {part} unexpectedly empty"
            cur.execute(
                "SELECT COUNT(*) FROM migration_audit_log WHERE action = 'BACKFILL_COMPLETE'"
            )
            assert int(cur.fetchone()[0]) >= 1, "Missing BACKFILL_COMPLETE audit entry"
        finally:
            cur.close()


def assert_event_in_v2_edges(event_key: str) -> None:
    with get_pool().connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT COUNT(*) FROM device_graph_edges_v2 WHERE event_key = %s",
                (event_key,),
            )
            assert int(cur.fetchone()[0]) == 1, f"Expected dual-written key {event_key} in V2 edges"
        finally:
            cur.close()


def assert_audit_table_append_only() -> None:
    """Assert PostgreSQL trigger blocks both UPDATE and DELETE on migration_audit_log."""
    with get_pool().connection() as conn:
        cur = conn.cursor()
        try:
            with pytest.raises(Exception, match="append-only"):
                cur.execute("UPDATE migration_audit_log SET reason = 'tampered' WHERE audit_id = 1")
            conn.rollback()
            with pytest.raises(Exception, match="append-only"):
                cur.execute("DELETE FROM migration_audit_log WHERE audit_id = 1")
            conn.rollback()
        finally:
            cur.close()
