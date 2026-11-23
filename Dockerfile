# ==============================================================================
# SmartPlot AI — Unified Production Cloud Container
# Runs Node.js Express Gateway (public facing) + Python FastAPI Microservice (internal)
# ==============================================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NODE_ENV=production \
    PORT=5000 \
    AI_SERVICE_URL=http://127.0.0.1:8000 \
    AI_SERVICE_TIMEOUT_MS=45000 \
    PYTHONPATH=/app

WORKDIR /app

# Install system dependencies & Node.js 20 LTS
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    git-lfs \
    ca-certificates \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install Python microservice requirements
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Install Node.js Gateway dependencies
COPY node-gateway/package*.json /app/node-gateway/
WORKDIR /app/node-gateway
RUN npm ci --only=production
WORKDIR /app

# Copy application source code
COPY backend /app/backend
COPY node-gateway /app/node-gateway

# Verify trained ML models are present and loadable
RUN python -c "from backend.app.ml.model import RoomRelationshipPredictor; RoomRelationshipPredictor.get_instance(); print('ML models verified in container!')"

# Copy and prepare entrypoint script
COPY scripts/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# Expose public gateway port
EXPOSE 5000

# Healthcheck queries the public Gateway health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:${PORT:-5000}/health || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
