# Writing missions v1

Status: built, 2 Dec 2026 (backend `app/modules/writing/`, mirror in `app/modules/content/`; app in uyren-mobile
`lib/features/writing/`). Project 4 of 4 in "the other skills around speaking" (after the fix loop,
`docs/practice-v1.md`; Get ready, `docs/get-ready-v1.md`; listening and reading, `docs/listening-reading-v1.md`).

## Why

Uyren is for getting better at speaking; writing supports it and matters in its own right, with its own progress in
Прогресс, on the same subscription (owner). tilmate has 284 writing tasks (19 text types, A1–C1, about 57 a level),
each with a model answer, a 6-point rubric and a report format (`~/Documents/API_WRITING_SPEAKING_RU.md` §4). tilmate
expects the app's own server to grade: "the prompt and level descriptors are ours (tilmate's), later; build the model
call as a separate module for now". This project puts writing tasks into the path as missions, graded by AI on our
server, with tilmate's report.

## Goals

- Every unit of the path gets one writing mission, chosen to fit the unit's theme and level.
- A writing mission: the task card, an editor with a word counter, send, a short wait, then tilmate's report (score
  out of 6, band, four criteria, corrections underlined in the learner's own text, praise, next steps, an improved
  version).
- After the first graded attempt: the model answer opens, and "Fix and send again" starts a new attempt from the
  learner's last text; the report shows the change since last time.
- Corrections with a grammar topic link to the existing grammar practice ("Практика").
- Прогресс shows writing progress.

## Non-goals (v1)

- tilmate's grading prompt and level descriptors (not written yet on their side; ours stands in, swappable).
- Free writing practice outside the path, or a writing task list by type (tilmate's §4.2 list screen; later).
- Tablet two-pane report layout (phone only in v1).
- Writing mistakes in the spoken warm-up (the warm-up is "say it again"; writing corrections feed grammar practice
  only).
- Human review of `unsafe` attempts (stored and flagged; no review tool yet).
- Speaking inside writing missions, or handwriting/photo input.

## Anti-goals

- Never red, never a sad face, never "wrong!": tilmate's and the owner's tone rules (positive first, the next goal
  instead of a verdict).
- Never charge a learner for an attempt that was not graded (too short, copied, not English).
- Never let the model's output reach the learner unchecked: every span, score and topic is re-validated.
- Never put the learner's text into the instructions: it goes to the model as fenced data.

## Decisions taken with the owner

- Grading: write our own prompt now, to tilmate's rubric and report format, in one swappable module; tilmate's prompt
  replaces it when ready (owner: "Write our own now").
- Quota: every graded attempt is a mission. A free learner gets one mission a day, writing or speaking; a rewrite is a
  new attempt and waits for the next day (owner: "Every attempt counts").
- Plus: at most 10 graded writing attempts a day (my call, stated to the owner; a cost guard, setting
  `UYREN_PLUS_WRITING_PER_DAY`).
- Approach: a writing module of its own (owner: "Yes, own module"; see Approaches).

## Approaches considered

1. **A module of its own (chosen).** `writing_attempts` table as tilmate's guide suggests, its own grading job and
   report endpoint, tilmate's report shape as is. Shares the grader plumbing (Anthropic client, safety check, span
   helpers, the arq worker) and the daily-mission check, which learns to count writing attempts.
2. Writing as a kind of mission run (`mission_runs` + `mission_turns` with text instead of audio). Reuses the quota
   claim and report table, but the speaking report shape, pipeline steps (transcribe, pronunciation) and every
   reader of runs would need "unless it's writing" cases.
3. Writing outside the path, as a separate list. Simplest, but the owner wants the skills mixed into the path.

## What exists to build on

- Content mirror (`docs/curriculum-v1.md`): `tilmate_tasks` for speaking, synced when `speaking_version` changes,
  retire-not-delete, a sync that would retire over a fifth is refused.
- Curriculum: missions of kind `task | checkpoint | listening | reading`; draft builder places one listening (3rd)
  and one reading (6th, or before the checkpoint) per unit by theme-word fit (`curriculum/builder.py`
  `place_comprehension`); path "now" rule: missions before the furthest done one are `open` only for
  listening/reading.
- Assessment (`app/modules/assessment/`): `ClaudeGrader` (Sonnet, `beta.messages.parse` structured output, fenced
  input, re-validation), `StubGrader` when no key, `safety.contains_profanity`, `spans.utf16_index`, arq queue +
  `sweep_stuck` sweeper, bands 5.4/4.5/3.6.
- Quota (`billing/quota.py`): `counted_today` over `mission_runs.counted_at`, `slots_used`, `claim` under a row lock
  on the learner; HTTP refusal `402 quota_exceeded` (answers upload).
- Practice: `GET /v1/practice/grammar/{topic_id}`; topic mastery drops back when a report correction names the topic.
- Library copy: 187 grammar topics (`topic_id` validation), vocab words by theme (fit scoring).

## Design

### Content (module `content`, mirror of tilmate writing)

- New table `writing_tasks` (id `W-…`, level, type, type_ord, title, status, payload JSONB = the task row, `model`
  JSONB = the `writing_models` row or null, source version, synced_at, retired_at). Synced when `writing_version`
  changes, with the same safety rules as speaking; models fetched in the same sync.
- Reference data (`writing_criteria`, `writing_rubric`, `writing_bands`) is stored with the version in one
  `writing_reference` row (JSONB) and read by the grader and report.
- Until api.tilmate.kz is reachable from here: a committed fixture (`app/modules/writing/fixtures/sample.json`) with
  a few tasks per level, their models, and our best reading of the rubric (20 sub-criteria; only the codes the guide
  names are certain: C1, C5, O5, V2, V3, G2, G3, G4). `scripts.content writing --fixture` loads it into dev; tests
  use it. A real sync replaces it. *(Builder's call.)*
- `UYREN_TILMATE_PUBLISHED_ONLY=true` (prod) takes only `status=published`, as for speaking.

### Curriculum

- `missions.kind` gains `writing`; new nullable `writing_task_id` (FK to `writing_tasks`, RESTRICT). The check
  constraint gains: `writing` has a writing task and nothing else; other kinds have no writing task.
- Draft builder: after listening/reading are placed, each unit gets the unused writing task of its level that best
  fits its theme (same fit rule as listening/reading, over `title_en`, `prompt_en`, `points_en`, `phrases`), placed
  just before the checkpoint. Each task at most once per level; a level that runs out leaves the unit without one
  (57 tasks, ~15 units: it does not). *(Builder's call.)*
- A writing mission is in the strict order like a speaking mission (it is a real mission and uses the day's slot);
  the furthest-done rule that makes earlier listening/reading missions `open` also covers writing, so a new version
  never pulls a learner back.
- Done = the learner has a `graded` attempt on that writing task (keyed by task, like speaking).
- Older app builds read an unknown mission kind as a speaking task. So the app sends `X-Uyren-Kinds: writing`
  (a list, for later kinds too) on `GET /v1/path` and Бүгін; for a client that does not, writing missions are left
  out of its path entirely (not shown, not in `total`/`done`, never blocking). *(Builder's call.)*
- (8 Dec 2026) The path's writing missions also carry `max_total` (6.0: the writing scale is tilmate's and did not
  change when speaking went to 10) and `last_attempt_id` (the newest graded text, to open its report from a done
  mission; `docs/curriculum-v1.md`). `skills.writing` in `GET /v1/progress` says `max_total: 6.0`.
- Path view: `kind: writing`, `title` (en), `type_kk`/`type_ru`, `words_min`/`words_max`, and `best_total` once
  graded.

### Attempts and quota

- New table `writing_attempts`: id (client-made UUID, idempotent), user_id, task_id, mission_id (nullable, as
  comprehension), text (exactly as sent), lang (en|kk|ru, the report language; default en), pasted_chars, status
  (`queued | grading | graded | too_short | off_topic | not_english | copied | unsafe | failed`), word_count,
  report JSONB, total, band, grader (e.g. `uyren-prompt-v1`, `stub-v1`), counted_at, tries, created_at, graded_at.
- When tilmate's prompt replaces ours, old reports stay as they are: no re-grading, still in `history`, best and
  recent totals. `grader` on each attempt keeps the option to filter later. *(Builder's call.)*
- On `POST`, before anything is stored as counted, the checks that need no AI run in the request:
  - `too_short`: fewer words than 30 % of `words_min` (word = `[A-Za-z0-9]+(['’-][A-Za-z0-9]+)*`).
  - `not_english`: fewer than half the letters are Latin, or fewer than half the words are English-looking
    *(heuristic is the builder's call)*.
  - `copied`: names, places and numbers masked in both texts, the task's `phrases` removed, then the share of the
    learner's 4-word sequences found in the model answer ≥ 30 % (setting `UYREN_WRITING_COPY_THRESHOLD`).
  - `unsafe` (profanity in the learner's text, `safety.contains_profanity`) is also caught here, before any slot.
  - Such an attempt is stored with its status, is not counted, and the response says so at once.
- Otherwise the attempt is **claimed** like a speaking run: learner row locked, today's counted missions checked, then
  `counted_at` stamped, in one transaction.
  - Free: `counted_today` now returns speaking runs **and** counted writing attempts; each counted writing attempt
    uses one slot. No slot → `402 quota_exceeded`, nothing stored.
  - Plus: counted writing attempts today < 10, else `429 writing_limit` (copy: "10 texts a day — come back
    tomorrow").
  - `quota_json` (`GET /v1/billing/status` and wherever it appears) counts both.
  - The speaking socket's `allows`/`claim` see writing attempts through the same `counted_today`.
- A counted attempt stays counted whatever the model says (`off_topic`, `unsafe`: the model was paid for). An attempt
  that ends `failed` (grader down after all retries) is un-counted (`counted_at` cleared) so the learner may send
  again. *(Builder's call.)*

### Grading (module `writing`, job `grade_writing`)

1. The job loads the attempt, task, model answer and reference data; marks it `grading`.
2. `WritingGrader` port: `StubWritingGrader` (no key: deterministic, points covered by keyword match, D
   sub-criteria 0.2, no corrections) and `ClaudeWritingGrader` (key set: `UYREN_GRADER_MODEL`, structured output).
3. Our prompt (`app/modules/writing/prompt.py`, one file, swappable for tilmate's): the task (prompt, points, reader,
   register, conventions, word range, level), short level descriptors A1–C1 (ours, until tilmate's), the rubric's D
   sub-criteria with what 0.3/0.2/0.1/0 mean, the output schema, the report language, and the learner's text fenced
   as data (angle brackets neutralised). The model returns: `off_topic`/`unsafe` flags; points covered; D scores with
   reasons; per sentence of the body (greeting, closing and signature excluded) the worst error of each kind (none /
   minor / serious / meaning lost) for O5, V2, V3, G2, G3; corrections (quote, suggestion, type, sub, severity,
   explanation, `topic_id` from the offered list or null); praise; summary; strengths; priorities; improved text.
4. Code computes the M sub-criteria exactly as §4.3 says: C1 = 0.3 × covered/all; C5 from the word count (in range up
   to 130 % of max 0.3; above 0.2; below min 0.3 × (words − ½min)/(½min), floor 0); O5/V2/V3/G2/G3 = 0.3 × (R − 0.50)
   / 0.45 clamped, R = mean of sentence weights 1/0.5/0.2/0; G4 from topics with ≥ 2 corrections (0 → 0.3, 1 → 0.2,
   2 → 0.1, 3+ → 0). Rounding to 0.01 per sub-criterion; criteria and total are sums; band from total.
5. Validation before storing (§4.3): D scores only 0/0.1/0.2/0.3 (else the nearest); each correction and praise is
   located in the text by its quote (`text[start:end] == original`, UTF-16 positions, first free match), unlocated
   ones dropped; no overlaps (praise yields to a correction); `topic_id` must be one offered (else null); at most 12
   corrections; every feedback string passes the profanity check (else the job retries).
6. `off_topic` or `unsafe` from the model (or profanity in the learner's text: `unsafe`) → that status, no scores.
7. Stored as tilmate's §4.4 JSON (`status`, `task_id`, `level`, `lang`, `word_count`, `sentence_count`,
   `max_total`, `total`, `band`, `band_label`, `scores`, `summary`, `criteria`, `strengths`, `corrections`,
   `praise`, `priorities`, `improved_text`), plus `grader` and `provisional: true` while our prompt stands in.
   `history` is added when the report is read.
8. Corrections with a `topic_id` move topic mastery back exactly like a speaking report correction does.
9. Retries and the sweeper as for speaking runs (4 tries, backoff), then `failed`.

### API

- `GET /v1/writing/{task_id}` → the task card (title, type kk/ru, prompt, points, reader, register, conventions,
  word range, summary kk/ru, phrases), `model` (text + notes kk/ru) only when the learner has a graded attempt on it,
  `attempts` (id, status, total, band, created_at; newest first), `last_text` (for "Fix and send again"). Retired
  task: `404 task_not_found`.
- `POST /v1/writing/{task_id}/attempts` body `{"attempt_id", "text", "lang", "pasted_chars"?, "mission_id"?}` →
  `202 {attempt_id, status: "queued"}`, or `200 {attempt_id, status: "too_short" | "not_english" | "copied"}`.
  Text at most 4 000 characters and 3 × `words_max` words (`422 text_too_long`). Same `attempt_id` again returns the
  stored attempt (no second claim). `402 quota_exceeded`, `429 writing_limit` as above. Rate limit: the
  practice write bucket.
- `GET /v1/writing/attempts/{attempt_id}` → `{status, report?}`; the app polls (every 2 s, up to 60 s, then "we'll
  keep checking", the report shows on return). `history` = totals of the learner's earlier graded attempts on the
  task, oldest first.
- `GET /v1/progress` `skills.writing`: `done` (distinct tasks graded) and `recent_total` (mean total of the last 5
  graded attempts, null before any).
- `finished_days` (streak, week) and history totals include days with a graded writing attempt. Reminders: a counted
  writing attempt today counts as today's mission (the learner used their slot; no "speak today" nudge).
- Account purge erases `writing_attempts`; after 12 months only scores are left, and the attempt answers
  `content_erased: true` (`docs/retention-v1.md`).

### App (uyren-mobile)

- Path and Бүгін: a writing mission shows with its own chip («Жазу» / «Письмо») and pen icon and opens
  `WritingScreen`. Free learners who used today's mission see the existing quota sheet when they press Send (not when
  they open the card: reading the card is free).
- Card: prompt (large), «Аудармасы» / «Перевод» toggle for `summary`, points as tick-able rows (for the learner
  only), «Кімге / Кому», «Стиль», «Рәсімдеу / Оформление», word range.
- Editor: English text field, word counter (grey below min, green in range, orange above 130 % of max; never red),
  phrase chips that insert at the cursor, draft kept on the phone per task until a graded attempt, Send enabled
  from 30 % of min. Large pastes are counted into `pasted_chars`.
- Waiting: «Мәтінді тексеріп жатырмыз…» / «Проверяем ваш текст…».
- Report (phone, my call; tilmate leaves it to us): total «4,41 / 6 · Почти B1» with the band's cheer line and
  «▲ +0,5» from history; summary and strengths (green card); four criterion tiles in tilmate's colours (content blue,
  organisation magenta, vocabulary violet, grammar orange) opening their sub-criteria and lost points; the learner's
  text with wavy underlines in the criterion colour and green praise highlights, tap → suggestion, explanation,
  «Практика» (grammar set by `topic_id`); «Келесі қадам» priorities with «Практика»; «Жақсартылған нұсқа» improved
  text; the model answer (after the first graded attempt); «Түзетіп, қайта жіберу» / «Исправить и отправить снова».
- Non-graded statuses: short neutral messages (too short: how many more words; copied: «Өз сөзіңізбен жазыңыз» /
  «Напишите своими словами»; not English; off topic: names the task; unsafe: neutral), text kept in the editor.
- Decimal comma, no trailing zeros (1,25 · 0,9 · 6), in both languages.
- Прогресс: a writing line in «Дағдылар», «N мәтін · орташа 4,2 / 6».

## Constraints

- api.tilmate.kz resets TLS from this Mac: real tasks, models and rubric names are unverified; the fixture stands in.
- No Anthropic key yet: the stub grader runs in dev; the Claude path is covered by tests with a fake client only.
- tilmate's rubric reading is partial (8 of 20 codes named in the guide); D sub-criteria names come from
  `writing_rubric` at sync.
- Learners' texts are personal data (minors from 13): stored in KZ, deletable, sent to the AI vendor as data under
  the existing consent; the cross-border question is the owner's, as for speaking.
- Cost: one Sonnet call per counted attempt (~2–4k tokens in, ~2k out); the Plus cap bounds it.

## Left to the builder

- Fixture contents and the stub grader's exact numbers.
- The `not_english` heuristic and name/place masking for the copy check.
- Prompt wording and level descriptors (ours, provisional, one file).
- Screen layout within the app's existing style; polling details.
- Rolling out (builder's call): the code ships dark. The fixture loads only outside prod (refused when
  `UYREN_TILMATE_PUBLISHED_ONLY=true`). No published curriculum version has writing missions until a real sync
  brings published tilmate writing tasks; then a new draft is built and published as usual. This project is done
  when it is merged and checked on dev with the fixture and the stub grader.
