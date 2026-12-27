# SPDX-License-Identifier: MIT
"""V1 CSV-DSL to V2 JSON-AST rule compiler, AST evaluator, and shadow-diff re-export."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.shadow_diff import run_shadow_diff
from app.v1_engine import ScoreDecision

__all__ = [
    "V2Rule",
    "compile_all_rules",
    "compile_csv_to_ast",
    "evaluate_ast",
    "load_v2_rules",
    "run_shadow_diff",
    "score_with_v2_rules",
]


@dataclass(frozen=True)
class V2Rule:
    rule_id: str
    name: str
    priority: int
    action: str
    score_delta: int
    hard_stop: bool
    enabled: bool
    ast_json: dict[str, Any]
    ast_hash: str


def compile_csv_to_ast(predicate_csv: str) -> dict[str, Any]:
    """Compile a V1 CSV-DSL predicate string into a canonical nested JSON-AST dictionary."""
    raise NotImplementedError("M2: compile_csv_to_ast is not yet implemented")


def compile_all_rules(conn: Any) -> dict[str, Any]:
    """Compile all 120 risk_rules_v1 rows into risk_rules_v2 with canonical ast_json & ast_hash."""
    raise NotImplementedError("M2: compile_all_rules is not yet implemented")


def evaluate_ast(ast_node: dict[str, Any], features: dict[str, Any]) -> bool:
    """Evaluate a V2 JSON-AST node against a transaction + device-graph feature map."""
    raise NotImplementedError("M2: evaluate_ast is not yet implemented")


def load_v2_rules(conn: Any) -> list[V2Rule]:
    """Load compiled rules from risk_rules_v2 ordered by (priority ASC, rule_id ASC)."""
    raise NotImplementedError("M2: load_v2_rules is not yet implemented")


def score_with_v2_rules(rules: list[V2Rule], features: dict[str, Any]) -> ScoreDecision:
    """Evaluate enabled V2 JSON-AST rules and combine matches into a ScoreDecision."""
    raise NotImplementedError("M2: score_with_v2_rules is not yet implemented")
