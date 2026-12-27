# SPDX-License-Identifier: MIT
"""Deterministic synthetic wallet anti-fraud dataset generator and loader (seed=416814)."""

from __future__ import annotations

import io
import json
import os
import random
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.clock import reset_global_clock
from app.db import get_pool, reset_database
from seed_digest import compute_dataset_sha256, rows_to_csv_bytes
from seed_rules import BASE_RULE_TS, generate_120_rules

SEED = 416814
NUM_ACCOUNTS = 5000
NUM_DEVICES = 6500
NUM_EVENTS = 30000
NUM_TXNS = 25000

CURRENCIES = ("USD", "EUR", "GBP", "SGD", "JPY")
CHANNELS = ("mobile_ios", "mobile_android", "web", "api", "pos")
COUNTRIES = ("US", "GB", "DE", "SG", "JP", "CA", "BR", "NG", "RU", "VN")
MERCHANTS = ("retail", "travel", "digital_goods", "p2p", "gaming", "remittance", "crypto")


def generate_synthetic_data(
    seed: int = SEED,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Generate deterministic (rules, device_events, wallet_txns) tuples offline."""
    rng = random.Random(seed)
    rules_rows: list[tuple[Any, ...]] = [
        (rid, name, prio, action, delta, hard, enabled, pred, BASE_RULE_TS)
        for rid, name, prio, action, delta, hard, enabled, pred in generate_120_rules()
    ]

    accounts = [f"ACC-{i:05d}" for i in range(1, NUM_ACCOUNTS + 1)]
    devices = [f"DEV-{i:05d}" for i in range(1, NUM_DEVICES + 1)]
    ring_devices = devices[:180]
    normal_devices = devices[180:]
    hot_subnets = [f"10.10.{i}.0/24" for i in range(1, 121)]
    normal_subnets = [f"10.{11 + (i // 250)}.{i % 250}.0/24" for i in range(2500)]
    flagged_accounts = set(accounts[:160])

    acct_home_dev = {acc: normal_devices[rng.randrange(len(normal_devices))] for acc in accounts}
    acct_home_ip = {acc: normal_subnets[rng.randrange(len(normal_subnets))] for acc in accounts}

    start_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    span_seconds = 117 * 86400
    event_rows: list[tuple[Any, ...]] = []
    for idx in range(1, NUM_EVENTS + 1):
        acc = accounts[rng.randrange(NUM_ACCOUNTS)]
        roll = rng.random()
        if roll < 0.14:
            dev = ring_devices[rng.randrange(len(ring_devices))]
        elif roll < 0.72:
            dev = acct_home_dev[acc]
        else:
            dev = normal_devices[rng.randrange(len(normal_devices))]

        ip_sub = (
            hot_subnets[rng.randrange(len(hot_subnets))]
            if rng.random() < 0.12
            else acct_home_ip[acc]
        )
        risk_flag = (acc in flagged_accounts) or (dev in ring_devices and rng.random() < 0.25)
        edge_weight = rng.randint(55, 95) if risk_flag else rng.randint(5, 35)
        ev_ts = start_ts + timedelta(seconds=(idx * span_seconds) // NUM_EVENTS)
        event_rows.append(
            (f"EVT-{seed}-{idx:06d}", acc, dev, ip_sub, risk_flag, edge_weight, ev_ts)
        )

    txn_start_ts = datetime(2026, 4, 29, 0, 0, 0, tzinfo=UTC)
    txn_rows: list[tuple[Any, ...]] = []
    for idx in range(1, NUM_TXNS + 1):
        acc = accounts[rng.randrange(NUM_ACCOUNTS)]
        if rng.random() < 0.14:
            dev = ring_devices[rng.randrange(len(ring_devices))]
        elif rng.random() < 0.75:
            dev = acct_home_dev[acc]
        else:
            dev = normal_devices[rng.randrange(len(normal_devices))]

        ip_sub = (
            hot_subnets[rng.randrange(len(hot_subnets))]
            if rng.random() < 0.14
            else acct_home_ip[acc]
        )
        t_roll = rng.random()
        if t_roll < 0.12:
            kyc_tier = 0
        elif t_roll < 0.35:
            kyc_tier = 1
        elif t_roll < 0.72:
            kyc_tier = 2
        else:
            kyc_tier = 3

        amt_roll = rng.random()
        if amt_roll < 0.45:
            amount_cents = rng.randint(500, 25000)
        elif amt_roll < 0.82:
            amount_cents = rng.randint(25001, 220000)
        else:
            amount_cents = rng.randint(220001, 1200000)

        currency = CURRENCIES[rng.randrange(len(CURRENCIES))]
        channel = CHANNELS[rng.randrange(len(CHANNELS))]
        country = COUNTRIES[rng.randrange(len(COUNTRIES))]
        account_age_days = rng.randint(1, 1200)
        is_new_device = rng.random() < 0.24
        is_vpn = rng.random() < 0.16
        velocity_1h = rng.randint(0, 18) if rng.random() < 0.18 else rng.randint(0, 5)
        extra_v24 = rng.randint(5, 95) if rng.random() < 0.2 else rng.randint(0, 18)
        velocity_24h = velocity_1h + extra_v24
        cb_90d = rng.randint(1, 5) if rng.random() < 0.10 else 0
        merchant_cat = MERCHANTS[rng.randrange(len(MERCHANTS))]
        txn_ts = txn_start_ts + timedelta(seconds=idx * 3)
        txn_rows.append(
            (
                f"TXN-{seed}-{idx:06d}",
                acc,
                dev,
                ip_sub,
                amount_cents,
                currency,
                channel,
                country,
                kyc_tier,
                account_age_days,
                is_new_device,
                is_vpn,
                velocity_1h,
                velocity_24h,
                cb_90d,
                merchant_cat,
                txn_ts,
            )
        )

    return rules_rows, event_rows, txn_rows


@lru_cache(maxsize=2)
def _cached_csv_payloads(seed: int) -> tuple[bytes, bytes, bytes]:
    cache_dir = Path("/tmp/fraud_seed_cache")
    paths = (
        cache_dir / f"rules_{seed}.csv",
        cache_dir / f"events_{seed}.csv",
        cache_dir / f"txns_{seed}.csv",
    )
    if all(p.is_file() for p in paths):
        return tuple(p.read_bytes() for p in paths)  # type: ignore[return-value]
    rules_rows, event_rows, txn_rows = generate_synthetic_data(seed=seed)
    payloads = (
        rows_to_csv_bytes(rules_rows),
        rows_to_csv_bytes(event_rows),
        rows_to_csv_bytes(txn_rows),
    )
    cache_dir.mkdir(parents=True, exist_ok=True)
    for path, raw in zip(paths, payloads, strict=True):
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(raw)
        tmp.replace(path)
    return payloads


def seed_database(
    conn: Any,
    seed: int = SEED,
    reset: bool = True,
    compute_hash: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Reset schema (optional) and COPY-load 120 rules, 30k events, and 25k wallet txns."""
    reset_global_clock()
    if reset:
        reset_database(conn)

    if use_cache:
        rules_csv, events_csv, txns_csv = _cached_csv_payloads(seed)
    else:
        rules_rows, event_rows, txn_rows = generate_synthetic_data(seed=seed)
        rules_csv = rows_to_csv_bytes(rules_rows)
        events_csv = rows_to_csv_bytes(event_rows)
        txns_csv = rows_to_csv_bytes(txn_rows)
    cur = conn.cursor()
    try:
        for idx_name in (
            "idx_device_events_v1_device_acct",
            "idx_device_events_v1_acct_device",
            "idx_device_events_v1_ip_acct",
            "idx_wallet_txns_account",
            "idx_wallet_txns_device",
        ):
            cur.execute(f"DROP INDEX IF EXISTS {idx_name}")
        cur.execute(
            """
            COPY risk_rules_v1 (
                rule_id, name, priority, action, score_delta, hard_stop, enabled,
                predicate_csv, created_at
            ) FROM STDIN WITH (FORMAT csv)
            """,
            stream=io.BytesIO(rules_csv),
        )
        cur.execute(
            """
            COPY device_events_v1 (
                event_key, account_id, device_id, ip_subnet, risk_flag, edge_weight, event_ts
            ) FROM STDIN WITH (FORMAT csv)
            """,
            stream=io.BytesIO(events_csv),
        )
        cur.execute(
            """
            COPY wallet_txns (
                txn_id, account_id, device_id, ip_subnet, amount_cents, currency,
                channel, country, kyc_tier, account_age_days, is_new_device, is_vpn,
                velocity_1h, velocity_24h, chargeback_count_90d, merchant_cat, event_ts
            ) FROM STDIN WITH (FORMAT csv)
            """,
            stream=io.BytesIO(txns_csv),
        )
        cur.execute(
            "CREATE INDEX idx_device_events_v1_device_acct "
            "ON device_events_v1 (device_id, account_id)"
        )
        cur.execute(
            "CREATE INDEX idx_device_events_v1_acct_device "
            "ON device_events_v1 (account_id, device_id)"
        )
        cur.execute(
            "CREATE INDEX idx_device_events_v1_ip_acct ON device_events_v1 (ip_subnet, account_id)"
        )
        cur.execute("CREATE INDEX idx_wallet_txns_account ON wallet_txns (account_id)")
        cur.execute("CREATE INDEX idx_wallet_txns_device ON wallet_txns (device_id)")
    finally:
        cur.close()
    conn.commit()
    if compute_hash:
        return compute_dataset_sha256(conn, seed=seed)
    return {"seed": seed, "rule_count": 120, "event_count": NUM_EVENTS, "txn_count": NUM_TXNS}


def main() -> int:
    pool = get_pool()
    with pool.connection() as conn:
        summary = seed_database(conn, seed=SEED, reset=True, compute_hash=True)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
