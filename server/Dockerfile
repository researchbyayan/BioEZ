FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/user

RUN useradd -m -u 1000 user

WORKDIR /app

COPY backend/requirements-runtime.txt /app/requirements-runtime.txt
RUN pip install --upgrade pip \
 && pip install -r /app/requirements-runtime.txt asyncpg cryptography

COPY --chown=user:user backend /app/backend
COPY --chown=user:user server /app/server

ENV PYTHONPATH=/app/backend:/app

USER 1000

EXPOSE 7860

CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "7860"]
