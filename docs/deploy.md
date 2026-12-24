# Deploying Uyren to a Kazakhstan VM

One VM runs everything with Docker Compose: Caddy (TLS) → API, the grading worker, Postgres 16.16, Redis 7.4.12.
Learner data and recordings stay on this VM (see the architecture doc, "Hosting, security and consent").

## Before the first deploy (owner decisions)

- [ ] A Kazakhstan provider and a VM: Ubuntu 24.04, 4 vCPU / 8 GB to start, a separate data disk for Docker volumes.
- [ ] A domain for the API (e.g. `api.uyren.kz`) pointing at the VM.
- [ ] **Apple and Google sign-in app ids** (`UYREN_APPLE_CLIENT_IDS`: the iOS bundle id `kz.uyren.uyren`;
      `UYREN_GOOGLE_CLIENT_IDS`): the only ways to sign in. There is no SMS sign-in, so no SMS provider is
      needed; with both lists empty nobody can sign in.
- [ ] The **Sign in with Apple key**, so that deleting an account also ends our access to the Apple account (App
      Store rule 5.1.1(v)): in the Apple developer account, Keys, make a key with Sign in with Apple for the app id.
      Set `UYREN_APPLE_SIGN_IN_KEY_ID`, `UYREN_APPLE_SIGN_IN_TEAM_ID` and `UYREN_APPLE_SIGN_IN_KEY` (the text of the
      .p8 file) on the API **and** the worker. Set them together with `UYREN_APPLE_CLIENT_IDS`: tokens of people who
      sign in before that are not kept. The app id must be first in that list. An
      unreadable key stops the start, but a wrong key or id does not: sign in with Apple once on the server and
      check that the API log has no "Apple refused a sign-in code".
- [ ] Keys you choose to enable: Soniox. Anthropic and Azure come later.
- [ ] Off-site backup storage (a second provider or bucket in Kazakhstan).

Prod settings are checked at startup: the API refuses to start unless `UYREN_TRUSTED_PROXIES` is set,
`UYREN_TILMATE_PUBLISHED_ONLY=true`, `UYREN_PUBLIC_BASE_URL` is https, `UYREN_DATABASE_URL` is not the development
database, `UYREN_TTS_PROVIDER` is not `say`, and the secrets are real (docs/hardening-v1.md, section 5).

## First deploy

1. Install Docker, Docker Compose v2 and git on the VM; clone the repo to `/opt/uyren`; check out a release tag.
2. `docker build -t uyren-backend:<tag> .`
3. `cp deploy/env.prod.example deploy/.env.prod`, `chmod 600`, fill in every value.
4. `cd deploy && docker compose -f docker-compose.prod.yml up -d`; `ps` should show api healthy, migrate
   exited 0, worker running; `curl -s https://<domain>/health`.
5. Content, once: `docker compose -f docker-compose.prod.yml exec api python -m scripts.content sync`, then
   `... content draft "A1-C1 v1"` and `... content publish <id>`.

Prod sets `UYREN_TILMATE_PUBLISHED_ONLY=true`, so only tasks the tilmate owner has published are mirrored.

## Releases

1. On the VM: check out the new tag and build `uyren-backend:<new tag>`.
2. Set `UYREN_VERSION=<new tag>` in `deploy/.env.prod`.
3. `docker compose -f docker-compose.prod.yml up -d` — the `migrate` service runs before the API and worker.

Rollback: set `UYREN_VERSION` back and run `up -d` again. Migrations are forward-only in production; a release
that changes the schema is rolled back by restoring the backup taken just before it.

## Retention

The worker erases learner content older than `UYREN_RETENTION_DAYS` (365, the 12 months the privacy policy promises)
every night at 22:30 UTC. An error line "Expired content was not fully erased" needs a look: see
`docs/retention-v1.md`.

## Backups

- `deploy/backup.sh` from cron at 03:15 nightly: a compressed `pg_dump`, kept 14 days in `deploy/backups/`
  (owner-only files, written under a temporary name and renamed when complete).
- Deleted accounts stay in backups until those age out (14 days). A restore brings back, live, every account
  deleted after the backup was taken: delete them again before opening the API. For each id in the worker's
  `Purged user <id>` log lines since the backup, run `UPDATE users SET deleted_at = now() WHERE id = '<id>'`;
  the sweeper then erases them within a few minutes.
- Copy `deploy/backups/` and the `uyren_audio` volume off the VM every night to the backup storage.
- Prove a backup restores, monthly and after every schema change: `./restore-check.sh backups/<file>.dump`
  loads it into a throwaway database and compares row counts. It changes nothing live.

## Google sign-in on the deletion page

The page `/legal/{lang}/delete-account` offers "Sign in with Google" once both of these are done, in this order:

1. In the Google Cloud console (APIs & Services → Credentials), open the **web** OAuth client and add to
   **Authorized redirect URIs**: `<UYREN_PUBLIC_BASE_URL>/legal/delete-account/google` (no language in it).
2. Set `UYREN_GOOGLE_WEB_CLIENT_ID` to that client's id, which must also be in `UYREN_GOOGLE_CLIENT_IDS` (the API refuses
   to start otherwise), and deploy. The page is cached for an hour, so the button can take that long to appear.

If the public address changes, add the new redirect URI too.

## Deletion requests by email

The public page `/legal/{lang}/delete-account` tells people without the app to write to `hello@uyren.kz`
(those who signed in with Apple, or everyone while Google sign-in on the page is off). We store no
email address, only the Apple or Google account id and a one-way code of a Google email, so the sender's address proves nothing: match by the details the
page asks for. The page promises the account is gone within 30 days of the request.

1. Find candidates by name: `uv run python -m scripts.vip find <name>` prints user ids.
2. Compare each candidate with the email (read only):

   ```sql
   SELECT u.id, u.created_at, i.provider, p.display_name, l.level,
          (SELECT birth_year FROM consents c WHERE c.user_id = u.id ORDER BY seq DESC LIMIT 1) AS birth_year,
          (SELECT max(created_at) FROM refresh_tokens r WHERE r.user_id = u.id) AS last_seen
   FROM users u
   JOIN auth_identities i ON i.user_id = u.id
   LEFT JOIN learner_profiles p ON p.user_id = u.id
   LEFT JOIN learner_levels l ON l.user_id = u.id
   WHERE u.id = '<id>' AND u.deleted_at IS NULL;
   ```

3. Delete only when exactly one account fits every detail. Otherwise write back with a question; do not tell the sender
   which detail was wrong or what the account holds.
4. Close it: `UPDATE users SET deleted_at = now() WHERE id = '<id>' AND deleted_at IS NULL;`. The sweeper erases the
   data within a few minutes; check that `purged_at` is set, then answer the email.

After restoring a backup, delete these accounts again too (see "Backups").

The page also says backup copies last at most 30 days. The nightly dumps here last 14; copies kept elsewhere, and
Railway's own volume backups, must be gone within 30 days as well.

## Local smoke test of this stack

Build `uyren-backend:smoke`, create `deploy/.env.prod` with `UYREN_VERSION=smoke`, then in `deploy/` run
`docker compose -f docker-compose.prod.yml -f docker-compose.smoke.yml up -d postgres redis migrate api worker`
and `curl -s localhost:8180/health`. The smoke override runs in `dev` mode, so the laptop needs no
production secrets (add `UYREN_DEV_SOCIAL_SIGN_IN=true` to sign in without Apple/Google); never use it on a server. Take it down with the same two files and `down` with volumes.

## Monitoring (Prometheus and Alertmanager)

The API exposes `GET /metrics` (Prometheus text format; metric list in `docs/hardening-v1.md`). In prod it
answers only with `Authorization: Bearer <UYREN_METRICS_TOKEN>`; with no token set it is `404`. The worker has no
metrics port: the API reads the grading backlog from Postgres and the last reminder run from Redis at scrape time,
so one target covers both. Counters are per API process: with several uvicorn workers, scrape each or run one.

1. Set `UYREN_METRICS_TOKEN` in `deploy/.env.prod` (32+ random characters) and `up -d` the API.
2. Run Prometheus where it can reach the API — preferably in the same Compose network (`api:8100`, no TLS hop);
   otherwise through Caddy at `https://<domain>/metrics` (the token is then the only protection, keep it secret).
   Put the same token in a file readable only by Prometheus, e.g. `/etc/prometheus/uyren_metrics_token`.
3. `prometheus.yml`:

   ```yaml
   global:
     scrape_interval: 15s
     evaluation_interval: 30s
   rule_files:
     - /etc/prometheus/alerts.yml          # copy of deploy/alerts.yml
   alerting:
     alertmanagers:
       - static_configs:
           - targets: ["alertmanager:9093"]
   scrape_configs:
     - job_name: uyren-api                 # the alerts use job="uyren-api"
       metrics_path: /metrics
       authorization:
         type: Bearer
         credentials_file: /etc/prometheus/uyren_metrics_token
       static_configs:
         - targets: ["api:8100"]           # or scheme: https + targets: ["api.uyren.kz"]
   ```

4. Check the rules before loading them: `promtool check rules deploy/alerts.yml` (CI checks the metric names
   with `tests/ops/test_alerts.py`). Reload Prometheus (`kill -HUP` or `POST /-/reload`).
5. Alertmanager: route by `severity` — `critical` to the on-call phone (Telegram/SMS), `warning` to the team
   chat; group by `alertname`, `repeat_interval: 4h`. Minimal `alertmanager.yml`:

   ```yaml
   route:
     receiver: team
     group_by: [alertname]
     repeat_interval: 4h
     routes:
       - matchers: [severity="critical"]
         receiver: on-call
   receivers:
     - name: team
       telegram_configs: [{bot_token_file: /etc/alertmanager/tg_token, chat_id: <team chat id>}]
     - name: on-call
       telegram_configs: [{bot_token_file: /etc/alertmanager/tg_token, chat_id: <on-call chat id>}]
   ```

Prometheus and Alertmanager are not in `docker-compose.prod.yml` yet: add them there (on the same network, with
their own volumes) or run them on a separate monitoring VM — the owner's choice.

## Notes

- API and worker share the `audio` volume; grading reads recordings the API wrote.
- Only Caddy is in front of the API, so `UYREN_TRUSTED_PROXIES` is the Docker network range. The compose file
  pins that network to `172.28.0.0/24`; change both together if it clashes with another network on the VM.

## Railway (test server)

A Railway project runs the backend as **one service** built from the `Dockerfile`, with the start command
`sh scripts/railway-start.sh` and the healthcheck path `/health` set in the service's Settings (Railway ignores a
`railway.toml`, so the repo has none). The script runs `alembic upgrade head`, then the grading worker and
the API together, because the worker reads the recordings the API writes and two Railway services cannot share a
volume. If either process stops, the container exits and Railway restarts it.

Add a **Postgres** and a **Redis** service to the project, a volume mounted at `/data/audio` on the backend, and
these variables on the backend service:

| Variable | Value |
|---|---|
| `UYREN_ENV` | `dev` for a test server (dev sign-in on, prod checks off); `prod` needs everything in "Before the first release" |
| `UYREN_DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (the plain `postgresql://` URL is switched to asyncpg by the app) |
| `UYREN_REDIS_URL` | `${{Redis.REDIS_URL}}` |
| `UYREN_JWT_SECRET` | 32+ random characters (`openssl rand -hex 32`); the dev default is public |
| `UYREN_DEV_SOCIAL_SIGN_IN` | `true` on a test server only |
| `UYREN_SONIOX_API_KEY`, `UYREN_ANTHROPIC_API_KEY`, `UYREN_AZURE_SPEECH_KEY`, `UYREN_AZURE_SPEECH_REGION` | the vendors' keys |
| `RAILWAY_RUN_UID` | `0`, so the container can write to the volume Railway mounts as root |

Give the service a public domain on port `8100` (or let Railway set `$PORT`).
