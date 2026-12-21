# Listening and reading missions v1

Status: built, 2 Dec 2026 (backend `app/modules/comprehension/`, curriculum builder and path; app in uyren-mobile
`lib/features/comprehension/`). Project 3 of 4 in "the other skills around speaking" (after the fix loop,
`docs/practice-v1.md`, and Get ready, `docs/get-ready-v1.md`; next: writing missions).

## Why

Uyren is for getting better at speaking; listening and reading support it and are important in their own right,
with their own progress in Прогресс (owner). Today the path holds only speaking tasks. tilmate's listening clips
and reading texts are already in our library copy, each with its own markable questions. This project puts them
into the path as missions of their own.

## Goals

- Every unit of the path gets one listening and one reading mission, chosen to fit the unit's theme and level.
- A listening mission: play the clip (as often as wanted), answer tilmate's questions with instant feedback, then
  see the transcript with each answer's evidence.
- A reading mission: read the text, answer its questions with instant feedback, each answer's evidence highlighted
  in the text.
- Always free and unlimited: they never count toward the free daily mission and never need Plus.
- Прогресс shows listening and reading progress.

## Non-goals (v1)

- Speaking inside these missions (decided: questions only; they are the only path missions without a recording).
- AI grading of any kind.
- Free practice of listening/reading outside the path (a later "practise" list can reuse the same screens).
- Hand-assigning clips and texts to units (later, as draft edits once there is an admin tool).
- Kazakh explanations (tilmate has none yet; see Constraints).

## Anti-goals

- Never a gate on score: a mission is done once every question is answered, whatever the result.
- Never shame: the same tone rules as practice (no red, no "wrong!").
- Never cost the learner their speaking: these missions do not use up the daily free mission.

## Decisions taken with the owner

- Inside a mission: questions only (option 3 of 3: questions then speak / speak only / questions only).
- Quota: listening and reading missions are always free and do not count (reverses the earlier "standalone
  listening/reading count toward the free mission", which assumed AI-graded speaking inside them).
- Approach: real missions in the curriculum (option 1 of 3, see Approaches).
- Streak: a finished listening or reading mission counts as a learning day (streak, week view, history totals),
  like a speaking mission. The evening reminder still looks only at speaking: a learner who read but did not speak
  today is still nudged to speak.

## Approaches considered

1. **Real missions in the curriculum (chosen).** A mission can point at a library clip or text as well as a speaking
   task; the draft builder places one of each per unit; finishing one is recorded like a run, so the path's
   done/now/locked rules, unit unlocking and curriculum versions keep working.
2. Stops slotted into the path when it is shown, outside the curriculum. Quicker, but not part of a published
   version: positions shift when content changes and progress is awkward to keep.
3. Hand-picked per unit. Best fit, but no admin tool yet and ~150 decisions per version; can come later on top of 1.

## What exists to build on

- `library_items` (`docs/library-v1.md`):
  - `source = listening`: 150 clips, 30 per level. Payload: `title_en/ru`, `genre`, `audio_url` (tilmate media,
    cacheable), `lines[]` (`n`, `name`, `text`, `start_ms`, `end_ms`), `key_words` {en: ru}, `questions[]` (6–10:
    `q_no`, `type` detail/tfng/inference/attitude, `prompt`, `options[]` with `text`, `is_correct`,
    `explanation_ru`, plus `evidence`, `evidence_line`, `type_title_ru`, `explanation_ru`).
  - `source = reading`: 505 texts, 101 per level. Payload: `title_en/ru/kk` (kk mostly null), `genre`, `kind`,
    `instruction` (matching texts only), `text_en`, `texts[]` (22 matching items: `key` A/B/C, `text`, `start`,
    `end`), `gloss`, `questions[]` (~8: types detail/tfng/inference/gap/vocab/reference/main_idea/attitude/match;
    `options[]` as above, or `answer_mode = type` with `accepted[]` for 102 typed gap questions; `evidence`,
    `ev_start`, `ev_end` character offsets into `text_en`; `type_title_kk/ru`; `explanation_ru`).
  - Neither has a theme.
- Curriculum (`docs/curriculum-v1.md`): per level ~15 units (110 missions); a unit = one theme, ≤ 8 speaking
  missions, the last a checkpoint; `missions(kind task|checkpoint, tilmate_task_id NOT NULL)`; path state from
  finished `mission_runs` keyed by tilmate task id.
- Practice marking (`app/modules/practice/exercises.py` `normalise`, `is_correct`): choice and typed answers,
  phone marks for instant feedback, server marks again.
- Theme words: `vocab_words` with `topic_name` = theme, and the shared stemmer (`practice/words.py` `stems`).
- Billing: the free daily mission is claimed when a speaking run counts (`mission_runs.counted_at`).

## Design

### Curriculum

- `missions.kind` gains `listening` and `reading`. `missions.tilmate_task_id` becomes nullable; new nullable
  `library_source` + `library_id` (composite FK to `library_items`, RESTRICT). A check constraint: `task`/`checkpoint`
  have a task and no library item; `listening`/`reading` have a library item (source matching the kind) and no task.
- Draft builder, per level, after the speaking units are planned: for each unit, pick the unused clip and the unused
  text of that level that best fit the unit's theme; insert the listening mission as the unit's 3rd mission and the
  reading mission as its 6th (or just before the checkpoint when the unit is shorter); the checkpoint stays last.
  "Fit" = how many distinct stems of the theme's vocab words at that level appear in the clip's lines / the text;
  ties broken by item id. Every clip/text is used at most once per level; when a level runs out (15 units, 30
  clips, 101 texts: it does not today) the unit simply gets none.
- The mixed-themes unit scores against all its tasks' themes together.
- Theme words: `vocab_words` whose `topic_name` equals the unit's theme (task themes use the vocab topic names,
  `docs/library-v1.md`) at the unit's level, as stems (`practice/words.py` `stems`). Units are filled in path order,
  so earlier units get first pick; a unit whose best fit scores zero still gets the next unused item by id (supply is
  ample). *(Builder's call.)*
- A 5-task unit becomes 7 missions: speaking 1–2, listening 3, speaking 4–5, reading 6, checkpoint 7. *(Builder's
  call.)*
- Path view: each mission carries `kind`; listening/reading missions carry `title` (en), `title_ru`/`title_kk`
  (kk falls back to ru), `genre` and `n_questions` instead of the task fields.

### Done, and the path

- New table `comprehension_runs`: `id`, `user_id`, `source` (listening|reading), `item_id`, `mission_id` (nullable),
  `answers` JSONB, `correct`, `total`, `item_hash`, `finished_at`.
- A listening/reading mission is `done` when the learner has a finished comprehension run for that library item
  (keyed by item, like speaking progress is keyed by task, so a new curriculum version keeps it).
- Listening/reading missions count in a unit's `total`/`done` and in level completion like any mission; a unit's
  checkpoint is still its last speaking mission and still passes the unit.
- `now` is the first not-done mission **after the learner's furthest done mission** (not the first not-done
  overall): when a new version inserts listening/reading missions into units a learner already passed, those show
  as `open` (startable, optional) and never pull them back. Before any done mission, `now` is the first mission.
  *(Builder's call, protects existing learners.)*
- A retired clip or text leaves the path like a retired task.
- Starting one is app-only (no mission socket, no catalog lookup); `mission/catalog.py` and detours keep handling
  speaking tasks only and ignore listening/reading missions. `mission_id` in the results is optional and only
  recorded if it is a mission of the published version pointing at that item; otherwise stored as null.

### API

- `GET /v1/comprehension/{source}/{item_id}` → the item for the screen: title(s), genre; for listening `audio_url`
  and `lines` (sent at once; the app reveals them after the last answer); for reading `text_en`, `instruction`,
  `texts`; `questions` with `q_no`, `type`, `type_title` (kk/ru, kk falls back to ru), `prompt`, `mode`
  (choice|type), `options` (`text`, `correct`, `explanation_ru`), `accepted` for typed, `evidence`, and for reading
  `ev_start`/`ev_end`. Retired items 404 `item_not_found`. Never touches quota.
- `POST /v1/comprehension/{source}/{item_id}/results` body `{"answers": [{"q_no": 1, "answer": "…"}],
  "mission_id": "…"?}` → the server marks every answer (`normalise` for typed), stores one finished run, returns
  `{correct, total}`. Every question must be answered (422 otherwise). Shares the `practice_writes_per_user_per_hour` bucket.
  Posting twice adds a second run (a learner may redo a mission); the path needs only one.
  The answers are stored with every run (they always were), and since 8 Dec 2026 the path returns the newest run
  of a done mission as `last_result` (`{run_id, correct, total, answers, finished_at, item_changed}`,
  `docs/curriculum-v1.md`), so the app can show the result again and offer a retry.
- `GET /v1/progress` `skills` gains `listening` and `reading`: `done` (distinct items finished, all time) and
  `recent_score` (share right over the last 5 runs of that skill, repeats included, null before any).
- `GET /v1/progress`: `finished_days` (streaks, week) include days with a finished comprehension run; the mission
  total in history counts them; reminders (`reminders/due.py`) keep checking speaking runs only.
- Account purge erases `comprehension_runs`; `answers` are emptied after 12 months (`docs/retention-v1.md`).

### App

- Path and Бүгін: a listening/reading mission shows with its own chip («Тыңдау» / «Аудирование»,
  «Оқу» / «Чтение») and opens `ComprehensionScreen` instead of the answer screen. The quota chip and sheet never
  appear for them.
- Listening: a player pinned at the top (play/pause, 5 s back, progress bar; audio streamed from `audio_url` with
  just_audio), questions one at a time under it with instant feedback (the right option and `explanation_ru`); after
  the last question: the score, then the transcript with speakers, each question's evidence line marked.
- Reading: the text scrolls above; one question at a time in a card at the bottom; after answering, the evidence is
  highlighted in the text. Matching texts show the A/B/C texts as separate cards.
- Typed gap questions use a text field and the practice `normaliseAnswer`; the server uses `exercises.normalise`
  against `accepted[]`. `match` questions are choice questions (options A/B/C).
- The right answers go to the phone (instant feedback; nothing is gated on score), the stored score is the server's.
- Tapping a transcript line seeks the player to its `start_ms`; an evidence line can be replayed. Audio that fails
  to load shows a retry and the questions stay answerable.
- Leaving mid-mission keeps nothing (the questions are short); results are posted once at the end, retried once on
  failure, and the path refreshes.
- Прогресс: listening and reading lines in the skills section, «N тапсырма · соңғы 5-те 80%».

## Constraints

- No Kazakh explanations exist: kk learners see `explanation_ru` (and the English evidence). Titles fall back to
  ru. tilmate may add kk later and the view will prefer it.
- Audio comes from tilmate's media server (cacheable forever, `?v=`), not ours.
- `just_audio` is already in the app (recorded answers).
- Content changes: the run stores the item's `payload_hash`; a result posted after the item changed is re-marked against the
  current item, and a removed `q_no` is skipped.

## Left to the builder

- Exact screen layout within the app's existing style (practice and answer screen patterns).
- Fit scoring details beyond the rule above.
- Rolling out: a new draft is built and published as usual; old versions keep their speaking-only units.
