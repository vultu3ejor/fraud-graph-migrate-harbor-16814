#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Harbor milestone DAG, checkpoint, and telemetry trace validator.

Validates:
1. `milestones/DAG.json`: acyclic DAG verified via Kahn's topological sort,
   valid dependency references, and existing checkpoint directories.
2. Optional replay of checkpoint verification scripts in topological order.
3. `milestones/trace.jsonl`: required schema fields (`timestamp`, `wait_ms`,
   `input_tokens`, `output_tokens`, `milestone_id`) and referential integrity.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import heapq
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

REQUIRED_TRACE_FIELDS: tuple[str, ...] = (
    "timestamp",
    "wait_ms",
    "input_tokens",
    "output_tokens",
    "milestone_id",
)

DEFAULT_CHECKPOINT_SCRIPTS: tuple[str, ...] = (
    "verify.sh",
    "check.sh",
    "checkpoint.sh",
    "verify.py",
    "check.py",
)


def _is_real_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return not math.isnan(value) and not math.isinf(value)
    return False


def _is_nonneg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _parse_timestamp(value: Any) -> tuple[bool, float | None, str | None]:
    if isinstance(value, bool):
        return False, None, "timestamp must be ISO-8601 string or epoch number, not bool"
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value) or value <= 0:
            return False, None, "numeric timestamp must be positive finite number"
        return True, float(value), None
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        iso = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            dt = datetime.fromisoformat(iso)
            return True, dt.timestamp(), None
        except ValueError:
            return False, None, f"invalid ISO-8601 timestamp: '{value}'"
    return False, None, "timestamp must be non-empty ISO-8601 string or epoch number"


def _normalize_milestones(dag_data: Any) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Extract normalized milestone map `{id: {id, depends_on, checkpoint_dir, checkpoint_script, raw}}`."""
    errors: list[str] = []
    milestones: dict[str, dict[str, Any]] = {}

    if not isinstance(dag_data, dict):
        return {}, ["DAG.json root must be a JSON object"]

    raw_items = dag_data.get("milestones")
    if raw_items is None:
        raw_items = dag_data.get("nodes")
    if raw_items is None:
        raw_items = dag_data.get("tasks")

    if isinstance(raw_items, dict):
        iterable: list[tuple[str | None, Any]] = [(str(k), v) for k, v in raw_items.items()]
    elif isinstance(raw_items, list):
        iterable = [(None, item) for item in raw_items]
    else:
        return {}, ["DAG.json must contain a 'milestones' (or 'nodes') list or object"]

    if not iterable:
        return {}, ["DAG.json contains zero milestones"]

    for idx, (key_id, item) in enumerate(iterable):
        if not isinstance(item, dict):
            errors.append(f"milestone entry #{idx} must be a JSON object")
            continue
        mid = item.get("id", key_id)
        if not isinstance(mid, str) or not mid.strip():
            errors.append(f"milestone entry #{idx} is missing a valid non-empty string 'id'")
            continue
        mid = mid.strip()
        if mid in milestones:
            errors.append(f"duplicate milestone id: '{mid}'")
            continue

        raw_deps = item.get("depends_on")
        if raw_deps is None:
            raw_deps = item.get("dependencies")
        if raw_deps is None:
            raw_deps = item.get("deps", [])
        if not isinstance(raw_deps, list) or not all(isinstance(d, str) and d.strip() for d in raw_deps):
            errors.append(f"milestone '{mid}': depends_on must be a list of non-empty strings")
            deps: list[str] = []
        else:
            deps = [d.strip() for d in raw_deps]

        cp_dir = item.get("checkpoint_dir")
        if cp_dir is None:
            cp_dir = item.get("checkpoint")
        if cp_dir is not None and (not isinstance(cp_dir, str) or not cp_dir.strip()):
            errors.append(f"milestone '{mid}': checkpoint_dir must be a non-empty string")
            cp_dir = None

        cp_script = item.get("checkpoint_script")
        if cp_script is None:
            cp_script = item.get("verify_script")
        if cp_script is not None and (not isinstance(cp_script, str) or not cp_script.strip()):
            errors.append(f"milestone '{mid}': checkpoint_script must be a non-empty string")
            cp_script = None

        milestones[mid] = {
            "id": mid,
            "depends_on": deps,
            "checkpoint_dir": cp_dir,
            "checkpoint_script": cp_script,
        }

    # Optional explicit edges list: [{"from": "M1", "to": "M2"}] or [["M1", "M2"]]
    raw_edges = dag_data.get("edges", [])
    if raw_edges is not None:
        if not isinstance(raw_edges, list):
            errors.append("DAG.json 'edges' must be a list if present")
        else:
            for idx, edge in enumerate(raw_edges):
                if isinstance(edge, dict) and "from" in edge and "to" in edge:
                    src, dst = edge["from"], edge["to"]
                elif isinstance(edge, list) and len(edge) == 2:
                    src, dst = edge[0], edge[1]
                else:
                    errors.append(f"edge #{idx} must be {{from, to}} or [from, to]")
                    continue
                if not isinstance(src, str) or not isinstance(dst, str):
                    errors.append(f"edge #{idx} endpoints must be strings")
                    continue
                if dst not in milestones:
                    errors.append(f"edge #{idx} target '{dst}' not found in milestones")
                    continue
                if src not in milestones[dst]["depends_on"]:
                    milestones[dst]["depends_on"].append(src)

    return milestones, errors


def kahns_topological_sort(milestones: dict[str, dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    """Run deterministic Kahn's topological sort.

    Returns `(topo_order, cycle_nodes, graph_errors)`.
    """
    graph_errors: list[str] = []
    in_degree: dict[str, int] = {mid: 0 for mid in milestones}
    adjacency: dict[str, list[str]] = {mid: [] for mid in milestones}

    for mid, info in milestones.items():
        seen_deps: set[str] = set()
        for dep in info["depends_on"]:
            if dep == mid:
                graph_errors.append(f"self-dependency cycle detected on milestone '{mid}'")
                continue
            if dep not in milestones:
                graph_errors.append(f"milestone '{mid}' depends on unknown milestone '{dep}'")
                continue
            if dep in seen_deps:
                continue
            seen_deps.add(dep)
            adjacency[dep].append(mid)
            in_degree[mid] += 1

    if graph_errors:
        return [], [], graph_errors

    heap: list[str] = [mid for mid, deg in in_degree.items() if deg == 0]
    heapq.heapify(heap)
    topo_order: list[str] = []

    while heap:
        node = heapq.heappop(heap)
        topo_order.append(node)
        for neighbor in sorted(adjacency[node]):
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                heapq.heappush(heap, neighbor)

    if len(topo_order) != len(milestones):
        cycle_nodes = sorted(mid for mid, deg in in_degree.items() if deg > 0)
        graph_errors.append(
            f"cycle detected in milestone DAG involving nodes: {', '.join(cycle_nodes)}"
        )
        return [], cycle_nodes, graph_errors

    return topo_order, [], []


def _resolve_checkpoint_dir(
    mid: str,
    explicit_dir: str | None,
    dag_dir: Path,
    repo_root: Path,
) -> Path:
    if explicit_dir:
        raw = Path(explicit_dir)
        if raw.is_absolute():
            return raw
        cand_dag = dag_dir / raw
        if cand_dag.exists():
            return cand_dag
        cand_repo = repo_root / raw
        if cand_repo.exists():
            return cand_repo
        return cand_dag
    # Fallback convention: milestones/checkpoints/<mid> or milestones/<mid>
    cand_cp = dag_dir / "checkpoints" / mid
    if cand_cp.exists():
        return cand_cp
    return dag_dir / mid


def _find_checkpoint_script(cp_dir: Path, explicit_script: str | None, repo_root: Path) -> Path | None:
    if explicit_script:
        raw = Path(explicit_script)
        if raw.is_absolute():
            return raw
        cand_cp = cp_dir / raw
        if cand_cp.exists():
            return cand_cp
        cand_repo = repo_root / raw
        if cand_repo.exists():
            return cand_repo
        return cand_cp
    for name in DEFAULT_CHECKPOINT_SCRIPTS:
        cand = cp_dir / name
        if cand.is_file():
            return cand
    return None


def _run_checkpoint_script(script_path: Path, cwd: Path, timeout_sec: int) -> dict[str, Any]:
    start = time.monotonic()
    if script_path.suffix == ".py":
        cmd = [sys.executable, str(script_path)]
    elif os.access(script_path, os.X_OK):
        cmd = [str(script_path)]
    else:
        cmd = ["bash", str(script_path)]

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        elapsed_ms = round((time.monotonic() - start) * 1000.0, 2)
        return {
            "script": str(script_path),
            "exit_code": proc.returncode,
            "passed": proc.returncode == 0,
            "duration_ms": elapsed_ms,
            "stdout_tail": proc.stdout[-1000:],
            "stderr_tail": proc.stderr[-1000:],
        }
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.monotonic() - start) * 1000.0, 2)
        return {
            "script": str(script_path),
            "exit_code": -1,
            "passed": False,
            "duration_ms": elapsed_ms,
            "stdout_tail": "",
            "stderr_tail": f"checkpoint script timed out after {timeout_sec}s",
        }


def validate_trace_jsonl(
    trace_path: Path,
    valid_milestone_ids: set[str],
    require_all_milestones: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    total_events = 0
    total_wait_ms = 0.0
    total_input_tokens = 0
    total_output_tokens = 0
    per_milestone_counts: dict[str, int] = {}
    prev_ts: float | None = None

    if not trace_path.is_file():
        return {
            "path": str(trace_path),
            "valid": False,
            "errors": [f"trace file not found: {trace_path}"],
            "warnings": [],
            "summary": {
                "event_count": 0,
                "total_wait_ms": 0.0,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "milestones_covered": [],
                "milestones_uncovered": sorted(valid_milestone_ids),
            },
        }

    raw_text = trace_path.read_text(encoding="utf-8")
    for lineno, line in enumerate(raw_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            errors.append(f"trace.jsonl line {lineno}: invalid JSON ({exc.msg})")
            continue
        if not isinstance(obj, dict):
            errors.append(f"trace.jsonl line {lineno}: entry must be a JSON object")
            continue

        total_events += 1
        missing_fields = [f for f in REQUIRED_TRACE_FIELDS if f not in obj]
        if missing_fields:
            errors.append(
                f"trace.jsonl line {lineno}: missing required fields: {', '.join(missing_fields)}"
            )
            continue

        ts_ok, ts_epoch, ts_err = _parse_timestamp(obj["timestamp"])
        if not ts_ok:
            errors.append(f"trace.jsonl line {lineno}: {ts_err}")
        elif prev_ts is not None and ts_epoch is not None and ts_epoch < prev_ts:
            warnings.append(f"trace.jsonl line {lineno}: timestamp decreased relative to previous event")
        if ts_epoch is not None:
            prev_ts = ts_epoch

        wait_ms = obj["wait_ms"]
        if not _is_real_number(wait_ms) or float(wait_ms) < 0:
            errors.append(f"trace.jsonl line {lineno}: wait_ms must be a non-negative number")
        else:
            total_wait_ms += float(wait_ms)

        in_tok = obj["input_tokens"]
        if not _is_nonneg_int(in_tok):
            errors.append(f"trace.jsonl line {lineno}: input_tokens must be a non-negative integer")
        else:
            total_input_tokens += in_tok

        out_tok = obj["output_tokens"]
        if not _is_nonneg_int(out_tok):
            errors.append(f"trace.jsonl line {lineno}: output_tokens must be a non-negative integer")
        else:
            total_output_tokens += out_tok

        mid = obj["milestone_id"]
        if not isinstance(mid, str) or not mid.strip():
            errors.append(f"trace.jsonl line {lineno}: milestone_id must be a non-empty string")
        else:
            mid = mid.strip()
            if valid_milestone_ids and mid not in valid_milestone_ids:
                errors.append(
                    f"trace.jsonl line {lineno}: milestone_id '{mid}' does not exist in DAG.json"
                )
            else:
                per_milestone_counts[mid] = per_milestone_counts.get(mid, 0) + 1

    if total_events == 0:
        errors.append("trace.jsonl contains zero trace events")

    covered = sorted(per_milestone_counts.keys())
    uncovered = sorted(valid_milestone_ids - set(covered))
    if uncovered:
        msg = f"milestones not referenced in trace.jsonl: {', '.join(uncovered)}"
        if require_all_milestones:
            errors.append(msg)
        else:
            warnings.append(msg)

    return {
        "path": str(trace_path),
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "event_count": total_events,
            "total_wait_ms": round(total_wait_ms, 2),
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "per_milestone_events": dict(sorted(per_milestone_counts.items())),
            "milestones_covered": covered,
            "milestones_uncovered": uncovered,
        },
    }


def verify_milestones(
    repo_root: Path,
    dag_arg: str = "milestones/DAG.json",
    trace_arg: str | None = None,
    replay: bool = False,
    replay_timeout: int = 120,
    require_replay_scripts: bool = False,
    require_all_milestones_traced: bool = False,
    skip_trace: bool = False,
) -> dict[str, Any]:
    root_resolved = repo_root.resolve()
    dag_raw = Path(dag_arg)
    dag_path = dag_raw.resolve() if dag_raw.is_absolute() else (root_resolved / dag_raw).resolve()
    dag_dir = dag_path.parent

    if trace_arg is not None:
        tr_raw = Path(trace_arg)
        trace_path = tr_raw.resolve() if tr_raw.is_absolute() else (root_resolved / tr_raw).resolve()
    else:
        trace_path = dag_dir / "trace.jsonl"

    errors: list[str] = []
    warnings: list[str] = []
    topo_order: list[str] = []
    cycle_nodes: list[str] = []
    checkpoints_report: dict[str, dict[str, Any]] = {}
    replay_report: dict[str, dict[str, Any]] = {}
    milestones: dict[str, dict[str, Any]] = {}

    if not dag_path.is_file():
        errors.append(f"DAG file not found: {dag_path}")
    else:
        try:
            dag_data = json.loads(dag_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"invalid JSON in {dag_path}: {exc}")
            dag_data = None

        if dag_data is not None:
            milestones, norm_errors = _normalize_milestones(dag_data)
            errors.extend(norm_errors)

            if milestones and not norm_errors:
                topo_order, cycle_nodes, graph_errors = kahns_topological_sort(milestones)
                errors.extend(graph_errors)

            for mid in sorted(milestones.keys()):
                info = milestones[mid]
                cp_dir = _resolve_checkpoint_dir(mid, info["checkpoint_dir"], dag_dir, root_resolved)
                exists = cp_dir.is_dir()
                if not exists:
                    errors.append(f"milestone '{mid}': checkpoint directory not found: {cp_dir}")
                script_path = _find_checkpoint_script(cp_dir, info["checkpoint_script"], root_resolved) if exists else None
                if info["checkpoint_script"] and (script_path is None or not script_path.is_file()):
                    errors.append(
                        f"milestone '{mid}': configured checkpoint_script not found: {info['checkpoint_script']}"
                    )
                checkpoints_report[mid] = {
                    "checkpoint_dir": str(cp_dir),
                    "exists": exists,
                    "script": str(script_path) if script_path and script_path.is_file() else None,
                }

            if replay and topo_order:
                for mid in topo_order:
                    cp_meta = checkpoints_report.get(mid, {})
                    script_str = cp_meta.get("script")
                    if not script_str:
                        msg = f"milestone '{mid}': no checkpoint script found for replay"
                        if require_replay_scripts:
                            errors.append(msg)
                        else:
                            warnings.append(msg)
                        continue
                    res = _run_checkpoint_script(Path(script_str), cwd=root_resolved, timeout_sec=replay_timeout)
                    replay_report[mid] = res
                    if not res["passed"]:
                        errors.append(
                            f"milestone '{mid}': checkpoint script failed (exit={res['exit_code']}): {script_str}"
                        )

    if skip_trace:
        trace_result: dict[str, Any] = {"skipped": True, "valid": True, "errors": [], "warnings": []}
    else:
        trace_result = validate_trace_jsonl(
            trace_path,
            valid_milestone_ids=set(milestones.keys()),
            require_all_milestones=require_all_milestones_traced,
        )
        errors.extend(trace_result["errors"])
        warnings.extend(trace_result["warnings"])

    status = "PASS" if not errors else "FAIL"
    return {
        "status": status,
        "repo_root": str(root_resolved),
        "dag_path": str(dag_path),
        "milestone_count": len(milestones),
        "acyclic": len(cycle_nodes) == 0 and len(topo_order) == len(milestones) and len(milestones) > 0,
        "topological_order": topo_order,
        "cycle_nodes": cycle_nodes,
        "checkpoints": checkpoints_report,
        "replay_executed": replay,
        "replay_results": replay_report,
        "trace": trace_result,
        "errors": errors,
        "warnings": warnings,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate Harbor milestones/DAG.json, checkpoints, and milestones/trace.jsonl."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=".",
        help="Target Harbor repository directory (default: current directory).",
    )
    parser.add_argument(
        "--dag",
        default="milestones/DAG.json",
        help="Path to DAG.json relative to target or absolute (default: milestones/DAG.json).",
    )
    parser.add_argument(
        "--trace",
        default=None,
        help="Path to trace.jsonl (default: trace.jsonl beside DAG.json).",
    )
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Execute checkpoint scripts in Kahn's topological order.",
    )
    parser.add_argument(
        "--replay-timeout",
        type=int,
        default=120,
        help="Per-checkpoint script timeout in seconds (default: 120).",
    )
    parser.add_argument(
        "--require-replay-scripts",
        action="store_true",
        help="Fail when --replay is set and a milestone lacks a checkpoint script.",
    )
    parser.add_argument(
        "--require-all-milestones-traced",
        action="store_true",
        help="Fail if any DAG milestone is missing from trace.jsonl.",
    )
    parser.add_argument(
        "--skip-trace",
        action="store_true",
        help="Skip trace.jsonl validation.",
    )
    parser.add_argument(
        "--report-out",
        default=None,
        help="Optional path to write JSON validation report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    target = Path(args.target)
    if not target.is_dir():
        print(json.dumps({"status": "FAIL", "errors": [f"target is not a directory: {target}"]}, indent=2, sort_keys=True))
        return 1

    result = verify_milestones(
        repo_root=target,
        dag_arg=args.dag,
        trace_arg=args.trace,
        replay=args.replay,
        replay_timeout=args.replay_timeout,
        require_replay_scripts=args.require_replay_scripts,
        require_all_milestones_traced=args.require_all_milestones_traced,
        skip_trace=args.skip_trace,
    )
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.report_out:
        out_path = Path(args.report_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
