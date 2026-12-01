# Practice v1 (fix loop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a speaking report, the learner practises the grammar topic behind each mistake, keeps the report's
words in a personal list, reviews both in one daily warm-up, and sees grammar and vocabulary progress in Прогресс.

**Architecture:** A new backend module `app/modules/practice/` serves exercise sets from the `library_items` copy,
re-marks answers on the server, keeps topic mastery and a learner word list, and extends `GET /v1/warmup` and
`GET /v1/progress`. The app gets a `lib/features/practice/` feature (exercise player, topic list) and extends the
report, warm-up and Прогресс screens. No AI calls anywhere.

**Tech Stack:** Backend FastAPI, SQLAlchemy async, Postgres, alembic, pytest (`~/uyren-backend`). App Flutter 3.47.7,
Riverpod 3, go_router, dio (`~/uyren-mobile`).

**Spec:** `docs/practice-v1.md` (approved 1 Dec 2026). Read it before any task.

## Global Constraints

- Branch `feat/practice` in both repos, from `main` (backend `3dbdb37`, app `7a414dc`).
- No AI or vendor calls; everything is marked from `library_items` payloads.
- Practice and warm-up never count against the daily mission quota and never need Plus.
- Server marks are the truth for progress; the phone's marks are for speed only.
- Learner level for practice = `placement.service.stored_level(session, user_id) or "A1"`.
- Topic set: 5 exercises; warm-up mini-set: 3 exercises, once per Almaty day (`progress.days.local_day`).
- Topic access: topic level ≤ learner level + 1 (in `LEVEL_ORDER`), else `404 topic_not_found`.
- Mastery: ≥ 8 correct of the last 10 attempts, on ≥ 2 different Almaty days. A later speaking correction on a
  mastered topic sets it back to `practising` and clears its recent results. Warm-up fix self-grades never count.
- Word review steps reuse `review.warmup.RIGHT_WAITS` (3, 7, 21 days) and `AGAIN_WAIT` (1 day); a new word's first
  review is 1 day after it is added; `known_at` is set by "right" at the last step.
- Warm-up: ≤ 3 fixes (unchanged), ≤ 5 due words, ≤ 1 grammar mini-set; `due` counts fixes + words + 1 if today's
  mini-set is open.
- Прогресс grammar headline: current level only (`mastered`/`total`), plus `earlier_mastered` for lower levels.
- kk/ru everywhere; kk content only when the item is `kk_ready`, else the ru variant; tone rules: no red.
- Account purge erases `practice_sets`, `practice_attempts`, `topic_progress`, `learner_words`.
- Writes are rate-limited with a new setting `practice_writes_per_user_per_hour = 120`.
- No Claude attribution in commits or PRs.

## Review Focus

1. **A library item retired or changed between `GET` set and `POST` results** → the item is skipped (not stored,
   not counted), the rest are marked. Test in Task 4.
2. **A topic with fewer offered items than the set size, or all answered in the last 14 days** → the set falls back
   to recently answered items, and only a topic with zero offered items gives `404 no_items`. Test in Task 3.
3. **An answer sent in kk for an item that is not `kk_ready`** → marked against the ru variant. Test in Task 2.
4. **Results posted twice at once (double tap, retry after a lost response)** → one set of attempts, the same
   summary both times. Test in Task 4.
5. **The learner's level changes** → the next day's warm-up and Прогресс use the new level; an open mini-set from an
   earlier day is never served again. Test in Task 6 and Task 7.

---

## Backend (`~/uyren-backend`)

### Task 1: Tables, migration, purge

**Files:**
- Create: `app/modules/practice/__init__.py`, `app/modules/practice/models.py`
- Create: `migrations/versions/20261201_c3e5a7b9d1f4_practice.py`
- Modify: `migrations/env.py` (import practice models), `app/main.py` (import models), `app/modules/account/purge.py`,
  `app/core/config.py` (`practice_writes_per_user_per_hour: int = 120`)
- Test: `tests/practice/__init__.py`, `tests/practice/test_models.py`, `tests/account/test_purge.py` (extend)

**Interfaces:**
- Produces (SQLAlchemy models in `app/modules/practice/models.py`):
  - `PracticeSet` (`practice_sets`): `id: UUID` pk, `user_id` FK users cascade, `kind: str` (`"topic"|"warmup"`),
    `topic_id: str(24)`, `item_ids: list[str]` (ARRAY String), `day: date | None` (warm-up only), `created_at`,
    `posted_at: datetime | None`, `summary: dict | None` (JSONB). Partial unique index
    `(user_id, day) WHERE kind = 'warmup'`.
  - `PracticeAttempt` (`practice_attempts`): `id` pk, `set_id` FK practice_sets cascade, `user_id`, `item_id: str`,
    `topic_id: str`, `correct: bool`, `at: datetime`. Index `(user_id, topic_id, at)`, unique `(set_id, item_id)`.
  - `TopicProgress` (`topic_progress`): pk `(user_id, topic_id)`, `state: str` (`practising|mastered`),
    `recent: list[dict]` JSONB (`[{"ok": bool, "day": "YYYY-MM-DD"}]`, newest last, ≤ 10), `mastered_at`,
    `updated_at`.
  - `LearnerWord` (`learner_words`): `id: UUID` pk, `user_id`, `word_id: str`, `source: str`, `seen_at`,
    `used_at | None`, `known_at | None`, `step: int` (0..3), `next_review_at`, unique `(user_id, word_id)`,
    index `(user_id, next_review_at) WHERE known_at IS NULL`.

- [ ] **Step 1:** Write `test_practice_tables_round_trip` (insert one row of each model, read back) and extend the
  purge test: `test_purge_erases_practice_rows` asserts the four tables hold no rows for the purged user.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice/test_models.py tests/account -q` → FAIL (no module).
- [ ] **Step 3:** Add the models, the migration (hand-written, matching models), the imports, the purge deletes
  (practice_attempts and practice_sets before users; topic_progress; learner_words) and the setting.
- [ ] **Step 4:** Run the tests above → PASS; `.venv/bin/alembic upgrade head && .venv/bin/alembic check` → no diff.
- [ ] **Step 5:** Commit `feat: practice tables (sets, attempts, topic progress, learner words)`.

### Task 2: Exercise view and marking

**Files:**
- Create: `app/modules/practice/exercises.py`
- Test: `tests/practice/test_exercises.py`, `tests/practice/fixtures.py` (one payload per format, copied from the
  dev DB shapes listed in the spec: `en_to_ru`, `ru_to_en`, `gap_choice`, `judge`, `find_mistake`, `type_form`)

**Interfaces:**
- Produces:
  - `Lang = Literal["kk", "ru"]`
  - `def exercise_view(item_id: str, payload: dict) -> dict` → `{"id", "format", "typed": bool, "ru": Variant,
    "kk": Variant | None}` where `Variant = {"prompt": str, "options": [{"text", "correct": bool, "explanation",
    "rule"}], "accepted": [str]}`; `kk` is None unless `payload["kk_ready"]`. `typed` = format is `type_form`.
  - `def is_correct(payload: dict, lang: Lang, answer: str) -> bool`
  - `def normalise(text: str) -> str` (trim, collapse spaces, casefold, `’`/`‘` → `'`)

- [ ] **Step 1:** Write tests:
  - `test_view_has_ru_and_kk_variants_when_kk_ready`, `test_view_kk_is_none_when_not_kk_ready`
  - `test_choice_answer_marked_by_option_text` (correct option → True; another option → False)
  - `test_typed_answer_accepts_answer_and_accepted_after_normalising` (`"  i’M   going "` vs `"I'm going"` → True)
  - `test_kk_answer_on_item_without_kk_is_marked_against_ru` (Review Focus 3)
  - `test_unknown_answer_is_wrong`
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice/test_exercises.py -q` → FAIL.
- [ ] **Step 3:** Implement the three functions. Choice formats: correct when `normalise(answer)` equals the
  normalised text of an option with `is_correct` in that language's options (`options` for ru, `options_kk` for kk);
  typed: equals `answer`/`answer_kk` or any of `accepted`/`accepted_kk` (ru lists when the kk list is missing).
- [ ] **Step 4:** Run the tests → PASS.
- [ ] **Step 5:** Commit `feat: practice exercise view and server-side marking`.

### Task 3: Topic sets (`GET /v1/practice/grammar/{topic_id}`)

**Files:**
- Create: `app/modules/practice/sets.py`, `app/modules/practice/api.py`
- Modify: `app/main.py` (include `practice_api.router`)
- Test: `tests/practice/helpers.py` (seed topics/items into `library_items`; a learner with a level),
  `tests/practice/test_sets.py`

**Interfaces:**
- Consumes: Task 2 `exercise_view`; `library.repository.LEVEL_ORDER`; `placement.service.stored_level`.
- Produces:
  - `TOPIC_SET_SIZE = 5`, `WARMUP_SET_SIZE = 3`, `RECENT_DAYS = 14`
  - `async def learner_level(session, user_id) -> str`
  - `async def topic_or_404(session, topic_id: str, level: str) -> LibraryItem` (`AppError("topic_not_found", 404)`)
  - `async def new_set(session, user_id, topic_id: str, size: int, kind: str, now: datetime, day: date | None = None)
    -> PracticeSet` (raises `AppError("no_items", 404)` when the topic has no offered items)
  - `def set_view(s: PracticeSet, topic: LibraryItem, items: list[LibraryItem]) -> dict` →
    `{"set_id", "topic": {"id", "level", "name_kk", "name_ru"}, "items": [exercise_view…]}`
  - Route `GET /v1/practice/grammar/{topic_id}` → `envelope(set_view(...))`

- [ ] **Step 1:** Write tests:
  - `test_set_has_five_offered_items_easy_first_and_mixed_formats` (≤ 2 per format, `difficulty` ascending)
  - `test_items_answered_in_last_14_days_are_skipped_when_enough_others`
  - `test_small_or_recently_done_topic_falls_back_to_recent_items` and `test_topic_without_items_is_no_items_404`
    (Review Focus 2)
  - `test_topic_two_levels_above_is_404_one_above_is_allowed`
  - `test_unknown_topic_is_404`, `test_signed_out_is_401`
  - `test_retired_items_are_never_served`
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice/test_sets.py -q` → FAIL.
- [ ] **Step 3:** Implement. Selection: offered, not retired, in topic; prefer items with options; take round-robin
  across formats ordered by `difficulty` then a random tiebreak; exclude item ids attempted by the learner within
  `RECENT_DAYS` unless fewer than `size` remain, then fill from those.
- [ ] **Step 4:** Run the tests → PASS.
- [ ] **Step 5:** Commit `feat: grammar practice sets by topic`.

### Task 4: Results and topic mastery

**Files:**
- Create: `app/modules/practice/mastery.py`
- Modify: `app/modules/practice/api.py`, `app/modules/practice/sets.py`, `app/modules/assessment/pipeline.py`
- Test: `tests/practice/test_results.py`, `tests/practice/test_mastery.py`

**Interfaces:**
- Consumes: Task 2 `is_correct`; Task 3 sets.
- Produces:
  - `MASTERY_WINDOW = 10`, `MASTERY_RIGHT = 8`, `MASTERY_DAYS = 2`
  - `def apply_results(row: TopicProgress | None, results: list[bool], day: date, now) -> TopicProgress` (pure on
    the row's fields; returns the updated or new row)
  - `async def knock_back(session, user_id, topic_ids: set[str], now) -> None` (mastered → practising, `recent`
    cleared, `mastered_at` None; other rows untouched)
  - `async def post_results(session, user_id, set_id: UUID, answers: list[Answer], now) -> dict` where
    `Answer = {item_id: str, lang: Lang, answer: str}`; returns `{"correct", "total", "topic": {"id", "state"}}`
  - Route `POST /v1/practice/grammar/{set_id}/results` body `{"answers": [Answer]}`, rate limit `practice`
    (`practice_writes_per_user_per_hour`), `404 set_not_found` for another learner's set

- [ ] **Step 1:** Write tests:
  - mastery (pure): `test_eight_of_last_ten_on_two_days_masters`, `test_eight_right_on_one_day_does_not_master`,
    `test_only_last_ten_count`
  - `test_results_are_marked_on_server_and_stored` (phone claims right, server says wrong → stored wrong)
  - `test_resend_returns_same_summary_and_stores_once` and `test_two_posts_at_once_store_one_set_of_attempts`
    (Review Focus 4; `asyncio.gather` two posts)
  - `test_retired_item_is_skipped_not_counted` (Review Focus 1)
  - `test_answers_for_items_outside_the_set_are_ignored`, `test_other_learners_set_is_404`
  - `test_speaking_correction_knocks_back_a_mastered_topic_and_restarts_it` (call `assess_run` path with a
    correction carrying that `topic_id`, then one right attempt does not re-master)
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice/test_results.py tests/practice/test_mastery.py -q` → FAIL.
- [ ] **Step 3:** Implement. `post_results` locks the set row (`with_for_update`); if `posted_at` is set, return
  `summary`; else mark each answer whose `item_id` is in `item_ids` against the current library payload (skip
  retired/missing), insert attempts, update `topic_progress` with `apply_results`, set `posted_at` and `summary`,
  commit. Wire `knock_back` in `assessment/pipeline.py` right after the new `Mistake` rows are added (topic ids of
  corrections with a topic).
- [ ] **Step 4:** Run the tests → PASS, plus `.venv/bin/pytest tests/assessment -q` → PASS.
- [ ] **Step 5:** Commit `feat: practice results marked on the server; topic mastery with speaking knock-back`.

### Task 5: Learner word list

**Files:**
- Create: `app/modules/practice/words.py`
- Modify: `app/modules/assessment/pipeline.py` (call after the report is stored), `app/modules/practice/api.py`
- Test: `tests/practice/test_words.py`

**Interfaces:**
- Produces:
  - `FIRST_WORD_REVIEW = timedelta(days=1)`, `WARMUP_WORDS = 5`
  - `async def collect_from_report(session, run_id: UUID, report: Report, now) -> None` (practise + pronunciation
    words → `learner_words`, `source="report"`; match by casefolded `english` in `vocab_words`, prefer the task's
    theme then the learner's level; skip non-`quizzable` and unmatched; never duplicates)
  - `async def mark_used(session, user_id, transcript: str, now) -> None` (word forms: casefold, strip `-s/-es/-ed/
    -ing`; sets `used_at` once)
  - `def word_card(word: LearnerWord, payload: dict) -> dict` → `{"id", "english", "meaning_kk", "meaning_ru",
    "choices": [4 English strings, shuffled]}` (distractors from `kk_to_en_wrong`, else `ru_to_en_wrong`)
  - `async def due_words(session, user_id, now, limit=WARMUP_WORDS) -> list[dict]`
  - `async def review_word(session, user_id, word_id: UUID, result: Literal["right","again"], now) -> dict`
    (row lock; `409 not_due`; steps as fixes; `known_at` at the last step)
  - Route `POST /v1/words/{id}/review` body `{"result"}` (rate limit `practice`)

- [ ] **Step 1:** Write tests:
  - `test_report_words_join_the_list_once_preferring_the_task_theme`
  - `test_unmatched_and_non_quizzable_words_are_skipped`
  - `test_transcript_marks_used_including_simple_forms` (`"vegetarians"` marks `vegetarian`)
  - `test_card_has_meaning_and_four_choices_with_the_answer`
  - `test_review_moves_steps_and_last_right_marks_known`, `test_not_due_word_is_409`
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice/test_words.py -q` → FAIL.
- [ ] **Step 3:** Implement; call `collect_from_report` and `mark_used` (joined turn texts) from `_assess` after
  `_store`, inside the same transaction.
- [ ] **Step 4:** Run the tests → PASS; `.venv/bin/pytest tests/assessment tests/answers -q` → PASS.
- [ ] **Step 5:** Commit `feat: learner word list from reports, used-in-speech and spaced review`.

### Task 6: The mixed warm-up

**Files:**
- Modify: `app/modules/review/warmup.py`, `app/modules/practice/sets.py`
- Test: `tests/review/test_warmup.py` (extend), `tests/practice/test_warmup_set.py`

**Interfaces:**
- Consumes: Task 3 `new_set`, `set_view`; Task 5 `due_words`; Task 4 `TopicProgress` rows.
- Produces:
  - `async def weakest_topic(session, user_id, level: str) -> str | None` (lowest share right among `practising`
    rows at or below level; else the newest fix's `topic_id`; else None)
  - `async def todays_warmup_set(session, user_id, now) -> dict | None` (today's open set for the Almaty day, else a
    new `kind="warmup"` set of `WARMUP_SET_SIZE`; None once today's set is posted or there is no topic)
  - `GET /v1/warmup` adds `"words": [word_card…]` and `"grammar": set_view | null`; `due` = due fixes + due words
    + (1 if `grammar` is not null)

- [ ] **Step 1:** Write tests:
  - `test_warmup_has_fixes_words_and_one_grammar_set`
  - `test_same_grammar_set_until_posted_then_none_until_tomorrow`
  - `test_yesterdays_unposted_set_is_not_served_today` and `test_new_level_picks_topics_from_the_new_level`
    (Review Focus 5)
  - `test_due_counts_fixes_words_and_open_set`, `test_no_topic_means_no_grammar`
  - existing warm-up tests keep passing
- [ ] **Step 2:** Run `.venv/bin/pytest tests/review tests/practice/test_warmup_set.py -q` → FAIL.
- [ ] **Step 3:** Implement. Reminder counts (`due_counts`) include due words but not the mini-set (it would make
  every learner "due" daily); note this in `docs/practice-v1.md`.
- [ ] **Step 4:** Run the tests → PASS; `.venv/bin/pytest tests/reminders -q` → PASS.
- [ ] **Step 5:** Commit `feat: one daily warm-up with fixes, words and a grammar mini-set`.

### Task 7: Progress skills, topic list, launch backfill, docs

**Files:**
- Modify: `app/modules/progress/service.py` (`skills`), `app/modules/practice/api.py`
- Create: `scripts/practice.py` (`backfill-words`)
- Modify: `docs/practice-v1.md` (status: built; endpoints), `docs/api-v1.md` (link), `docs/progress-v1.md`
- Test: `tests/practice/test_progress_skills.py`, `tests/practice/test_topics.py`, `tests/practice/test_backfill.py`

**Interfaces:**
- Produces:
  - `GET /v1/progress` adds `"skills": {"grammar": {"level", "mastered", "total", "earlier_mastered"},
    "vocabulary": {"seen", "used", "known"}}` (grammar for the `level` query param, as the rest of progress)
  - `GET /v1/practice/grammar/topics` → `{"level", "topics": [{"id", "level", "category", "name_kk", "name_ru",
    "state": "new|practising|mastered"}]}`: current level first, then lower levels; within a level `practising`
    first (lowest share right), then `new` in tilmate order, then `mastered`
  - `python -m scripts.practice backfill-words [--dry-run]`: runs `collect_from_report` over every done report,
    spreading `next_review_at` evenly over the next 7 days; idempotent

- [ ] **Step 1:** Write tests: `test_grammar_counts_current_level_only_and_earlier_mastered_apart`,
  `test_level_change_recounts_for_the_new_level` (Review Focus 5), `test_vocabulary_seen_used_known`,
  `test_topics_list_order_and_states`, `test_backfill_spreads_reviews_over_seven_days_and_is_idempotent`.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/practice tests/progress -q` → FAIL.
- [ ] **Step 3:** Implement; update the docs.
- [ ] **Step 4:** Full check: `.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy app &&
  .venv/bin/pytest -q` → all green, mypy no new errors over main's 10.
- [ ] **Step 5:** Commit `feat: grammar and vocabulary progress, topic list, word backfill`.

## App (`~/uyren-mobile`)

### Task 8: Models and repository

**Files:**
- Create: `lib/features/practice/data/practice_models.dart`, `lib/features/practice/data/practice_repository.dart`,
  `lib/features/practice/application/practice_providers.dart`
- Modify: `lib/features/review/data/review_models.dart` (`Warmup.words`, `Warmup.grammar`, `hasDue` from `due`),
  `lib/features/review/data/review_repository.dart` (`reviewWord`),
  `lib/features/progress/data/progress_models.dart` (`Progress.skills`)
- Test: `test/features/practice/practice_fixture.dart`, `test/features/practice/practice_models_test.dart`,
  `test/features/review/review_data_test.dart`, `test/features/progress/progress_models_test.dart` (extend)

**Interfaces:**
- Produces:
  - `ExerciseVariant {prompt, options: List<ExerciseOption{text, correct, explanation, rule}>, accepted}`
  - `Exercise {id, format, typed, ru: ExerciseVariant, kk: ExerciseVariant?}` with
    `ExerciseVariant variantFor(String lang)` (kk when present, else ru) and `bool check(String lang, String answer)`
    (same normalising as the server's `normalise`)
  - `PracticeSet {setId, topic: PracticeTopic{id, level, nameKk, nameRu}, items: List<Exercise>}`
  - `PracticeAnswer {itemId, lang, answer}`, `PracticeSummary {correct, total, topicState}`
  - `WordCard {id, english, meaningKk, meaningRu, choices}`
  - `GrammarSkill {level, mastered, total, earlierMastered}`, `VocabularySkill {seen, used, known}`,
    `Skills {grammar, vocabulary}` (null when the server omits them)
  - `TopicListItem {id, level, category, nameKk, nameRu, state}`
  - `PracticeRepository`: `topicSet(topicId)`, `postResults(setId, answers)`, `topics()`
  - `ReviewRepository.reviewWord(String wordId, ReviewResult result)`

- [ ] **Step 1:** Write parsing tests from fixture JSON matching Tasks 3–7 (incl. `kk: null`, missing `skills`).
- [ ] **Step 2:** Run `flutter test test/features/practice test/features/review test/features/progress` → FAIL.
- [ ] **Step 3:** Implement models (immutable, `fromJson`) and repository methods.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: practice models and repository`.

### Task 9: Exercise player screen

**Files:**
- Create: `lib/features/practice/application/practice_controller.dart` (+ state),
  `lib/features/practice/presentation/practice_screen.dart`,
  `lib/features/practice/presentation/widgets/exercise_panel.dart` (choice + typed renderers)
- Modify: `lib/core/router/routes.dart` (`practiceTopic(String topicId)` → `/practice/grammar/:topicId`),
  `lib/core/router/app_router.dart`, `lib/l10n/app_kk.arb`, `lib/l10n/app_ru.arb`
- Test: `test/features/practice/practice_controller_test.dart`, `test/features/practice/practice_screen_test.dart`

**Interfaces:**
- Consumes: Task 8.
- Produces: `practiceControllerProvider` (family by topic id, or seeded with a preloaded `PracticeSet` for the
  warm-up), phases `loading → answering(index, picked?) → posting → done(summary)` and `failed(error)`;
  `PracticeScreen({String? topicId, PracticeSet? set})`; `ExercisePanel` widget reused by the warm-up.

- [ ] **Step 1:** Write tests: one exercise at a time with instant feedback and explanation; typed answer field;
  kk/ru variant by locale with ru fallback; results posted once at the end with the set's id; a failed post keeps
  the answers and «Қайталау» resends the same `set_id`; summary text; `expectNoRed`.
- [ ] **Step 2:** Run `flutter test test/features/practice` → FAIL.
- [ ] **Step 3:** Implement; strings `practiceTitle`, `practiceCheck`, `practiceNext`, `practiceRight`,
  `practiceAlmost`, `practiceSummary(correct, total)`, `practiceMastered`, `practiceKeepGoing` (kk + ru).
- [ ] **Step 4:** Run → PASS; `flutter analyze` → no issues.
- [ ] **Step 5:** Commit `feat: grammar practice screen`.

### Task 10: «Жаттығу» on the report

**Files:**
- Modify: `lib/features/report/presentation/widgets/report_sections.dart` (`CorrectionTile`),
  `lib/features/report/presentation/widgets/report_feedback.dart` (`ReportPriorities`), l10n (`reportPractise`)
- Test: `test/features/report/report_feedback_test.dart` (extend)

- [ ] **Step 1:** Write tests: a correction and a priority with `topicId` show «Жаттығу»; tapping pushes
  `Routes.practiceTopic(topicId)`; items without a topic show none.
- [ ] **Step 2:** Run `flutter test test/features/report` → FAIL.
- [ ] **Step 3:** Implement (button beside the topic chip).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: practise a report's grammar topic from the report`.

### Task 11: The mixed warm-up in the app

**Files:**
- Modify: `lib/features/review/application/warmup_session.dart`, `warmup_providers.dart`,
  `lib/features/review/presentation/warmup_screen.dart`, `lib/features/home/tabs/today_tab.dart` (card when
  `due > 0`); Create `lib/features/review/presentation/widgets/word_card_view.dart`; l10n
- Test: `test/features/review/warmup_screen_test.dart` (extend)

**Interfaces:**
- Consumes: Task 8 `Warmup.words`, `Warmup.grammar`, `ReviewRepository.reviewWord`; Task 9 `ExercisePanel`.
- Produces: `WarmupSession` steps `fix → word → grammar`, each skippable.

- [ ] **Step 1:** Write tests: order fixes → words → mini-set; a word card marks the picked English, posts
  right/again and asks to say it aloud; the mini-set posts its results once; skip moves on; Today card shows with
  only words or only a mini-set waiting.
- [ ] **Step 2:** Run `flutter test test/features/review test/features/home` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat: one daily warm-up with words and a grammar mini-set`.

### Task 12: Прогресс skills and the topic list

**Files:**
- Modify: `lib/features/progress/presentation/progress_tab.dart`, `widgets/progress_cards.dart`,
  `lib/core/router/routes.dart` (`practiceTopics` = `/practice/topics`), `app_router.dart`, l10n
- Create: `lib/features/practice/presentation/topics_screen.dart`
- Test: `test/features/progress/progress_tab_test.dart` (extend), `test/features/practice/topics_screen_test.dart`

- [ ] **Step 1:** Write tests: grammar row "A2 · 4 / 36" plus "earlier levels: 3" only when > 0; vocabulary row
  "used · known · seen"; rows hidden when `skills` is missing; «Тақырыпты жаттықтыру» opens the topic list grouped
  by level and category with state chips; tapping a topic opens the player.
- [ ] **Step 2:** Run `flutter test test/features/progress test/features/practice` → FAIL.
- [ ] **Step 3:** Implement (speaking stays first and largest).
- [ ] **Step 4:** Full check: `dart format --output=none --set-exit-if-changed lib test && flutter analyze &&
  flutter gen-l10n && git diff --exit-code -- lib/l10n && flutter test --coverage &&
  tool/check_coverage.sh coverage/lcov.info 80` → all pass.
- [ ] **Step 5:** Commit `feat: grammar and vocabulary progress, practise a topic`.

### Task 13: Live check

- [ ] Run the backend branch on a free port with its own worker (Redis db 2, `UYREN_SPEECH_PROVIDER=fake`), run
  `python -m scripts.practice backfill-words`, build the app with `--dart-define=API_BASE_URL=http://localhost:<port>`
  and on the simulator: open a report → «Жаттығу» → 5 exercises → summary; Бүгін warm-up shows words and the
  mini-set; Прогресс shows both rows and the topic list. Screenshot each.
