# SPDX-License-Identifier: MIT
"""V1 CSV-DSL fraud rule evaluator and deterministic decision combiner."""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.v1_graph import (
    fetch_v1_graph_features_single,
    preload_v1_graph_stats,
    record_scoring_audit,
)

__all__ = [
    "ALL_RULE_FIELDS",
    "ATOM_RE",
    "BOOL_FIELDS",
    "INT_FIELDS",
    "OP_FUNCS",
    "STR_FIELDS",
    "ScoreDecision",
    "V1Rule",
    "combine_rule_matches",
    "compare_value",
    "compile_csv_callable",
    "evaluate_csv_predicate",
    "fetch_v1_graph_features_single",
    "load_v1_rules",
    "parse_typed_literal",
    "preload_v1_graph_stats",
    "record_scoring_audit",
    "score_with_v1_rules",
]

BOOL_FIELDS: frozenset[str] = frozenset({"is_new_device", "is_vpn"})
INT_FIELDS: frozenset[str] = frozenset(
    {
        "amount_cents",
        "kyc_tier",
        "account_age_days",
        "velocity_1h",
        "velocity_24h",
        "chargeback_count_90d",
        "device_shared_accounts",
        "account_device_count",
        "device_high_risk_hops",
        "ip_subnet_accounts",
    }
)
STR_FIELDS: frozenset[str] = frozenset({"currency", "channel", "country", "merchant_cat"})
ALL_RULE_FIELDS: frozenset[str] = BOOL_FIELDS | INT_FIELDS | STR_FIELDS

ATOM_RE = re.compile(
    r"^(?P<neg>NOT:)?\s*(?P<field>[a-z_][a-z0-9_]*)\s*"
    r"(?P<op>>=|<=|!=|==|>|<|\bNOT_IN\b|\bIN\b)\s*(?P<val>.+?)\s*$"
)

OP_FUNCS: dict[str, Callable[[Any, Any], bool]] = {
    "==": operator.eq,
    "!=": operator.ne,
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "IN": lambda a, b: a in b,
    "NOT_IN": lambda a, b: a not in b,
}


@dataclass(frozen=True)
class V1Rule:
    rule_id: str
    name: str
    priority: int
    action: str
    score_delta: int
    hard_stop: bool
    enabled: bool
    predicate_csv: str


@dataclass(frozen=True)
class ScoreDecision:
    decision: str
    risk_score: int
    matched_rules: list[str]


def _parse_bool(raw: str) -> bool:
    low = raw.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    raise ValueError(f"Invalid boolean literal: {raw!r}")


def parse_typed_literal(field: str, op: str, raw_val: str) -> Any:
    """Parse a scalar or pipe-separated list literal according to field schema."""
    if op in {"IN", "NOT_IN"}:
        items = [tok.strip() for tok in raw_val.split("|") if tok.strip()]
        if not items:
            raise ValueError(f"Empty list literal for {field} {op}")
        if field in INT_FIELDS:
            return [int(x) for x in items]
        if field in BOOL_FIELDS:
            return [_parse_bool(x) for x in items]
        return items
    if field in INT_FIELDS:
        return int(raw_val)
    if field in BOOL_FIELDS:
        return _parse_bool(raw_val)
    return raw_val


def compare_value(actual: Any, op: str, expected: Any) -> bool:
    fn = OP_FUNCS.get(op)
    if fn is None:
        raise ValueError(f"Unsupported operator: {op!r}")
    return bool(fn(actual, expected))


PY_CMP_OPS: dict[str, type[ast.cmpop]] = {
    "==": ast.Eq,
    "!=": ast.NotEq,
    ">": ast.Gt,
    ">=": ast.GtE,
    "<": ast.Lt,
    "<=": ast.LtE,
    "IN": ast.In,
    "NOT_IN": ast.NotIn,
}


@lru_cache(maxsize=1024)
def compile_csv_callable(predicate_csv: str) -> Callable[[dict[str, Any]], bool]:
    """Compile a V1 CSV-DSL predicate string into a fast CPython bytecode callable."""
    or_clauses = [c.strip() for c in predicate_csv.split(";") if c.strip()]
    if not or_clauses:
        raise ValueError("Empty predicate_csv")
    or_exprs: list[ast.expr] = []
    for clause in or_clauses:
        terms = [t.strip() for t in clause.split(",") if t.strip()]
        if not terms:
            raise ValueError(f"Empty AND clause in predicate: {predicate_csv!r}")
        and_exprs: list[ast.expr] = []
        for term in terms:
            match = ATOM_RE.match(term)
            if not match:
                raise ValueError(f"Malformed V1 CSV predicate term: {term!r}")
            field = match.group("field")
            if field not in ALL_RULE_FIELDS:
                raise ValueError(f"Unknown rule field: {field!r}")
            op = match.group("op")
            expected = parse_typed_literal(field, op, match.group("val"))
            if isinstance(expected, list):
                expected = frozenset(expected)
            sub = ast.Subscript(
                value=ast.Name(id="f", ctx=ast.Load()),
                slice=ast.Constant(value=field),
                ctx=ast.Load(),
            )
            node: ast.expr = ast.Compare(
                left=sub, ops=[PY_CMP_OPS[op]()], comparators=[ast.Constant(value=expected)]
            )
            if match.group("neg"):
                node = ast.UnaryOp(op=ast.Not(), operand=node)
            and_exprs.append(node)
        or_exprs.append(
            and_exprs[0] if len(and_exprs) == 1 else ast.BoolOp(op=ast.And(), values=and_exprs)
        )
    body = or_exprs[0] if len(or_exprs) == 1 else ast.BoolOp(op=ast.Or(), values=or_exprs)
    lam = ast.Expression(
        body=ast.Lambda(
            args=ast.arguments(
                posonlyargs=[],
                args=[ast.arg(arg="f")],
                kwonlyargs=[],
                kw_defaults=[],
                defaults=[],
            ),
            body=body,
        )
    )
    ast.fix_missing_locations(lam)
    return eval(compile(lam, "<v1_csv>", "eval"), {"__builtins__": {}})  # noqa: S307


def evaluate_csv_predicate(predicate_csv: str, features: dict[str, Any]) -> bool:
    """Evaluate V1 CSV DSL: ';' separates OR clauses, ',' separates AND terms, 'NOT:' negates."""
    return bool(compile_csv_callable(predicate_csv)(features))


def combine_rule_matches(matched: list[tuple[str, int, str, int, bool]]) -> ScoreDecision:
    """Deterministic decision combiner shared by V1 and V2 engines."""
    raw_score = sum(item[3] for item in matched)
    risk_score = max(0, min(100, raw_score))
    rule_ids = [item[0] for item in matched]

    for _, _, action, _, hard_stop in matched:
        if hard_stop:
            return ScoreDecision(decision=action, risk_score=risk_score, matched_rules=rule_ids)

    actions = {item[2] for item in matched}
    if "BLOCK" in actions or risk_score >= 70:
        decision = "BLOCK"
    elif "REVIEW" in actions or risk_score >= 35:
        decision = "REVIEW"
    else:
        decision = "ALLOW"
    return ScoreDecision(decision=decision, risk_score=risk_score, matched_rules=rule_ids)


def load_v1_rules(conn: Any) -> list[V1Rule]:
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT rule_id, name, priority, action, score_delta, hard_stop, enabled, predicate_csv
            FROM risk_rules_v1
            ORDER BY priority ASC, rule_id ASC
            """
        )
        return [
            V1Rule(
                rule_id=row[0],
                name=row[1],
                priority=int(row[2]),
                action=row[3],
                score_delta=int(row[4]),
                hard_stop=bool(row[5]),
                enabled=bool(row[6]),
                predicate_csv=row[7],
            )
            for row in cur.fetchall()
        ]
    finally:
        cur.close()


def score_with_v1_rules(rules: list[V1Rule], features: dict[str, Any]) -> ScoreDecision:
    matched: list[tuple[str, int, str, int, bool]] = []
    for rule in rules:
        if not rule.enabled:
            continue
        if evaluate_csv_predicate(rule.predicate_csv, features):
            matched.append(
                (rule.rule_id, rule.priority, rule.action, rule.score_delta, rule.hard_stop)
            )
    return combine_rule_matches(matched)
