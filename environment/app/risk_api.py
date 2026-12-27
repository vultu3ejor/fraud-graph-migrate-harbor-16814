# SPDX-License-Identifier: MIT
"""FastAPI risk scoring and zero-downtime V1->V2 migration API."""

from __future__ import annotations

import time
from typing import Any

from fastapi import FastAPI, HTTPException

from app.api_helpers import build_base_features, read_migration_state, upsert_v1_device_event
from app.clock import get_clock
from app.cutover_gate import (
    CutoverBlockedError,
    attempt_cutover,
    list_migration_audit,
    rollback_to_v1,
)
from app.db import get_pool
from app.graph_backfill import BackfillCrashError, get_backfill_status, run_backfill
from app.rule_compiler import compile_all_rules, load_v2_rules, run_shadow_diff, score_with_v2_rules
from app.schemas import BackfillRequest, CutoverRequest, RollbackRequest, ScoreRequest
from app.v1_engine import (
    fetch_v1_graph_features_single,
    load_v1_rules,
    record_scoring_audit,
    score_with_v1_rules,
)
from app.v2_schema import dual_write_edge, expand_v2_schema, fetch_v2_graph_features_single

app = FastAPI(title="Wallet Anti-Fraud Risk Engine", version="1.0.0")


@app.get("/health")
def health() -> dict[str, Any]:
    with get_pool().connection() as conn:
        state = read_migration_state(conn)
    return {"status": "ok", **state}


@app.get("/api/v1/migration/status")
def migration_status() -> dict[str, Any]:
    with get_pool().connection() as conn:
        return read_migration_state(conn)


@app.post("/api/v1/score")
def score_v1_endpoint(req: ScoreRequest) -> dict[str, Any]:
    """Live wallet scoring endpoint; stays HTTP 200 across expand, backfill, cutover, rollback."""
    t0 = time.perf_counter_ns()
    ev_ts = get_clock().now()
    event_key = req.event_key or f"LIVE-{req.txn_id}"

    with get_pool().connection() as conn:
        state = read_migration_state(conn)
        event_id = upsert_v1_device_event(conn, req, event_key, ev_ts)
        if state["dual_write_enabled"]:
            dual_write_edge(
                conn,
                source_event_id=event_id,
                event_key=event_key,
                account_id=req.account_id,
                device_id=req.device_id,
                ip_subnet=req.ip_subnet,
                risk_flag=req.risk_flag,
                edge_weight=req.edge_weight,
                event_ts=ev_ts,
            )

        features = build_base_features(req)
        engine = state["active_engine"]
        if engine == "v2":
            graph = fetch_v2_graph_features_single(
                conn, req.account_id, req.device_id, req.ip_subnet
            )
            features.update(graph)
            decision = score_with_v2_rules(load_v2_rules(conn), features)
        else:
            graph = fetch_v1_graph_features_single(
                conn, req.account_id, req.device_id, req.ip_subnet
            )
            features.update(graph)
            decision = score_with_v1_rules(load_v1_rules(conn), features)

        elapsed_us = max(1, (time.perf_counter_ns() - t0) // 1000)
        record_scoring_audit(
            conn,
            txn_id=req.txn_id,
            engine_version=engine,
            decision=decision,
            latency_us=elapsed_us,
            scored_at=ev_ts,
        )
        conn.commit()

    return {
        "txn_id": req.txn_id,
        "engine_version": engine,
        "decision": decision.decision,
        "risk_score": decision.risk_score,
        "matched_rules": decision.matched_rules,
        "graph_features": graph,
        "latency_ms": round(elapsed_us / 1000.0, 3),
    }


@app.post("/api/v2/score")
def score_v2_endpoint(req: ScoreRequest) -> dict[str, Any]:
    """Explicit V2 scoring endpoint using risk_rules_v2 JSON-AST and partitioned edges."""
    t0 = time.perf_counter_ns()
    ev_ts = get_clock().now()
    event_key = req.event_key or f"LIVE-{req.txn_id}"
    try:
        with get_pool().connection() as conn:
            state = read_migration_state(conn)
            if not state["v2_schema_ready"]:
                raise HTTPException(status_code=409, detail="V2 schema not yet expanded")
            event_id = upsert_v1_device_event(conn, req, event_key, ev_ts)
            dual_write_edge(
                conn,
                source_event_id=event_id,
                event_key=event_key,
                account_id=req.account_id,
                device_id=req.device_id,
                ip_subnet=req.ip_subnet,
                risk_flag=req.risk_flag,
                edge_weight=req.edge_weight,
                event_ts=ev_ts,
            )
            features = build_base_features(req)
            graph = fetch_v2_graph_features_single(
                conn, req.account_id, req.device_id, req.ip_subnet
            )
            features.update(graph)
            decision = score_with_v2_rules(load_v2_rules(conn), features)
            elapsed_us = max(1, (time.perf_counter_ns() - t0) // 1000)
            record_scoring_audit(
                conn,
                txn_id=req.txn_id,
                engine_version="v2",
                decision=decision,
                latency_us=elapsed_us,
                scored_at=ev_ts,
            )
            conn.commit()
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc

    return {
        "txn_id": req.txn_id,
        "engine_version": "v2",
        "decision": decision.decision,
        "risk_score": decision.risk_score,
        "matched_rules": decision.matched_rules,
        "graph_features": graph,
        "latency_ms": round(elapsed_us / 1000.0, 3),
    }


@app.post("/api/v2/migration/expand")
def expand_endpoint() -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return expand_v2_schema(conn)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.post("/api/v2/migration/compile-rules")
def compile_rules_endpoint() -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return compile_all_rules(conn)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.post("/api/v2/migration/backfill")
def backfill_endpoint(req: BackfillRequest) -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return run_backfill(
                conn,
                job_id=req.job_id,
                chunk_size=req.chunk_size,
                crash_after_chunks=req.crash_after_chunks,
            )
    except BackfillCrashError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.get("/api/v2/migration/backfill/{job_id}")
def backfill_status_endpoint(job_id: str) -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return get_backfill_status(conn, job_id=job_id)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.get("/api/v2/migration/shadow-diff")
def shadow_diff_endpoint() -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return run_shadow_diff(conn)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.post("/api/v2/migration/cutover")
def cutover_endpoint(req: CutoverRequest) -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return attempt_cutover(conn, reason=req.reason, recheck=req.recheck)
    except CutoverBlockedError as exc:
        raise HTTPException(status_code=409, detail={"reason": exc.reason, **exc.details}) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.post("/api/v2/migration/rollback")
def rollback_endpoint(req: RollbackRequest) -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return rollback_to_v1(conn, reason=req.reason)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.get("/api/v2/migration/audit")
def migration_audit_endpoint() -> dict[str, Any]:
    try:
        with get_pool().connection() as conn:
            return {"rows": list_migration_audit(conn)}
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
