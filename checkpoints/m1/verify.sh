#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M1 verifier: validates V1 live baseline, seed=416814, and M2 stub boundary.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16814}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py -k "test_m1_"
python3 - <<PY
from app.v2_schema import expand_v2_schema
try:
    expand_v2_schema(None)
    raise SystemExit("M1 baseline unexpectedly implemented M2 expand_v2_schema")
except NotImplementedError:
    print("M1 boundary check OK: M2 expand_v2_schema not yet implemented in baseline")
PY
'
