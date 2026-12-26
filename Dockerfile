# One image runs all three services; the command picks which (see deploy/compose.yml).
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# The dashboard (frontend/), built once; only its output goes into the image.
FROM node:22.23.1-bookworm-slim AS web
WORKDIR /web/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
COPY src/paaludar/web/i18n /web/src/paaludar/web/i18n
RUN npm run build

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.12
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY --from=web /web/src/paaludar/web/app ./src/paaludar/web/app
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN useradd --system --uid 10001 --create-home --home-dir /home/paaludar paaludar
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
COPY scripts ./scripts
RUN mkdir -p /app/data && chown paaludar:paaludar /app/data
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    PAALUDAR_ENV=production PAALUDAR_DEMO=0 COOKIE_SECURE=1 API_DOCS=0 TZ=Asia/Kolkata \
    FORWARDED_ALLOW_IPS=*
# The container is reachable only through the reverse proxy (its port is bound to 127.0.0.1), so the
# visitor's address it passes on can be trusted. The public form's limits need it.
USER paaludar
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"
CMD ["uvicorn", "paaludar.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
