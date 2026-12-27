#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC3 fast AST/domain mutation harness executing 24 mutants across all 4 modules (<2 min)."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mutant_catalog import MUTANTS, MutantSpec  # noqa: E402
from mutant_db import (  # noqa: E402
    cleanup_worker_dbs,
    clone_worker_db,
    prepare_seed_template,
    replace_db_name,
)


def _prepare_oracle_dir(src_env: Path, patch_path: Path, dst_root: Path) -> Path:
    env_dst = dst_root / "environment"
    shutil.copytree(src_env, env_dst)
    proc = subprocess.run(
        ["patch", "-p1", "--forward"],
        input=patch_path.read_text(encoding="utf-8"),
        cwd=str(dst_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed applying reference.patch:\n{proc.stdout}\n{proc.stderr}")
    return env_dst


def _run_pytest(
    env_dir: Path,
    tests_dir: Path,
    db_url: str,
    expr: str | None = None,
    *,
    pre_seeded: bool = True,
) -> tuple[int, str]:
    env = os.environ.copy()
    env["HARBOR_ENV_DIR"] = str(env_dir)
    env["PYTHONPATH"] = str(env_dir)
    env["DATABASE_URL"] = db_url
    if pre_seeded:
        env["HARBOR_PRE_SEEDED"] = "1"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-x",
        "--tb=line",
        "-o",
        "cache_dir=/tmp/pytest_cache",
        str(tests_dir / "test_outputs.py"),
    ]
    if expr:
        cmd.extend(["-k", expr])
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def _eval_one_mutant(
    spec: MutantSpec,
    oracle_env: Path,
    td_path: Path,
    tests_dir: Path,
    base_db_url: str,
    db_queue: queue.Queue[str],
) -> dict[str, object]:
    db_name = db_queue.get()
    m_start = time.monotonic()
    run_env = td_path / f"run_{spec.mutant_id}"
    try:
        clone_worker_db(base_db_url, db_name)
        db_url = replace_db_name(base_db_url, db_name)
        shutil.copytree(oracle_env, run_env)
        target_file = run_env / spec.rel_path
        original = target_file.read_text(encoding="utf-8")
        if spec.old_snippet not in original:
            raise RuntimeError(f"Mutant {spec.mutant_id}: snippet not found in {spec.rel_path}")
        mutated = original.replace(spec.old_snippet, spec.new_snippet, 1)
        if mutated == original:
            raise RuntimeError(f"Mutant {spec.mutant_id}: produced no-op diff")
        target_file.write_text(mutated, encoding="utf-8")

        diff_lines = list(
            difflib.unified_diff(
                original.splitlines(),
                mutated.splitlines(),
                fromfile=f"a/{spec.rel_path}",
                tofile=f"b/{spec.rel_path}",
                lineterm="",
                n=1,
            )
        )
        rc, out = _run_pytest(run_env, tests_dir, db_url=db_url, expr=spec.pytest_expr)
        dur_ms = round((time.monotonic() - m_start) * 1000.0, 2)
        first_fail = next(
            (
                ln
                for ln in out.splitlines()
                if ln.startswith("FAILED ") or "AssertionError" in ln or "Error:" in ln
            ),
            out.splitlines()[-1] if out.splitlines() else "",
        )
        return {
            "mutant_id": spec.mutant_id,
            "module": spec.module,
            "file": spec.rel_path,
            "description": spec.description,
            "status": "KILLED" if rc != 0 else "SURVIVED",
            "exit_code": rc,
            "duration_ms": dur_ms,
            "evidence_line": first_fail[:240],
            "diff": "\n".join(diff_lines),
        }
    finally:
        shutil.rmtree(run_env, ignore_errors=True)
        db_queue.put(db_name)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run fast AST/domain mutation audit (<2 min).")
    parser.add_argument("--env-dir", default="/workspace/environment")
    parser.add_argument("--patch", default="/solution/reference.patch")
    parser.add_argument("--tests-dir", default="/tests")
    parser.add_argument("--min-kill-rate", type=float, default=0.90)
    parser.add_argument("--budget-seconds", type=float, default=120.0)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--out", default=None, help="Optional JSON output path.")
    args = parser.parse_args()

    t_start = time.monotonic()
    src_env = Path(args.env_dir).resolve()
    patch_path = Path(args.patch).resolve()
    tests_dir = Path(args.tests_dir).resolve()
    base_db_url = os.environ.get(
        "DATABASE_URL", "postgresql://fraudlab:fraudlab_offline_dev@db:5432/fraud_graph"
    )
    worker_dbs = [f"fraud_graph_mut_w{i}" for i in range(max(1, args.workers))]

    try:
        with tempfile.TemporaryDirectory(prefix="ch16814_mut_") as td:
            td_path = Path(td)
            oracle_root = td_path / "oracle"
            oracle_root.mkdir()
            oracle_env = _prepare_oracle_dir(src_env, patch_path, oracle_root)
            prepare_seed_template(base_db_url, oracle_env)
            clone_worker_db(base_db_url, worker_dbs[0])
            base_rc, base_out = _run_pytest(
                oracle_env,
                tests_dir,
                db_url=replace_db_name(base_db_url, worker_dbs[0]),
                expr="test_m1_v1_baseline_seed_and_live_scoring",
            )
            if base_rc != 0:
                sys.stderr.write(f"ERROR: unmutated oracle failed baseline check:\n{base_out}\n")
                return 1

            db_queue: queue.Queue[str] = queue.Queue()
            for name in worker_dbs:
                db_queue.put(name)
            with ThreadPoolExecutor(max_workers=len(worker_dbs)) as pool:
                futs = [
                    pool.submit(
                        _eval_one_mutant,
                        spec,
                        oracle_env,
                        td_path,
                        tests_dir,
                        base_db_url,
                        db_queue,
                    )
                    for spec in MUTANTS
                ]
                results = [fut.result() for fut in futs]
    finally:
        cleanup_worker_dbs(base_db_url, worker_dbs)

    killed = sum(1 for r in results if r["status"] == "KILLED")
    elapsed_s = round(time.monotonic() - t_start, 2)
    total = len(results)
    kill_rate = round(killed / total, 4) if total else 0.0
    passed = total >= 20 and kill_rate >= args.min_kill_rate and elapsed_s < args.budget_seconds

    report = {
        "schema_version": "1.0",
        "task_id": "fraud_graph_migrate_harbor_16814",
        "status": "PASS" if passed else "FAIL",
        "summary": {
            "total_mutants": total,
            "killed": killed,
            "survived": total - killed,
            "kill_rate": kill_rate,
            "min_kill_rate": args.min_kill_rate,
            "elapsed_seconds": elapsed_s,
            "budget_seconds": args.budget_seconds,
        },
        "mutants": results,
    }
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
