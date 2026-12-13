# One image for the API, the Celery worker and the migration job.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Tesseract reads scanned pages and photos (English, Hindi, Gujarati). It is only used by the
# worker, but the API, worker and migration share this image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-guj \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY config/alembic.ini ./alembic.ini
COPY backend ./backend
COPY rag ./rag
COPY agentic ./agentic
# The scripted agent suite (agentic/evals) and the RAG questions and documents (rag/evals) travel with
# their packages: the Evaluation Lab's tabs read them from there.

# A newer pip resolves faster, and the retries and longer timeout ride out a slow or flaky package index.
RUN pip install --upgrade pip \
    && pip install --retries 8 --timeout 60 .

RUN useradd --create-home app
USER app
