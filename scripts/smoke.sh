#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${CONTEXTO_BASE_URL:-http://127.0.0.1:8000}"
TENANT_ID="${CONTEXTO_TENANT_ID:-1}"
PROJECT_ID="${CONTEXTO_PROJECT_ID:-}"

HEALTH_URL="${BASE_URL%/}/api/local/health?tenant_id=${TENANT_ID}"
if [[ -n "${PROJECT_ID}" ]]; then
  HEALTH_URL="${HEALTH_URL}&project_id=${PROJECT_ID}"
fi

echo "[smoke] start"
echo "[smoke] base_url=${BASE_URL}"
echo "[smoke] tenant_id=${TENANT_ID}"
if [[ -n "${PROJECT_ID}" ]]; then
  echo "[smoke] project_id=${PROJECT_ID}"
fi

echo "[smoke] check local health endpoint"
HEALTH_BODY="$(curl -fsS --max-time 20 "${HEALTH_URL}")" || {
  echo "[smoke][fail] local health request failed: ${HEALTH_URL}"
  exit 1
}

echo "[smoke][ok] local health request succeeded"
printf '%s\n' "${HEALTH_BODY}" | python3 -c '
import json, sys
raw = sys.stdin.read()
try:
    data = json.loads(raw)
except Exception as exc:
    print(f"[smoke][fail] health response is not valid JSON: {exc}")
    sys.exit(1)

checks = data.get("checks", [])
failing = [c for c in checks if c.get("status") == "fail"]
if failing:
    print("[smoke][fail] health checks reported fail:")
    for c in failing:
        print(f" - {c.get(\"id\")}: {c.get(\"message\", \"\")}")
    sys.exit(1)

warnings = [c for c in checks if c.get("status") == "warn"]
if warnings:
    print("[smoke][warn] health checks reported warnings:")
    for c in warnings:
        print(f" - {c.get(\"id\")}: {c.get(\"message\", \"\")}")

print("[smoke][ok] health checks have no fail status")
'

if command -v contexto >/dev/null 2>&1; then
  echo "[smoke] run contexto doctor"
  if contexto doctor; then
    echo "[smoke][ok] contexto doctor passed"
  else
    echo "[smoke][fail] contexto doctor failed"
    exit 1
  fi
else
  echo "[smoke][skip] contexto CLI not found on PATH; skipped doctor"
fi

echo "[smoke][ok] smoke checks passed"
