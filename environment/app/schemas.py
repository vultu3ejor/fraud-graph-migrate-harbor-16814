# SPDX-License-Identifier: MIT
"""Pydantic request models for the Wallet Anti-Fraud Risk & Migration API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ScoreRequest(BaseModel):
    txn_id: str
    event_key: str | None = None
    account_id: str
    device_id: str
    ip_subnet: str
    amount_cents: int = Field(ge=0)
    currency: str
    channel: str
    country: str
    kyc_tier: int = Field(ge=0, le=3)
    account_age_days: int = Field(ge=0)
    is_new_device: bool
    is_vpn: bool
    velocity_1h: int = Field(ge=0)
    velocity_24h: int = Field(ge=0)
    chargeback_count_90d: int = Field(ge=0)
    merchant_cat: str
    risk_flag: bool = False
    edge_weight: int = 10


class BackfillRequest(BaseModel):
    job_id: str = "default_backfill"
    chunk_size: int = Field(default=1000, ge=10, le=10000)
    crash_after_chunks: int | None = None


class CutoverRequest(BaseModel):
    reason: str = "verified_zero_drift"
    recheck: bool = True


class RollbackRequest(BaseModel):
    reason: str = "operator_rollback"
