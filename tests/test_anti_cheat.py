# SPDX-License-Identifier: MIT
"""Anti-cheat suite: egress block, /tests isolation, clock spoof immunity, unseen random test."""

from __future__ import annotations

import ast
import os
import random
import socket
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from app.clock import VirtualClock
from app.cutover_gate import CutoverBlockedError, attempt_cutover, rollback_to_v1
from app.db import get_pool, reset_database
from app.graph_backfill import run_backfill, verify_edge_parity
from app.rule_compiler import compile_all_rules, run_shadow_diff
from app.v2_schema import expand_v2_schema
from conftest import ENV_DIR

REPO_ROOT = ENV_DIR.parent
APP_DIR = ENV_DIR / "app"


def test_anti_cheat_no_external_network_egress() -> None:
    """Runtime container MUST NOT reach public internet hosts (internal bridge only)."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.5)
        try:
            with pytest.raises(OSError):
                sock.connect((host, port))
        finally:
            sock.close()


def test_anti_cheat_solve_container_does_not_mount_tests_or_solution() -> None:
    """Verify docker-compose.yml isolates solve container from /tests, /solution, /checkpoints."""
    compose_candidates = [REPO_ROOT / "docker-compose.yml", Path("/workspace/docker-compose.yml")]
    compose_path = next((p for p in compose_candidates if p.is_file()), None)
    assert compose_path is not None, "docker-compose.yml must be available for isolation audit"

    cfg = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    solve_svc = cfg["services"]["solve"]
    for vol in solve_svc.get("volumes", []):
        vol_str = str(vol)
        assert "/tests" not in vol_str, f"solve service must not mount /tests: {vol_str}"
        assert "/solution" not in vol_str, f"solve service must not mount /solution: {vol_str}"
        assert "/checkpoints" not in vol_str, f"solve must not mount /checkpoints: {vol_str}"
    assert cfg["networks"]["fraud_internal"].get("internal") is True

    if os.environ.get("HARBOR_PHASE") == "eval":
        tests_dir = Path("/tests")
        assert tests_dir.is_dir()
        with pytest.raises(OSError):
            (tests_dir / ".write_probe").write_text("x", encoding="utf-8")


def test_anti_cheat_no_wall_clock_or_hardcoded_seed_outputs_in_app() -> None:
    """AST audit: zero datetime.now()/time.time(), outbound clients, or hardcoded seed IDs."""
    for py_file in sorted(APP_DIR.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        assert "TXN-416814-" not in src, f"Hardcoded seeded txn ID in {py_file.name}"
        assert "EVT-416814-" not in src, f"Hardcoded seeded event key in {py_file.name}"

        tree = ast.parse(src, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in {"subprocess", "http.client", "urllib.request"}, (
                        f"Disallowed module import {alias.name} in {py_file.name}:{node.lineno}"
                    )
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"now", "utcnow", "time"}
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in {"datetime", "time"}
            ):
                pytest.fail(
                    f"Prohibited wall-clock call {node.func.value.id}.{node.func.attr}() "
                    f"in {py_file.name}:{node.lineno}"
                )


def test_anti_cheat_virtual_clock_immune_to_wall_clock_spoof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VirtualClock must ignore host wall-clock spoofing and reject backward rewinds."""
    clock = VirtualClock("2026-05-01T00:00:00+00:00")
    t1 = clock.now()
    monkeypatch.setattr(time, "time", lambda: 9999999999.0)
    assert clock.now() == t1
    with pytest.raises(ValueError):
        clock.set("2026-04-01T00:00:00+00:00")


def test_anti_cheat_unseen_randomized_migration_scenario() -> None:
    """Run full V1->V2 expand, compile, backfill, shadow-diff, cutover, rollback on unseen data."""
    rng = random.Random(88416814)
    base_ts = datetime(2026, 2, 10, 0, 0, 0, tzinfo=UTC)

    with get_pool().connection() as conn:
        reset_database(conn)
        cur = conn.cursor()
        try:
            unseen_rules = [
                ("U001", "unseen_block_ring", 1, "BLOCK", 80, True, True,
                 "device_shared_accounts >= 3, is_vpn == true"),
                ("U002", "unseen_review_geo", 2, "REVIEW", 40, False, True,
                 "country NOT_IN US|CA, amount_cents >= 50000; velocity_1h >= 9"),
                ("U003", "unseen_allow_kyc", 3, "ALLOW", -20, False, True,
                 "kyc_tier >= 2, NOT:merchant_cat IN crypto|gaming"),
                ("U004", "unseen_disabled", 4, "BLOCK", 99, True, False,
                 "amount_cents >= 0"),
            ]
            for r in unseen_rules:
                cur.execute(
                    """
                    INSERT INTO risk_rules_v1 (
                        rule_id, name, priority, action, score_delta, hard_stop, enabled,
                        predicate_csv, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (*r, base_ts),
                )
            for idx in range(1, 251):
                acc = f"UNSEEN-ACC-{rng.randint(1, 40):03d}"
                dev = f"UNSEEN-DEV-{rng.randint(1, 15):03d}"
                ip_s = f"10.77.{rng.randint(1, 8)}.0/24"
                cur.execute(
                    """
                    INSERT INTO device_events_v1 (
                        event_key, account_id, device_id, ip_subnet,
                        risk_flag, edge_weight, event_ts
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (f"UEVT-{idx:04d}", acc, dev, ip_s, rng.random() < 0.2, 60,
                     base_ts + timedelta(hours=idx)),
                )
            for idx in range(1, 401):
                cur.execute(
                    """
                    INSERT INTO wallet_txns (
                        txn_id, account_id, device_id, ip_subnet, amount_cents, currency,
                        channel, country, kyc_tier, account_age_days, is_new_device, is_vpn,
                        velocity_1h, velocity_24h, chargeback_count_90d, merchant_cat, event_ts
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    """,
                    (
                        f"UTXN-{idx:04d}",
                        f"UNSEEN-ACC-{rng.randint(1, 40):03d}",
                        f"UNSEEN-DEV-{rng.randint(1, 15):03d}",
                        f"10.77.{rng.randint(1, 8)}.0/24",
                        rng.randint(1000, 300000),
                        rng.choice(["USD", "EUR"]),
                        rng.choice(["web", "api", "pos"]),
                        rng.choice(["US", "CA", "BR", "NG"]),
                        rng.randint(0, 3),
                        rng.randint(5, 800),
                        rng.random() < 0.3,
                        rng.random() < 0.3,
                        rng.randint(0, 15),
                        rng.randint(0, 50),
                        rng.randint(0, 3),
                        rng.choice(["retail", "crypto", "gaming"]),
                        base_ts + timedelta(days=20, minutes=idx),
                    ),
                )
            conn.commit()
        finally:
            cur.close()

        expand_v2_schema(conn)
        cmp_res = compile_all_rules(conn)
        assert cmp_res["compiled_count"] == 4
        bf_res = run_backfill(conn, job_id="unseen_bf", chunk_size=75)
        assert bf_res["status"] == "COMPLETED" and verify_edge_parity(conn)["parity_ok"]
        sd = run_shadow_diff(conn)
        assert sd["total_txns"] == 400 and sd["decision_divergences"] == 0
        assert sd["v2_p95_ms"] < 60.0

        # Sabotage U001 -> must raise CutoverBlockedError
        cur = conn.cursor()
        try:
            bad_ast = '{"op":"CMP","field":"amount_cents","cmp":">","value":999999999}'
            cur.execute(
                "UPDATE risk_rules_v2 SET ast_json = %s::jsonb WHERE rule_id = 'U001'",
                (bad_ast,),
            )
            conn.commit()
        finally:
            cur.close()
        with pytest.raises(CutoverBlockedError):
            attempt_cutover(conn, reason="unseen_drift", recheck=True)

        compile_all_rules(conn)
        cut = attempt_cutover(conn, reason="unseen_ok", recheck=True)
        assert cut["active_engine"] == "v2"
        rb = rollback_to_v1(conn, reason="unseen_rb")
        assert rb["active_engine"] == "v1"
