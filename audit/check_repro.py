#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC1 reproducibility verifier: confirms identical seed=416814 SHA-256 across runs and builds."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ENV_DIR = Path(os.environ.get("HARBOR_ENV_DIR", "/workspace/environment")).resolve()
if str(ENV_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_DIR))

from app.db import get_pool  # noqa: E402
from seed_fraud import SEED, seed_database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify deterministic seed=416814 SHA-256.")
    parser.add_argument("--compare-hash", default=None, help="Prior build combined SHA-256.")
    parser.add_argument("--compare-txns-hash", default=None, help="Prior build 25k-txn SHA-256.")
    args = parser.parse_args()

    pool = get_pool()
    with pool.connection() as conn:
        run1 = seed_database(conn, seed=SEED, reset=True, compute_hash=True, use_cache=False)
    with pool.connection() as conn:
        run2 = seed_database(conn, seed=SEED, reset=True, compute_hash=True, use_cache=False)

    same_in_build = (
        run1["combined_sha256"] == run2["combined_sha256"]
        and run1["txns_sha256"] == run2["txns_sha256"]
    )
    same_across_builds = True
    if args.compare_hash is not None:
        same_across_builds = same_across_builds and (run1["combined_sha256"] == args.compare_hash)
    if args.compare_txns_hash is not None:
        same_across_builds = same_across_builds and (run1["txns_sha256"] == args.compare_txns_hash)

    passed = (
        same_in_build
        and same_across_builds
        and run1["rule_count"] == 120
        and run1["event_count"] == 30000
        and run1["txn_count"] == 25000
    )
    report = {
        "schema_version": "1.0",
        "task_id": "fraud_graph_migrate_harbor_16814",
        "seed": SEED,
        "status": "PASS" if passed else "FAIL",
        "rule_count": run1["rule_count"],
        "event_count": run1["event_count"],
        "txn_count": run1["txn_count"],
        "run1_combined_sha256": run1["combined_sha256"],
        "run2_combined_sha256": run2["combined_sha256"],
        "txns_sha256": run1["txns_sha256"],
        "rules_sha256": run1["rules_sha256"],
        "events_sha256": run1["events_sha256"],
        "prior_build_combined_sha256": args.compare_hash,
        "prior_build_txns_sha256": args.compare_txns_hash,
        "identical_within_build": same_in_build,
        "identical_across_builds": same_across_builds,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
