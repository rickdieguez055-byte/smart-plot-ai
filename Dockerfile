# ==============================================================================
# SmartPlot AI — Unified Production Cloud Container (Render Free / Cloud Docker)
# Runs Node.js Express Gateway (0.0.0.0:$PORT) + Python FastAPI (127.0.0.1:8000)
# Optimized for 512 MB RAM environments via mmap_mode='r' & single-thread caps
# ==============================================================================
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    NODE_ENV=production \
    PORT=7860 \
    HOST=0.0.0.0 \
    AI_SERVICE_URL=http://127.0.0.1:8000 \
    AI_SERVICE_TIMEOUT_MS=60000 \
    PYTHONPATH=/app \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    NUMEXPR_NUM_THREADS=1 \
    SOLVER_NUM_WORKERS=1 \
    MALLOC_ARENA_MAX=2 \
    NODE_OPTIONS=--max-old-space-size=96

WORKDIR /app

# Install system dependencies & Node.js 20 LTS
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install Python microservice requirements
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Install Node.js Gateway production dependencies
COPY node-gateway/package.json node-gateway/package-lock.json /app/node-gateway/
WORKDIR /app/node-gateway
RUN npm ci --omit=dev
WORKDIR /app

# Copy application source and trained ML V2 artifacts (filtered by .dockerignore)
COPY backend /app/backend
COPY node-gateway /app/node-gateway

# Guarantee real V2 ML model binaries are baked in (handles PaaS Git clones that omit Git LFS objects)
RUN set -e; \
    HF_BASE="https://huggingface.co/spaces/mueed112/smartplot-ai/resolve/main/backend/app/ml/artifacts"; \
    for f in preprocessor_v2.joblib rf_door_v2.joblib rf_adj_v2.joblib v2_thresholds.json; do \
      p="/app/backend/app/ml/artifacts/$f"; \
      if [ ! -f "$p" ] || grep -q "git-lfs.github.com" "$p" 2>/dev/null || [ "$(wc -c < "$p")" -lt 200 ]; then \
        echo "Downloading real ML artifact $f from Hugging Face CDN..."; \
        curl -fsSL "$HF_BASE/$f" -o "$p"; \
      fi; \
    done

# Strictly verify trained ML V2 models are real binaries and loadable (fail fast if fallback)
RUN python -c "from backend.app.ml.model import RoomRelationshipPredictor; p = RoomRelationshipPredictor.get_instance(); assert p.is_loaded and p.model_version == 'v2', f'ML V2 failed to load: loaded={p.is_loaded} version={p.model_version}'; print('ML V2 models verified in container!')"

# Copy and normalize entrypoint script (strip Windows CRLF)
COPY scripts/entrypoint.sh /app/entrypoint.sh
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

# Non-root container user (compatible with Render & HF Spaces UID 1000)
RUN useradd -m -u 1000 user && chown -R user:user /app
USER user

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:${PORT:-7860}/health || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
