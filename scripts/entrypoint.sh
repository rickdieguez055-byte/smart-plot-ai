#!/bin/bash
set -euo pipefail

export PORT="${PORT:-7860}"
export HOST="${HOST:-0.0.0.0}"
export AI_SERVICE_URL="http://127.0.0.1:8000"
export AI_SERVICE_TIMEOUT_MS="${AI_SERVICE_TIMEOUT_MS:-60000}"

echo "======================================================="
echo "   SMARTPLOT AI — PRODUCTION CLOUD BACKEND (PORT $PORT)"
echo "   Starting internal FastAPI microservice on 127.0.0.1:8000..."
echo "======================================================="

cd /app
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
FASTAPI_PID=$!

echo "Pre-warming ML V2 models and waiting for FastAPI readiness (max 120s)..."
READY=0
for i in $(seq 1 120); do
  if ! kill -0 "$FASTAPI_PID" 2>/dev/null; then
    echo "ERROR: FastAPI microservice process exited unexpectedly during startup."
    wait "$FASTAPI_PID" || true
    exit 1
  fi
  if curl -fsS http://127.0.0.1:8000/health > /dev/null 2>&1; then
    echo "FastAPI microservice is healthy & ML V2 models pre-warmed (after ${i}s)!"
    READY=1
    break
  fi
  sleep 1
done

if [ "$READY" -ne 1 ]; then
  echo "ERROR: FastAPI microservice did not become healthy within 120 seconds."
  kill -TERM "$FASTAPI_PID" 2>/dev/null || true
  exit 1
fi

echo "Starting Node.js Gateway on ${HOST}:${PORT}..."
cd /app/node-gateway
node src/index.js &
GATEWAY_PID=$!

trap 'kill -TERM "$FASTAPI_PID" "$GATEWAY_PID" 2>/dev/null || true' SIGINT SIGTERM

wait -n "$FASTAPI_PID" "$GATEWAY_PID"
EXIT_CODE=$?
kill -TERM "$FASTAPI_PID" "$GATEWAY_PID" 2>/dev/null || true
exit "$EXIT_CODE"
