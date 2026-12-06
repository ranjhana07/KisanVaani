# API service: FastAPI + LangGraph orchestrator + the specialist agents, and (same image, different
# command) the one-shot loader that fills PostgreSQL and builds the vector index.
# Tesseract is here because the loader OCRs the scanned 2025 subsidy circular.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models \
    HF_HUB_DISABLE_XET=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements/api.txt requirements/api.txt
RUN pip install --no-cache-dir -r requirements/api.txt

COPY kisanvaani/ kisanvaani/
COPY backend/ backend/
COPY scripts/ scripts/
COPY --chmod=755 docker/api-entrypoint.sh /usr/local/bin/api-entrypoint.sh

# Run as a non-root user; /models is the shared Hugging Face cache volume.
RUN useradd --create-home --uid 10001 kisan && mkdir -p /models /app/data && chown -R kisan /models /app/data
USER kisan

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=5 \
  CMD curl -fsS http://localhost:8000/health || exit 1

ENTRYPOINT ["api-entrypoint.sh"]
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
