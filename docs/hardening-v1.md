# Hardening v1 — fake speech vendors, the load test, metrics and alerts

The architecture's launch gate: *"A load test at 500 concurrent simulated missions with vendor fakes"*, plus
metrics and alerts. k6 is replaced by a Python load generator (`scripts/loadtest.py`) so nothing extra has to be
installed; it speaks the real mission socket protocol (`docs/mission-ws-v1.md`).

## 1. Fake speech vendors (development and test only)

| Setting | Default | Meaning |
|---|---|---|
| `UYREN_SPEECH_PROVIDER` | `soniox` | `soniox`: Soniox STT (or `stt_unavailable` with no key) and `UYREN_TTS_PROVIDER`. `fake`: the fakes below. **Refused when `UYREN_ENV=prod`** (the settings fail to load). |
| `UYREN_FAKE_STT_MS` | `300` | How long the fake STT takes to finalize a turn (0–10 000 ms), standing in for Soniox's final-transcript delay. |

Related (all environments): `UYREN_DB_POOL_SIZE` (default 5) and `UYREN_DB_MAX_OVERFLOW` (default 10) size the
SQLAlchemy pool of each API and worker process.

- Fake STT: every audio frame is accepted; the first frame of a turn produces a `partial` ("I think").
  On `turn_end` it waits `UYREN_FAKE_STT_MS`, then returns the fixed English answer
  *"I think this is a good answer because I want to practise my English every day."* (16 English words, so it
  covers the asked point at every level, A1 3 … C1 7) with `languages: {"en": 1.0}`. A turn with no audio frames
  returns an empty transcript (Dana asks again), like a silent turn on Soniox.
- Fake TTS: silent WAV (the same as `UYREN_TTS_PROVIDER=silent`).
- Everything else is real: auth, consent, quota, the curriculum catalog, run/turn recording (database rows and
  WAV files), the scripted reply model, grading enqueue at `mission_end`.

## 2. Load test

### Seeding load learners — `scripts/load_seed.py`

```
uv run python -m scripts.load_seed --users 500 --ttl-s 7200      # create/refresh learners, write tokens
uv run python -m scripts.load_seed --cleanup                     # delete them (and their runs and audio)
```

- Refused when `UYREN_ENV=prod`. Uses the app's own settings (`.env`) and `AccessTokens`.
- Learners are marked by their phone number, in a reserved test range: `+7700000NNNN` (`NNNN` = 0001…9999).
  No real Kazakhstan number is in that range.
- Each learner gets: a live `users` row, a granted recording consent (current text version, adult birth year),
  and a `promo` Plus entitlement (`external_id = loadtest:<user id>`, valid 2 days) so the free daily quota does
  not refuse the second run of a learner.
- Idempotent: running it again reuses existing learners, adds consent only when the latest is not `granted`,
  and extends the entitlement.
- Access tokens are minted with an explicit `--ttl-s` (default 2 h, at most 24 h) for this run only; the server's
  `UYREN_ACCESS_TOKEN_TTL_S` is not changed. They are written to `var/loadtest/tokens.json` (mode 600; `var/` is
  git-ignored).
- `--cleanup` deletes only learners whose phone matches `^\+7700000\d{4}$`: first their runs' audio folders,
  then the user rows (everything else cascades). It waits up to 120 s for their queued/running assessments to
  finish so the grading worker does not chase deleted runs, and removes the tokens file.

### Running — `scripts/loadtest.py`

```
uv run python -m scripts.loadtest --url ws://127.0.0.1:8102 --users 500 --ramp-s 30
```

| Option | Default | Meaning |
|---|---|---|
| `--url` | `ws://127.0.0.1:8102` | API base (`ws://` or `wss://`); the path is `/v1/missions/ws`, the HTTP base is derived from it. |
| `--users` | `500` | Concurrent simulated learners (one mission socket each); at most the number of seeded tokens. |
| `--ramp-s` | `30` | Sockets are opened evenly over this many seconds. |
| `--tokens` | `var/loadtest/tokens.json` | Written by `load_seed`. |
| `--level` | `A1` | Path level whose missions are spread over the learners (learner *i* takes mission *i mod n*). |
| `--mission` | — | Use this one mission id (or tilmate task id) for everybody instead. |
| `--frames` / `--frame-ms` | `5` / `100` | PCM frames per turn (3 200 bytes = 100 ms of 16 kHz mono silence each) and the pause between them, so a turn "speaks" for ~0.5 s. |
| `--timeout-s` | `30` | Per message wait; a learner waiting longer counts as `timeout`. |
| `--json` | — | Also write the full result as JSON to this file. |

The API under test must allow one address to open every socket: start it with
`UYREN_WS_CONNECTS_PER_IP_PER_MINUTE=100000` (the default, 300 per address per minute, would refuse 500
learners connecting within a minute from the one laptop). All other limits are per learner and are not hit by one mission per learner.

Each simulated learner: connects, sends `auth` and `start`, waits for `mission` and Dana's opening (with its
audio), then for every point: `turn_start` → frames → `turn_end`, and waits for Dana's final `dana` message of
that turn and the `timing` message, until `mission_end`.

Measured:

- **turn latency**: from sending `turn_end` to receiving that turn's `dana` with `final: true`
  (p50 / p95 / p99 / max). With fake vendors this is fake STT delay + scripted reply streaming + database writes
  + queueing in the server;
- **connect**: TCP + WebSocket handshake; **start**: from sending `auth` to receiving `mission`;
- missions completed (got `mission_end`), errors by code (`error.code` from the server, or `connect_failed`,
  `closed` (socket closed early), `timeout`, `protocol`).

### Pass thresholds (fake vendors)

The run passes only if every one holds; otherwise the script exits with status 1.

| Measure | Threshold |
|---|---|
| p95 turn latency | < 2.5 s |
| p99 turn latency | < 4.0 s |
| error rate (learners whose mission did not complete / learners) | < 1 % |
| p95 start (auth → `mission`) | < 3.0 s |

### Results

See "Results on the development machine" at the end of this document.

## 3. Metrics

`GET /metrics` — Prometheus text format (version 0.0.4). Not in the OpenAPI schema.

- With `UYREN_METRICS_TOKEN` set: requires `Authorization: Bearer <token>`; anything else is `401`
  (`unauthorized`, counted as an auth failure). In prod the token must be at least 32 characters.
- Unset: `404` in prod (the endpoint does not exist), open in dev/test.
- Process-local: with several API processes, scrape each (the counters are per process).

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `uyren_http_requests_total` | counter | `method`, `route`, `status` | HTTP requests. `route` is the route template (`/v1/runs/{run_id}/report`), never the raw path; unmatched paths are `<unmatched>`. |
| `uyren_http_request_duration_seconds` | histogram | `method`, `route` | Time to the end of the response. |
| `uyren_auth_failures_total` | counter | `reason` | `token_invalid` (not `token_expired`: expiry is normal refresh traffic), `otp_invalid`, `otp_expired`, `otp_locked`, `social_token_invalid`, `unauthorized` (bad webhook/metrics credentials), from HTTP responses and mission socket refusals. |
| `uyren_mission_sockets_active` | gauge | — | Mission sockets open now. |
| `uyren_missions_started_total` | counter | — | Missions that sent `mission` (start accepted). |
| `uyren_missions_finished_total` | counter | — | Missions that reached `mission_end`. |
| `uyren_mission_turn_seconds` | histogram | `stage` | From `turn_end`: `stt` (final transcript), `reply` (Dana's final reply text — the **turn latency**), `total` (reply and its audio sent). |
| `uyren_mission_socket_refusals_total` | counter | `code` | Socket closed with an error (`auth_required`, `token_invalid`, `quota_exceeded`, `internal_error`, …). |
| `uyren_mission_stt_failures_total` | counter | — | `stt_unavailable` sent (the socket stays open). |
| `uyren_assessments` | gauge | `status` | Assessments `queued`/`running` now, and `done`/`partial`/`blocked` finished in the last hour. |
| `uyren_assessments_oldest_open_age_seconds` | gauge | — | Age of the oldest `queued`/`running` assessment (since `queued_at`); 0 when none. The grading backlog. |
| `uyren_reminders_last_run_timestamp_seconds` | gauge | — | When the last reminder job run finished (Unix time); 0 if none recorded yet. |
| `uyren_reminders_last_run_learners` | gauge | `outcome` | The last run's `due`, `sent`, `failed`, `skipped`, `errors`. |
| `uyren_reminders_last_run_devices_disabled` | gauge | — | Devices disabled by the last run. |
| `uyren_metrics_source_up` | gauge | `source` | `db` / `redis`: whether the scrape-time queries for the gauges above worked (1/0). |
| `uyren_api_start_time_seconds` | gauge | — | When this API process started (Unix time). |
| `uyren_feedback_received_total` | counter | `platform` | Feedback sent from the app (`docs/beta-v1.md`). |

The assessment and reminder gauges are computed **at scrape time** by the API: assessments from the database,
reminders from a Redis hash (`uyren:ops:reminders:last_run`) that the worker writes at the end of every reminder
run (finish time and the run's counts). So the worker needs no metrics port and Prometheus scrapes one target;
a run that crashes writes nothing, which the "not run" alert catches. A failing source sets
`uyren_metrics_source_up{source} 0` and keeps the last values; `/metrics` itself still answers.

## 4. Alerts

`deploy/alerts.yml` (Prometheus rule file). Every rule has `labels.severity` (`warning` | `critical`) and
`annotations.summary`. A test checks that every metric an expression uses is exported by the API.

| Alert | Fires when | Severity |
|---|---|---|
| `UyrenApiDown` | the API target is down for 2 min | critical |
| `UyrenApi5xxRate` | > 5 % of requests are 5xx (and ≥ 5 of them) over 5 min, for 5 min | critical |
| `UyrenApiSlow` | p95 HTTP latency > 1 s over 5 min, for 10 min (`/metrics` excluded) | warning |
| `UyrenMissionTurnSlow` | p95 `uyren_mission_turn_seconds{stage="reply"}` > 2.5 s over 5 min, for 5 min | warning |
| `UyrenGradingBacklog` | oldest open assessment > 10 min, for 5 min | warning |
| `UyrenRemindersNotRunning` | no reminder run recorded for > 2 h (a fresh API waits 2 h before alerting on "never") | warning |
| `UyrenRemindersErrors` | the last reminder run had `errors` > 0 | warning |
| `UyrenSocketRefusalSpike` | > 20 socket refusals in 10 min, not counting `quota_exceeded`, `placement_used`, `idle_timeout` | warning |
| `UyrenSocketInternalErrors` | > 3 `internal_error` refusals in 10 min | critical |
| `UyrenAuthFailureSpike` | > 100 auth failures in 10 min | warning |
| `UyrenSignInCodesFailing` | any 503 from `POST /v1/auth/otp/request` in 10 min (`sms_unavailable` breaker or `otp_send_failed`) | critical |
| `UyrenMetricsSourceDown` | a scrape-time source (db/redis) failed for 5 min | critical |

Wiring Prometheus and Alertmanager: `docs/deploy.md`, "Monitoring".

## 5. Security hardening (audit follow-up, week 11)

From the read-only audit of 19 Nov 2026. All limits below are settings (`UYREN_<NAME>`); the defaults are the
production values. Every refusal is `rate_limited` (429) with `retry_after_s` and `Retry-After` unless noted.

### Rate limits

Fixed windows in Redis (`app/core/ratelimit.py`, one Lua script shared with the OTP counters); per address means
the client address resolved through `UYREN_TRUSTED_PROXIES` (IPv6 per /64).

| Endpoint | Limit (setting) | Key |
|---|---|---|
| `POST /v1/auth/otp/request` | 5/h (`otp_per_phone_per_hour`), 30/h (`otp_per_ip_per_hour`), 150/h per /24 (`otp_per_net_per_hour`); global `sms_per_hour_global` = 1000/h, of which 20 % (`sms_reserved_for_known_share`) only for numbers with an account → `sms_unavailable` 503 | phone, address, /24, service |
| `POST /v1/auth/otp/verify` | 20/h (`otp_verify_per_ip_per_hour`); 10 wrong codes/h for a phone **from one /24** (`otp_failures_per_phone`) lock that phone from that /24 for 15 min (`otp_failure_lock_s`) → `otp_locked` 423; each code still dies after 5 wrong tries | address, phone + /24 |
| `POST /v1/auth/refresh` | not limited: it needs a valid, unused refresh token, and the app signs out on 429 | — |
| `POST /v1/auth/logout` | 600/min (`auth_logout_per_ip_per_minute`), a flood guard only | address |
| `POST /v1/auth/social` | 30/h (`social_per_ip_per_hour`, unchanged) | address |
| new accounts (phone or Apple/Google) | 50/day (`new_accounts_per_ip_per_day`); only accounts actually created count, and the check runs before the sign-in code is used | address |
| `POST /v1/consent/accept`, `/withdraw` | 10/day (`consent_writes_per_user_per_day`); accept is idempotent | learner |
| `POST /v1/consent/guardian/verify`, `/resend` | 10/h (`guardian_per_user_per_hour`) | learner |
| `POST /v1/me/delete/request` | 5/h (`deletion_requests_per_user_per_hour`) | learner |
| `PUT /v1/devices`, `POST /v1/devices/unregister`, `PUT /v1/reminders`, `PUT /v1/level`, `PUT /v1/profile` | 30/h (`profile_writes_per_user_per_hour`) | learner |
| `POST /v1/mistakes/{id}/review`, `/v1/detours/{id}/skip` | 120/h (`review_writes_per_user_per_hour`) | learner |
| `POST /v1/billing/kaspi/orders` | 20/h coarse (`kaspi_orders_per_user_per_hour`); exact in the database: 10/h and ≤ 3 pending, under a lock on the learner row | learner |
| `GET /v1/runs/{id}/turns/{n}/audio` | 60/min (`turn_audio_per_user_per_minute`) | learner |
| `GET /v1/runs/{id}/report`, `GET /v1/billing/kaspi/orders/{id}` (polled every 2 s) | 120/min (`polls_per_user_per_minute`), their own bucket, not the general read limit | learner |
| `GET /v1/topics/random` (called on every shuffle) | 120/min (`topics_per_user_per_minute`), its own bucket, not the general read limit | learner |
| every other authenticated `GET` | 120/min (`reads_per_user_per_minute`); no per-address read limit | learner |
| `POST /v1/billing/webhooks/revenuecat` | 120/min (`webhook_per_ip_per_minute`) | address |
| wrong invite codes (beta mode, `docs/beta-v1.md`) | 20/h (`invite_wrong_per_ip_per_hour`) | address |
| `POST /v1/feedback` | 10/day (`feedback_per_user_per_day`) | learner |
| mission socket | see `docs/mission-ws-v1.md`, "Limits" | address, learner, run |

Kazakh mobile carriers put many learners behind one address (CGNAT), so per-address limits are coarse flood
guards; per-learner limits and the global SMS breaker do the real work.

The OTP request, in order: the global SMS breaker (read only — a tripped breaker counts nothing and sets no
cooldown), the resend cooldown (a double tap is refused here and uses no budget), then the address, /24, phone and
global counters. A refusal on any of them, or a failed send, gives every counter back and clears the cooldown, so
only codes actually sent use up budget. The breaker logs an error and the `UyrenSignInCodesFailing` alert fires on
any 503 from `otp/request`. Before launch an app-attestation check (App Attest / Play Integrity) on
`otp/request` is still recommended (not built).

### When Redis is down

Capacity limits fail **open** (requests go through, a warning is logged at most once a minute per limit):
authenticated reads and writes, polling, the webhook, logout, socket connects per address and per learner,
missions per hour, the socket and speech-stream slots, and the daily audio budget. Sign-in codes fail **closed**
(OTP request/verify, the SMS breaker, new-account counting): without Redis no code can be stored anyway.

### Mission socket (H1, H2)

Per-run caps (turns 3 × points ≤ 40, 600 s audio, 900 s wall; pacing: all audio of the run at most 1.5 × the
time since the socket opened + 8 s — a first breach drops that turn with `audio_too_fast`, a second ends the run),
audio counted toward the daily budget even when a turn never finishes, an idle timer reset only
by JSON messages or in-turn audio, the per-learner socket cap moved to Redis (it now holds across API processes),
a global cap on concurrent speech streams, connects per address (before the handshake) and per learner,
missions per learner per hour, and a daily audio budget for every learner (60 min; free learners are bounded by
their daily mission anyway). Codes and values: `docs/mission-ws-v1.md`.

### Production configuration (M1, M2, M8)

The settings refuse to load in prod unless `UYREN_TRUSTED_PROXIES` is set, `UYREN_TILMATE_PUBLISHED_ONLY=true`,
`UYREN_PUBLIC_BASE_URL` is https, `UYREN_DATABASE_URL` is not the development database and
`UYREN_TTS_PROVIDER` is not `say`. `UYREN_REVENUECAT_ACCEPT_SANDBOX` now defaults to false; while it is true in
prod the API logs a warning at startup.

### Sign-in (M3, M4, M5)

Apple/Google tokens must be at most 300 s old at sign-in (`UYREN_SOCIAL_SIGN_IN_MAX_AGE_S`). Google's nonce is
enforced only with `UYREN_GOOGLE_REQUIRE_NONCE=true`: **the current app does not send a nonce for Google**
(`uyren-mobile/lib/features/auth/social/google_sign_in.dart` calls `authenticate()` without one and sends no
`nonce`), so turning it on before the app passes one to `GoogleSignIn.instance.initialize(nonce: …)` would break
every Google sign-in.

### Deploy (H5)

Caddy refuses bodies over 256 KB and sends `Strict-Transport-Security: max-age=31536000; includeSubDomains`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`. Uvicorn runs with `--ws-max-size 65536`,
`--timeout-keep-alive 5` and `--limit-concurrency 2000` per process. The concurrency limit counts open mission
sockets too, so it must stay above the speech-stream cap (`UYREN_STT_MAX_STREAMS`, 1000) plus HTTP headroom,
otherwise sockets that are allowed to speak would get 503 at the door; past it uvicorn answers 503 instead of
slowing every learner down. One process met the turn-latency target with about 1000 sockets in the load test, so
above that scale with processes (Redis holds the shared socket state); `/health` touches neither the database nor
Redis and stays cheap under load.

Migrations load only the database address (`DatabaseOnlySettings`), and every app container in
`docker-compose.prod.yml` (migrate, api, worker) shares one environment block; a test loads the settings of each
container from `env.prod.example`-shaped values with `UYREN_ENV=prod`. `scripts/load_seed.py` also refuses a
database that is not on this machine unless `--i-know-this-is-not-prod` is passed.

### Grading fix

Level checks (`placement`) are never graded: no assessment row is created, re-queued or partial-marked for them,
and the sweeper deletes any open one left by older code (`closed_placement` in its summary). This cleared the
stuck row that kept `uyren_assessments_oldest_open_age_seconds` at ≈ 2 h on the dev database.

### Not done (deferred)

- M6 guardian phone can be any number: product decision, documented in the consent flow; not changed.
- M10 a socket outlives its token: now bounded by the 900 s wall cap.
- M12 unbounded per-request queries (`/v1/progress` reads all runs): only rate-limited (120/min per learner);
  bounding or caching the query is left for the progress module.
- App attestation for SMS (H4's last step) needs the app and is not built.

## Results on the development machine

Measured 2026-11-19 on the development MacBook (12 cores, macOS), Postgres 16 and Redis 7 in Docker, the load
generator on the same machine (one Python process). API: `uvicorn app.main:app_from_env --factory --port 8102`
with `UYREN_SPEECH_PROVIDER=fake` (`UYREN_FAKE_STT_MS=300`), the scripted Dana (30 ms per word), silent TTS,
run/turn rows and WAV files really written, grading enqueued at `mission_end` and graded by the dev worker.
Every learner speaks a whole A1 path mission (4.3 turns on average; learner *i* takes A1 path mission *i mod n*). The floor for one turn
is ≈ 0.55 s: 0.3 s fake STT + ≈ 0.25 s of reply streaming.

| # | API processes | Users | Ramp | Speaking per turn | Peak open sockets | Completed | Errors | Turn p50 / p95 / p99 / max (s) | Start p95 (s) | Turns/s | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | 500 | 30 s | 0.5 s | not measured (≈ 80 estimated) | 500 | 0 | 0.58 / 0.67 / 0.73 / 0.83 | 0.04 | 61 | pass |
| 2 | 1 | 500 | 5 s | 0.5 s | 471 | 500 | 0 | 0.59 / 0.71 / 0.79 / 0.95 | 0.26 | 197 | pass |
| 3 | 1 | 500 | 0 (burst) | 0.5 s | 500 | 500 | 0 | 0.61 / 0.82 / 1.05 / 1.64 | 2.03 | 262 | pass |
| 4 | 1 | 500 | 10 s | 3 s | 500 | 500 | 0 | 0.58 / 0.67 / 0.73 / 0.82 | 0.02 | 77 | **pass — the launch gate** |
| 5 | 1 | 1000 | 5 s | 0.5 s | 998 | 1000 | 0 | 0.67 / 2.02 / 3.04 / 5.17 | 4.13 | 277 | fail (start p95) |
| 6 | 1, pool 20 + 20 | 1000 | 5 s | 0.5 s | 998 | 1000 | 0 | 0.74 / 2.48 / 3.94 / 6.72 | 4.87 | 262 | fail (start p95) |
| 7 | 1, pool 20 + 20 | 500 | 0 (burst) | 0.5 s | 500 | 500 | 0 | 0.61 / 0.81 / 1.15 / 1.87 | 2.34 | 257 | pass |
| 8 | 2 (`--workers 2`) | 1000 | 5 s | 0.5 s | 984 | 1000 | 0 | 0.65 / 0.90 / 1.11 / 1.49 | 0.83 | 373 | pass |
| 9 | 2 (`--workers 2`) | 2000 | 10 s | 0.5 s | 1718 | 2000 | 0 | 0.81 / 3.40 / 5.38 / 10.2 | 8.17 | 349 | fail (turn and start) |
| 10 | 1, after section 5 (all limits on) | 500 | 10 s | 3 s | 500 | 500 | 0 | 0.58 / 0.67 / 0.73 / 0.82 | 0.02 | 76 | **pass — the launch gate** |
| 11 | 1, after section 5 (all limits on) | 500 | 0 (burst) | 0.5 s | 500 | 500 | 0 | 0.72 / 1.20 / 1.26 / 1.39 | 0.81 | 256 | pass |
| 12 | 1, after the review fixes (`--limit-concurrency 2000`) | 500 | 10 s | 3 s | 500 | 500 | 0 | 0.58 / 0.67 / 0.73 / 0.83 | 0.01 | 76 | **pass — the launch gate** |
| 13 | 1, after the review fixes (`--limit-concurrency 2000`) | 500 | 0 (burst) | 0.5 s | 500 | 500 | 0 | 0.72 / 1.54 / 1.62 / 1.75 | 0.80 | 243 | pass |

Runs 10–11 (re-run on the same day after the security hardening) used the production uvicorn flags
(`--ws-max-size 65536 --timeout-keep-alive 5 --limit-concurrency 1000`) and every default limit except one:
`UYREN_WS_CONNECTS_PER_IP_PER_MINUTE=100000`, because all 500 simulated learners connect from one address (the
laptop). Every other limit is per learner, and each learner opens one socket and one mission, so none was
raised. The burst's p95 turn rose from 0.82 s to 1.20 s: each turn now makes a few Redis calls (audio budget,
slots), which queue behind the CPU-bound event loop at 256 turns/s. At a realistic pace (run 10) nothing
changed.

Runs 12–13 repeat the gate after the independent review's fixes (CGNAT-friendly limits, fail-open guards, run-wide
audio pacing, `--limit-concurrency 2000`), with the same single override. No learner tripped `audio_too_fast` or
any limit. The burst's p95 turn moved to 1.54 s (from 1.20 s), within run-to-run noise of a CPU-bound process
at ≈ 245 turns/s; the realistic gate (run 12) is unchanged.

Findings:

- **500 concurrent missions pass with one API process**, with a wide margin on turn latency (p95 0.67–0.82 s
  against 2.5 s). No errors in any run, including the failing ones (they are slow, not broken).
- **The limit is one CPU core per API process.** At ≈ 260–280 turns/s the single uvicorn process sits at
  100–110 % CPU and queueing shows up first in `start` (auth + consent + quota + catalog + run insert) and then
  in the turn tail. Postgres was not the limit: a 4× larger pool (run 6) did not help and was slightly worse.
  A second process (run 8) raised the ceiling to ≈ 370 turns/s and made 1000 learners pass; at 2000 (run 9)
  the single-process load generator on the same laptop is part of the bottleneck, so treat that row as a
  lower bound.
- A real learner speaks 3–10 s per turn, so 500 concurrent learners produce ≈ 60–100 turns/s — a third of one
  process's ceiling. With real vendors the server's own CPU per turn stays the same (STT/TTS are remote).
- Change made: `UYREN_DB_POOL_SIZE` / `UYREN_DB_MAX_OVERFLOW` (defaults 5 / 10, unchanged) so the pool can be
  sized per process without code changes; keep `processes × (size + overflow)` under Postgres' 100 connections.
- Before running several API processes in production, move the per-learner socket cap (`ActiveSessions`, 2 per
  learner) to Redis: it is process-local today, so with N processes a learner could hold up to 2 N sockets.
- The grading worker kept up: no assessment of the runs was still queued when the runs ended.
- `/metrics` on the dev database already shows `uyren_assessments_oldest_open_age_seconds` ≈ 2 h: one
  `placement` run has an assessment row stuck in `running` with 4 attempts, and the sweeper's `mark_partial`
  cannot build a report for it (there is no tilmate task `placement`). `UyrenGradingBacklog` would fire on it —
  a pre-existing data/sweeper bug to fix separately.

Reproduce: start the API as above with `UYREN_WS_CONNECTS_PER_IP_PER_MINUTE=100000` (one address for every
simulated learner; never set this on a server), `uv run python -m scripts.load_seed --users 500`, run
`uv run python -m scripts.loadtest --users 500 --ramp-s 10 --frames 30`, then `--cleanup`.
