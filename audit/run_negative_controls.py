#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AC2 negative-control verifier: confirms v1_passthrough and drop_rule cheats MUST fail."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _prepare_oracle(src_env: Path, patch_path: Path, dst_root: Path) -> Path:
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
        raise RuntimeError(f"Failed applying oracle patch: {proc.stdout}\n{proc.stderr}")
    return env_dst


def _run_pytest(env_dir: Path, tests_dir: Path, expr: str) -> tuple[int, str]:
    env = os.environ.copy()
    env["HARBOR_ENV_DIR"] = str(env_dir)
    env["PYTHONPATH"] = str(env_dir)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-x",
            "--tb=short",
            "-o",
            "cache_dir=/tmp/pytest_cache",
            str(tests_dir / "test_outputs.py"),
            "-k",
            expr,
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def main() -> int:
    src_env = Path("/workspace/environment")
    patch_path = Path("/solution/reference.patch")
    tests_dir = Path("/tests")

    failures = 0
    with tempfile.TemporaryDirectory(prefix="ch16814_neg_") as td:
        td_path = Path(td)

        # Negative Control 1: v1_passthrough (V2 silently delegates scoring to V1 CSV engine)
        nc1_root = td_path / "nc_v1_passthrough"
        nc1_root.mkdir()
        nc1_env = _prepare_oracle(src_env, patch_path, nc1_root)
        risk_api = nc1_env / "app" / "risk_api.py"
        orig_api = risk_api.read_text(encoding="utf-8")
        cheat_api = orig_api.replace(
            "decision = score_with_v2_rules(load_v2_rules(conn), features)",
            "decision = score_with_v1_rules(load_v1_rules(conn), features)",
        )
        assert cheat_api != orig_api
        risk_api.write_text(cheat_api, encoding="utf-8")

        rc1, out1 = _run_pytest(
            nc1_env, tests_dir, "test_m2_compile_120_rules_ast_and_no_v1_passthrough"
        )
        print("=== Negative Control 1: v1_passthrough ===")
        print(f"exit_code={rc1} (expected non-zero)")
        print(out1[-1200:])
        if rc1 == 0:
            print("ERROR: v1_passthrough cheat unexpectedly passed!", file=sys.stderr)
            failures += 1

        # Negative Control 2: drop_rule (compiler silently drops rule R001 during migration)
        nc2_root = td_path / "nc_drop_rule"
        nc2_root.mkdir()
        nc2_env = _prepare_oracle(src_env, patch_path, nc2_root)
        compiler = nc2_env / "app" / "rule_compiler.py"
        orig_cmp = compiler.read_text(encoding="utf-8")
        cheat_cmp = orig_cmp.replace(
            "        for rule in v1_rules:",
            (
                "        for rule in v1_rules:\n"
                '            if rule.rule_id == "R001":\n'
                "                continue"
            ),
            1,
        )
        assert cheat_cmp != orig_cmp
        compiler.write_text(cheat_cmp, encoding="utf-8")

        rc2, out2 = _run_pytest(
            nc2_env,
            tests_dir,
            "test_m2_compile_120_rules_ast_and_no_v1_passthrough or test_m4_shadow_diff",
        )
        print("\n=== Negative Control 2: drop_rule ===")
        print(f"exit_code={rc2} (expected non-zero)")
        print(out2[-1200:])
        if rc2 == 0:
            print("ERROR: drop_rule cheat unexpectedly passed!", file=sys.stderr)
            failures += 1

    print(f"\nNegative Controls Summary: {2 - failures}/2 cheats rejected")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
