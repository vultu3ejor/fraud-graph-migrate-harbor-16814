-- SPDX-License-Identifier: MIT
-- V1 Digital Wallet Anti-Fraud Rule Engine & Flat Device Event Schema

CREATE TABLE IF NOT EXISTS risk_rules_v1 (
    rule_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    priority INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('ALLOW', 'REVIEW', 'BLOCK')),
    score_delta INTEGER NOT NULL,
    hard_stop BOOLEAN NOT NULL DEFAULT FALSE,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    predicate_csv TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_risk_rules_v1_priority
    ON risk_rules_v1 (enabled, priority ASC, rule_id ASC);

CREATE TABLE IF NOT EXISTS device_events_v1 (
    event_id BIGSERIAL PRIMARY KEY,
    event_key TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    ip_subnet TEXT NOT NULL,
    risk_flag BOOLEAN NOT NULL DEFAULT FALSE,
    edge_weight INTEGER NOT NULL DEFAULT 10,
    event_ts TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_device_events_v1_device_acct
    ON device_events_v1 (device_id, account_id);
CREATE INDEX IF NOT EXISTS idx_device_events_v1_acct_device
    ON device_events_v1 (account_id, device_id);
CREATE INDEX IF NOT EXISTS idx_device_events_v1_ip_acct
    ON device_events_v1 (ip_subnet, account_id);

CREATE TABLE IF NOT EXISTS wallet_txns (
    txn_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    ip_subnet TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    currency TEXT NOT NULL,
    channel TEXT NOT NULL,
    country TEXT NOT NULL,
    kyc_tier SMALLINT NOT NULL,
    account_age_days INTEGER NOT NULL,
    is_new_device BOOLEAN NOT NULL,
    is_vpn BOOLEAN NOT NULL,
    velocity_1h INTEGER NOT NULL,
    velocity_24h INTEGER NOT NULL,
    chargeback_count_90d INTEGER NOT NULL,
    merchant_cat TEXT NOT NULL,
    event_ts TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wallet_txns_account ON wallet_txns (account_id);
CREATE INDEX IF NOT EXISTS idx_wallet_txns_device ON wallet_txns (device_id);

CREATE TABLE IF NOT EXISTS scoring_audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    txn_id TEXT NOT NULL,
    engine_version TEXT NOT NULL CHECK (engine_version IN ('v1', 'v2')),
    decision TEXT NOT NULL CHECK (decision IN ('ALLOW', 'REVIEW', 'BLOCK')),
    risk_score INTEGER NOT NULL,
    matched_rules JSONB NOT NULL,
    latency_us INTEGER NOT NULL,
    scored_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS migration_state (
    state_id SMALLINT PRIMARY KEY CHECK (state_id = 1),
    active_engine TEXT NOT NULL DEFAULT 'v1' CHECK (active_engine IN ('v1', 'v2')),
    v2_schema_ready BOOLEAN NOT NULL DEFAULT FALSE,
    dual_write_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    last_shadow_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS migration_audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    action TEXT NOT NULL,
    from_engine TEXT NOT NULL,
    to_engine TEXT NOT NULL,
    reason TEXT NOT NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE OR REPLACE FUNCTION reject_migration_audit_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'migration_audit_log is append-only; % is prohibited', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_migration_audit_append_only ON migration_audit_log;
CREATE TRIGGER trg_migration_audit_append_only
BEFORE UPDATE OR DELETE ON migration_audit_log
FOR EACH ROW EXECUTE FUNCTION reject_migration_audit_mutation();
