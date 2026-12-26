# Build from a folder that holds backend/ and server/ side by side. In the repo that is the root:
#   docker build -f server/Dockerfile -t bioez-server .
# The deploy workflow copies this file to the top of the Space, next to the same two folders.
FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/user \
    PYTHONPATH=/app/backend:/app

RUN useradd -m -u 1000 user

WORKDIR /app

COPY backend/requirements-runtime.txt backend/constraints-runtime.txt /tmp/
RUN pip install -r /tmp/requirements-runtime.txt -c /tmp/constraints-runtime.txt asyncpg==0.32.0 cryptography==51.0.1

COPY --chown=user:user backend /app/backend
COPY --chown=user:user server /app/server

USER 1000

# Fail the build, not the first chat, if a file, package or system library is missing.
RUN python -c "import asyncpg, cryptography, server.app, bioez.app, bioez.biology, bioez.molecules; from PIL import Image"

EXPOSE 7860

# One worker: the per-minute limit is kept in memory.
# No access log: nothing is recorded about key requests.
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "7860", "--workers", "1", "--no-access-log"]
