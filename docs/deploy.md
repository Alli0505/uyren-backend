# Deploying Uyren to a Kazakhstan VM

One VM runs everything with Docker Compose: Caddy (TLS) → API, the grading worker, Postgres 16.16, Redis 7.4.12.
Learner data and recordings stay on this VM (see the architecture doc, "Hosting, security and consent").

## Before the first deploy (owner decisions)

- [ ] A Kazakhstan provider and a VM: Ubuntu 24.04, 4 vCPU / 8 GB to start, a separate data disk for Docker volumes.
- [ ] A domain for the API (e.g. `api.uyren.kz`) pointing at the VM.
- [ ] **An SMS provider for sign-in codes.** In `prod` the API refuses to start without one (no codes in logs).
      A Kazakhstan SMS gateway adapter has to be added behind `OtpSender` once one is chosen.
- [ ] Keys you choose to enable: Soniox; Apple/Google sign-in app ids. Anthropic and Azure come later.
- [ ] Off-site backup storage (a second provider or bucket in Kazakhstan).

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

## Local smoke test of this stack

Build `uyren-backend:smoke`, create `deploy/.env.prod` with `UYREN_VERSION=smoke`, then in `deploy/` run
`docker compose -f docker-compose.prod.yml -f docker-compose.smoke.yml up -d postgres redis migrate api worker`
and `curl -s localhost:8180/health`. The smoke override runs in `dev` mode (codes in the log) because there is
no SMS provider; never use it on a server. Take it down with the same two files and `down` with volumes.

## Notes

- API and worker share the `audio` volume; grading reads recordings the API wrote.
- Only Caddy is in front of the API, so `UYREN_TRUSTED_PROXIES` is the Docker network range. The compose file
  pins that network to `172.28.0.0/24`; change both together if it clashes with another network on the VM.
- Apple sign-in also requires revoking Apple tokens when an account is deleted (App Store rule); that needs the
  Apple key from your developer account and is not built yet.
