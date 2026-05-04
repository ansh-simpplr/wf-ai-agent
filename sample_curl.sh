#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"

BASE_URL="${BASE_URL:-http://localhost:8000}"
ENDPOINT="${BASE_URL}/v1/wf-ai-agent/workflow-builder-agent"

if [[ -f "$ENV_FILE" ]]; then
  SMTIP_TID="$(grep -E '^SMTIP_TID=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")"
  SMTIP_FEATURE="$(grep -E '^SMTIP_FEATURE=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")"
fi

SMTIP_TID="${SMTIP_TID:?Set SMTIP_TID in .env or export it}"
SMTIP_FEATURE="${SMTIP_FEATURE:?Set SMTIP_FEATURE in .env or export it}"

echo "→ POST ${ENDPOINT}"
echo "  x-smtip-tid:     ${SMTIP_TID}"
echo "  x-smtip-feature: ${SMTIP_FEATURE}"
echo ""

curl -sS -X POST "${ENDPOINT}" \
  -H "Content-Type: application/json" \
  -H "x-smtip-tid: ${SMTIP_TID}" \
  -H "x-smtip-feature: ${SMTIP_FEATURE}" \
  -d '{
    "input_data": "Hi, My name is Vikram"
  }' | python3 -m json.tool 2>/dev/null || cat

echo ""
