# fraud_graph_migrate_harbor_16814

Harbor Ultra Long Horizon benchmark environment (B4 Expert) modeling a zero-downtime V1-to-V2 migration of a digital-wallet anti-fraud rule engine and device-graph store in a 2-container offline FastAPI + PostgreSQL 16 stack (`<= 1.5 GB RAM`, `<= 2 vCPU`, `seed=416814`).

## Coupled Migration Scope

1. Expand V2 JSON-AST rules (`risk_rules_v2`) and range-partitioned device-graph edges (`device_graph_edges_v2`) while keeping live V1 `POST /api/v1/score` online (HTTP 200).
2. Compile all 120 V1 CSV-DSL rules into canonical JSON-AST and run a 25,000-transaction shadow-diff parity check (`GET /api/v2/migration/shadow-diff`) with 0 ALLOW/REVIEW/BLOCK divergence and `p95 < 60ms`.
3. Execute idempotent dual-write and cursor-checkpointed chunk backfill (`graph_backfill.py`) that survives mid-run worker crashes and produces 0 duplicate edges under 16 parallel live scoring calls.
4. Enforce a gated cutover (`POST /api/v2/migration/cutover` returning HTTP 409 when false-negative drift > 0 and HTTP 200 on 0 drift) plus reversible V1 rollback (`POST /api/v2/migration/rollback`) with database-enforced append-only audit rows.

## Repository Layout

- `task.yaml`, `task.toml`, `instruction.md`: Harbor task metadata and engineering specification.
- `Dockerfile`, `docker-compose.yml`: Offline 2-container `python:3.12-slim` + `postgres:16-alpine` stack with internal-only bridge network and baked wheelhouse.
- `environment/`: Baseline V1 FastAPI service, PostgreSQL schema (`db/schema_v1.sql`), and deterministic `seed=416814` generator (`seed_fraud.py`: 120 rules, 30,000 device events, 25,000 wallet transactions).
- `solution/`: Idempotent `solve.sh`, oracle `reference.patch`, and distinct valid `alt_impl.patch`.
- `tests/`: Decoupled functional grading suite (`test_outputs.py`), helpers (`helpers.py`, `conftest.py`), and anti-cheat suite (`test_anti_cheat.py`).
- `milestones/` and `checkpoints/m1..m4/`: Acyclic M1-M4 dependency DAG, telemetry `trace.jsonl`, and replayable git/SQL checkpoints.
- `audit/`: Full offline verification harness (`verify_all.sh`), mutation runner (`run_mutants.py`), milestone verifier (`verify_milestones.py`), reproducibility/nop/oracle/alt/negative-control/trial/compliance logs, and `SHA256SUMS`.

## Offline Reproduction

```bash
sha256sum -c audit/SHA256SUMS
bash audit/verify_all.sh
```
