# SPDX-License-Identifier: MIT
"""Pure-stdlib HTTP client helpers and synthetic payload builders for grading tests."""

from __future__ import annotations

import http.client
import json
from typing import Any
from urllib.parse import urlparse


def http_json(
    base_url: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any]]:
    """Send an HTTP JSON request using pure stdlib http.client (zero external HTTP libs)."""
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    headers: dict[str, str] = {"Accept": "application/json"}
    body: bytes | None = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            data = {"raw": raw}
        return resp.status, data
    finally:
        conn.close()


def sample_safe_txn(
    txn_id: str = "TXN-LIVE-SAFE-01", event_key: str | None = None
) -> dict[str, Any]:
    """Build a low-risk domestic mobile/retail wallet transaction payload."""
    return {
        "txn_id": txn_id,
        "event_key": event_key or f"LIVE-{txn_id}",
        "account_id": "ACC-04999",
        "device_id": "DEV-06499",
        "ip_subnet": "10.19.99.0/24",
        "amount_cents": 3500,
        "currency": "USD",
        "channel": "pos",
        "country": "US",
        "kyc_tier": 3,
        "account_age_days": 650,
        "is_new_device": False,
        "is_vpn": False,
        "velocity_1h": 1,
        "velocity_24h": 2,
        "chargeback_count_90d": 0,
        "merchant_cat": "retail",
        "risk_flag": False,
        "edge_weight": 10,
    }


def sample_high_risk_txn(
    txn_id: str = "TXN-LIVE-RISK-01", event_key: str | None = None
) -> dict[str, Any]:
    """Build a high-risk fraud-ring crypto/VPN wallet transaction payload."""
    return {
        "txn_id": txn_id,
        "event_key": event_key or f"LIVE-{txn_id}",
        "account_id": "ACC-00010",
        "device_id": "DEV-00001",
        "ip_subnet": "10.10.1.0/24",
        "amount_cents": 450000,
        "currency": "USD",
        "channel": "api",
        "country": "NG",
        "kyc_tier": 0,
        "account_age_days": 4,
        "is_new_device": True,
        "is_vpn": True,
        "velocity_1h": 16,
        "velocity_24h": 85,
        "chargeback_count_90d": 4,
        "merchant_cat": "crypto",
        "risk_flag": True,
        "edge_weight": 90,
    }


def validate_ast_structure(node: dict[str, Any]) -> None:
    """Recursively assert that a JSON-AST node strictly conforms to the V2 schema."""
    assert isinstance(node, dict), f"AST node must be dict, got {type(node)}"
    op = node.get("op")
    assert op in {"OR", "AND", "NOT", "CMP"}, f"Unexpected AST op: {op!r}"
    if op == "CMP":
        assert isinstance(node.get("field"), str) and node["field"]
        assert node.get("cmp") in {"==", "!=", ">", ">=", "<", "<=", "IN", "NOT_IN"}
        assert "value" in node
    elif op == "NOT":
        validate_ast_structure(node["child"])
    else:
        children = node.get("children")
        assert isinstance(children, list) and len(children) >= 1
        for child in children:
            validate_ast_structure(child)
