# Speech service: speech to text and text to speech (services/speech/main.py).
# Separate from the API service because the models are the heavy part: IndicConformer is ~2.6 GB on
# disk and ~3 GB of RAM, and torch, onnxruntime and PyAV come with it. The models are NOT baked into
# the image: IndicConformer is gated, so the developer downloads it once with their own Hugging Face
# login and the cache is mounted at /models (see README). Nothing is downloaded while answering.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models \
    HF_HUB_OFFLINE=1 \
    OMP_NUM_THREADS=4

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements/speech.txt requirements/speech.txt
RUN pip install --no-cache-dir -r requirements/speech.txt

COPY kisanvaani/ kisanvaani/
COPY services/ services/

RUN useradd --create-home --uid 10001 kisan && mkdir -p /models && chown -R kisan /models
USER kisan

EXPOSE 8100
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD curl -fsS http://localhost:8100/health || exit 1

CMD ["uvicorn", "services.speech.main:app", "--host", "0.0.0.0", "--port", "8100"]
