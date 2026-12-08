# Onboarding profile and free talk topics v1

Two small additions for the app's onboarding and its "free talk" screen: the learner's profile (name, avatar,
bio, goals) and a shuffled choice of speaking topics at the learner's level.

## Learner profile

One row per account in `learner_profiles` (module `app/modules/profile/`).

```json
Profile = { "display_name": "Aliya" | null, "avatar": "a3" | null, "bio": "", "goals": ["travel", "work"],
            "onboarded": true }
```

- `GET /v1/profile` → `Profile`. Never saved: `{"display_name": null, "avatar": null, "bio": "", "goals": [],
  "onboarded": false}`.
- `PUT /v1/profile` with `{"display_name", "avatar", "bio"?, "goals"}` → the saved `Profile`. It replaces the
  whole profile: a `bio` left out is saved as `""`. Unknown fields are ignored.
- `GET /v1/me` carries the same object as `"profile"`.

Rules (anything else is `validation_error`, 422, naming the field):

| Field | Rule |
|---|---|
| `display_name` | required string; trimmed, runs of whitespace inside become one space; then 1–40 characters, at least one visible letter or digit (any script), no control characters (NUL, tab, newline, …); see "Text hygiene" |
| `avatar` | optional; `null`, left out, or an id the app picked from its own set of pictures: `^[a-z0-9_-]{1,32}$` (since 8 Dec 2026; before that it was required and one of `a1` … `a8`, which stay valid). Left out or `null` = no avatar |
| `bio` | optional string; trimmed, runs of whitespace become one space; then at most 160 characters; one line: no control characters, newlines or Unicode line/paragraph separators; see "Text hygiene" |
| `goals` | required; 1–3 different values from `work`, `study`, `travel`, `exam`, `move`, `people`, `culture`, `self`; kept in the order sent |

Decisions:

- **Onboarded** means "has saved a profile once". The first successful `PUT` stores `onboarded_at`; later
  saves never change or clear it (`coalesce` in the upsert).
- The save is one `INSERT … ON CONFLICT DO UPDATE`, so two saves at once leave one row (the later wins).
- Writes take the same lock on the learner row as `PUT /v1/level` (`lock_live_learner`): a learner who has
  deleted their account gets `token_invalid` (401) and nothing is written.
- Account deletion erases the profile row.
- Limits: `PUT /v1/profile` shares the 30/h bucket of the other profile writes
  (`profile_writes_per_user_per_hour`); `GET` counts as an ordinary read.
- Names are not checked for bad language in v1 (they are shown only to their owner).
- **Text hygiene** (`display_name` and `bio`): the text is NFC-normalised before it is measured and stored.
  Refused: format characters (bidi overrides and isolates, zero-width spaces and marks, soft hyphen, BOM, tag
  characters) except the zero-width joiner, which emoji sequences need; more than 2 combining marks in a
  row. Hangul filler letters (U+3164, U+115F, U+1160, U+FFA0) do not count as the name's letter, so a name
  cannot be blank on screen. Whitespace runs in the bio collapse to one space, as in the name.
- **The stored text is still plain user input.** Anything that renders it must escape it: HTML-escape in web
  views, admin pages and emails; and an export to CSV or a spreadsheet must neutralise formulas (prefix a
  cell that starts with `=`, `+`, `-`, `@`, tab or carriage return with `'`). A name such as `=1+1` or
  `<b>Ali</b>` is valid here.

## Free talk topics

Module `app/modules/topics/`. A topic is a task of the local tilmate mirror (`tilmate_tasks`); its `id` is
sent as `start.mission` on the mission socket, which starts a free run (`docs/mission-ws-v1.md`). No socket
change.

```json
Topic = { "id": "S-A2-PL-07", "level": "A2", "theme": "Food & drink", "theme_kk": "…", "theme_ru": "…",
          "title_en": "At the café", "situation_en": "…", "type": "at_a_place",
          "type_name_kk": "…", "type_name_ru": "…", "points": 3, "speak_max_s": 60 | null }
```

- `GET /v1/topics/random?count=5&theme=<theme>&exclude=<ids>` → `{"level": "A2", "topics": [Topic]}`.
  - `count`: 1–10, default 5.
  - `theme`: optional, the exact `theme` string from `/v1/topics/themes` (at most 64 characters, the column
    size). A theme with no topics (or an unknown one) gives `"topics": []`, not an error.
  - `exclude`: optional, task ids separated by commas and nothing else (no spaces, no empty items), at most 50
    after removing repeats. Ids of other levels or unknown tasks are simply not found. A malformed list is
    `validation_error`.
  - Topics the learner has just seen (`exclude`) are skipped while enough others remain. When they do not,
    the draw is filled up from the excluded ones, which then come last; a topic never appears twice. Fewer
    than `count` topics come back only when the level (or theme) has fewer.
- `GET /v1/topics/themes` → `{"level": "A2", "themes": [{"theme", "title_kk", "title_ru", "count"}]}`: the
  themes of the learner's level that have at least one topic, in the everyday-first order of the path
  (`app/modules/curriculum/themes.py`; themes it does not know come last, by name, titled with the theme
  itself).

Decisions:

- **Level** is the learner's stored level (`learner_levels`), or `A1` when never set. There is no `level`
  parameter: the app changes the level with `PUT /v1/level`.
- **Only startable tasks are offered**, by the catalog's own rules (`mission.catalog.load_script`): not
  retired; `status == "published"` unless `UYREN_TILMATE_PUBLISHED_ONLY` is false; an id shaped like a task
  id (the catalog starts free runs only from those); never the placement call. And a task must have something
  to talk about: `points_en` is a list of strings with at least one non-blank item (the socket answers
  `mission_not_found` for a script with no points, and the script builder cannot read a non-string item).
  Such tasks are left out of `/random` and of the `/themes` counts. Other fields of an odd shape read as
  empty (`""`, `null`) instead of failing the draw.
- The shuffle is done by Postgres (`ORDER BY <excluded>, random() LIMIT count`); the level is never loaded
  into the API process. With a few hundred tasks per level this sort is cheap; revisit if a level grows past
  tens of thousands.
- `points` is the number of talking points (`points_en`, blank ones not counted, as in the mission script);
  `title_en` is the task title; `theme_kk`/`theme_ru` reuse the path's theme titles.
- Topics already done are not filtered out: free talk may repeat a task, and the app passes what it has
  just shown in `exclude`.
- Limits: `/v1/topics/random` has its own bucket, 120/min per learner (`topics_per_user_per_minute`), apart
  from the general read limit, because the app calls it on every shuffle. `/v1/topics/themes` is an ordinary
  read. Free runs themselves stay under the mission limits and the daily free mission.
