# Dev flags v1

The app's **Dev controls** screen (Profile) lets a tester open everything for their own account on a test
server: every set and every mission of every level, in any order, a level chosen by hand at any time, and no
daily limits. User request: "in profile add a separate dev control flags screen: (level change, open sets and
etc, for testing needs)".

## Flag

- `users.dev_open` (bool, default false), migration `b6d8f0a2c4e8`. Separate from the private VIP list
  (`users.vip`, docs/daily-sets-v1.md, "VIP"), which this feature never changes.
- **Honoured only outside prod.** Each database session carries `honour_dev_flags` in `Session.info`
  (`app/core/db.make_sessionmaker`); the API and the worker turn it on when `UYREN_ENV` is `dev` or `test`.
  Scripts and anything else default to off. In prod a stored `dev_open` opens nothing.
- Where it counts, it counts as VIP: `curriculum.access.is_vip` is `vip or (dev_open and honoured)`, so the set
  gate, the path, the level choice (`can_choose`, `PUT /v1/level`) and the level check's daily limit follow.

## API

Both routes answer `404 not_found` in prod, before sign-in, so nothing about them shows there. They are not in
the OpenAPI schema.

- `GET /v1/dev/flags` → `{"success": true, "data": {"open_all": false, "vip": false, "env": "test"}, "error": null}`.
  `open_all`: the caller's own `dev_open` as stored; `vip`: whether the caller is on the private VIP list;
  `env`: `"dev"` | `"test"`.
- `PUT /v1/dev/flags` with `{"open_all": true}` → the same object. Sets only the caller's own flag. Rate-limited
  with the profile writes (`profile_writes_per_user_per_hour`, `429 rate_limited`). A body without
  `open_all`, or with other fields, is `422 validation_error`.
- No sign-in, or a deleted account: `401 token_invalid`.

## Billing status

`GET /v1/billing/status` `vip` reports the **effective** value: true for a VIP learner, and on a test server
also for a learner with `open_all` on, because the app uses it to show everything as open. In prod it is the
VIP list only. The dev screen reads the list membership itself from `GET /v1/dev/flags` `vip`.

Turning `open_all` off closes things again; missions done meanwhile stay done.
