# uyren-backend

Backend for **Uyren AI**, a speaking-first English coach for Kazakhstan. Architecture:
"Uyren AI — System Architecture v1" (Claude Docs). API contract: [docs/api-v1.md](docs/api-v1.md).

One FastAPI app split into modules under `app/modules/` (week 1: `identity`, `consent`). Modules call
each other's services, never each other's tables. `/v1/me` in `app/api/` composes them.

## Run locally

```bash
docker compose up -d                 # Postgres :5441 (uyren + uyren_test), Redis :6381
cp .env.example .env                 # then put real random values in the two secrets
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app_from_env --factory --port 8100
uv run arq app.worker.WorkerSettings  # grading worker (separate process)
```

In `dev` the sign-in code is printed to the server log (`DEV OTP for ...`). There is no fixed backdoor code.

## Test

```bash
uv run pytest --cov      # needs the compose Postgres; fails under 80% coverage
uv run ruff check . && uv run ruff format --check .
```

## Week 1 scope

- Phone OTP sign-in (KZ numbers only): hashed single-use codes, 60 s resend cooldown, 5 attempts,
  per-phone and per-IP hourly limits.
- JWT access tokens (15 min) and opaque refresh tokens (30 days) with rotation and reuse detection.
- Consent: versioned text (DRAFT until legal review), adult and parent-confirmed flows, withdrawal.

Not yet: Apple/Google sign-in, a real SMS provider (startup refuses `prod` without one), account deletion.
