# Uyren API and worker (same image, different command).
FROM python:3.13-slim-bookworm AS base
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY scripts ./scripts
RUN uv sync --frozen --no-dev

RUN useradd --system --uid 10001 --home /app uyren && mkdir -p /data/audio && chown -R uyren /data
USER uyren
ENV PATH="/app/.venv/bin:$PATH" UYREN_AUDIO_DIR=/data/audio
EXPOSE 8100
# No --proxy-headers: the app trusts X-Forwarded-For only from UYREN_TRUSTED_PROXIES.
CMD ["uvicorn", "app.main:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8100"]
