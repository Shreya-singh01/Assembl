FROM python:3.10-slim

ARG EMBEDDING_BACKEND=sbert
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/app/.hf
ENV EMBEDDING_BACKEND=${EMBEDDING_BACKEND}
WORKDIR /app

COPY pyproject.toml ./
COPY app ./app

RUN if [ "$EMBEDDING_BACKEND" = "hashing" ]; then \
        pip install ".[redis]"; \
    else \
        pip install "torch==2.7.1+cpu" --extra-index-url https://download.pytorch.org/whl/cpu && \
        pip install ".[ml,redis]" && \
        python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"; \
    fi

RUN useradd --create-home appuser && chown -R appuser /app
USER appuser
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
