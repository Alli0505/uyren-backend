# Daily sets: the whole level on the path (v1)

Status: design, 10 Dec 2026. Backend `~/uyren-backend`, app `~/uyren-mobile`.

## Why

A learner should move up a level by working through the level's tilmate material, not a sample of it. Today the
path holds every speaking mission but only one listening, one reading and one writing mission per theme unit
(about 14 of 30 clips, 14 of 101 texts and 14 of 105 writing tasks at A1). This design puts the level's
listening, reading, speaking and writing on the path as 30 sets of 10 missions, and makes the interface English.

Vocabulary and grammar stay in their own tabs for now and do not count toward moving up (a later project).

## Goals

- Each level's path is 30 sets. Each set has 10 missions in this order:
  `Listen — Read · Write · Speak — Read · Write · Speak — Read · Write · Speak` (writing before speaking since 11 Dec 2026, the owner's call).
  The listening story opens the set; three rounds follow.
  That is 30 listening, 90 reading, 90 speaking and 90 writing missions: 300 per level.
- Every listening clip of the level is used once. Reading, speaking and writing use the 90 that fit their set
  best; the rest of each kind is left out of the path.
- A learner moves up when all 300 missions of their level are done (the existing rule: every mission on the
  path is done).
- The interface is English. The language chooser picks Kazakh or Russian, which is used only for translations.

## Non-goals

- Vocabulary and grammar sessions on the path; changes to the Practice tabs.
- New content, or changes to how missions themselves work (calls, recorded answers, questions, grading).
- A home for the left-out missions (they are not shown anywhere in v1).

## Anti-goals

- A learner losing work: missions already done stay done wherever they land in the new path.
- A set that reads as random: the missions of a set should share words with its listening story where the
  content allows.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Bigger theme units: every mission placed in its best theme unit | Smallest change; ~18 long uneven units, 346 stops |
| B | Skill rounds: a fixed listen/read/speak/write rhythm per unit | Predictable; still 346 stops, monotonous |
| **C** | **Daily sets (chosen)**: one stop = a short story in several steps | 30 sets per level, reading feeds speaking and writing; matching is more work |

The person chose C, then fixed it at 30 sets of 10 missions in the order above.

## Findings that shape the design

- Only speaking missions carry a theme. Listening, reading and writing do not. A throwaway match on A1 and B2
  (word overlap against tilmate's theme word lists, general word lists removed) gave coherent sets in places
  ("My Big Family": a pen friend, a friend of the family, My Family, Our family photo) but most sets did not
  share one theme: on average 4 of 10 missions agreed with the set's most common theme.
- So **a set is named after its listening story** (`title_en` of its clip, e.g. "My Big Family", "Welcome to
  Medeu"), the one item every set has exactly once. Missions are still chosen to fit that story.
- The existing curriculum model already fits: a set is a `Unit` with 10 `Mission` rows (kinds `reading`,
  `task`, `writing`, `listening`), built into a new draft curriculum version and published. No new tables.

## The design

### Building the sets (backend, `app/modules/curriculum`)

A new pure builder replaces the theme units for every level:

1. **Anchors.** The level's live listening clips, in id order, are the sets (set 1 = `L-A1-01`); every level
   has exactly 30 today. The builder takes at most 30 and makes one set per clip, so fewer clips means fewer sets.
   A kind with no content (production speaking today) leaves its places empty rather than failing the build.
2. **Fit.** Every reading text, speaking task and writing task has a word profile: the stems of its English
   text, kept only where they are in the level's theme word lists, minus the general lists
   ("Small words", "General words", "Common verbs", "Describing words"). Fit between two items = shared
   stems weighted by rarity, plus closeness of their theme profiles. A speaking task's own theme counts strongly.
3. **Choosing 90 of each.** Per kind, keep the number per type proportional to the type's share (speaking at
   A1: 9 of each of its 10 types), so no type disappears. Then fill each set's 3 places per kind by best total
   fit to the set (its clip and the items already in it), best pairs first. Leftovers are left out.
4. **Rounds.** Inside a set, the 3 readings, 3 speakings and 3 writings are paired into 3 rounds
   (Read · Write · Speak) by the pairing with the highest total fit (36 possibilities). The listening clip is
   the set's first mission.
5. **Order inside a round** is fixed: reading, then writing, then speaking: the learner writes about the text
   first, then says it aloud (changed 11 Dec 2026; before, speaking came second).

Builder's call: the exact weights, provided the same input always gives the same plan (deterministic, ties by id).

The builder's output goes through the existing `create_draft_from_mirror` → draft version → `publish` route.

### The path (backend)

- A set is a unit. The clip's English title is stored in `Unit.theme` (String(64); the longest clip title is
  34 characters), which `_unit_view` already returns as `title_en`. No clip has a Kazakh title, so
  `title_kk`/`title_ru` hold the English title too; `can_do_*` is empty for sets and `can_do_en` returns empty
  for a title that is not a theme.
- **A set is passed when all its missions are done** (no checkpoint any more; speaking, reading, listening and
  writing all count). `_UnitSteps.passed()` changes accordingly; the `checkpoint` kind stays valid for old
  versions. The next set opens when the current one is passed.
- **Missions go strictly in order**, inside a set and across sets: the step to do now (`next`) is the first
  mission not done; every other undone mission is `locked` until its turn, and the set gate refuses it
  (a done mission may always be retried). **Every set up to the furthest set holding a done mission is
  unlocked** so a learner's earlier work can be seen, and missions done further on stay `done`. *(Changed
  while building, 10 Dec: the first draft made undone missions before the furthest done one `open` and put
  `now` after it.)* (There are no production learners yet: the backend has never been deployed.)
- Missions done under the old path count wherever they land. Done missions that were left out of the path no
  longer count toward moving up.
- Moving up: unchanged (`path_completed`: every mission shown on the path is done). With 300 missions per level
  this now means the whole set list.
- The path response keeps its shape (`units[]` with `missions[]`), plus per mission a `round` (1–3, or null
  for the listening) so the app can draw the rounds, and at the top `done` and `total` missions for the level.
  The progress endpoint's `_level` adds the same `missions_done` / `missions_total` beside `units_passed`.
- Rebuilds: a content change is a full rebuild published as a new version; sets may reshuffle. Done missions
  still count wherever they land (v1 accepts the reshuffle).
- Production: sets are not published to production until tilmate publishes speaking (all 550 speaking tasks
  are `draft`, so `UYREN_TILMATE_PUBLISHED_ONLY` gives an empty speaking mirror).

### The app (`~/uyren-mobile`)

The approved mockup is v3 (10 Dec 2026). The app's `DESIGN.md` holds the visual rules.

**Path screen.**
- Header: the level badge, "Set 22 of 30", the streak. No mission count, no row of finished sets.
- The current set: a story card for its listening clip on top (the set's title, a waveform, the clip length, a
  play button), then three rounds, each a row read left to right (Read · Speak · Write) with "Round 1/2/3".
- Gems: done = filled in the skill's colour with its white glyph; now = a little larger, lifted with a soft
  coloured shadow, its label bold; ahead = white with an outline in the skill's tint. **No ticks or check marks
  anywhere** (no `PassedSeal` on the path).
- One cobalt button opens the next step ("Read: A Stop on the Road · 3 min").
- Below: tomorrow's set as one quiet row (moon, title, "Set 23 · opens tomorrow"), or the Plus offer when the
  lock is `plus`. Finished sets are reachable by scrolling up, each folded to one line (number and title).

```
A1   Set 22 of 30                     🔥 12
┌ Welcome to Medeu  ·  Today's story 1:12  ▶ ┐
Round 1   ◆ Read   ◆ Speak   ◆ Write
Round 2   ◈ Read   ◇ Speak   ◇ Write
Round 3   ◇ Read   ◇ Speak   ◇ Write
[ Read: A Stop on the Road · 3 min ]
☾ A Cat Called Arman — Set 23 · opens tomorrow
```

**Set complete screen** (after the tenth mission of a set):
- Light ground. The set's mark is the picture: the ten gems settle one by one, in the order they were done,
  into a diamond (the listening gem on top, the 3×3 rounds below). This is the screen's one animation; with
  reduced motion the mark is simply there.
- Title: the set's name (28 px, 700); under it "Set 22 is yours. Ten steps in 31 minutes."
- Four quiet result rows, each with a small skill gem: Listened 4 of 4 (correct answers), Read 11 of 12,
  Spoke 7.8 / 10 (mean of the set's speaking totals), Wrote 4.6 / 6 (mean writing band). A row shows "—" while
  a grade is still pending.
- "Tomorrow: A Cat Called Arman" (or "Next: …" for VIP), an ink "Back to my path" button and a quiet
  "See the reports" link.
- The data comes from a new `GET /v1/sets/{unit_id}/summary`.

**Language.**
- The interface is always English (the app's `en` strings); the `kk` and `ru` interface translations are no
  longer offered.
- The chooser in profile (and on welcome) becomes **Translations: Қазақша / Русский**. Default: Russian when
  the phone's language is Russian, else Kazakh. It is kept between launches.
- Content picks English wherever it has English; otherwise the translation language. Word meanings follow the
  chooser. Listening and reading explanations exist only in Russian (`explanation_ru`) and are shown in Russian.
  Speaking reports use their English explanations (`why_en`); writing reports are requested with `lang=en`
  (already supported). Push reminders are English.
- The parental consent text stays in the translation language (Kazakh or Russian), with English one tap
  away: it is a legal text for parents and still awaits a lawyer's review. (My call; the person can override.)

### Limits: one set a day

A set takes about 30 minutes; it is the day's practice.

- **One new set a day, on every plan.** When a learner passes a set, the next one opens at the next midnight,
  Kazakhstan time (Asia/Almaty, as today's quota). Until then the path shows the next set locked with "Opens
  tomorrow". Missions of the day's set and of sets already passed stay open for retries.
- **Remote settings.** The number of free sets and the VIP list can also be set from Firebase
  (docs/remote-config-v1.md); below, "first set only" is the default.
- **Free plan: the learner's first set only.** A learner without Plus can do every mission of their first set
  (the first set they start, at the level they were placed in). Every later set asks for Plus. Free means the
  whole set: there is no separate count of free missions any more.
- **Plus:** every set, one new set a day.
- A set finished after midnight (started at 23:50, passed at 00:20) still opens the next set only at the
  following midnight, so a learner never opens two new sets in one Kazakhstan day.
- **Retries** of missions already done are not limited by this rule; the existing per-hour abuse limits stay.
- **VIP.** On Firebase's private `vip_user_ids` list (docs/remote-config-v1.md), or with a `vip` flag on the
  learner, kept only in the server's database and set only by a
  server script (`scripts/vip.py <user id>`; `scripts/vip.py find <name>` gives a learner's id), never by the
  API or the app. VIP opens everything (owner, 15 Dec 2026): Plus, every set and every mission of every level
  at once (`open` = true and `lock` = null on every set; the first mission not done is `now`, every other one
  not done is `open`, and may be started in any order), a level chosen by hand at any time (`can_choose` stays
  true and `PUT /v1/level` always takes the choice) and the level check with no daily limit. The product
  owner's own accounts are VIP. Removing the flag uses the same script; the learner's done missions stay done.
  On test servers a learner may also turn this on for themselves from the app's Dev controls; that is a
  separate flag (`dev_open`), ignored in prod, and it never changes the VIP list (docs/dev-flags-v1.md).
- The path tells the app why a set is closed: `lock` = `null` | `"tomorrow"` (with `opens_at`) | `"plus"`.
  The app shows the time or the Plus offer.

## Constraints

- Backend: FastAPI, SQLAlchemy async, alembic; tests with pytest. App: Flutter 3.47.7, Riverpod 3, go_router.
- Only published tilmate content reaches learners in production (`UYREN_TILMATE_PUBLISHED_ONLY`). Writing,
  listening and reading are published; speaking is all `draft` today, so a production path would have no
  speaking until tilmate publishes it.
- Missions point at tilmate ids with `ON DELETE RESTRICT`; content is soft-retired, never deleted.
- Limits replace today's free daily mission count (`UYREN_FREE_MISSIONS_PER_DAY`) and the writing daily
  quota; see "Limits".

## Left to the builder

- The fit weights and tie rules (deterministic).
- Retired items inside an existing set are hidden, as today; the set's total shrinks.
- The visual design of the path screen within the existing design system.
- Migrating the chooser's stored value: a saved `en` becomes the default translation language.
