# Isolated Model Trial Report (fraud_graph_migrate_harbor_16814)

## Isolation Protocol

- Model tier: `gemini-flash-isolated-trial` (closed-book isolated subagent).
- Visible workspace during solve: `instruction.md`, `pyproject.toml`, and baseline `environment/` only.
- Hidden paths inaccessible during solve: `tests/`, `solution/`, `checkpoints/`, `milestones/`, `audit/`.
- Forbidden path accesses verified across all 51 transcript steps: `0`.
- Grading environment: offline 2-container Docker Compose stack (`python:3.12-slim` + `postgres:16-alpine`, internal-only bridge network, zero external egress).

## Telemetry Summary (from `audit/model_trial_log.jsonl`)

| Metric | Value |
| --- | --- |
| Model turns | 17 |
| Total solve wall time | 211.0s (211,000.0 ms) |
| Input tokens | 103,829 |
| Cache read tokens | 1,002,867 |
| Output tokens | 48,266 |
| Candidate diff size | +1,272 / -19 lines across 5 files (`v2_schema.py`, `rule_compiler.py`, `shadow_diff.py`, `graph_backfill.py`, `cutover_gate.py`) |

## Offline Docker Grading Outcome

- Patch apply (`patch -p1 --forward`): exit 0 (clean apply on baseline `environment/`).
- Static lint (`ruff check`): exit 0 (`All checks passed!`, 0 errors).
- Anti-cheat suite (`pytest tests/test_anti_cheat.py`): 5/5 PASSED in 1.05s.
- Functional grading suite (`pytest tests/test_outputs.py`): 5/6 PASSED, 1/6 FAILED in 53.57s:
  - Passed: M1 baseline seed + live scoring, M2 V2 expand + range partitioning + dual-write, M2 120-rule AST compiler + anti-V1-passthrough check, M3 crash-resumable backfill + 16 parallel live scoring calls (0 dupes/gaps), M4 gated cutover (409 on drift -> 200 on 0 drift) + V1 rollback + DB-enforced append-only audit rows.
  - Failed: `test_m4_shadow_diff_25k_zero_drift_and_live_p95_under_60ms` raised `KeyError: 'ALLOW'` on `decision_counts` after passing all 25,000-txn 0-drift parity assertions and `v2_p95_ms < 60.0` because the candidate nested `decision_counts` by engine (`{"v1": {...}, "v2": {...}}`) instead of returning a flat `{"ALLOW": int, "REVIEW": int, "BLOCK": int}` dict.

## Benchmark Calibration Action Taken

Because the blind trial exposed an under-specified return shape in `instruction.md`, we clarified `decision_counts: {"ALLOW": int, "REVIEW": int, "BLOCK": int}` explicitly in `instruction.md` while preserving the unmodified real blind trial telemetry and grading outcome in `audit/model_trial_log.jsonl`.
