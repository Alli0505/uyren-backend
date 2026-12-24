# Uyren API v1 — week 1 contract

Base URL (dev): `http://localhost:8100`. All bodies are JSON. Every response uses one envelope:

```json
{ "success": true,  "data": { ... }, "error": null }
{ "success": false, "data": null,    "error": { "code": "rate_limited", "message": "...", "retry_after_s": 42 } }
```

`retry_after_s` appears on `rate_limited`,
`too_many_orders` and `too_many_pending_orders`, with the same value in the `Retry-After` header. Authenticated calls
send `Authorization: Bearer <access_token>`.

Any endpoint may answer `rate_limited` (429): limits per address and per learner are listed in
`docs/hardening-v1.md` ("Rate limits"). The app should wait `retry_after_s` and not retry in a loop; a 429 is never
a reason to sign the learner out.

## Auth (identity module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| POST | `/v1/auth/social` | `{ provider: apple or google, id_token, nonce?, invite_code? (beta) }` | `TokenPair` (details: "Apple / Google sign-in" below) |
| POST | `/v1/auth/refresh` | `{ "refresh_token": "..." }` | `TokenPair` (old refresh token is now spent) |
| POST | `/v1/auth/logout` | `{ "refresh_token": "..." }` | `null` |
| GET | `/v1/me` | — | `Me` |

```json
TokenPair = {
  "access_token": "jwt", "refresh_token": "opaque", "token_type": "bearer",
  "expires_in_s": 900, "user": { "id": "uuid", "is_new": true }
}
Me = {
  "id": "uuid",
  "consent": { "status": "none" | "granted" | "withdrawn", "version": "2026-12-v5-draft" | null },
  "profile": Profile
}
```

Sign-in is Apple or Google only. There is no phone or SMS sign-in: `POST /v1/auth/otp/request` and
`/v1/auth/otp/verify` are gone (404), and `phone` is no longer part of
`TokenPair.user` or `Me` (December 2026; the column is dropped).

- At most 30 Apple/Google token checks per address per hour and 50 new accounts per address per day (only
  accounts actually created count): `rate_limited`. Existing learners can always sign in.
- `/auth/refresh` is not rate-limited.
- Closed beta (`docs/beta-v1.md`): while `UYREN_BETA_MODE=true`, `/auth/social` takes an optional
  `"invite_code"`, needed only to create a new account. No invite → `invite_required` (403); an unknown,
  revoked, expired or used-up one → `invite_invalid` (403); the app asks for the invite and repeats the request
  with it (and a fresh ID token if the first is older than 5 minutes). 20 wrong invite codes per network per
  hour → `rate_limited`; Redis unavailable during the invite check → `signup_unavailable` (503).

## Consent (consent module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/consent/current?lang=en` | — | `{ "version", "lang", "title", "body_md", "processors": [ { "name", "purpose", "country" } ] }` |
| POST | `/v1/consent/accept` | `{ "version": "...", "birth_year": 2008, "guardian_confirmed": true }` | `{ "status": "granted" }` |
| POST | `/v1/consent/withdraw` | — | `{ "status": "withdrawn" }` |

- `lang` is `en`, `kk` or `ru`; without it the text is English. The `version` is the same in every language.
- Only `birth_year` is collected, so anyone whose `current_year - birth_year` is 18 or less is treated as
  possibly under 18 (conservative), and anyone with a difference of 13 or less is refused with `age_not_allowed`.
- Accepting the same version again while consent is already `granted` changes nothing and answers
  `{ "status": "granted" }` (no new history row). `accept` and `withdraw`: 10 per learner per day.
- The birth year is fixed once given (`birth_year_locked`). Withdrawing adds a history row; accepting again
  later is allowed.
- `guardian_confirmed` (boolean, default `false`): a parent or guardian ticked the box on the learner's own
  device. A learner who may be under 18 must send `true`; without it the answer is `guardian_required` (422)
  and nothing is stored. With it consent is `granted` at once and the server records when the guardian
  confirmed. For an adult the field is ignored. A non-boolean value is `validation_error`.
- There is no SMS code to the parent and no waiting state: `guardian/verify`, `guardian/resend`, the
  `guardian_phone` field (ignored if sent) and the `pending_guardian` status are gone. A consent left
  `pending_guardian` by an older build reads as `none`; the learner accepts again.
- Recording is allowed only when `granted`.
- Accepting an old `version` returns `consent_version_mismatch`.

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
                             "state": "done" | "now" | "locked", "title_en", "type_name_kk", "type_name_ru",
                             "last_run_id": "<uuid>" | null }] }],
  "next": <the mission whose state is "now"> | null,
  "detour": Detour | null,
  "learner_level": { "level": "A2" | null, "source": "placement" | "chosen" | "path_completed" | null,
                     "updated_at": "…" | null }
}
```

- `level` is `A1`…`C1`; anything else is `validation_error`.
- Every mission of the unit is listed (`missions.length == total`). Retired tasks are left out.
- With no published curriculum: `{"level", "version": null, "units": [], "next": null, "detour": null,
  "learner_level"}`.
- A done mission points at the learner's latest finished result, so the app opens the result and offers «retry»
  (all null until there is one; `docs/curriculum-v1.md`): speaking `last_run_id` (→ `GET /v1/runs/{id}/report`),
  writing `last_attempt_id` (→ `GET /v1/writing/attempts/{id}`), listening/reading `last_result`
  `{run_id, correct, total, answers: {"<q_no>": "<answer>"} | null, finished_at, item_changed}`.
- `learner_level` is the learner's stored level, whatever `level` was asked for. It moves up by itself when every
  mission of the level is done (`source: "path_completed"`, `docs/placement-v1.md`).
- Missions open strictly in order: only `now` (and `done`, to repeat) can be started from the path.
- `next` is null when nothing can be started next (everything is done, or the rest is locked).
- Start a mission by sending its `id` as `start.mission` on the mission socket (`docs/mission-ws-v1.md`).
- Rules (unlocking, progress across versions): `docs/curriculum-v1.md`. Real example: `docs/examples-path-a1.json`.
- Header `X-Uyren-Kinds: writing` (a comma-separated list): the app can open writing missions. Without it they are
  left out of the path entirely, so an older build never meets them. A writing mission carries
  `"kind": "writing"`, `"task_id": null`, `writing_task_id`, `title_en`, `type_name_kk/ru` («Жазу»/«Письмо»),
  `text_type_kk/ru`, `words_min`, `words_max`, `best_total` (null until graded), `max_total` (6.0, what
  `best_total` is out of) and `last_attempt_id`; see `docs/writing-v1.md`.

## Reports and mistakes (assessment module)

| Method | Path | Success `data` |
|---|---|---|
| GET | `/v1/runs/{run_id}/report` | `{ "status": "queued" \| "running" \| "done" \| "partial" \| "blocked", "report": Report \| null }` |
| GET | `/v1/mistakes` | `{ "items": [{ "id", "run_id", "turn", "original", "better", "why_kk", "why_ru", "next_review_at" }] }` |

- `run_id` comes from the mission socket's `mission_end`. Grading runs in the background after the mission;
  poll the report every 2 s for up to 60 s. Another learner's run is `not_found`.
- `Report` is described in `docs/assessment-v1.md`. Since 8 Dec 2026 a speaking report is out of 10 (four areas
  of 2.5); reports graded before stay out of 6. Always show `total` / `max_total` and `score` / `max` as the
  report gives them. `history` is on the 10 scale whatever the report's own (`history_max_total`). `partial` has
  the transcript and language share but no scores; `blocked` (swearing) has no turns and no scores, only a neutral message for the app to show.
- The mistake bank lists the newest 100 items.

## History and progress (progress module)

| Method | Path | Success `data` |
|---|---|---|
| GET | `/v1/runs?limit=20&before=<run id>` | `{ "items": [{ "id", "task_id", "title", "level", "finished_at", "report_status", "total", "max_total", "band" }], "next" }` |
| GET | `/v1/runs/{run_id}/turns/{index}/audio` | the learner's own recording, `audio/wav` (not the envelope) |
| GET | `/v1/progress?level=A1` | streak, week, totals, trend, areas, scale, level, learner_level, skills — see `docs/progress-v1.md` |

Open a past report with `GET /v1/runs/{id}/report`. All three answer `not_found` for another learner's runs.

## Apple / Google sign-in and account deletion

| Method | Path | Body | Success `data` |
|---|---|---|---|
| POST | `/v1/auth/social` | `{ provider: apple or google, id_token, nonce?, authorization_code? (Apple), invite_code? }` | `TokenPair` |
| POST | `/v1/me/delete` | none | `{ status: deleted }` |

- Apple needs `nonce`: the app makes a random nonce, gives Apple its sha256, and sends the raw nonce here.
- Apple also takes `authorization_code`, the one-time code from the same sign-in. The server exchanges it for a
  refresh token, keeps that encrypted, and revokes it when the account is erased (App Store rule 5.1.1(v)). It is
  optional and never makes a sign-in fail. While Apple cannot be reached at deletion, the rest is erased and the
  sweeper tries again for up to 7 days (`app/modules/account/purge.py`).
- A provider with no configured app id answers `provider_disabled` (404); a bad token `social_token_invalid` (401).
- Local testing: with `UYREN_DEV_SOCIAL_SIGN_IN=true` (refused in prod) an `id_token` of `dev:<account>`
  (8–64 of `A-Z a-z 0-9 _ -`) signs in as that made-up account with no provider involved; the same account
  is the same learner each time. Dev builds of the app use it to sign in automatically.
- The ID token must be issued at most 5 minutes before sign-in (`UYREN_SOCIAL_SIGN_IN_MAX_AGE_S`), so a token
  copied from an old session cannot be replayed. Apple must send `nonce`; Google must too once
  `UYREN_GOOGLE_REQUIRE_NONCE=true` (off until the app passes a nonce to Google sign-in).
- Deleting the account is one signed-in request, `POST /v1/me/delete` (no body, no code, no second sign-in):
  the app asks "are you sure?" itself. At most 5 per learner per hour (`rate_limited`). The old two-step
  endpoints `/v1/me/delete/request` and `/v1/me/delete/confirm` are gone (404).
- `GET /legal/{en|kk|ru}/delete-account` is a public web page (HTML, no sign-in): the steps in the app, how to ask by
  email without the app, what is deleted, and what is kept and for how long. Its address goes in Google Play's Data
  safety form. Words: `app/modules/legal/delete_account_texts.py`; keep them true to `app/modules/account/purge.py`
  and to the app's button labels. Requests by email are handled as in `docs/deploy.md`, "Deletion requests by email".
  With `UYREN_GOOGLE_WEB_CLIENT_ID` set, the page also deletes by signing in with Google, with no app and no scripts:
  `GET /legal/{lang}/delete-account/google` sends the browser to Google (`openid` scope only), Google posts a signed ID
  token to `POST /legal/delete-account/google`, which shows the account found, and
  `POST /legal/{lang}/delete-account/confirm` with its 10-minute ticket closes it as `POST /v1/me/delete` does. Token
  checks count in the same per-address sign-in limit. Unset: these routes are 404 and the page offers email only.
- Apple/Google token checks are limited per client address (`rate_limited`, 429, with `retry_after_s`).
- Deletion closes the account at once (every token stops working). A background job then erases all runs,
  recordings, reports, mistakes and consents (retried by the sweeper); the same Apple/Google account may sign
  up anew as a new learner.
- What a learner said or wrote is erased after 12 months even in a live account; scores and progress stay
  (`docs/retention-v1.md`).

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
| PUT | `/v1/profile` | `{ "display_name", "avatar"?: "<id>" \| null, "bio"?, "goals": [1–3 of work, study, travel, exam, move, people, culture, self] }` | `Profile` |
| GET | `/v1/topics/random?count=5&theme=…&exclude=S-A1-PL-01,S-A1-PL-02` | — | `{ "level": "A2", "topics": [Topic] }` |
| GET | `/v1/topics/themes` | — | `{ "level": "A2", "themes": [{ "theme", "title_kk", "title_ru", "count" }] }` |

```json
Profile = { "display_name": "Aliya" | null, "avatar": "a3" | null, "bio": "", "goals": ["travel"], "onboarded": true }
Topic = { "id": "S-A2-PL-07", "level", "theme", "theme_kk", "theme_ru", "title_en", "situation_en", "type",
          "type_name_kk", "type_name_ru", "points": 3, "speak_max_s": 60 | null }
```

- A learner who never saved a profile gets nulls, `""`, `[]` and `"onboarded": false`; the first `PUT` sets
  `onboarded` for good. `PUT` replaces the whole profile; a bad field is `validation_error`.
- `avatar` is an id the app picks from its own pictures: `^[a-z0-9_-]{1,32}$`, or `null` / left out for none
  (since 8 Dec 2026; `a1` … `a8` stay valid). `GET /v1/me` returns it as `profile.avatar`.
- The level is not part of the profile: `GET /v1/level`; `PUT /v1/level` works only for the first choice and is
  `409 level_locked` afterwards (`docs/placement-v1.md`, "How a level changes").
- Topics are for the learner's level (`A1` when none is set). `count` is 1–10; `exclude` takes at most 50 task
  ids. Start one by sending its `id` as `start.mission` on the mission socket.
- Rules and decisions: `docs/onboarding-topics-v1.md`.

## Error codes

`validation_error` (422) · `rate_limited` (429) · `token_invalid` (401) · `token_expired` (401) ·
`content_empty` (409) · `not_draft` (409) ·
`consent_version_mismatch` (409) · `age_not_allowed` (422) · `birth_year_locked` (409) · `guardian_required` (422) ·
`social_token_invalid` (401) · `provider_disabled` (404) ·
`checkout_unavailable` (503) · `too_many_orders` (429) · `too_many_pending_orders` (429) ·
`invite_required` (403) · `invite_invalid` (403) · `signup_unavailable` (503) ·
`unauthorized` (401, webhook) · `bad_request` (400, webhook) · `not_found` (404) · `http_error` (other 4xx) · `internal_error` (500)

Removed with the SMS code (older app builds may still reference them): `invalid_phone`, `otp_cooldown`,
`otp_invalid`, `otp_expired`, `otp_locked`, `otp_send_failed`, `sms_unavailable`, `guardian_same_phone`,
`guardian_pending`, `guardian_not_pending`, `reauth_required`.

## Recorded answers

Missions are one recorded answer since 30 Nov 2026: `GET /v1/missions/{ref}`, `PUT /v1/answers/{answer_id}?mission={ref}`.
See `docs/answers-v1.md`. Get ready before a mission (`get_ready` in the mission, `POST /v1/missions/{ref}/get-ready`):
`docs/get-ready-v1.md`.

## Listening and reading

`docs/listening-reading-v1.md`. `GET /v1/comprehension/{listening|reading}/{item_id}` (the clip or text with its
questions, right answers and Russian explanations; `404 item_not_found` for unknown or retired items) and
`POST /v1/comprehension/{source}/{item_id}/results` (`{"answers": [{"q_no", "answer"}], "mission_id"?}` →
`{"correct", "total"}`; every question answered or `422 answers_incomplete`; shares the practice write limit; never
counts a mission). The answers are kept: a done listening or reading mission on `GET /v1/path` carries them in
`last_result`.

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
  4 000 characters and ≤ 3 × `words_max` words (`422 text_too_long`); `lang` `en` | `kk` | `ru` is the report language (default `en`).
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

Added 8 Dec 2026 (same document):

| Method | Path | Body | Success `data` |
|---|---|---|---|
| GET | `/v1/practice/vocabulary?limit=10` | — | `{ "level", "words": [VocabularyCard], "counts": VocabularyCounts }` |
| POST | `/v1/practice/vocabulary/results` | `{ "answers": [{ "id", "result": "right" \| "again" }] }` (≤ 20) | `{ "items": [{ "id", "step", "known", "next_review_at" }], "counts": VocabularyCounts }` |
| GET | `/v1/practice/grammar/topics` | — | `{ "level", "topics": [… + "group_id", "name_en"], "groups": [{ "id", "title_en", "title_kk", "title_ru", "order", "total", "mastered" }] }` |

## Interface language (`en`, `kk`, `ru`)

The app has three interface languages; English is the default. There is no language header and no stored
per-account language: the server learns the language only where it has to choose or write text.

**The app sends its language** (each accepts `en` | `kk` | `ru`; left out = `en`; anything else is
`validation_error`):

| Where | Field | What it picks |
|---|---|---|
| `GET /v1/consent/current` | query `lang` | title, body and processor purposes |
| `PUT /v1/devices` | body `lang` (stored per device) | the language of push reminders to that device; send it again when the learner changes language |
| `POST /v1/writing/{task_id}/attempts` | body `lang` (stored per attempt) | the language of the writing report (AI feedback and our fixed lines) |
| `POST /v1/practice/grammar/{set_id}/results` | `answers[].lang` | which exercise variant the learner answered; `en` is marked like `ru` (the base exercise) |

**Everywhere else the response carries every language side by side** and the app shows the one it needs:
`*_kk`, `*_ru` and, where English exists, `*_en`. New `*_en` fields:

- speaking report (`GET /v1/runs/{id}/report`): `areas[].note_en`, `corrections[].why_en`,
  `corrections[].topic_name_en`, `praise[].comment_en`, `priorities[].text_en`,
  `priorities[].topic_name_en`, `praise_en`. English feedback is written in simple (A2) English.
  They are `""` in reports graded before English was added;
- warm-up fixes (`GET /v1/warmup`, mistakes): `why_en` (`""` for older fixes);
- missions (`GET /v1/missions/{ref}`, the socket's `mission` message): `type_name_en`, `instruction_en`;
- the path (`GET /v1/path`): units `title_en`, `can_do_en`; missions `type_name_en`; writing missions also
  `text_type_en` (null: tilmate has no English text-type names yet);
- topics (`GET /v1/topics/random`, `/v1/topics/themes`): `theme_en`, `type_name_en`, `title_en`;
- detours: `type_name_en`;
- exercises: an `en` variant next to `ru` and `kk` (below).

**What is null or empty in English** (tilmate's content has Russian and Kazakh help only; the server never
puts a Russian or Kazakh text into an English field):

- exercise `en` variant: `prompt`, `options[].text`, `options[].correct` and `accepted` are the base
  exercise's; `instruction`, `explanation`, `rule`, `options[].explanation`, `options[].rule` are `null`
  and `title` is `""` unless tilmate sends them in English;
- writing report with `lang: "en"`: `criteria.*[].name` is `null` (sub-criterion names exist in ru/kk only;
  `code` is always there), `corrections[].topic_name` and `priorities[].topic_name` are the topic's English
  name or `null`; `band_label` is our own English label;
- `type_name_en` is `null` (path, detours) or `""` (missions, topics) for a task tilmate did not name in
  English;
- there is no English for: word meanings (`meaning_kk`/`meaning_ru`), starters' translations (`kk`/`ru`),
  writing task `type_kk`/`type_ru`, `summary_kk`/`summary_ru`, model-answer `notes_kk`/`notes_ru`,
  listening/reading `type_title_kk`/`type_title_ru`, `title_kk`/`title_ru` and `explanation_ru`. These
  fields are unchanged; in English the app shows the English side only (`en`, `english`, `title_en`).
