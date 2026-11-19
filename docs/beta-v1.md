# Closed beta v1

A closed beta of about 50 learners: new accounts need an invite code while beta mode is on, and every learner
can send feedback from the app.

## Invite-only sign-up

- `UYREN_BETA_MODE=true` turns it on (default false). Existing learners always sign in; only creating a new
  account needs an invite.
- Invite codes: 8 characters from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no 0/O/1/I), case-insensitive, each with
  a number of uses and an expiry. Created and listed with the admin CLI:
  `uv run python -m scripts.beta invite create --uses 50 --days 30 [--note "school A"]`,
  `… invite list`, `… invite revoke CODE`.
- `POST /v1/auth/otp/verify` and `POST /v1/auth/social` take an optional `"invite_code"`. In beta mode, when the
  phone (or Apple/Google identity) has no live account yet (a deleted account counts as none, so coming back
  needs an invite too):
  - the sign-in code is checked first **without using it up**: a wrong, expired or locked code gets the usual
    `otp_invalid` / `otp_expired` / `otp_locked` (and costs one of the code's 5 attempts), exactly as for a number
    that has an account — the invite errors appear only with a right code, so they don't reveal which numbers
    are registered;
  - without a valid code → `403 invite_required` **before the sign-in code is used**, so the app can ask for the
    invite and send the same request again with it;
  - an unknown, revoked, expired or used-up code → `403 invite_invalid` (the sign-in code is not used either);
  - with a valid code → the account is created and one use is taken (atomically, never more uses than allowed);
    the account records which invite it came from (`invite_uses`).
  - The use is taken under a lock on the invite row in the same transaction that creates the account: a wrong
    sign-in code (`otp_invalid`) takes no use, and two learners racing for the last use are served one after
    the other (the second gets `invite_invalid` with their sign-in code still valid). If the account was created
    by a parallel request in the meantime (or, for Apple/Google, the identity already existed), the learner
    signs in to it and the use is given back.
  - If Redis cannot be reached while the invite is checked, sign-up fails closed with `503 signup_unavailable`
    ("try again soon"); existing learners are not affected by the invite gate.
  - The per-address cap on new accounts (`rate_limited`, `docs/api-v1.md`) is checked first, then the invite.
  - An `invite_code` sent by a learner who already has an account is ignored.
- Invite checks are rate-limited so codes can't be guessed: 20 wrong codes per network (/24, IPv6 /64) per hour
  (`UYREN_INVITE_WRONG_PER_IP_PER_HOUR`) → `429 rate_limited`. A missing code (`invite_required`) does not count
  as wrong, and it does not use the `otp/verify` per-address budget either (a new learner makes two verify calls:
  the first answers `invite_required`, the second carries the invite).
- Shared addresses: Kazakh carriers put many learners behind one address (CGNAT). Someone guessing codes from a
  carrier network can lock sign-up (not sign-in) for that whole /24 for up to an hour; existing learners are never
  affected. If this happens during the beta, raise `UYREN_INVITE_WRONG_PER_IP_PER_HOUR` or hand out codes again.

## Feedback

- `POST /v1/feedback` with `{"text": "…", "rating": 1..5 | null, "screen": "…", "app_version": "1.0.0+7",
  "platform": "ios" | "android", "run_id": "…" | null}` → `201 {"id": "…"}`.
  - Required: `text` (1–2000 characters), `screen` (1–64 characters, the route the learner was on),
    `app_version` (1–32 characters) — all trimmed, and none may contain a NUL character — and `platform`.
    Optional: `rating` (1–5), `run_id` — when given it must be the learner's own run (otherwise `404 not_found`).
    Anything else invalid → `422 validation_error`.
  - At most 10 per learner per 24 hours (`UYREN_FEEDBACK_PER_USER_PER_DAY`; a window that starts with the first
    one) → `429 rate_limited`. Checked after validation and the run check, and only stored feedback counts, so
    a refused request never uses a slot. Fails open if Redis is down.
  - Counted in `/metrics` as `uyren_feedback_received_total{platform}`.
- Stored in `feedback` (user, text, rating, screen, app version, platform, run, created). Account deletion
  erases it.
- Export for the team: `uv run python -m scripts.beta feedback export --since 2026-11-20 > feedback.csv`
  (from UTC midnight of that date; columns `created_at, learner, rating, screen, app_version, platform, run_id,
  text`; no phone numbers — the learner is their opaque account id). Learners who deleted their account are left
  out. A cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`, so a spreadsheet
  shows it as text instead of running it as a formula.
- `invite create` bounds: `--uses` 1–10 000, `--days` 1–365, `--note` up to 200 characters.
- The CLI's writes (`invite create`, `invite revoke`) refuse a database that is not on this machine unless
  `--i-know-this-is-not-prod` is given before the command (on the server: inside the api container, with the flag).

## Release notes for the beta

- The app shows its version (from the build) in Мен, and sends it with feedback.
- Beta builds use the same API as production; there is no separate beta server.
