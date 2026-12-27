# Checkpoint M2: V2 Schema Expansion & 120-Rule AST Compiler

Applies `m2.patch` (expanding `risk_rules_v2`, range-partitioned `device_graph_edges_v2`, `backfill_checkpoints`, and `shadow_diff_runs`, plus the 120-rule CSV->JSON-AST compiler) and verifies M1 + M2 invariants plus the M3 boundary (`run_backfill` raises `NotImplementedError`).
