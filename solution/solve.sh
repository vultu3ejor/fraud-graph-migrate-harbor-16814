#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Apply reference V1->V2 fraud-graph migration patch idempotently.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCH_FILE="${HARBOR_PATCH:-${SCRIPT_DIR}/reference.patch}"
TARGET_ROOT="${HARBOR_WORKSPACE:-$(cd "${SCRIPT_DIR}/.." && pwd)}"

if [[ ! -f "${PATCH_FILE}" ]]; then
  echo "error: patch not found at ${PATCH_FILE}" >&2
  exit 1
fi

if [[ ! -d "${TARGET_ROOT}/environment/app" ]]; then
  echo "error: target workspace missing environment/app at ${TARGET_ROOT}" >&2
  exit 1
fi

cd "${TARGET_ROOT}"

if patch -p1 --dry-run --forward --silent < "${PATCH_FILE}" >/dev/null 2>&1; then
  patch -p1 --forward < "${PATCH_FILE}"
  echo "Applied $(basename "${PATCH_FILE}") cleanly to ${TARGET_ROOT}"
elif patch -p1 --dry-run --reverse --silent < "${PATCH_FILE}" >/dev/null 2>&1; then
  echo "$(basename "${PATCH_FILE}") already applied in ${TARGET_ROOT} (idempotent no-op)"
else
  echo "error: $(basename "${PATCH_FILE}") failed dry-run against ${TARGET_ROOT}" >&2
  exit 1
fi

python3 -m compileall -q "${TARGET_ROOT}/environment"
echo "Solution syntax check: OK"
