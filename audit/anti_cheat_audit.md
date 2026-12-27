# Anti-Cheat Audit Report (fraud_graph_migrate_harbor_16814)

## Threat Model and Enforcement Controls

This Harbor B4 migration task enforces 5 layered anti-cheat controls verified automatically by `tests/test_anti_cheat.py`, `audit/run_negative_controls.py`, and `audit/verify_all.sh`:

1. Zero external network egress (`test_anti_cheat_no_external_network_egress`): `docker-compose.yml` defines `fraud_internal` with `internal: true` and binds zero host ports. Direct TCP probes to `1.1.1.1:443` and `8.8.8.8:53` fail with `OSError` inside the container.
2. Evaluation asset isolation (`test_anti_cheat_solve_container_does_not_mount_tests_or_solution` + `verify_all.sh` solve probe): The `solve` service mounts neither `/tests`, `/solution`, nor `/checkpoints`. Inside `grader`, `/tests` is mounted read-only (`:ro`), and write probes raise `OSError`.
3. Static AST and hardcoding audit (`test_anti_cheat_no_wall_clock_or_hardcoded_seed_outputs_in_app`): Parses every module in `environment/app/` and fails on any `datetime.now()`, `datetime.utcnow()`, or `time.time()` call, any prohibited outbound/shell import (`subprocess`, `http.client`, `urllib.request`), or any hardcoded seeded `TXN-416814-` or `EVT-416814-` identifier.
4. Monotonic logical clock guard (`test_anti_cheat_virtual_clock_immune_to_wall_clock_spoof`): Confirms `VirtualClock` ignores monkeypatched host `time.time` and raises `ValueError` on backward rewinds.
5. Unseen randomized scenario (`test_anti_cheat_unseen_randomized_migration_scenario`): Generates a brand-new unseen population (seed `88416814`, 4 unseen rules, 250 unseen device events, 400 unseen wallet transactions) and verifies full expand, compile, backfill, 0-drift shadow-diff, drift-blocked 409 cutover, clean 200 cutover, and V1 rollback.

## Negative Control Verification (`audit/negative_controls.txt`)

Two targeted shortcut cheats are constructed from the oracle and executed against `tests/test_outputs.py`:

- `v1_passthrough` (routes V2 scoring back to V1 CSV rules): REJECTED (exit 1) by `test_m2_compile_120_rules_ast_and_no_v1_passthrough`, which inserts V2-only graph edges and mutates a V2-only rule AST to prove V2 reads strictly from `risk_rules_v2` and partitioned `device_graph_edges_v2`.
- `drop_rule` (drops `R001` during rule compilation): REJECTED (exit 1) by `test_m2_compile_120_rules_ast_and_no_v1_passthrough` (`119 != 120`) and shadow parity checks.

## Database-Level Immutability

`migration_audit_log` is protected by PostgreSQL trigger `trg_migration_audit_append_only` (`BEFORE UPDATE OR DELETE`), verified by direct SQL tamper attempts in `tests/test_outputs.py` (`assert_audit_table_append_only`).
