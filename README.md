# uyren-backend

Backend for **Uyren AI**, a speaking-first English coach for Kazakhstan. Architecture:
"Uyren AI — System Architecture v1" (Claude Docs). API contract: [docs/api-v1.md](docs/api-v1.md).

One FastAPI app split into modules under `app/modules/` (week 1: `identity`, `consent`). Modules call
each other's services, never each other's tables. `/v1/me` in `app/api/` composes them.

## Run locally

```bash
docker compose up -d                 # Postgres :5441 (uyren + uyren_test), Redis :6381
cp .env.example .env                 # then put a real random value in the secret
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app_from_env --factory --port 8100
uv run arq app.worker.WorkerSettings  # grading worker (separate process)
```

Sign-in is Apple or Google only (no phone or SMS). For local work set `UYREN_DEV_SOCIAL_SIGN_IN=true`: an `id_token` of
`dev:<account>` then signs in without a provider (refused in `prod`).

## Test

```bash
uv run pytest --cov      # needs the compose Postgres; fails under 80% coverage
uv run ruff check . && uv run ruff format --check .
```

## Week 1 scope

- Apple/Google sign-in (`POST /v1/auth/social`) with per-address hourly limits. There is no phone/SMS sign-in.
- JWT access tokens (15 min) and opaque refresh tokens (30 days) with rotation and reuse detection.
- Consent: versioned text (DRAFT until legal review), adult and parent-confirmed flows, withdrawal.
- Account deletion with one signed-in request (`POST /v1/me/delete`), and a public page about it for people without
  the app (`GET /legal/{en,kk,ru}/delete-account`).
- Learner content is erased after 12 months, progress stays (`docs/retention-v1.md`).
