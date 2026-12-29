# The web version of BioEZ. Build from the repository root: docker build -f web/Dockerfile .
FROM python:3.11-slim-bookworm AS python
WORKDIR /app
COPY backend/requirements-runtime.txt backend/constraints-runtime.txt backend/
RUN pip install --no-cache-dir -r backend/requirements-runtime.txt cryptography==51.0.1 -c backend/constraints-runtime.txt

FROM rust:1-slim-bookworm AS rust-builder
WORKDIR /native
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip \
  && rm -rf /var/lib/apt/lists/* \
  && pip3 install --no-cache-dir --break-system-packages "maturin>=1.7,<2.0"
COPY native/bioez-native /native/bioez-native
WORKDIR /native/bioez-native
ENV CARGO_BUILD_JOBS=2
RUN maturin build --release --features python -i python3 --out /wheels

FROM python AS screens
COPY --from=node:24-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:24-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
COPY package.json package-lock.json ./
# Nothing here needs Electron itself, which install scripts would download.
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY . .
ARG RENDER_GIT_COMMIT
ENV RENDER_GIT_COMMIT=$RENDER_GIT_COMMIT BIOEZ_WEB_BUILD=1 BIOEZ_LICENSE_PYTHON=/usr/local/bin/python
RUN npm run build:web && node scripts/attributions.mjs && mkdir -p dist-web/release && cp -R dist/release/credits.json dist/release/licenses dist-web/release/

FROM python
COPY --from=rust-builder /wheels/*.whl /tmp/wheels/
RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels
RUN useradd --system --create-home bioez
COPY backend/bioez backend/bioez
COPY shared shared
COPY web/*.py web/
RUN python -m compileall -q backend/bioez web
COPY package.json publik-app-token.txt ./
COPY --from=screens /app/dist-web dist-web
ENV PYTHONPATH=/app/backend:/app PYTHONUNBUFFERED=1
USER bioez
CMD ["python", "-m", "web.server"]
