# Frontend service: Streamlit. It only calls the API service over HTTP; no database, no models.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements/frontend.txt requirements/frontend.txt
RUN pip install --no-cache-dir -r requirements/frontend.txt

COPY frontend/ frontend/
COPY .streamlit/ .streamlit/

RUN useradd --create-home --uid 10001 kisan
USER kisan

EXPOSE 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD curl -fsS http://localhost:8501/_stcore/health || exit 1

CMD ["streamlit", "run", "frontend/app.py", \
     "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
