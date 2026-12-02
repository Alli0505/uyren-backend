# Listening and Reading Missions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put one listening and one reading mission (tilmate clip/text + its questions, no recording) into every
unit of the path; always free; done when every question is answered; counts for the streak; listening and reading
progress in Прогресс.

**Architecture:** Backend: `missions` can point at a `library_items` row; the draft builder places one clip and
one text per unit by theme fit; `path_for` handles both kinds and the "furthest done" rule; a new
`app/modules/comprehension/` module serves items and marks results into `comprehension_runs`, which also feed
streaks and skills. App: path missions of kind listening/reading open a new `ComprehensionScreen` (no quota gate).

**Tech Stack:** FastAPI, SQLAlchemy async, alembic, Postgres, pytest; Flutter 3.47.7, Riverpod 3, go_router,
just_audio.

**Spec:** `docs/listening-reading-v1.md` (uyren-backend)

## Global Constraints

- Branch `feat/listening-reading` in both repos from `origin/main` (backend 58c7497, app 45acd8d). No commit or PR
  mentions Claude.
- Questions only; never touches quota (`ensureMissionAllowed` is not called; no `mission_runs` row); never needs Plus.
- Done = every question answered, any score. Score never gates.
- Placement in a unit: listening = 3rd mission, reading = 6th, each capped at "just before the checkpoint"; the
  checkpoint (speaking) stays last and still passes the unit. Each clip/text at most once per level.
- `now` = first not-done mission after the learner's furthest done mission; not-done missions before it in unlocked
  units are `open`.
- Streak/week/history totals count comprehension runs; reminders' "spoke today" check stays speaking-only.
- Results: every question answered (else 422), shares `practice_writes_per_user_per_hour`.
- kk falls back to ru for titles and type titles; explanations are `explanation_ru` for both languages.
- Path view for comprehension missions: `type_name_kk` «Тыңдау» / `type_name_ru` «Аудирование» (listening),
  «Оқу» / «Чтение» (reading).
- Backend checks: `uv run pytest`, ruff check + format, mypy no new errors (10 on main). App checks: format,
  analyze, gen-l10n clean, `flutter test --coverage` + `tool/check_coverage.sh` (80%).

## Review Focus

1. A learner mid-path when a new version inserts comprehension missions into units they passed → not pulled back
   → Task 3 `test_inserted_missions_before_the_furthest_done_are_open`.
2. A clip/text retired after publishing → leaves the path, GET 404 `item_not_found` → Task 3
   `test_retired_item_leaves_the_path`, Task 4 `test_retired_item_is_404`.
3. Typed gap answers with case, spaces or a curly apostrophe ("Aren’t") → right → Task 4
   `test_typed_gap_is_marked_like_practice`.
4. Posting results fails twice → the done screen still shows, the path is refreshed, no error UI → Task 7
   `test_post_failure_still_finishes`.
5. Audio fails to load → a retry shows and the questions stay answerable → Task 8
   `test_audio_failure_keeps_questions_answerable`.

---

## Backend (`~/uyren-backend`)

### Task 1: Schema

**Files:**
- Modify: `app/modules/curriculum/models.py` (Mission), `app/modules/account/purge.py`
- Create: `app/modules/comprehension/__init__.py`, `app/modules/comprehension/models.py`,
  `migrations/versions/20261202_e5a7c9b1d3f6_listening_reading.py` (match the repo's migration folder/naming)
- Test: `tests/comprehension/__init__.py`, `tests/comprehension/test_models.py`

**Interfaces:**
- Produces: `Mission.tilmate_task_id: str | None`; `Mission.library_source: str | None`;
  `Mission.library_id: str | None` (composite FK `(library_source, library_id)` → `library_items(source, id)`,
  RESTRICT); kind constants `LISTENING = "listening"`, `READING = "reading"` in `curriculum/models.py`; check
  constraint `ck_missions_target`: `(kind in ('task','checkpoint') and tilmate_task_id is not null and library_id is
  null) or (kind in ('listening','reading') and tilmate_task_id is null and library_source = kind and library_id is
  not null)`. `ComprehensionRun(id uuid, user_id FK users CASCADE, source String(12), item_id String(48),
  mission_id uuid | None FK missions SET NULL, answers JSONB, correct SmallInteger, total SmallInteger, item_hash
  String(64), finished_at timestamptz)`, index `(user_id, source, finished_at)`.

- [ ] **Step 1: Failing tests** — `test_listening_mission_needs_a_listening_item` (kind listening with a task id →
  IntegrityError; with `library_source="reading"` → IntegrityError; with a listening item → ok);
  `test_task_mission_needs_a_task`; `test_comprehension_run_round_trip`; `test_purge_erases_comprehension_runs`
  (the existing purge test's pattern).
- [ ] **Step 2: Run** `uv run pytest tests/comprehension tests/account -q` — Expected: FAIL.
- [ ] **Step 3: Implement** models, migration (column nullable, new columns, FK, check, new table), purge; run
  `uv run alembic upgrade head` on the dev DB.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: missions can point at a listening clip or reading text; comprehension runs`.

### Task 2: Draft builder

**Files:**
- Modify: `app/modules/curriculum/builder.py`, `app/modules/curriculum/service.py` (`create_draft_from_mirror`)
- Test: the existing builder test module (extend) and `tests/curriculum/test_draft_comprehension.py`

**Interfaces:**
- Produces: `MissionPlan(task_id: str | None, type_ord: int, kind: str, library_id: str | None = None)`;
  `UnitPlan.themes: tuple[str, ...]` (the unit's tasks' themes; one for a themed unit);
  `@dataclass(frozen=True) ItemRef(source: str, item_id: str, level: str, stems: frozenset[str])`;
  `def place_comprehension(units: list[UnitPlan], items: list[ItemRef], theme_stems: dict[tuple[str, str],
  frozenset[str]]) -> list[UnitPlan]` (pure; `build_draft` stays as is). `LISTENING_AT = 3`, `READING_AT = 6`.
- Rule: per level, units in path order; per unit, listening then reading: the unused item of that level and source
  maximising `len(item.stems & unit_stems)` (`unit_stems` = union of `theme_stems[(level, t)]` over
  `unit.themes`), ties → smallest `item_id`. Final mission order: speaking missions in order, with the listening
  mission inserted to be the 3rd mission and the reading mission the 6th, each placed no later than directly
  before the checkpoint.
- `create_draft_from_mirror` loads non-retired `listening`/`reading` items (stems of the joined `lines[].text` /
  `text_en`) and theme stems from `vocab_words` (`topic_name`, `level`, `quizzable` not False) via
  `practice.words.stems`, then writes `Mission(kind=…, library_source=kind, library_id=…, tilmate_task_id=None)`.

- [ ] **Step 1: Failing tests** — `test_each_unit_gets_one_clip_and_one_text`;
  `test_positions_three_and_six_checkpoint_last` (7 speaking → `[t,t,L,t,t,R,t,t,cp]`);
  `test_short_unit_puts_reading_before_checkpoint` (5 speaking → `[t,t,L,t,t,R,cp]`);
  `test_two_task_unit_keeps_checkpoint_last` (2 speaking → `[t,L,R,cp]`); `test_best_fit_and_no_reuse_within_a_level`;
  `test_ties_and_zero_fit_take_smallest_id`; `test_mixed_unit_scores_all_its_themes`; `test_runs_out_quietly`
  (more units than clips → later units get no listening); `test_draft_writes_library_missions` (DB).
- [ ] **Step 2: Run** `uv run pytest tests/curriculum -q` — Expected: new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS, existing curriculum tests too.
- [ ] **Step 5: Commit** `feat: the draft builder puts a listening and a reading mission in every unit`.

### Task 3: Path

**Files:**
- Modify: `app/modules/curriculum/service.py` (`path_for`, `_mission_view`), `docs/curriculum-v1.md`
- Create: `app/modules/comprehension/runs.py`
- Test: `tests/curriculum/test_path_comprehension.py`

**Interfaces:**
- Produces: `async def finished_item_ids(session, user_id) -> set[tuple[str, str]]` (source, item_id).
  Comprehension mission view: `{"id", "task_id": None, "kind", "state", "source", "item_id", "title_en",
  "title_kk", "title_ru", "genre", "n_questions", "type_name_kk", "type_name_ru"}`.
- `path_for` outer-joins `TilmateTask` and `LibraryItem`; a target is retired when its task or item is; after
  collecting the visible missions of unlocked units with their done flags: `now` = the first not-done one after the
  last done one (the first one when none done); not-done ones before it → `open`; after it → `locked`; missions in
  locked units → `locked`.

- [ ] **Step 1: Failing tests** — `test_listening_mission_is_now_after_two_done`; `test_finishing_it_moves_now_on`;
  `test_inserted_missions_before_the_furthest_done_are_open`; `test_unit_still_passes_by_its_checkpoint`;
  `test_retired_item_leaves_the_path`; `test_counts_in_unit_total`; `test_view_fields_and_kk_title_falls_back_to_ru`.
- [ ] **Step 2: Run** `uv run pytest tests/curriculum -q` — Expected: FAIL.
- [ ] **Step 3: Implement**; update `docs/curriculum-v1.md` (kinds, placement, now rule).
- [ ] **Step 4: Run** `uv run pytest tests/curriculum tests/progress -q` — Expected: PASS.
- [ ] **Step 5: Commit** `feat: listening and reading missions on the path; never pulled back`.

### Task 4: Comprehension API

**Files:**
- Create: `app/modules/comprehension/views.py`, `marking.py`, `api.py`; register the router where the other
  routers are registered
- Test: `tests/comprehension/test_api.py`, `tests/comprehension/helpers.py` (`listening_row`, `reading_row`,
  `seed_items`)

**Interfaces:**
- Produces: `GET /v1/comprehension/{source}/{item_id}` → view per spec (questions: `q_no`, `type`,
  `type_title_kk`, `type_title_ru`, `prompt`, `mode` choice|type, `options[{text, correct, explanation_ru}]`,
  `accepted`, `explanation_ru`, `evidence`, `evidence_line` (listening), `ev_start`/`ev_end` (reading));
  `POST …/results` body `{"answers": [{"q_no": int, "answer": str}] (max 30), "mission_id": uuid | None}` →
  `{"correct": n, "total": n}`; `def mark(question: dict, answer: str) -> bool` (choice: `normalise` equals a
  correct option's text; type: `normalise` in `accepted`).
- Errors: unknown source, missing or retired item → 404 `item_not_found`; a current `q_no` unanswered → 422
  `answers_incomplete`; unknown `q_no` ignored.

- [ ] **Step 1: Failing tests** — `test_listening_view_has_audio_lines_and_questions`;
  `test_reading_view_has_text_offsets_and_matching_texts`; `test_kk_type_title_falls_back_to_ru`;
  `test_retired_item_is_404`; `test_results_marks_and_stores_a_run` (2 of 3 right → `{correct: 2, total: 3}`, one
  run with `item_hash == payload_hash`); `test_typed_gap_is_marked_like_practice` ("Aren’t " for `aren't`);
  `test_unanswered_question_is_422`; `test_mission_id_kept_only_if_it_points_at_the_item`;
  `test_never_counts_a_mission`; `test_needs_sign_in`.
- [ ] **Step 2: Run** `uv run pytest tests/comprehension -q` — Expected: FAIL.
- [ ] **Step 3: Implement**; add a `docs/api-v1.md` section.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: listening and reading items and their marked results`.

### Task 5: Progress

**Files:**
- Modify: `app/modules/progress/service.py` (`finished_days`, `recent_finished_days`), `app/modules/practice/skills.py`
  (`skills`), `docs/progress-v1.md`, `docs/listening-reading-v1.md` (Status: built)
- Create: `app/modules/comprehension/skills.py`
- Test: `tests/comprehension/test_progress.py`

**Interfaces:**
- Produces: `async def comprehension_skill(session, user_id, source: str) -> dict` → `{"done": int,
  "recent_score": float | None}`; `skills()` also returns `listening` and `reading`.

- [ ] **Step 1: Failing tests** — `test_a_reading_day_keeps_the_streak`; `test_week_and_totals_count_comprehension`;
  `test_reminder_still_sees_no_speaking_today`; `test_skill_done_counts_distinct_items`;
  `test_recent_score_over_last_five_runs_with_repeats`; `test_skill_empty_is_zero_and_null`.
- [ ] **Step 2: Run** `uv run pytest tests/comprehension tests/progress tests/reminders -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full backend checks — Expected: green, mypy 10.
- [ ] **Step 5: Commit** `feat: listening and reading keep the streak and show in progress`.

## App (`~/uyren-mobile`)

### Task 6: Models and repository

**Files:**
- Modify: `lib/features/path/data/path_models.dart` (`PathMissionKind` + `listening`, `reading`;
  `PathMission.source`, `itemId`, `isComprehension`), `lib/features/practice/data/practice_models.dart`
  (`Skills.listening`, `Skills.reading`: `ComprehensionSkill(done, recentScore)`)
- Create: `lib/features/comprehension/data/comprehension_models.dart`, `comprehension_repository.dart`
- Test: `test/features/comprehension/comprehension_models_test.dart`, path model test extension

**Interfaces:**
- Produces: `ComprehensionSource { listening, reading }`; `ClipLine(n, name, text, startMs, endMs)`;
  `MatchText(key, text)`; `ComprehensionQuestion(qNo, type, typeTitleKk, typeTitleRu, prompt, mode: QuestionMode
  {choice, type}, options: List<ComprehensionOption(text, correct, explanationRu)>, accepted, explanationRu,
  evidence, evidenceLine?, evStart?, evEnd?)` with `bool check(String answer)` (practice `normaliseAnswer`);
  `ComprehensionItem(source, id, titleEn, titleKk, titleRu, genre, audioUrl?, lines, textEn?, instruction?, texts,
  questions)` with `title(lang)`; `ComprehensionRepository.item(source, id)`,
  `.postResults(source, id, Map<int, String> answers, {String? missionId}) → Future<ComprehensionScore(correct,
  total)>`.

- [ ] **Steps:** failing parse tests (listening; reading with matching texts; typed gap `check("Aren’t ")`;
  unknown kind → task; comprehension path mission fields; skills with/without listening) → run (FAIL) → implement
  → run (PASS) → commit `feat: listening and reading models`.

### Task 7: Controller

**Files:**
- Create: `lib/features/comprehension/application/comprehension_controller.dart`, `comprehension_providers.dart`
- Test: `test/features/comprehension/comprehension_controller_test.dart`

**Interfaces:**
- Produces: `comprehensionControllerProvider` (autoDispose family on `ComprehensionArgs(source, itemId,
  missionId?)`); phases `loading, loadFailed, answering, posting, done`; state `index`, `answers: Map<int,String>`,
  `lastResult: bool?`, `score`, `postFailed`; methods `answer(String)` (once per question; sets feedback), `next()`,
  `reload()`. After the last `next()`: `posting` → POST (one retry on ApiError) → `done` with the server score, or
  on failure `done` with the phone's count and `postFailed: true`.

- [ ] **Steps:** failing tests `test_loads_into_answering`, `test_answer_gives_feedback_once`,
  `test_last_next_posts_all_answers`, `test_post_failure_still_finishes`, `test_load_failure_can_retry` → run (FAIL)
  → implement → run (PASS) → commit `feat: listening and reading controller`.

### Task 8: Screens, routing, Прогресс

**Files:**
- Create: `lib/features/comprehension/audio/clip_player.dart` (`ClipPlayer`: `load(url)`, `play`, `pause`,
  `seek(Duration)`, `positionStream`, `duration`, `dispose`; `JustAudioClipPlayer`; `clipPlayerProvider`),
  `lib/features/comprehension/presentation/comprehension_screen.dart`, `widgets/clip_player_bar.dart`,
  `widgets/question_card.dart`, `widgets/reading_text.dart`, `widgets/transcript.dart`
- Modify: `lib/core/router/routes.dart` (`Routes.comprehension(source, id, {missionId})` →
  `/comprehension/{source}/{id}?mission=`), the router, `redirect.dart` allowlist (`/comprehension/`),
  `lib/features/path/presentation/open_mission.dart` (`openPathMission(context, ref, PathMission)`: comprehension →
  push the route without the quota gate, then invalidate path and progress; otherwise `openMission`),
  `path_screen.dart`, `today_tab.dart`, `progress_cards.dart` (listening/reading lines), l10n kk/ru
- Test: `test/features/comprehension/comprehension_screen_test.dart`, path/today/progress test extensions

- l10n: `comprehensionNext` «Келесі»/«Дальше», `comprehensionFinish` «Аяқтау»/«Завершить», `comprehensionScore`
  «{correct}/{total} дұрыс»/«{correct} из {total} верно», `comprehensionTranscript` «Аудио мәтіні»/«Текст аудио»,
  `comprehensionAudioFailed` «Аудио ашылмады»/«Аудио не загрузилось», `skillListening` «Тыңдау»/«Аудирование»,
  `skillReading` «Оқу»/«Чтение», `skillComprehensionLine` «{done} тапсырма · соңғы 5-те {score}%»/
  «{done} заданий · за последние 5: {score}%».

- [ ] **Step 1: Failing widget tests** — `test_listening_shows_player_and_first_question`;
  `test_choice_feedback_shows_explanation_never_red`; `test_typed_gap_field`;
  `test_reading_highlights_evidence_after_answer`; `test_matching_texts_show_as_cards`;
  `test_done_shows_score_and_transcript`; `test_tapping_a_line_seeks`; `test_audio_failure_keeps_questions_answerable`;
  `test_path_opens_comprehension_without_the_quota_gate`; `test_progress_shows_listening_and_reading`.
- [ ] **Steps 2–4:** run (FAIL) → implement → full app checks green.
- [ ] **Step 5: Commit** `feat: listening and reading mission screens`.

### Task 9: Live check

- [ ] Run the migration on the dev DB, build and publish a new draft, restart the API on :8105 from the branch,
  build the app for the simulator: a unit shows listening 3rd and reading 6th; listening plays, questions give
  feedback, the transcript seeks; reading highlights evidence; with the quota used they still open; finishing moves
  `now` on; Прогресс shows the lines and today counts for the streak. Fix anything found test-first.
