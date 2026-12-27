# Checkpoint M1: V1 Live CSV-DSL Engine & Seed=416814

Validates the baseline V1 schema (`schema_m1.sql`), deterministic `seed=416814` loading (120 rules, 30,000 device events, 25,000 wallet txns), live `POST /api/v1/score` returning HTTP 200, and the M2 unimplemented boundary (`expand_v2_schema` raises `NotImplementedError`).
