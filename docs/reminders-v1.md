# Push reminders v1

One short reminder a day, at the hour the learner chose (Almaty time), only on days they have not spoken yet.

## Devices

- `PUT /v1/devices` with `{"token": "…", "platform": "ios" | "android", "lang": "en" | "kk" | "ru"}` (default `en`) → 204. Registers
  or refreshes the device push token (APNs token on iOS, FCM token on Android). A token is unique: if it was
  registered by another account on the same phone, it moves to this one. At most 5 devices per learner:
  the learner's disabled devices are dropped first, then the least recently seen. The token must fit the
  platform (`422` otherwise): iOS, hex, 64–200 characters; Android, letters, digits, `_`, `:` and `-`,
  up to 512.
- `POST /v1/devices/unregister` with `{"token": "…"}` → 204. The app calls it before signing out. Only the
  learner's own token is removed; an unknown token is ignored.
- A token the push service reports as invalid is disabled and never used again (until registered again).

## Settings

- `GET /v1/reminders` → `{"enabled": true, "hour": 19}` (defaults for a learner who never changed them).
- `PUT /v1/reminders` with `{"enabled": bool, "hour": 8..21}` → the same object. Hours outside 8–21 are refused
  (`422`): no reminders at night.

## When a reminder is sent

A worker job runs at the top of every hour. For each learner whose chosen hour is the current Almaty hour, it
sends one reminder if all hold:

- reminders are enabled and the learner has at least one active device;
- the account is not deleted;
- no reminder was sent to them today (Almaty day);
- they have not spoken today: no mission or level-check turn counted today.

The message is the first that applies:

| Kind | When | kk | ru |
|---|---|---|---|
| `warmup` | fixes are due in the warm-up | Қайта айт: {n} түзету сізді күтіп тұр | Повтори: вас ждут исправления ({n}) |
| `streak` | a streak of 2+ days would break today | {n} күн қатарынан! Бүгін де Данамен сөйлесіңіз | Серия {n} дн. подряд — поговорите с Даной и сегодня |
| `daily` | otherwise | Бүгінгі миссия дайын. Дана сізді күтеді | Миссия дня готова. Дана ждёт вас |

Title: «Uyren». Payload data: `{"kind": "warmup" | "streak" | "daily", "route": "/warmup" | "/home/today"}`.
The language is the device's `lang` (`en`, `kk` or `ru`). English: «Say it again: {n} fixes are waiting for you»,
«{n} days in a row! Talk to Dana today too», «Today's mission is ready. Dana is waiting for you». Kazakh and
Russian text are drafts for native review.

A reminder counts as sent once at least one device accepted it (`reminders_sent`, one row per learner per day);
if every device failed, nothing is recorded and nothing is retried that day.

So that a reminder is never sent twice, the job *claims* it before sending: right before sending it checks
again that the account is live and the learner has not spoken today, then writes the `reminders_sent` row
(only one run can). It sends only if it claimed the row, and deletes the row again if every device failed.
A run that stops after claiming never sends again that day. Learners are processed in pages of 500, up to
32 at a time; the job may run for up to 50 minutes and returns `due`, `sent`, `failed`, `skipped` (deleted,
spoke meanwhile or claimed by another run), `errors` and devices `disabled`.

A reminder the push service cannot deliver within 2 hours (the phone is off) is dropped by APNs/FCM, so it
never arrives late in the evening.

## Senders

- `log` (development, the default): writes the reminder to the server log.
- APNs (iOS) is used when `UYREN_APNS_KEY_ID`, `UYREN_APNS_TEAM_ID`, `UYREN_APNS_KEY` (the .p8 private key) and
  `UYREN_APNS_TOPIC` (bundle id) are set; `UYREN_APNS_SANDBOX=true` for development builds. Token-based auth
  (ES256 JWT, renewed every 50 minutes), HTTP/2 to `api.push.apple.com` / `api.sandbox.push.apple.com`.
  `400 BadDeviceToken` and `410 Unregistered` disable the device. A `403` (provider token refused) signs a
  new token and retries once.
- FCM (Android) is used when `UYREN_FCM_SERVICE_ACCOUNT` (the service-account JSON) is set: OAuth token from a
  signed RS256 assertion, then HTTP v1 `messages:send`. `404 UNREGISTERED`, or `400 INVALID_ARGUMENT` whose
  field violation names `message.token`, disables the device; any other `400` is a failure logged as an
  error. A `401` fetches a new access token and retries once.
- A platform with no configured sender falls back to `log` in development. In production it sends nothing
  (so nothing is recorded as sent) and the worker logs a warning at startup naming the missing settings.
- The HTTP client's request logs (which would show device tokens in APNs URLs) are kept at `WARNING`.

## Storage

- `push_devices`: user, token (unique), platform, lang, created, last seen, disabled.
- `reminder_settings`: user (key), enabled, hour, updated.
- `reminders_sent`: user, Almaty day (unique together), kind, sent at.
- Account deletion erases all three.
