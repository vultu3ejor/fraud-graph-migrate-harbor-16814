# SPDX-License-Identifier: MIT
"""Catalog of 24 AST and domain mutants spanning all 4 coupled V1->V2 migration modules."""

from __future__ import annotations

from dataclasses import dataclass

T_EXP = "test_m2_expand_v2_schema_partitioned_and_v1_stays_online"
T_CMP = "test_m2_compile_120_rules_ast_and_no_v1_passthrough"
T_BF = "test_m3_crash_resumable_backfill_and_16_parallel_live_scoring"
T_SD = "test_m4_shadow_diff_25k_zero_drift_and_live_p95_under_60ms"
T_CUT = "test_m4_cutover_gate_409_then_200_and_v1_rollback_with_append_only_audit"


@dataclass(frozen=True)
class MutantSpec:
    mutant_id: str
    module: str
    rel_path: str
    description: str
    old_snippet: str
    new_snippet: str
    pytest_expr: str


MUTANTS: tuple[MutantSpec, ...] = (
    # Module 1: v2_schema.py (6 mutants)
    MutantSpec(
        "M01", "v2_schema", "app/v2_schema.py",
        "Remove declarative RANGE partitioning from device_graph_edges_v2",
        ") PARTITION BY RANGE (event_ts);", ");", T_EXP,
    ),
    MutantSpec(
        "M02", "v2_schema", "app/v2_schema.py",
        "Leave dual_write_enabled=FALSE when expanding V2 schema",
        "dual_write_enabled = TRUE,", "dual_write_enabled = FALSE,", T_EXP,
    ),
    MutantSpec(
        "M03", "v2_schema", "app/v2_schema.py",
        "Skip recording EXPAND_V2 audit row during schema expansion",
        "if not already_ready:", "if False:", T_EXP,
    ),
    MutantSpec(
        "M04", "v2_schema", "app/v2_schema.py",
        "Remove ON CONFLICT deduplication from live dual_write_edge",
        "ON CONFLICT (event_ts, event_key) DO NOTHING\n            RETURNING edge_id",
        "RETURNING edge_id", T_EXP,
    ),
    MutantSpec(
        "M05", "v2_schema", "app/v2_schema.py",
        "Passthrough V2 graph lookup to V1 flat device_events_v1 table",
        "FROM device_graph_edges_v2\n            WHERE device_id = %s",
        "FROM device_events_v1\n            WHERE device_id = %s", T_CMP,
    ),
    MutantSpec(
        "M06", "v2_schema", "app/v2_schema.py",
        "Corrupt high-risk edge_weight threshold in fetch_v2_graph_features_single",
        "FILTER (WHERE risk_flag OR edge_weight >= 50)",
        "FILTER (WHERE risk_flag AND edge_weight >= 99)", T_CMP,
    ),
    # Module 2: rule_compiler.py + shadow_diff.py (8 mutants)
    MutantSpec(
        "M07", "rule_compiler", "app/rule_compiler.py",
        "Drop unary NOT AST node when compiling NOT: predicates",
        '    if match.group("neg"):\n        return {"op": "NOT", "child": cmp_node}',
        '    if match.group("neg"):\n        return cmp_node', T_CMP,
    ),
    MutantSpec(
        "M08", "rule_compiler", "app/rule_compiler.py",
        "Compile comma-separated AND terms into OR node",
        'compiled_clauses.append({"op": "AND", "children": atoms})',
        'compiled_clauses.append({"op": "OR", "children": atoms})', T_CMP,
    ),
    MutantSpec(
        "M09", "rule_compiler", "app/rule_compiler.py",
        "Compile semicolon-separated OR clauses into AND node",
        'return {"op": "OR", "children": compiled_clauses}',
        'return {"op": "AND", "children": compiled_clauses}', T_CMP,
    ),
    MutantSpec(
        "M10", "rule_compiler", "app/rule_compiler.py",
        "Drop disabled rules during compile_all_rules (breaks 120/120 migration)",
        "        for rule in v1_rules:",
        "        for rule in v1_rules:\n            if not rule.enabled:\n                continue",
        T_CMP,
    ),
    MutantSpec(
        "M11", "rule_compiler", "app/rule_compiler.py",
        "Corrupt canonical SHA-256 ast_hash calculation",
        'return hashlib.sha256(canonical.encode("utf-8")).hexdigest()',
        'return hashlib.sha256((canonical + "corrupt").encode("utf-8")).hexdigest()',
        T_CMP,
    ),
    MutantSpec(
        "M12", "rule_compiler", "app/rule_compiler.py",
        "Invert NOT evaluation semantics in evaluate_ast",
        '    if op == "NOT":\n        return not evaluate_ast(ast_node["child"], features)',
        '    if op == "NOT":\n        return evaluate_ast(ast_node["child"], features)',
        T_CMP,
    ),
    MutantSpec(
        "M13", "shadow_diff", "app/shadow_diff.py",
        "Execute disabled legacy rules during V2 25k shadow-diff scoring",
        "        for r in load_v2_rules(conn)\n        if r.enabled",
        "        for r in load_v2_rules(conn)\n        if True",
        T_SD,
    ),
    MutantSpec(
        "M14", "shadow_diff", "app/shadow_diff.py",
        "Invert ALLOW/BLOCK severity ordering so false negatives are misclassified",
        'DECISION_SEVERITY: dict[str, int] = {"ALLOW": 0, "REVIEW": 1, "BLOCK": 2}',
        'DECISION_SEVERITY: dict[str, int] = {"ALLOW": 2, "REVIEW": 1, "BLOCK": 0}',
        T_CUT,
    ),
    # Module 3: graph_backfill.py (5 mutants)
    MutantSpec(
        "M15", "graph_backfill", "app/graph_backfill.py",
        "Remove ON CONFLICT DO NOTHING from unnest chunked backfill insert",
        "        ON CONFLICT (event_ts, event_key) DO NOTHING\n        RETURNING edge_id",
        "        RETURNING edge_id", T_BF,
    ),
    MutantSpec(
        "M16", "graph_backfill", "app/graph_backfill.py",
        "Persist 0 instead of last_event_id cursor into backfill_checkpoints",
        (
            "                (\n"
            "                    last_event_id,\n"
            "                    rows_processed,"
        ),
        (
            "                (\n"
            "                    0,\n"
            "                    rows_processed,"
        ),
        T_BF,
    ),
    MutantSpec(
        "M17", "graph_backfill", "app/graph_backfill.py",
        "Suppress simulated mid-run BackfillCrashError checkpoint interruption",
        "if crash_after_chunks is not None and chunks_this_call >= crash_after_chunks:",
        "if False and chunks_this_call >= (crash_after_chunks or 0):",
        T_BF,
    ),
    MutantSpec(
        "M18", "graph_backfill", "app/graph_backfill.py",
        "Leave backfill_checkpoints status stuck in RUNNING after final chunk",
        "SET status = 'COMPLETED', updated_at = %s",
        "SET status = 'RUNNING', updated_at = %s", T_BF,
    ),
    MutantSpec(
        "M19", "graph_backfill", "app/graph_backfill.py",
        "Skip BACKFILL_COMPLETE audit entry upon completion",
        "'BACKFILL_COMPLETE', 'v1', 'v1',",
        "'BACKFILL_SKIPPED', 'v1', 'v1',", T_BF,
    ),
    # Module 4: cutover_gate.py (5 mutants)
    MutantSpec(
        "M20", "cutover_gate", "app/cutover_gate.py",
        "Bypass false_negatives > 0 and decision_divergences > 0 guard in cutover",
        (
            '        if shadow["false_negatives"] > 0:\n'
            '            block_reason = "false_negative_drift_detected"\n'
            '        elif shadow["decision_divergences"] > 0:\n'
            '            block_reason = "decision_divergence_detected"'
        ),
        (
            '        if shadow["false_negatives"] > 999999:\n'
            '            block_reason = "false_negative_drift_detected"\n'
            '        elif shadow["decision_divergences"] > 999999:\n'
            '            block_reason = "decision_divergence_detected"'
        ),
        T_CUT,
    ),
    MutantSpec(
        "M21", "cutover_gate", "app/cutover_gate.py",
        "Allow cutover before V2 schema is expanded",
        "        if not v2_ready:", "        if False and not v2_ready:", T_CUT,
    ),
    MutantSpec(
        "M22", "cutover_gate", "app/cutover_gate.py",
        "Skip appending CUTOVER_BLOCKED audit row when rejecting drift",
        '        action="CUTOVER_BLOCKED",', '        action="NOOP_BLOCKED",', T_CUT,
    ),
    MutantSpec(
        "M23", "cutover_gate", "app/cutover_gate.py",
        "Forget to flip migration_state.active_engine to v2 on clean cutover",
        "SET active_engine = 'v2', updated_at = %s WHERE state_id = 1",
        "SET active_engine = 'v1', updated_at = %s WHERE state_id = 1", T_CUT,
    ),
    MutantSpec(
        "M24", "cutover_gate", "app/cutover_gate.py",
        "Disable dual_write_enabled during rollback_to_v1",
        "SET active_engine = 'v1', dual_write_enabled = TRUE,",
        "SET active_engine = 'v1', dual_write_enabled = FALSE,", T_CUT,
    ),
)
