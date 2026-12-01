# Uyren API and worker (same image, different command).
FROM python:3.13-slim-bookworm AS base
# ffmpeg converts the app's .m4a answers to WAV for the speech services (docs/answers-v1.md).
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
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
# --ws-max-size: a mission socket message is at most 64 KB (docs/mission-ws-v1.md).
# --limit-concurrency: open connections (mission sockets included) plus in-flight requests per process, past
# which uvicorn answers 503. It must stay above the speech-stream cap (UYREN_STT_MAX_STREAMS, 1000) plus HTTP
# headroom, or sockets that may speak would be refused at the door; one process met the turn-latency target
# with about 1000 sockets in the load test (docs/hardening-v1.md). /health is answered without touching the
# database or Redis, so it stays cheap when the process is busy.
CMD ["uvicorn", "app.main:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8100", \
     "--ws-max-size", "65536", "--timeout-keep-alive", "5", "--limit-concurrency", "2000"]
