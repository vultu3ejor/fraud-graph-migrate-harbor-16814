# License and Provenance Statement

## Task Identification

| Field | Value |
| --- | --- |
| Task ID | `fraud_graph_migrate_harbor_16814` (Order `#16814`) |
| Track / Category | `B4` Digital Wallet Anti-Fraud Large-Scale Migration & Upgrade (Expert) |
| Repository | `fraud_graph_migrate_harbor_16814/` |
| Delivery Date (UTC) | `2026-12-27` |
| Contributor | `BirchDeploy <birchdeploy@users.noreply.local>` |

## Originality and Provenance

All task specifications, starting workspace modules (`environment/`), PostgreSQL 16 schema files (`environment/db/schema_v1.sql`), deterministic synthetic dataset generator (`environment/seed_fraud.py`, `seed=416814`), reference and alternative solutions (`solution/solve.sh`, `solution/reference.patch`, `solution/alt_impl.patch`), grading and anti-cheat suites (`tests/`), milestone DAG and checkpoints (`milestones/`, `checkpoints/`), and audit scripts (`audit/`) in this repository were authored clean-room by the contributor specifically for this delivery.

This delivery does not derive from or strip code out of any existing third-party repository, proprietary system, or private client asset. All 120 wallet anti-fraud rules, 30,000 device-graph events, and 25,000 wallet transactions are 100% synthetic and deterministically generated offline with RFC 1918 synthetic subnets and synthetic prefixed identifiers.

## License Grant and AI Training / Evaluation Rights

All original materials in this repository are licensed under the MIT License (full text below).

In addition to the permissions in the MIT License, the contributor grants the commissioning party, the platform, and their designated licensees a perpetual, irrevocable, worldwide, non-exclusive, royalty-free, transferable, and sublicensable license to use, copy, store, distribute, publicly display, modify, adapt, translate, reformat, and create derivative works from all original materials in this repository for:

- Training, pre-training, post-training, fine-tuning, reinforcement learning, and distillation of artificial intelligence and machine learning models.
- Automated and human benchmark evaluation, scoring, calibration, and safety or anti-cheat auditing.
- Redaction, re-packaging, synthetic augmentation, and incorporation into internal or commercial benchmark datasets.

## Data Hygiene and Compliance Attestation

Before delivery, the repository was scanned with `check_licenses.py` using `--strict-unknown --fail-on-weak-copyleft` flags. The contributor attests that this repository contains:

- No real production data, live risk bureaus, device-fingerprint SaaS integrations, or customer records.
- No live credentials, API keys, cloud access keys, personal access tokens, or private cryptographic keys.
- No real personal identifying information (real phone numbers, national resident IDs, physical addresses, or private emails).
- Zero restrictive share-alike or proprietary dependencies (zero GPL, AGPL, SSPL, LGPL, or MPL packages; pure permissive MIT, Apache-2.0, BSD, PSF-2.0, and PostgreSQL dependencies only).

## Third-Party Dependencies and Assets

All external packages and base container images are pinned and documented below. Notice `pg8000==1.31.2` (BSD-3-Clause) is used as the PostgreSQL 16 driver so that 100% of Python runtime and test dependencies are strictly permissive with zero share-alike components, and tests use Python standard-library `urllib` and `http.client` with zero third-party HTTP client packages. See `audit/spdx_inventory.json` for the machine-readable SPDX inventory.

| Component | Version | Ecosystem | SPDX License | Source URL | Usage Scope |
| --- | --- | --- | --- | --- | --- |
| `python:3.12-slim` | `3.12` | Docker / Python | `PSF-2.0` | `https://hub.docker.com/_/python` | Offline Python runtime container |
| `postgres:16-alpine` | `16` | Docker / Database | `PostgreSQL` | `https://hub.docker.com/_/postgres` | Offline fraud rules and partitioned graph database |
| `fastapi` | `0.115.6` | Python | `MIT` | `https://pypi.org/project/fastapi/0.115.6/` | Fraud scoring and migration REST API |
| `uvicorn` | `0.32.1` | Python | `BSD-3-Clause` | `https://pypi.org/project/uvicorn/0.32.1/` | ASGI server for live HTTP concurrency tests |
| `pydantic` | `2.10.3` | Python | `MIT` | `https://pypi.org/project/pydantic/2.10.3/` | Request/response validation |
| `pg8000` | `1.31.2` | Python | `BSD-3-Clause` | `https://pypi.org/project/pg8000/1.31.2/` | Pure-Python permissive PostgreSQL 16 driver |
| `pyyaml` | `6.0.2` | Python | `MIT` | `https://pypi.org/project/PyYAML/6.0.2/` | Harbor manifest and Compose verification |
| `pytest` | `8.3.4` | Python | `MIT` | `https://pypi.org/project/pytest/8.3.4/` | Grading and anti-cheat test runner |
| `ruff` | `0.8.4` | Python | `MIT` | `https://pypi.org/project/ruff/0.8.4/` | Static lint audit |

## Verification Artifacts

- `audit/repro_hashes.txt` and `audit/repro_report.json`: 2x cold `--no-cache` Docker build reproducibility and deterministic `seed=416814` SHA-256 verification.
- `audit/nop_result.txt`, `audit/oracle_result.txt`, `audit/alt_impl_result.txt`, and `audit/negative_controls.txt`: baseline failure, oracle pass, alternative implementation pass, and negative control rejection logs.
- `audit/mutation_report.json`: AST and domain mutation testing results (`>=20` mutants, `>=90%` kill rate in `<2 min`).
- `audit/milestones_report.json`, `milestones/DAG.json`, `milestones/trace.jsonl`, and `checkpoints/m1..m4/`: milestone DAG, checkpoint replay, and trace validation.
- `audit/model_trial_log.jsonl`, `audit/model_trial_report.md`, and `audit/anti_cheat_audit.md`: isolated model trial telemetry and anti-cheat audit records.
- `audit/compliance_scan.txt`, `audit/spdx_inventory.json`, and `audit/SHA256SUMS`: zero-hit license/secret/PII compliance scan and file integrity manifest.

## MIT License

Copyright (c) 2026 BirchDeploy

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
