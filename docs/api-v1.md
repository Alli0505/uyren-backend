# Uyren API v1 — week 1 contract

Base URL (dev): `http://localhost:8100`. All bodies are JSON. Every response uses one envelope:

```json
{ "success": true,  "data": { ... }, "error": null }
{ "success": false, "data": null,    "error": { "code": "otp_invalid", "message": "...", "retry_after_s": 42 } }
```

`retry_after_s` appears on `rate_limited`, `otp_cooldown`, `otp_locked` (phone lock), `sms_unavailable`,
`too_many_orders` and `too_many_pending_orders`, with the same value in the `Retry-After` header. Authenticated calls
send `Authorization: Bearer <access_token>`.

Any endpoint may answer `rate_limited` (429): limits per address and per learner are listed in
`docs/hardening-v1.md` ("Rate limits"). The app should wait `retry_after_s` and not retry in a loop; a 429 is never
a reason to sign the learner out.

## Auth (identity module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| POST | `/v1/auth/otp/request` | `{ "phone": "+77011234567" }` | `{ "expires_in_s": 300, "resend_after_s": 60 }` (HTTP 202) |
| POST | `/v1/auth/otp/verify` | `{ "phone": "...", "code": "123456", "invite_code": "..." (beta) }` | `TokenPair` |
| POST | `/v1/auth/refresh` | `{ "refresh_token": "..." }` | `TokenPair` (old refresh token is now spent) |
| POST | `/v1/auth/logout` | `{ "refresh_token": "..." }` | `null` |
| GET | `/v1/me` | — | `Me` |

```json
TokenPair = {
  "access_token": "jwt", "refresh_token": "opaque", "token_type": "bearer",
  "expires_in_s": 900, "user": { "id": "uuid", "phone": "+77011234567", "is_new": true }
}
Me = {
  "id": "uuid", "phone": "+77011234567",
  "consent": { "status": "none" | "pending_guardian" | "granted" | "withdrawn", "version": "2026-11-v1-draft" | null },
  "profile": Profile
}
```

Phones are normalised to E.164; only Kazakhstan numbers (+7 7xx) are accepted at launch.
In `dev` the OTP code is printed to the API log (no fixed backdoor code).

- `otp/request`: at most 5 codes per phone, 30 per address and 150 per /24 per hour (a second tap inside the
  60 s cooldown is `otp_cooldown` and uses nothing). When the service has sent its hourly SMS budget the answer
  is `sms_unavailable` (503) until the hour ends; the last 20 % of the budget is kept for numbers that already
  have an account.
- `otp/verify`: 20 tries per address per hour. 10 wrong codes for one phone from one network (/24) within an hour
  lock that phone's sign-in from that network for 15 minutes (`otp_locked`, 423, with `retry_after_s`), even with
  the right code; other networks are not affected.
- At most 50 new accounts per address per day (phone and Apple/Google together; only accounts actually created
  count): `rate_limited`, checked before the code is used, so the same code works after the limit resets.
  Existing learners can always sign in.
- `/auth/refresh` is not rate-limited.
- Closed beta (`docs/beta-v1.md`): while `UYREN_BETA_MODE=true`, `otp/verify` and `/auth/social` take an optional
  `"invite_code"`, needed only to create a new account. The sign-in code is checked first (without using it up):
  a wrong code answers `otp_*` as usual. With a right code and no invite → `invite_required` (403); an unknown,
  revoked, expired or used-up one → `invite_invalid` (403); the code stays valid, so the app asks for the invite
  and repeats the same request with it. 20 wrong invite codes per network per hour → `rate_limited`; Redis
  unavailable during the invite check → `signup_unavailable` (503).

## Consent (consent module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/consent/current?lang=kk` | — | `{ "version", "lang", "title", "body_md", "processors": [ { "name", "purpose", "country" } ] }` |
| POST | `/v1/consent/accept` | `{ "version": "...", "birth_year": 2008, "guardian_phone": "+7..." }` | `{ "status": "granted" }` or `{ "status": "pending_guardian", "expires_in_s": 300, "resend_after_s": 60 }` |
| POST | `/v1/consent/guardian/verify` | `{ "code": "123456" }` | `{ "status": "granted" }` |
| POST | `/v1/consent/guardian/resend` | — | `{ "expires_in_s": 300, "resend_after_s": 60 }` |
| POST | `/v1/consent/withdraw` | — | `{ "status": "withdrawn" }` |

- `lang` is `kk` or `ru`.
- Only `birth_year` is collected, so anyone whose `current_year - birth_year` is 18 or less is treated as
  possibly under 18 (conservative), and anyone with a difference of 13 or less is refused with `age_not_allowed`.
- Accepting the same version again while consent is already `granted` changes nothing and answers
  `{ "status": "granted" }` (no new history row). `accept` and `withdraw`: 10 per learner per day.
- The birth year is fixed once given (`birth_year_locked`); accepting again while a parent's code is pending
  returns `guardian_pending`. Withdrawing adds a history row; accepting again later is allowed.
- If the parent's SMS cannot be sent, `accept` returns `otp_send_failed` but the consent stays
  `pending_guardian`; call `guardian/resend`.
- A learner who may be under 18 must send `guardian_phone`; their own number returns `guardian_same_phone`; the guardian gets an OTP and the
  status stays `pending_guardian` until `guardian/verify` succeeds. Recording is allowed only when `granted`.
- Accepting an old `version` returns `consent_version_mismatch`.

`guardian/verify` and `guardian/resend` return the same OTP errors as sign-in (`otp_invalid`, `otp_expired`,
`otp_locked`, `otp_cooldown`, `rate_limited`, `otp_send_failed`).

## Path (curriculum module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/path?level=A1` | — | `Path` |

```json
Path = {
  "level": "A1", "version": "A1-C1 draft 1" | null,
  "units": [{ "id", "position", "theme", "title_kk", "title_ru", "can_do_kk", "can_do_ru", "done": 2, "total": 9,
              "passed": true | false,
              "missions": [{ "id": "<uuid>", "task_id": "S-A1-AB-01", "kind": "task" | "checkpoint",
                             "state": "done" | "now" | "locked", "title_en", "type_name_kk", "type_name_ru" }] }],
  "next": <the mission whose state is "now"> | null
}
```

- `level` is `A1`…`C1`; anything else is `validation_error`.
- Every mission of the unit is listed (`missions.length == total`). Retired tasks are left out.
- With no published curriculum: `{"level", "version": null, "units": [], "next": null}`.
- Missions open strictly in order: only `now` (and `done`, to repeat) can be started from the path.
- `next` is null when nothing can be started next (everything is done, or the rest is locked).
- Start a mission by sending its `id` as `start.mission` on the mission socket (`docs/mission-ws-v1.md`).
- Rules (unlocking, progress across versions): `docs/curriculum-v1.md`. Real example: `docs/examples-path-a1.json`.
- Header `X-Uyren-Kinds: writing` (a comma-separated list): the app can open writing missions. Without it they are
  left out of the path entirely, so an older build never meets them. A writing mission carries
  `"kind": "writing"`, `"task_id": null`, `writing_task_id`, `title_en`, `type_name_kk/ru` («Жазу»/«Письмо»),
  `text_type_kk/ru`, `words_min`, `words_max` and `best_total` (null until graded); see `docs/writing-v1.md`.

## Reports and mistakes (assessment module)

| Method | Path | Success `data` |
|---|---|---|
| GET | `/v1/runs/{run_id}/report` | `{ "status": "queued" \| "running" \| "done" \| "partial" \| "blocked", "report": Report \| null }` |
| GET | `/v1/mistakes` | `{ "items": [{ "id", "run_id", "turn", "original", "better", "why_kk", "why_ru", "next_review_at" }] }` |

- `run_id` comes from the mission socket's `mission_end`. Grading runs in the background after the mission;
  poll the report every 2 s for up to 60 s. Another learner's run is `not_found`.
- `Report` is described in `docs/assessment-v1.md`. `partial` has the transcript and language share but no
  scores; `blocked` (swearing) has no turns and no scores, only a neutral message for the app to show.
- The mistake bank lists the newest 100 items.

## History and progress (progress module)

| Method | Path | Success `data` |
|---|---|---|
| GET | `/v1/runs?limit=20&before=<run id>` | `{ "items": [{ "id", "task_id", "title", "level", "finished_at", "report_status", "total", "band" }], "next" }` |
| GET | `/v1/runs/{run_id}/turns/{index}/audio` | the learner's own recording, `audio/wav` (not the envelope) |
| GET | `/v1/progress?level=A1` | streak, week, totals, trend, areas, level — see `docs/progress-v1.md` |

Open a past report with `GET /v1/runs/{id}/report`. All three answer `not_found` for another learner's runs.

## Apple / Google sign-in and account deletion

| Method | Path | Body | Success `data` |
|---|---|---|---|
| POST | `/v1/auth/social` | `{ provider: apple or google, id_token, nonce?, invite_code? }` | `TokenPair` (`user.phone` is null) |
| POST | `/v1/me/delete/request` | none | `{ method: code, expires_in_s, resend_after_s }` or `{ method: provider, provider }` |
| POST | `/v1/me/delete/confirm` | `{ code }` or `{ provider, id_token, nonce? }` | `{ status: deleted }` |

- Apple needs `nonce`: the app makes a random nonce, gives Apple its sha256, and sends the raw nonce here.
- A provider with no configured app id answers `provider_disabled` (404); a bad token `social_token_invalid` (401).
- Local testing: with `UYREN_DEV_SOCIAL_SIGN_IN=true` (refused in prod) an `id_token` of `dev:<account>`
  (8–64 of `A-Z a-z 0-9 _ -`) signs in as that made-up account with no provider involved; the same account
  is the same learner each time. Dev builds of the app use it to sign in automatically.
- The ID token must be issued at most 5 minutes before sign-in (`UYREN_SOCIAL_SIGN_IN_MAX_AGE_S`), so a token
  copied from an old session cannot be replayed. Apple must send `nonce`; Google must too once
  `UYREN_GOOGLE_REQUIRE_NONCE=true` (off until the app passes a nonce to Google sign-in).
- Deleting with Apple/Google needs a token issued in the last 5 minutes (sign in again right before confirming);
  an older one is `social_token_invalid`. An Apple/Google account that sends `{ code }` gets `reauth_required` (409).
- Apple/Google token checks are limited per client address (`rate_limited`, 429, with `retry_after_s`).
- Deletion closes the account at once (every token stops working). A background job then erases all runs,
  recordings, reports, mistakes and consents (retried by the sweeper); the phone is blanked and may sign up anew.

## Billing (billing module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/billing/status` | none | `{ plan, plus, quota, offers, checkout }` |
| POST | `/v1/billing/kaspi/orders` | `{ product: plus_month or plus_year }` | `Order` + `checkout_url` (201) |
| GET | `/v1/billing/kaspi/orders/{order_id}` | none | `Order` `{ order_id, product, amount_kzt, status, created_at, paid_at }` |
| POST | `/v1/billing/webhooks/revenuecat` | RevenueCat event (server to server) | `{ received: true }` |

Free learners get one spoken mission per Kazakhstan day; the mission socket refuses more with `quota_exceeded`.
Full rules, product prices and the webhook mapping: `docs/billing-v1.md`.

## Profile and free talk topics (profile and topics modules)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/profile` | — | `Profile` |
| PUT | `/v1/profile` | `{ "display_name", "avatar": "a1"…"a8", "bio"?, "goals": [1–3 of work, study, travel, exam, move, people, culture, self] }` | `Profile` |
| GET | `/v1/topics/random?count=5&theme=…&exclude=S-A1-PL-01,S-A1-PL-02` | — | `{ "level": "A2", "topics": [Topic] }` |
| GET | `/v1/topics/themes` | — | `{ "level": "A2", "themes": [{ "theme", "title_kk", "title_ru", "count" }] }` |

```json
Profile = { "display_name": "Aliya" | null, "avatar": "a3" | null, "bio": "", "goals": ["travel"], "onboarded": true }
Topic = { "id": "S-A2-PL-07", "level", "theme", "theme_kk", "theme_ru", "title_en", "situation_en", "type",
          "type_name_kk", "type_name_ru", "points": 3, "speak_max_s": 60 | null }
```

- A learner who never saved a profile gets nulls, `""`, `[]` and `"onboarded": false`; the first `PUT` sets
  `onboarded` for good. `PUT` replaces the whole profile; a bad field is `validation_error`.
- Topics are for the learner's level (`A1` when none is set). `count` is 1–10; `exclude` takes at most 50 task
  ids. Start one by sending its `id` as `start.mission` on the mission socket.
- Rules and decisions: `docs/onboarding-topics-v1.md`.

## Error codes

`validation_error` (422) · `invalid_phone` (422) · `rate_limited` (429) · `otp_cooldown` (429) ·
`otp_invalid` (400) · `otp_expired` (400) · `otp_locked` (423) · `token_invalid` (401) · `token_expired` (401) ·
`otp_send_failed` (503) · `content_empty` (409) · `not_draft` (409) ·
`consent_version_mismatch` (409) · `age_not_allowed` (422) · `birth_year_locked` (409) · `guardian_required` (422) · `guardian_same_phone` (422) ·
`guardian_pending` (409) · `guardian_not_pending` (409) · `social_token_invalid` (401) · `provider_disabled` (404) ·
`reauth_required` (409) · `checkout_unavailable` (503) · `too_many_orders` (429) · `too_many_pending_orders` (429) ·
`sms_unavailable` (503) · `invite_required` (403) · `invite_invalid` (403) · `signup_unavailable` (503) ·
`unauthorized` (401, webhook) · `bad_request` (400, webhook) · `not_found` (404) · `http_error` (other 4xx) · `internal_error` (500)

## Recorded answers

Missions are one recorded answer since 30 Nov 2026: `GET /v1/missions/{ref}`, `PUT /v1/answers/{answer_id}?mission={ref}`.
See `docs/answers-v1.md`. Get ready before a mission (`get_ready` in the mission, `POST /v1/missions/{ref}/get-ready`):
`docs/get-ready-v1.md`.

## Listening and reading

`docs/listening-reading-v1.md`. `GET /v1/comprehension/{listening|reading}/{item_id}` (the clip or text with its
questions, right answers and Russian explanations; `404 item_not_found` for unknown or retired items) and
`POST /v1/comprehension/{source}/{item_id}/results` (`{"answers": [{"q_no", "answer"}], "mission_id"?}` →
`{"correct", "total"}`; every question answered or `422 answers_incomplete`; shares the practice write limit; never
counts a mission).

## Writing

`docs/writing-v1.md`.

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/writing/{task_id}` | — | `{task, model \| null, attempts, last_text}` |
| POST | `/v1/writing/{task_id}/attempts` | `{attempt_id, text, lang, pasted_chars?, mission_id?}` | `{attempt_id, status, word_count?}` |
| GET | `/v1/writing/attempts/{attempt_id}` | — | `{attempt_id, task_id, status, report \| null}` |

- `task`: tilmate's card fields (`prompt_en`, `points_en`, `reader`, `register`, `conventions_en`, `words_min`,
  `words_max`, `summary_kk/ru`, `phrases`, `type_kk/ru`); `model` (`text_en`, `notes_kk/ru`) only after the learner's
  first graded text on the task; `attempts` newest first (≤ 20).
- POST: `attempt_id` is made by the phone (a resend returns the stored attempt and never counts twice); `text` ≤
  4 000 characters and ≤ 3 × `words_max` words (`422 text_too_long`); `lang` `kk` | `ru` is the report language.
  `200` with `too_short` | `not_english` | `copied` | `unsafe` when the checks before grading stop it (never
  counted); else `202 queued`, counted as the day's mission (`402 quota_exceeded`) or one of Plus's 10 daily texts
  (`429 writing_limit`). `409 attempt_conflict` for an id used on another task or by another learner.
- Report: tilmate's format (guide §4.4) plus `grader`, `provisional`, and `history` (earlier graded totals on the
  task, oldest first). Statuses: `queued`, `grading`, `graded`, `off_topic`, `unsafe`, `failed` (the grader gave up;
  the day's mission is given back).

## Library

Our copy of tilmate grammar, vocabulary, listening and reading: `docs/library-v1.md`.

## Practice (grammar, words, warm-up)

See `docs/practice-v1.md`: exercise sets by grammar topic, results, the topic list, word reviews, and the
`words`/`grammar` parts of `GET /v1/warmup` and `skills` in `GET /v1/progress`.
