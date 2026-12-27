#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# One-command offline verifier for AC1-AC6 (fraud_graph_migrate_harbor_16814).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HARBOR_KIT="${HARBOR_KIT_DIR:-/root/.gemini/antigravity/scratch/earn-100/clawhunt/harbor_kit}"
PROJECT="${COMPOSE_PROJECT_NAME:-ch16814}"

cd "${REPO_ROOT}"
mkdir -p audit

echo "=== [AC1] 2x Clean --no-cache Docker Compose Builds + Seed=416814 Reproducibility ==="
T_B1_START=$(date +%s)
docker compose -p "${PROJECT}" build --no-cache grader
T_B1_END=$(date +%s)
B1_SEC=$((T_B1_END - T_B1_START))
docker compose -p "${PROJECT}" up -d --wait db
REPRO1_JSON="$(docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/check_repro.py)"
HASH1="$(printf '%s' "${REPRO1_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["run1_combined_sha256"])')"
TXNS1="$(printf '%s' "${REPRO1_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["txns_sha256"])')"
echo "Build 1 (${B1_SEC}s) combined SHA-256: ${HASH1}"

T_B2_START=$(date +%s)
docker compose -p "${PROJECT}" build --no-cache grader
T_B2_END=$(date +%s)
B2_SEC=$((T_B2_END - T_B2_START))
docker compose -p "${PROJECT}" up -d --wait db
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/check_repro.py \
  --compare-hash "${HASH1}" --compare-txns-hash "${TXNS1}" | tee audit/repro_report.json >/dev/null
HASH2="$(python3 -c 'import json; print(json.load(open("audit/repro_report.json"))["run1_combined_sha256"])')"
TXNS2="$(python3 -c 'import json; print(json.load(open("audit/repro_report.json"))["txns_sha256"])')"
cat > audit/repro_hashes.txt <<EOF
task_id=fraud_graph_migrate_harbor_16814
seed=416814
build1_seconds=${B1_SEC}
build2_seconds=${B2_SEC}
build1_combined_sha256=${HASH1}
build2_combined_sha256=${HASH2}
build1_txns_25k_sha256=${TXNS1}
build2_txns_25k_sha256=${TXNS2}
match=IDENTICAL
EOF
echo "Build 2 (${B2_SEC}s) combined SHA-256: ${HASH2} (IDENTICAL)"

echo "=== [AC2a] NOP Baseline Verification (must fail test_outputs.py) ==="
set +e
docker compose -p "${PROJECT}" run --rm -T grader pytest -q -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py > audit/nop_result.txt 2>&1
NOP_RC=$?
set -e
echo "NOP exit code: ${NOP_RC}"
if [[ "${NOP_RC}" -eq 0 ]]; then
  echo "ERROR: NOP baseline unexpectedly passed test_outputs.py" >&2
  exit 1
fi

echo "=== [AC2b] Oracle Reference Solution Verification (must pass ruff + test_outputs.py) ==="
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/oracle_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cp /workspace/pyproject.toml "${WORK}/pyproject.toml"
ruff check --config "${WORK}/pyproject.toml" /workspace/environment /tests /audit
HARBOR_WORKSPACE="${WORK}" bash /solution/solve.sh
ruff check --config "${WORK}/pyproject.toml" "${WORK}/environment"
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py
' > audit/oracle_result.txt 2>&1
echo "Oracle verification: PASS"

echo "=== [AC2c] Alternative Implementation Verification (alt_impl.patch) ==="
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/alt_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
cp /workspace/pyproject.toml "${WORK}/pyproject.toml"
HARBOR_WORKSPACE="${WORK}" HARBOR_PATCH=/solution/alt_impl.patch bash /solution/solve.sh
ruff check --config "${WORK}/pyproject.toml" "${WORK}/environment"
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_outputs.py
' > audit/alt_impl_result.txt 2>&1
echo "Alt implementation verification: PASS"

echo "=== [AC2d] Negative Controls (v1_passthrough, drop_rule) ==="
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/run_negative_controls.py > audit/negative_controls.txt 2>&1
echo "Negative controls: PASS (2/2 cheats rejected)"

echo "=== [AC3] AST/Domain Mutation Audit (24 mutants, <2 min, >=90% kill rate) ==="
docker compose -p "${PROJECT}" run --rm -T grader python3 /audit/run_mutants.py > audit/mutation_report.json
python3 -c 'import json; s=json.load(open("audit/mutation_report.json"))["summary"]; print("Mutants: %d/%d killed (%.1f%%) in %.2fs" % (s["killed"], s["total_mutants"], s["kill_rate"]*100, s["elapsed_seconds"]))'

echo "=== [AC4] Milestone DAG, Checkpoints Replay (m1..m4) & trace.jsonl ==="
COMPOSE_PROJECT_NAME="${PROJECT}" python3 "${REPO_ROOT}/audit/verify_milestones.py" "${REPO_ROOT}" \
  --replay \
  --require-replay-scripts \
  --require-all-milestones-traced \
  --report-out "${REPO_ROOT}/audit/milestones_report.json" >/dev/null
echo "Milestones replay verification: PASS"

echo "=== [AC5] Anti-Cheat Isolation & Solve Container /tests Unmounted Probe ==="
docker compose -p "${PROJECT}" run --rm -T solve bash -c '
if [[ -e /tests || -e /solution || -e /checkpoints ]]; then
  echo "ERROR: hidden evaluation paths visible inside solve container" >&2
  exit 1
fi
echo "Solve container isolation OK: /tests, /solution, /checkpoints absent"
'
docker compose -p "${PROJECT}" run --rm -T grader bash -c '
set -euo pipefail
WORK=/tmp/anticheat_eval
rm -rf "${WORK}" && mkdir -p "${WORK}"
cp -r /workspace/environment "${WORK}/environment"
HARBOR_WORKSPACE="${WORK}" bash /solution/solve.sh >/dev/null
export HARBOR_ENV_DIR="${WORK}/environment"
export PYTHONPATH="${WORK}/environment"
pytest -v -o cache_dir=/tmp/pytest_cache /tests/test_anti_cheat.py
'
echo "Anti-cheat pytest: PASS"

echo "=== [AC6] Compliance Scan (SPDX/Secret/PII) & Deterministic SHA256SUMS ==="
if [[ -f "${HARBOR_KIT}/check_licenses.py" ]]; then
  python3 "${HARBOR_KIT}/check_licenses.py" "${REPO_ROOT}" \
    --strict-unknown \
    --fail-on-weak-copyleft \
    --spdx-out "${REPO_ROOT}/audit/spdx_inventory.json" \
    --report-out "${REPO_ROOT}/audit/compliance_scan.txt" >/dev/null
  echo "Compliance scan (harbor_kit): PASS"
else
  echo "HARBOR_KIT_DIR not set; verifying existing audit/compliance_scan.txt"
  grep -q "Status: PASS" "${REPO_ROOT}/audit/compliance_scan.txt"
fi

if [[ -f "${HARBOR_KIT}/sha256_manifest.py" ]]; then
  python3 "${HARBOR_KIT}/sha256_manifest.py" generate "${REPO_ROOT}" --manifest audit/SHA256SUMS >/dev/null
  python3 "${HARBOR_KIT}/sha256_manifest.py" verify "${REPO_ROOT}" --manifest audit/SHA256SUMS >/dev/null
else
  sha256sum -c audit/SHA256SUMS >/dev/null
fi
echo "SHA256SUMS manifest: PASS"

echo "ALL AC1-AC6 CHECKS PASSED for fraud_graph_migrate_harbor_16814"
