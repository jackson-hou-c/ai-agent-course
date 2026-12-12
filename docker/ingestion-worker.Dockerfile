FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md ./
COPY app ./app
COPY src ./src

RUN pip install --no-cache-dir ".[ingestion,rag]"

CMD ["celery", "-A", "app.ab_expert.tasks.celery_app:celery_app", "worker", "--loglevel=INFO", "--queues=ingestion", "--concurrency=2"]
