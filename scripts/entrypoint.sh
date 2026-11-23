#!/bin/bash
set -e

PORT="${PORT:-5000}"
export PORT
export AI_SERVICE_URL="http://127.0.0.1:8000"
export AI_SERVICE_TIMEOUT_MS="${AI_SERVICE_TIMEOUT_MS:-45000}"

echo "======================================================="
echo "   SMARTPLOT AI — PRODUCTION CLOUD BACKEND"
echo "   Starting internal FastAPI microservice on port 8000..."
echo "======================================================="

# 1. Start Python FastAPI microservice on internal loopback port 8000
cd /app
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 &
FASTAPI_PID=$!

# 2. Wait for FastAPI to pre-warm ML models and report healthy
echo "Pre-warming ML models and waiting for FastAPI readiness..."
for i in {1..30}; do
  if curl -s http://127.0.0.1:8000/health > /dev/null 2>&1; then
    echo "✓ FastAPI microservice is healthy & ML models pre-warmed!"
    break
  fi
  sleep 1
done

# 3. Start Node.js Express Gateway on public $PORT
echo "Starting Node.js Gateway on public port $PORT..."
cd /app/node-gateway
node src/index.js &
GATEWAY_PID=$!

# Trap signals for graceful shutdown
trap "kill -TERM $FASTAPI_PID $GATEWAY_PID 2>/dev/null" SIGINT SIGTERM

wait -n $FASTAPI_PID $GATEWAY_PID
