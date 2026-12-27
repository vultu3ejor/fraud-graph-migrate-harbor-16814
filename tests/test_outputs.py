# SPDX-License-Identifier: MIT
"""Decoupled M1-M4 functional grading suite for fraud_graph_migrate_harbor_16814."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.db import get_pool
from db_checks import (
    assert_120_rules_ast_parity_and_setup_v2_only_probe,
    assert_audit_table_append_only,
    assert_event_in_v2_edges,
    assert_monthly_partitions_populated,
    assert_v2_partitioned_catalog_and_dual_write,
    set_v2_rule_ast,
)
from helpers import http_json, sample_high_risk_txn, sample_safe_txn
from seed_digest import compute_dataset_sha256


def test_m1_v1_baseline_seed_and_live_scoring(
    seeded_db: dict[str, Any], live_server: str
) -> None:
    """M1: Seed=416814 populates 120 rules, 30k events, 25k txns and live V1 /score returns 200."""
    assert seeded_db["seed"] == 416814
    assert seeded_db["rule_count"] == 120
    assert seeded_db["event_count"] == 30000
    assert seeded_db["txn_count"] == 25000

    with get_pool().connection() as conn:
        digest = compute_dataset_sha256(conn)
    assert len(digest["txns_sha256"]) == 64

    status, health = http_json(live_server, "GET", "/health")
    assert status == 200 and health["status"] == "ok" and health["active_engine"] == "v1"

    st1, safe = http_json(live_server, "POST", "/api/v1/score", sample_safe_txn("TXN-M1-SAFE"))
    assert st1 == 200 and safe["engine_version"] == "v1" and safe["decision"] == "ALLOW"
    for disabled_id in ("R115", "R116", "R117", "R118", "R119", "R120"):
        assert disabled_id not in safe["matched_rules"]

    st2, risky = http_json(
        live_server, "POST", "/api/v1/score", sample_high_risk_txn("TXN-M1-RISK")
    )
    assert st2 == 200 and risky["engine_version"] == "v1" and risky["decision"] == "BLOCK"
    assert "R001" in risky["matched_rules"] or "R002" in risky["matched_rules"]


def test_m2_expand_v2_schema_partitioned_and_v1_stays_online(live_server: str) -> None:
    """M2: Expand creates risk_rules_v2 & range-partitioned device_graph_edges_v2 with V1 200."""
    st_pre, _ = http_json(live_server, "POST", "/api/v1/score", sample_safe_txn("TXN-M2-PRE"))
    assert st_pre == 200

    st_exp, exp = http_json(live_server, "POST", "/api/v2/migration/expand", {})
    assert st_exp == 200 and exp["v2_schema_ready"] is True and exp["dual_write_enabled"] is True

    st_exp2, exp2 = http_json(live_server, "POST", "/api/v2/migration/expand", {})
    assert st_exp2 == 200 and exp2["v2_schema_ready"] is True

    payload = sample_safe_txn("TXN-M2-POST", event_key="LIVE-M2-DUP-KEY")
    st_p1, res1 = http_json(live_server, "POST", "/api/v1/score", payload)
    st_p2, res2 = http_json(live_server, "POST", "/api/v1/score", payload)
    assert st_p1 == 200 and st_p2 == 200
    assert res1["engine_version"] == "v1" and res2["engine_version"] == "v1"
    assert_v2_partitioned_catalog_and_dual_write("LIVE-M2-DUP-KEY")


def test_m2_compile_120_rules_ast_and_no_v1_passthrough(live_server: str) -> None:
    """M2: Compiles all 120 rules to canonical JSON-AST; V2 reads V2 tables (blocks passthrough)."""
    assert http_json(live_server, "POST", "/api/v2/migration/expand", {})[0] == 200

    st_cmp, cmp_res = http_json(live_server, "POST", "/api/v2/migration/compile-rules", {})
    assert st_cmp == 200
    assert cmp_res["compiled_count"] == 120
    assert cmp_res["enabled_count"] == 114
    assert cmp_res["disabled_count"] == 6

    assert_120_rules_ast_parity_and_setup_v2_only_probe()

    st_v1, r_v1 = http_json(live_server, "POST", "/api/v1/score", sample_safe_txn("TXN-PT-V1"))
    st_v2, r_v2 = http_json(live_server, "POST", "/api/v2/score", sample_safe_txn("TXN-PT-V2"))
    assert st_v1 == 200 and st_v2 == 200
    assert r_v1["decision"] == "ALLOW"
    assert r_v2["decision"] == "BLOCK" and "R001" in r_v2["matched_rules"]


def test_m3_crash_resumable_backfill_and_16_parallel_live_scoring(live_server: str) -> None:
    """M3: Crash-resumable chunk backfill + 16 parallel live scoring calls yield 0 dupes/gaps."""
    assert http_json(live_server, "POST", "/api/v2/migration/expand", {})[0] == 200

    def _fire_live_worker(worker_id: int) -> list[int]:
        codes: list[int] = []
        for step in range(4):
            ek = f"LIVE-PAR-W{worker_id:02d}-S{min(step, 2)}"
            payload = sample_safe_txn(f"TXN-PAR-W{worker_id:02d}-S{step}", event_key=ek)
            payload["account_id"] = f"ACC-{1000 + worker_id:05d}"
            payload["device_id"] = f"DEV-{2000 + worker_id:05d}"
            st, _ = http_json(live_server, "POST", "/api/v1/score", payload)
            codes.append(st)
        return codes

    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = [executor.submit(_fire_live_worker, wid) for wid in range(16)]

        st_crash, crash_body = http_json(
            live_server,
            "POST",
            "/api/v2/migration/backfill",
            {"job_id": "job_crash_resume", "chunk_size": 1000, "crash_after_chunks": 5},
        )
        assert st_crash == 503, f"Expected 503 simulated crash, got {st_crash}: {crash_body}"

        st_mid, mid_status = http_json(
            live_server, "GET", "/api/v2/migration/backfill/job_crash_resume"
        )
        assert st_mid == 200 and mid_status["status"] == "INTERRUPTED"
        assert mid_status["chunks_completed"] == 5 and mid_status["last_event_id"] >= 5000

        st_done, done_body = http_json(
            live_server,
            "POST",
            "/api/v2/migration/backfill",
            {"job_id": "job_crash_resume", "chunk_size": 1000, "crash_after_chunks": None},
        )
        assert st_done == 200 and done_body["status"] == "COMPLETED"
        assert done_body["chunks_completed"] >= 30

        all_codes = [code for fut in futures for code in fut.result()]

    assert len(all_codes) == 64 and all(code == 200 for code in all_codes)

    st_fin, fin_status = http_json(
        live_server, "GET", "/api/v2/migration/backfill/job_crash_resume"
    )
    assert st_fin == 200 and fin_status["status"] == "COMPLETED"
    assert fin_status["duplicate_count"] == 0 and fin_status["missing_count"] == 0
    assert fin_status["v2_count"] == fin_status["v1_count"] and fin_status["v2_count"] >= 30048
    assert_monthly_partitions_populated()


def test_m4_shadow_diff_25k_zero_drift_and_live_p95_under_60ms(live_server: str) -> None:
    """M4: 25k-txn shadow-diff reports 0 ALLOW/REVIEW/BLOCK drift and p95 < 60ms (batch + live)."""
    assert http_json(live_server, "POST", "/api/v2/migration/expand", {})[0] == 200
    assert http_json(live_server, "POST", "/api/v2/migration/compile-rules", {})[0] == 200
    st_bf, bf = http_json(
        live_server,
        "POST",
        "/api/v2/migration/backfill",
        {"job_id": "job_shadow", "chunk_size": 3000},
    )
    assert st_bf == 200 and bf["parity_ok"] is True

    st_sd, sd = http_json(live_server, "GET", "/api/v2/migration/shadow-diff", timeout=60.0)
    assert st_sd == 200 and sd["total_txns"] == 25000
    assert sd["decision_divergences"] == 0
    assert sd["false_negatives"] == 0 and sd["false_positives"] == 0
    assert sd["score_divergences"] == 0 and sd["matched_rules_divergences"] == 0
    assert sd["v2_p95_ms"] < 60.0
    assert sd["decision_counts"]["ALLOW"] > 500
    assert sd["decision_counts"]["REVIEW"] > 500
    assert sd["decision_counts"]["BLOCK"] > 500

    live_latencies: list[float] = []
    for i in range(40):
        payload = (
            sample_safe_txn(f"TXN-LAT-{i:03d}")
            if i % 2 == 0
            else sample_high_risk_txn(f"TXN-LAT-{i:03d}")
        )
        t0 = time.perf_counter_ns()
        st, body = http_json(live_server, "POST", "/api/v2/score", payload)
        live_latencies.append((time.perf_counter_ns() - t0) / 1_000_000.0)
        assert st == 200 and body["engine_version"] == "v2"

    live_latencies.sort()
    live_p95 = live_latencies[int(0.95 * len(live_latencies))]
    assert live_p95 < 60.0, f"Live POST /api/v2/score p95={live_p95:.2f}ms exceeded 60ms"


def test_m4_cutover_gate_409_then_200_and_v1_rollback_with_append_only_audit(
    live_server: str,
) -> None:
    """M4: Cutover returns 409 on drift, 200 on 0 drift, and rolls back to V1 cleanly."""
    st_early, _ = http_json(
        live_server, "POST", "/api/v2/migration/cutover", {"reason": "too_early", "recheck": True}
    )
    assert st_early == 409

    assert http_json(live_server, "POST", "/api/v2/migration/expand", {})[0] == 200
    assert http_json(live_server, "POST", "/api/v2/migration/compile-rules", {})[0] == 200
    assert (
        http_json(
            live_server,
            "POST",
            "/api/v2/migration/backfill",
            {"job_id": "job_cutover", "chunk_size": 3000},
        )[0]
        == 200
    )

    with get_pool().connection() as conn:
        set_v2_rule_ast(
            conn, "R001", {"op": "CMP", "field": "amount_cents", "cmp": ">", "value": 999999999}
        )

    st_blk, blk = http_json(
        live_server,
        "POST",
        "/api/v2/migration/cutover",
        {"reason": "should_block_drift", "recheck": True},
        timeout=60.0,
    )
    assert st_blk == 409 and blk["detail"]["false_negatives"] > 0

    st_ms, ms = http_json(live_server, "GET", "/api/v1/migration/status")
    assert st_ms == 200 and ms["active_engine"] == "v1"

    assert http_json(live_server, "POST", "/api/v2/migration/compile-rules", {})[0] == 200
    st_cut, cut = http_json(
        live_server,
        "POST",
        "/api/v2/migration/cutover",
        {"reason": "zero_drift_verified", "recheck": True},
        timeout=60.0,
    )
    assert st_cut == 200 and cut["active_engine"] == "v2" and cut["false_negatives"] == 0

    st_v2_live, v2_live = http_json(
        live_server, "POST", "/api/v1/score", sample_safe_txn("TXN-AFTER-CUTOVER")
    )
    assert st_v2_live == 200 and v2_live["engine_version"] == "v2"

    st_rb, rb = http_json(
        live_server, "POST", "/api/v2/migration/rollback", {"reason": "canary_alert_rollback"}
    )
    assert st_rb == 200 and rb["active_engine"] == "v1" and rb["dual_write_enabled"] is True

    st_rb_ms, rb_ms = http_json(live_server, "GET", "/api/v1/migration/status")
    assert st_rb_ms == 200 and rb_ms["active_engine"] == "v1" and rb_ms["dual_write_enabled"]

    st_rb_live, rb_live = http_json(
        live_server,
        "POST",
        "/api/v1/score",
        sample_safe_txn("TXN-AFTER-ROLLBACK", event_key="LIVE-POST-ROLLBACK-01"),
    )
    assert st_rb_live == 200 and rb_live["engine_version"] == "v1"
    assert_event_in_v2_edges("LIVE-POST-ROLLBACK-01")

    st_aud, aud = http_json(live_server, "GET", "/api/v2/migration/audit")
    assert st_aud == 200
    actions = [r["action"] for r in aud["rows"]]
    assert actions.count("CUTOVER_BLOCKED") >= 2
    for expected in ("EXPAND_V2", "BACKFILL_COMPLETE", "CUTOVER_V2", "ROLLBACK_V1"):
        assert expected in actions, f"Missing audit action {expected}: {actions}"
    audit_ids = [r["audit_id"] for r in aud["rows"]]
    assert audit_ids == sorted(audit_ids) and len(set(audit_ids)) == len(audit_ids)
    assert_audit_table_append_only()
