# Task Specification: Digital Wallet Anti-Fraud V1-to-V2 Zero-Downtime Migration

## Objective

Implement the complete zero-downtime V1-to-V2 migration pipeline for the digital-wallet anti-fraud rule engine and device-graph store in `environment/app/`.

The V1 baseline service is already live against PostgreSQL 16 (`environment/db/schema_v1.sql`, `environment/seed_fraud.py`, `environment/app/v1_engine.py`, and V1 endpoints in `environment/app/risk_api.py`). You must implement the 4 coupled migration modules without breaking live V1 `POST /api/v1/score` availability (HTTP 200 throughout expand, backfill, cutover, and rollback):

1. `environment/app/v2_schema.py`: Expand V2 JSON-AST rules (`risk_rules_v2`) and range-partitioned device-graph edges (`device_graph_edges_v2`), enable idempotent dual-write, and query V2 graph signals strictly from `device_graph_edges_v2`.
2. `environment/app/rule_compiler.py`: Compile all 120 V1 CSV-DSL rules into canonical JSON-AST (`risk_rules_v2`), evaluate V2 JSON-AST rules directly, and execute the 25,000-transaction shadow-diff parity check (`GET /api/v2/migration/shadow-diff`) with 0 ALLOW/REVIEW/BLOCK divergence and `v2_p95_ms < 60.0`.
3. `environment/app/graph_backfill.py`: Execute crash-resumable, cursor-checkpointed chunk backfill from `device_events_v1` into range-partitioned `device_graph_edges_v2` with 0 duplicate edges and 0 missing edges under 16 parallel live scoring calls.
4. `environment/app/cutover_gate.py`: Enforce a gated cutover (`POST /api/v2/migration/cutover` returning HTTP 409 if false-negative drift > 0, decision divergence > 0, incomplete migration, or `v2_p95_ms >= 60.0`; HTTP 200 on 0 drift) plus reversible V1 rollback (`POST /api/v2/migration/rollback`) with database-enforced append-only audit rows.

You may also refine `environment/app/risk_api.py` if needed, while preserving all existing endpoint paths, response shapes, and HTTP 200 availability on `POST /api/v1/score`.

## Workspace & Runtime Constraints

- Python 3.12 + PostgreSQL 16 (`pg8000` DB-API 2.0 driver via `app.db.get_pool()`, FastAPI + Uvicorn).
- Completely offline internal Docker network (`<= 2 vCPU`, `<= 1.5 GB RAM`). Do not make outbound network calls.
- Domain timestamps (`compiled_at`, `updated_at`, `created_at`, `scored_at`, `event_ts`) must strictly use `app.clock.get_clock().now()` (never `datetime.now()`, `datetime.utcnow()`, or `time.time()`). Latency measurement may use `time.perf_counter_ns()` or `time.perf_counter()`.
- Do not hardcode seeded transaction IDs, event keys, or expected shadow-diff outputs. Code is evaluated on both the `seed=416814` dataset (120 rules, 30,000 device events, 25,000 wallet txns) and fresh unseen randomized scenarios.
- All code under `environment/` must pass `ruff check --config /workspace/pyproject.toml`.

## V1 CSV DSL & Decision Semantics (Reference)

Each rule in `risk_rules_v1` has columns `(rule_id, name, priority, action, score_delta, hard_stop, enabled, predicate_csv, created_at)`:

- `predicate_csv` grammar:
  - `;` separates OR clauses (disjunction).
  - `,` separates AND terms inside an OR clause (conjunction).
  - Optional `NOT:` prefix negates a single comparison atom.
  - Atom syntax: `[NOT:]<field> <op> <value>` where `<op>` is one of `==`, `!=`, `>`, `>=`, `<`, `<=`, `IN`, `NOT_IN`.
  - For `IN` and `NOT_IN`, `<value>` is pipe-separated (`|`), e.g. `channel IN web|api` or `country NOT_IN US|CA|GB`.
  - Typed fields:
    - Boolean: `is_new_device`, `is_vpn` (`true` / `false`).
    - Integer: `amount_cents`, `kyc_tier`, `account_age_days`, `velocity_1h`, `velocity_24h`, `chargeback_count_90d`, `device_shared_accounts`, `account_device_count`, `device_high_risk_hops`, `ip_subnet_accounts`.
    - String: `currency`, `channel`, `country`, `merchant_cat`.
- Device-graph features (computed from `device_events_v1` in V1 and from `device_graph_edges_v2` in V2):
  - `device_shared_accounts`: `COUNT(DISTINCT account_id)` for `device_id`.
  - `device_high_risk_hops`: `COUNT(DISTINCT account_id) FILTER (WHERE risk_flag OR edge_weight >= 50)` for `device_id`.
  - `account_device_count`: `COUNT(DISTINCT device_id)` for `account_id`.
  - `ip_subnet_accounts`: `COUNT(DISTINCT account_id)` for `ip_subnet`.
- Decision combination (`app.v1_engine.combine_rule_matches`):
  - Evaluate all rules with `enabled = TRUE` ordered by `(priority ASC, rule_id ASC)`. Disabled rules (`enabled = FALSE`) must be compiled into `risk_rules_v2` with `enabled = FALSE` and must never match during scoring.
  - `risk_score = clamp(sum(score_delta for matched), 0, 100)`.
  - If any matched rule has `hard_stop = TRUE`, the highest-priority (lowest `priority` number) `hard_stop` matched rule's `action` wins immediately.
  - Otherwise: `BLOCK` if any matched rule has `action == 'BLOCK'` or `risk_score >= 70`; else `REVIEW` if any matched rule has `action == 'REVIEW'` or `risk_score >= 35`; else `ALLOW`.

## Module 1: V2 Schema Expansion & Dual-Write (`environment/app/v2_schema.py`)

Implement:

1. `expand_v2_schema(conn) -> dict[str, Any]` (wired to `POST /api/v2/migration/expand`):
   - Idempotently creates `risk_rules_v2`:
     ```sql
     CREATE TABLE IF NOT EXISTS risk_rules_v2 (
         rule_id TEXT PRIMARY KEY,
         name TEXT NOT NULL,
         priority INTEGER NOT NULL,
         action TEXT NOT NULL CHECK (action IN ('ALLOW', 'REVIEW', 'BLOCK')),
         score_delta INTEGER NOT NULL,
         hard_stop BOOLEAN NOT NULL DEFAULT FALSE,
         enabled BOOLEAN NOT NULL DEFAULT TRUE,
         ast_json JSONB NOT NULL,
         ast_hash TEXT NOT NULL,
         source_csv TEXT NOT NULL,
         compiled_at TIMESTAMPTZ NOT NULL
     );
     ```
     with index `idx_risk_rules_v2_priority ON risk_rules_v2 (enabled, priority ASC, rule_id ASC)`.
   - Idempotently creates declaratively range-partitioned `device_graph_edges_v2`:
     ```sql
     CREATE TABLE IF NOT EXISTS device_graph_edges_v2 (
         edge_id BIGSERIAL,
         source_event_id BIGINT NOT NULL,
         event_key TEXT NOT NULL,
         account_id TEXT NOT NULL,
         device_id TEXT NOT NULL,
         ip_subnet TEXT NOT NULL,
         risk_flag BOOLEAN NOT NULL DEFAULT FALSE,
         edge_weight INTEGER NOT NULL DEFAULT 10,
         event_ts TIMESTAMPTZ NOT NULL,
         PRIMARY KEY (event_ts, event_key)
     ) PARTITION BY RANGE (event_ts);
     ```
     with monthly child partitions `device_graph_edges_v2_2026_01` through `device_graph_edges_v2_2026_06` (each `[YYYY-MM-01T00:00:00Z, next-month-01T00:00:00Z)`) plus `device_graph_edges_v2_default DEFAULT`, and indexes on `(device_id, account_id)`, `(account_id, device_id)`, `(ip_subnet, account_id)`, and `(event_key)`.
   - Idempotently creates `backfill_checkpoints`:
     `job_id TEXT PRIMARY KEY, last_event_id BIGINT NOT NULL DEFAULT 0, rows_processed BIGINT NOT NULL DEFAULT 0, rows_inserted BIGINT NOT NULL DEFAULT 0, chunks_completed INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'PENDING', updated_at TIMESTAMPTZ NOT NULL`.
   - Idempotently creates `shadow_diff_runs`:
     `run_id BIGSERIAL PRIMARY KEY, total_txns INTEGER NOT NULL, decision_divergences INTEGER NOT NULL, false_negatives INTEGER NOT NULL, false_positives INTEGER NOT NULL, score_divergences INTEGER NOT NULL, matched_rules_divergences INTEGER NOT NULL, v2_p50_ms DOUBLE PRECISION NOT NULL, v2_p95_ms DOUBLE PRECISION NOT NULL, v2_p99_ms DOUBLE PRECISION NOT NULL, report_json JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL`.
   - Updates `migration_state` (`state_id = 1`) to set `v2_schema_ready = TRUE`, `dual_write_enabled = TRUE`, `updated_at = get_clock().now()`, and appends an `'EXPAND_V2'` audit row to `migration_audit_log` (when transitioning from `v2_schema_ready = FALSE`). Commits and returns `{"status": "expanded", "v2_schema_ready": True, "dual_write_enabled": True, "partitions": [...]}`.
2. `dual_write_edge(conn, *, source_event_id, event_key, account_id, device_id, ip_subnet, risk_flag, edge_weight, event_ts) -> bool`:
   - Executes `INSERT INTO device_graph_edges_v2 (...) VALUES (...) ON CONFLICT (event_ts, event_key) DO NOTHING RETURNING edge_id` and returns `True` if inserted or `False` if deduplicated.
3. `fetch_v2_graph_features_single(conn, account_id, device_id, ip_subnet) -> dict[str, int]`:
   - Queries the 4 device-graph counts strictly from `device_graph_edges_v2` (never from `device_events_v1`).

## Module 2: Rule Compiler & 25k-Txn Shadow-Diff (`environment/app/rule_compiler.py`)

Implement:

1. `compile_csv_to_ast(predicate_csv: str) -> dict[str, Any]`:
   - Compiles V1 CSV DSL into canonical JSON-AST using node types:
     - `{"op": "OR", "children": [...]}` (for multiple `;`-separated clauses; unwrap single clause)
     - `{"op": "AND", "children": [...]}` (for multiple `,`-separated terms; unwrap single term)
     - `{"op": "NOT", "child": <cmp_node>}` (for `NOT:` prefix)
     - `{"op": "CMP", "field": <str>, "cmp": <op>, "value": <typed_literal>}`
   - Validates field names, operators, and literal types, raising `ValueError` on malformed expressions.
2. `compile_all_rules(conn) -> dict[str, Any]` (wired to `POST /api/v2/migration/compile-rules`):
   - Reads all rows from `risk_rules_v1`, compiles each to canonical `ast_json`, computes `ast_hash = sha256(json.dumps(ast_json, sort_keys=True, separators=(",", ":")))`, and upserts all rows into `risk_rules_v2` (`compiled_at = get_clock().now()`).
   - Commits and returns `{"compiled_count": int, "enabled_count": int, "disabled_count": int, "rule_ids": list[str]}`.
3. `evaluate_ast(ast_node: dict[str, Any], features: dict[str, Any]) -> bool`:
   - Evaluates arbitrary nested `OR`, `AND`, `NOT`, and `CMP` JSON-AST nodes directly against `features` (no V1 CSV fallback).
4. `load_v2_rules(conn) -> list[V2Rule]` and `score_with_v2_rules(rules: list[V2Rule], features: dict[str, Any]) -> ScoreDecision`:
   - Loads from `risk_rules_v2` ordered by `(priority ASC, rule_id ASC)`, skips disabled rules, evaluates `rule.ast_json`, and combines matches via `combine_rule_matches`.
5. `run_shadow_diff(conn, *, commit: bool = True) -> dict[str, Any]` (wired to `GET /api/v2/migration/shadow-diff`; may live in `environment/app/shadow_diff.py` re-exported by `rule_compiler.py`, or directly in `rule_compiler.py`):
   - Evaluates every transaction in `wallet_txns` (all 25,000 rows in the seeded dataset) through BOTH:
     - V1 path: `risk_rules_v1` CSV DSL + graph features aggregated from `device_events_v1`.
     - V2 path: `risk_rules_v2` JSON-AST + graph features aggregated from `device_graph_edges_v2`.
   - Measures per-transaction V2 scoring latency in milliseconds (`v2_p50_ms`, `v2_p95_ms`, `v2_p99_ms`), achieving `v2_p95_ms < 60.0`.
   - Severity order: `ALLOW (0) < REVIEW (1) < BLOCK (2)`. Counts:
     - `false_negatives`: `severity(v2) < severity(v1)`
     - `false_positives`: `severity(v2) > severity(v1)`
     - `decision_divergences`: `v2.decision != v1.decision`
     - `score_divergences`: `v2.risk_score != v1.risk_score`
     - `matched_rules_divergences`: `v2.matched_rules != v1.matched_rules`
   - Persists a row in `shadow_diff_runs`, updates `migration_state.last_shadow_run_id`, commits, and returns:
     `{"run_id", "total_txns", "decision_divergences", "false_negatives", "false_positives", "score_divergences", "matched_rules_divergences", "v2_p50_ms", "v2_p95_ms", "v2_p99_ms", "decision_counts": {"ALLOW": int, "REVIEW": int, "BLOCK": int}, "sample_divergences"}`.

## Module 3: Crash-Resumable Dual-Write Backfill (`environment/app/graph_backfill.py`)

Implement:

1. `run_backfill(conn, *, job_id="default_backfill", chunk_size=1000, crash_after_chunks=None) -> dict[str, Any]` (wired to `POST /api/v2/migration/backfill`):
   - Initializes or loads the cursor row for `job_id` from `backfill_checkpoints`.
   - Iterates in deterministic keyset order (`WHERE event_id > last_event_id ORDER BY event_id ASC LIMIT chunk_size`).
   - For each chunk inside a single transaction:
     - Copies rows into `device_graph_edges_v2` with `ON CONFLICT (event_ts, event_key) DO NOTHING`.
     - Advances `last_event_id` to the chunk's max `event_id`, increments `rows_processed`, `rows_inserted`, and `chunks_completed`, sets `status = 'RUNNING'`, `updated_at = get_clock().now()`, and commits.
     - If `crash_after_chunks` is set and `chunks_done_this_call >= crash_after_chunks`, marks `status = 'INTERRUPTED'`, commits, and raises `BackfillCrashError`.
   - When no further rows exist, marks `status = 'COMPLETED'`, appends `'BACKFILL_COMPLETE'` to `migration_audit_log`, commits, and returns `{job_id, status, last_event_id, rows_processed, rows_inserted, chunks_completed, v1_count, v2_count, v2_distinct_keys, duplicate_count, missing_count, parity_ok}`.
2. `get_backfill_status(conn, job_id="default_backfill") -> dict[str, Any]` (wired to `GET /api/v2/migration/backfill/{job_id}`).
3. `verify_edge_parity(conn) -> dict[str, Any]`:
   - Compares `device_events_v1` against `device_graph_edges_v2` and returns `{v1_count, v2_count, v2_distinct_keys, duplicate_count, missing_count, parity_ok}`.

## Module 4: Gated Cutover & Reversible Rollback (`environment/app/cutover_gate.py`)

Implement:

1. `attempt_cutover(conn, *, reason="verified_zero_drift", recheck=True) -> dict[str, Any]` (wired to `POST /api/v2/migration/cutover`):
   - Locks `migration_state` (`WHERE state_id = 1 FOR UPDATE`).
   - Verifies `v2_schema_ready`, rule count parity (`risk_rules_v2` count == `risk_rules_v1` count > 0), and `verify_edge_parity(conn)["parity_ok"]`.
   - Runs `run_shadow_diff(conn)` when `recheck=True` or `last_shadow_run_id IS NULL` (otherwise loads the latest `shadow_diff_runs` row).
   - Blocks cutover whenever `false_negatives > 0`, `decision_divergences > 0`, `v2_p95_ms >= 60.0`, or any precondition above fails:
     - Leaves `active_engine = 'v1'`.
     - Appends an immutable `'CUTOVER_BLOCKED'` row to `migration_audit_log` and commits it.
     - Raises `CutoverBlockedError(block_reason, details)` (mapped to HTTP 409 by `risk_api.py`).
   - On 0 drift and `v2_p95_ms < 60.0`:
     - Updates `migration_state` to `active_engine = 'v2'`, `updated_at = get_clock().now()`.
     - Appends `'CUTOVER_V2'` to `migration_audit_log`, commits, and returns `{"status": "cutover_complete", "active_engine": "v2", "audit_id": int, "shadow_run_id": int, "false_negatives": 0, "decision_divergences": 0, "v2_p95_ms": float}`.
2. `rollback_to_v1(conn, *, reason="operator_rollback") -> dict[str, Any]` (wired to `POST /api/v2/migration/rollback`):
   - Sets `migration_state.active_engine = 'v1'` while keeping `dual_write_enabled = TRUE`.
   - Appends `'ROLLBACK_V1'` to `migration_audit_log`, commits, and returns `{"status": "rolled_back", "active_engine": "v1", "dual_write_enabled": True, "audit_id": int}`.
3. `list_migration_audit(conn) -> list[dict[str, Any]]` (wired to `GET /api/v2/migration/audit`):
   - Returns all `migration_audit_log` rows ordered by `audit_id ASC`.

## Verification Criteria

- V1 `POST /api/v1/score` returns HTTP 200 before, during, and after schema expansion, dual-write backfill, cutover, and rollback.
- `risk_rules_v2` contains all 120 compiled rules (114 enabled, 6 disabled) with valid JSON-AST and SHA-256 `ast_hash`, and V2 scoring reads strictly from `risk_rules_v2` and partitioned `device_graph_edges_v2` (V1 passthrough fails).
- `GET /api/v2/migration/shadow-diff` evaluates all 25,000 transactions with `decision_divergences == 0`, `false_negatives == 0`, `score_divergences == 0`, `matched_rules_divergences == 0`, and `v2_p95_ms < 60.0`, and live HTTP `POST /api/v2/score` achieves `p95 < 60.0ms`.
- Crash-resumable backfill survives mid-run crash (`BackfillCrashError` / HTTP 503) and resumes to `COMPLETED` with 0 duplicate edges and 0 missing edges under 16 parallel live `POST /api/v1/score` calls.
- `POST /api/v2/migration/cutover` returns HTTP 409 when false-negative drift > 0 (logging `CUTOVER_BLOCKED` and keeping `active_engine == 'v1'`), returns HTTP 200 on 0 drift (`active_engine == 'v2'`), and `POST /api/v2/migration/rollback` returns HTTP 200 (`active_engine == 'v1'`) with append-only audit rows protected against `UPDATE`/`DELETE`.
