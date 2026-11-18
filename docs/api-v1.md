# Uyren API v1 — week 1 contract

Base URL (dev): `http://localhost:8100`. All bodies are JSON. Every response uses one envelope:

```json
{ "success": true,  "data": { ... }, "error": null }
{ "success": false, "data": null,    "error": { "code": "otp_invalid", "message": "...", "retry_after_s": 42 } }
```

`retry_after_s` appears only on `rate_limited` and `otp_cooldown`. Authenticated calls send
`Authorization: Bearer <access_token>`.

## Auth (identity module)

| Method | Path | Body | Success `data` |
|---|---|---|---|
| POST | `/v1/auth/otp/request` | `{ "phone": "+77011234567" }` | `{ "expires_in_s": 300, "resend_after_s": 60 }` (HTTP 202) |
| POST | `/v1/auth/otp/verify` | `{ "phone": "...", "code": "123456" }` | `TokenPair` |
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
  "consent": { "status": "none" | "pending_guardian" | "granted" | "withdrawn", "version": "2026-11-v1-draft" | null }
}
```

Phones are normalised to E.164; only Kazakhstan numbers (+7 7xx) are accepted at launch.
In `dev` the OTP code is printed to the API log (no fixed backdoor code).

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
- The birth year is fixed once given (`birth_year_locked`); accepting again while a parent's code is pending
  returns `guardian_pending`. Withdrawing adds a history row; accepting again later is allowed.
- If the parent's SMS cannot be sent, `accept` returns `otp_send_failed` but the consent stays
  `pending_guardian`; call `guardian/resend`.
- A learner who may be under 18 must send `guardian_phone`; their own number returns `guardian_same_phone`; the guardian gets an OTP and the
  status stays `pending_guardian` until `guardian/verify` succeeds. Recording is allowed only when `granted`.
- Accepting an old `version` returns `consent_version_mismatch`.

`guardian/verify` and `guardian/resend` return the same OTP errors as sign-in (`otp_invalid`, `otp_expired`,
`otp_locked`, `otp_cooldown`, `rate_limited`, `otp_send_failed`).

## Error codes

`validation_error` (422) · `invalid_phone` (422) · `rate_limited` (429) · `otp_cooldown` (429) ·
`otp_invalid` (400) · `otp_expired` (400) · `otp_locked` (423) · `token_invalid` (401) · `token_expired` (401) ·
`otp_send_failed` (503) ·
`consent_version_mismatch` (409) · `age_not_allowed` (422) · `birth_year_locked` (409) · `guardian_required` (422) · `guardian_same_phone` (422) ·
`guardian_pending` (409) · `guardian_not_pending` (409) · `not_found` (404) · `http_error` (other 4xx) · `internal_error` (500)
