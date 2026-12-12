FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md ./
COPY app ./app
COPY src ./src

RUN pip install --no-cache-dir ".[inference]"

EXPOSE 8001

CMD ["uvicorn", "app.rag_inference.api:app", "--host", "0.0.0.0", "--port", "8001"]
