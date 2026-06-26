#!/usr/bin/env bash
# Inmarket sports cockpit
# Smoke test for agent-backend (requires GEMINI_API_KEY in .env)
set -euo pipefail
BASE="${1:-http://localhost:8000}"

echo "==> GET /health"
curl -s "$BASE/health" | python3 -m json.tool

echo ""
echo "==> GET /api/games"
curl -s "$BASE/api/games" | python3 -m json.tool

echo ""
echo "==> POST /api/agent/chat (score + odds)"
curl -N -s -X POST "$BASE/api/agent/chat" \
  -H "Content-Type: application/json" \
  -d '{"message":"What is the current score and betting spread?","game_id":"401873344"}'

echo ""
echo ""
echo "==> POST /api/agent/chat (weather)"
curl -N -s -X POST "$BASE/api/agent/chat" \
  -H "Content-Type: application/json" \
  -d '{"message":"What are the stadium weather conditions right now?","game_id":"401873344"}'

echo ""
