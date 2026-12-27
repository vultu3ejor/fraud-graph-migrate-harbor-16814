#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Checkpoint M3 verifier: replays m3.patch and verifies M1+M2+M3 invariants and M4 boundary.

set -euo pipefail

PROJECT="${COMPOSE_PROJECT_NAME:-ch16814}"
docker compose -p "${PROJECT}" up -d --wait db >/dev/null
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/ckpt_m3
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cd "${WORK}"
patch -p1 --forward < /checkpoints/m3/m3.patch >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py -k "test_m1_ or test_m2_ or test_m3_"
python3 - <<PY
from app.cutover_gate import attempt_cutover
try:
    attempt_cutover(None)
    raise SystemExit("M3 checkpoint unexpectedly implemented M4 attempt_cutover")
except NotImplementedError:
    print("M3 boundary check OK: M4 attempt_cutover not yet implemented")
PY
'
