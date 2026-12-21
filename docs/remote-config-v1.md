# Settings controlled from Firebase

Firebase Remote Config has two separate templates. We use both, for different things.

| | Server template (private) | Client template (public) |
| --- | --- | --- |
| Read by | our worker, with a service account | every phone with the app |
| Holds | the VIP list, limits, sign-up | update and maintenance screens |
| Enforced by | the backend | the app |

**Never put emails, learner ids, keys or anything private in the client template: anyone with the app can read it.**
A setting that opens content or costs money always goes in the server template.

## Server template

| Parameter | Type | Values | Effect | Absent |
| --- | --- | --- | --- | --- |
| `vip_users` | String | Gmail addresses, split by commas or new lines | those people are VIP (docs/daily-sets-v1.md) | nobody from Firebase |
| `free_sets` | Number | 1 to 100 | sets of each level open without Plus | 1 |
| `daily_audio_minutes` | Number | 5 to 240 | speaking per learner per day | `UYREN_DAILY_AUDIO_MINUTES` |
| `new_accounts` | Boolean | true / false | false: nobody new can sign up; learners still sign in | open |
| `invite_only` | Boolean | true / false | true: new accounts need an invite code | `UYREN_BETA_MODE` |

- The worker reads the template every minute (`refresh_remote_config`) and stores the checked values in the
  `remote_config` table. The API reads that row, so a request never waits for Firebase.
- Firebase down, or the key revoked: the last values stay, and the worker logs a warning.
- A value that does not parse or is out of range keeps the last good value of that parameter (or, if there never was
  one, counts as absent), and the worker logs an error. A mistyped entry in the VIP list is left out; the others count.
- Removing a parameter, or choosing "Use in-app default", goes back to the last column. An empty VIP list takes
  VIP away from everyone who had it from Firebase.
- Only default values are read. Conditions in the server template are ignored.
- The `vip` flag of `scripts/vip.py` still works and is separate: a learner is VIP when either says so.
- A key that cannot be read turns this feature off (the worker logs it) and stops nothing else.
- One Firebase project serves every server that has the key, and the values apply to all of them. Give the key to a
  test server only to try the feature.

### The VIP list

`vip_users` takes, for example, `ali.bek@gmail.com, dana@gmail.com`. It applies within a minute.

- Use the address the person signs in to Uyren with. Capitals, dots and `+tags` in a Gmail address do not matter.
- Someone can be listed before they join: they are VIP from their first sign-in.
- Only addresses Google itself runs count: Gmail and Google Workspace. A Google account made with another address
  (such as mail.ru) must be listed by learner id.
- Apple does not give us an email. List those people by learner id, in the same list: Profile, "Learner ID",
  tap to copy.
- Learners who last signed in before this was added (December 2026) must sign out and in once, or be listed by id.
- We keep no address. Sign-in stores a keyed one-way code of it (`auth_identities.email_code`, erased with the
  account), and the worker turns the list into the same codes. The key comes from `UYREN_JWT_SECRET`: after
  changing that secret, learners listed by email must sign in again.
- A JSON parameter works too: `{"ali.bek@gmail.com": "note"}`.

## Client template

Read by the app (uyren-mobile, `lib/core/remote/`).

| Parameter | Type | Effect | Default |
| --- | --- | --- | --- |
| `min_build_android` | Number | builds below it show "Update Uyren" and cannot go on | 0 |
| `min_build_ios` | Number | the same on iPhone | 0 |
| `store_url_ios` | String | the App Store page the button opens | empty: no button |
| `maintenance` | Boolean | true: "We'll be right back" instead of the app | false |
| `maintenance_message` | String | the text on that screen | the app's own text |

`maintenance` only covers the app's screens. The server keeps answering, and a phone that is offline keeps the
last value it got.

The build is the number after `+` in the app's version (`1.0.0+7` is build 7). Raise `min_build_*` only after
that build is live in the store, or learners are locked out.

## Setting it up

1. Google Cloud console, the Firebase project, IAM, Service accounts: create `uyren-remote-config` with only
   the role **Firebase Remote Config Viewer** (`roles/cloudconfig.viewer`).
2. Create a JSON key for it. Put its contents in Railway as `UYREN_FIREBASE_CONFIG_SERVICE_ACCOUNT` on the
   backend service (there the API and the worker run together) and deploy, then delete the downloaded file. Never commit it or send it in a chat.
3. Firebase console, Remote Config, switch the template selector to **Server**, add the parameters, publish.
4. Switch to **Client**, add the client parameters, publish.
5. The worker logs `Remote settings changed to template N` within a minute.

Anyone who can edit Remote Config can give VIP, so keep the project's editors few. The Firebase console keeps
every version with its author and can roll one back.
