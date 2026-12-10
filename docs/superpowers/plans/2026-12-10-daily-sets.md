# Daily sets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put each level's listening, reading, speaking and writing on the path as 30 sets of 10 missions, one new set a day (free: first set only; VIP: no limits), with an English interface, a kk/ru translation chooser, the v3 path screen and a Set complete screen.

**Architecture:** A pure set builder replaces the theme units in `create_draft_from_mirror`; the path service gets the
new passing/unlocking rules, per-mission `round`, and per-set `lock` computed from first-done times; one set gate
replaces the free daily mission count at every place a mission is counted. The app reads `round`/`lock`, redraws
Жол, shows Set complete when a set turns passed, and fixes its interface to English.

**Tech Stack:** FastAPI, SQLAlchemy async, alembic, pytest (`uv run pytest`); Flutter 3.47.7, Riverpod 3, go_router
(`~/development/flutter/bin/flutter test`).

**Spec:** `~/uyren-backend/docs/daily-sets-v1.md`; visual rules `~/uyren-mobile/DESIGN.md`.

## Global Constraints

- Set order: `Listen — Read · Speak · Write — Read · Speak · Write — Read · Speak · Write`; at most 30 sets per level, one per live listening clip in id order.
- Builder is deterministic: same input, same plan; ties by id.
- A set passes when every visible mission is done. Every set up to the furthest set holding a done mission is unlocked; undone missions before the furthest done one are `open`.
- Day = Asia/Almaty (`app.modules.progress.days.KZ`, `billing.quota.day_bounds`).
- `lock`: `null | "tomorrow" (+ opens_at) | "plus"`. VIP: no locks. Free: only sets at position 1. Plus: a set with no done mission waits for tomorrow when the learner passed a set today.
- VIP is set only by `scripts/vip.py`, never through the API.
- Retries of done missions are not limited; the per-hour rate limits stay.
- App interface always English; translation language `kk|ru`, default `ru` when the phone is Russian, else `kk`; a saved `en` becomes the default.
- No ticks or check marks on the path; done = filled gem. No uppercase letter-spaced labels. Tokens only from `lib/design/tokens.dart`.
- Never print `.env` values. No Claude attribution in commits or PRs. Commit on branch `feat/daily-sets` in each repo; push and PRs only after the person says so.

## Review Focus

1. A learner with missions done under the old path: nothing they did is lost, their sets are unlocked, and the gate lets them continue. (B3 `test_old_progress_unlocks_up_to_the_furthest_set`, B5 gate test.)
2. Set passed at 23:50 and at 00:20 Almaty: the next set opens at the following midnight in both cases. (B4 `test_set_passed_after_midnight_opens_next_midnight`.)
3. Plus that lapses mid-set: later sets show `plus`, done missions still show done, speaking in them is refused with 4402. (B4/B5 tests.)
4. A level with fewer clips than 30, or with no speaking tasks: the build still succeeds with fewer sets / empty places. (B1 tests.)
5. The app on a phone set to Russian, first launch: English interface, Russian word translations. (A1 test.)

---

## Backend (`~/uyren-backend`, branch `feat/daily-sets`)

### Task B1: Pure set builder

**Files:** Create `app/modules/curriculum/sets.py`; Test `tests/curriculum/test_sets_builder.py`.

**Interfaces — Produces:**
- `SetItem(kind: str, item_id: str, level: str, kind_type: str, stems: frozenset[str], theme: str | None = None, title: str = "", type_ord: int = 0)` — kind ∈ `listening|reading|task|writing`; `kind_type` = speaking `type_ord` as str, writing `type`, reading `genre`.
- `build_sets(level: str, items: list[SetItem], vocab: dict[str, frozenset[str]]) -> list[UnitPlan]` — `vocab` = theme name → stems for that level. Each `UnitPlan` has `theme` = clip title[:64], `title_kk == title_ru == theme`, `can_do_* = ""`, missions in the fixed order (listening `MissionPlan(None, 0, "listening", library_id=…)`, reading likewise, speaking `MissionPlan(task_id, type_ord, "task")`, writing `MissionPlan(None, 0, "writing", writing_id=…)`), skipping places a kind cannot fill.
- `GENERAL_LISTS = ("Small words", "General words", "Common verbs", "Describing words")`, `SETS_PER_LEVEL = 30`, `PER_KIND = 3`.

Algorithm (not determined by the tests):
1. Level vocabulary = union of `vocab` stems except `GENERAL_LISTS`. Profile(item) = `stems ∩ vocabulary`. `idf(s) = log(N / (1 + df(s)))` over all items of the level.
2. Theme vector(item) = for each theme, `|profile ∩ theme stems| / |profile|`; a speaking task's own `theme` adds 1.0.
3. `fit(a, b) = Σ idf over profile(a) ∩ profile(b) + 2.0 × cosine(theme vectors)`.
4. Sets = clips sorted by id, first 30. Kinds placed in the order reading, speaking, writing. Per kind: type quotas = largest-remainder share of `PER_KIND × n_sets` by `kind_type` count. Score every (set, item) as `fit(item, clip) + 0.5 × mean fit(item, items already in the set)`; sort by (−score, set position, item id); take greedily while the set has < 3 of the kind, the item is unused and its type is under quota.
5. Rounds: keep readings in id order; choose among the 36 (speaking, writing) permutations the one with the highest Σ fit(reading_i, speaking_i) + fit(speaking_i, writing_i); ties to the first permutation in `itertools.permutations` order.

- [ ] Step 1: tests — `test_thirty_clips_make_thirty_sets_of_ten_in_order` (kinds sequence equals `["listening"] + ["reading","task","writing"]*3` for every set; every clip once), `test_fewer_clips_make_fewer_sets`, `test_a_kind_with_no_content_leaves_its_places_empty` (no speaking → 7 missions per set, build succeeds), `test_speaking_types_stay_proportional` (10 types × 11 tasks, 30 sets → 9 of each type), `test_items_that_share_words_with_the_clip_land_in_its_set`, `test_same_input_gives_the_same_plan` (shuffled input, equal output).
- [ ] Step 2: run `uv run pytest tests/curriculum/test_sets_builder.py -q` → FAIL (module missing).
- [ ] Step 3: implement `sets.py`.
- [ ] Step 4: run → PASS. Step 5: commit `feat: build daily sets from a level's clips, texts and tasks`.

### Task B2: Drafts are built as sets

**Files:** Modify `app/modules/curriculum/service.py` (`create_draft_from_mirror`, `_comprehension_items`, `_writing_items`), `app/modules/curriculum/themes.py` (`can_do_en` returns `""` for a title that is not a theme); Test `tests/curriculum/test_draft_sets.py`; update `tests/curriculum/test_draft_comprehension.py` to the new shape.

**Interfaces:** Consumes `build_sets`. Produces: drafts whose units are sets (`theme` = clip title), positions 1..n per level; builder functions `build_draft`, `place_comprehension`, `place_writing` and their tests are deleted (dead).

- [ ] Step 1: test `test_draft_makes_one_set_per_clip` (seed 2 A1 clips, 6 texts, 6 tasks, 6 writing tasks → 2 units × 10 missions, unit theme = clip `title_en`, mission kinds in order) and `test_draft_without_clips_has_no_units_for_that_level`.
- [ ] Step 2: run → FAIL. Step 3: implement (vocab per level from `_theme_stems`; speaking theme from `TilmateTask.theme`). Step 4: `uv run pytest tests/curriculum -q` → PASS. Step 5: commit `feat: drafts are daily sets`.

### Task B3: Path rules for sets

**Files:** Modify `app/modules/curriculum/service.py` (`_UnitSteps.passed`, `_states`, `path_for`, `_item_view`); update `tests/curriculum/test_path*.py`; Test `tests/curriculum/test_path_sets.py`.

**Interfaces — Produces:** `passed()` = every visible step finished (and at least one). `_states`: unlocked = sets in order while the previous passed, extended through the furthest set holding a done mission; any undone mission before the furthest done one (any kind, any set) is `open`. Mission views gain `"round": int | None` (k-th reading/task/writing of its set → k; listening → None); listening/reading views gain `"duration_ms"` (from payload, else None). `path_for` returns `"done"` and `"total"` (missions of the level). Unit views gain `"open": bool` (unlocked).

- [ ] Step 1: tests `test_a_set_passes_when_all_ten_are_done`, `test_the_next_set_opens_after_a_pass`, `test_old_progress_unlocks_up_to_the_furthest_set`, `test_rounds_are_numbered_per_kind`, `test_path_counts_done_and_total`; rewrite checkpoint-specific tests in `test_path.py` to the new rule (a retired mission is hidden and does not block a pass).
- [ ] Step 2: FAIL. Step 3: implement. Step 4: `uv run pytest tests/curriculum tests/placement tests/progress -q` → PASS. Step 5: commit `feat: sets pass when every mission is done`.

### Task B4: Locks and VIP

**Files:** Create `app/modules/curriculum/access.py`, `scripts/vip.py`, migration `migrations/versions/20261210_<rev>_users_vip.py`; Modify `app/modules/identity/models.py` (`vip: Mapped[bool]`, server default false), `mission/runs.py`, `comprehension/runs.py`, `writing/runs.py` (first-done times), `curriculum/service.py`, `curriculum/api.py`; Tests `tests/curriculum/test_set_locks.py`, `tests/scripts/test_vip.py`.

**Interfaces — Produces:**
- `first_finished_at(session, user_id) -> dict[str, datetime]` (mission runs; min `finished_at` per task), `first_answered_at(...) -> dict[tuple[str, str], datetime]` (comprehension), `first_graded_at(...) -> dict[str, datetime]` (writing; min `created_at` of graded attempts).
- `@dataclass(frozen=True) SetAccess(vip: bool, plus: bool, now: datetime)`; `async def set_access(session, user_id, now) -> SetAccess`.
- `def set_lock(position: int, has_done: bool, access: SetAccess, passed_today: bool) -> str | None`: vip → None; not plus and position != 1 → "plus"; not has_done and passed_today → "tomorrow"; else None.
- `path_for(session, user_id, level, writing=False, access: SetAccess | None = None)`: with `access`, each unit view has `"lock"` and `"opens_at"` (ISO next Almaty midnight when tomorrow, else None); a locked set's undone missions are `locked` and `next` skips them. `passed_today` = some set of the published version (any level) whose last first-done time falls on today's Almaty day. Without `access` nothing is locked (level-up and progress keep their behaviour).
- `GET /v1/path` passes `set_access(...)`; `scripts/vip.py <user id> [--off]` sets/clears the flag and prints the result.

- [ ] Step 1: tests `test_free_learner_has_only_the_first_set` (set 2 → `plus`), `test_plus_learner_waits_for_tomorrow_after_a_pass` (`opens_at` = next midnight), `test_set_passed_after_midnight_opens_next_midnight` (passes at 23:50 and at 00:20 local), `test_a_started_set_is_never_tomorrow_locked`, `test_vip_has_no_locks`, `test_lapsed_plus_keeps_done_missions_done`; `test_vip_script_sets_and_clears_the_flag`.
- [ ] Step 2: FAIL. Step 3: implement + migration (`uv run alembic upgrade head`). Step 4: `uv run pytest tests/curriculum tests/scripts -q` → PASS. Step 5: commit `feat: one new set a day, Plus after the first, VIP without limits`.

### Task B5: The set gate replaces the free mission count

**Files:** Create `app/modules/curriculum/gate.py`; Modify `billing/quota.py` (`DbQuotaGate` non-placement branches, `quota_json`), `answers/service.py` (`_has_room`), `writing/quota.py` (`claim_attempt`: drop the Plus daily text limit), `core/config.py` (remove `free_missions_per_day`, `plus_writing_per_day`), `main.py`, `answers/api.py`, `writing/api.py`, `billing/api.py` (status adds `"vip": bool`), `mission/session.py` (refusal message); Tests: rewrite `tests/billing/test_quota.py`, `test_session_quota.py`, `test_status_api.py`, writing quota tests; new `tests/curriculum/test_gate.py`.

**Interfaces — Produces:** `async def start_refusal(session, user_id, now, *, task_id: str | None = None, writing_task_id: str | None = None) -> str | None` — None = allowed; `"plus"` | `"tomorrow"` | `"locked"`. Rule: VIP → None; the target is a mission of the learner's current-level path (built with `access`) in an `open` set with `lock` None → None; on that path but its set is closed → that set's lock or `"locked"`; not on the path (free practice) → None with Plus, else `"plus"`. Placement keeps `placement_allowed`. Refusals keep wire codes (`quota_exceeded`/4402, `QuotaUsed`). `quota_json` returns `{"daily_limit": None, "used_today": 0, "remaining": None, "retry_open": False, "resets_at": …}` so older app builds never block.

- [ ] Step 1: tests `test_free_learner_may_speak_in_set_one`, `test_free_learner_is_refused_in_set_two`, `test_free_practice_needs_plus`, `test_tomorrow_set_is_refused_until_midnight`, `test_vip_may_start_anything`, `test_retry_of_a_done_mission_is_allowed`, `test_writing_in_an_open_set_is_never_daily_limited`.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: `uv run pytest -q` (whole suite) → PASS. Step 5: commit `feat: the set gate replaces the daily free mission`.

### Task B6: Set summary and progress counts

**Files:** Create `app/modules/curriculum/summary.py`; Modify `curriculum/api.py` (`GET /v1/sets/{unit_id}/summary`), `progress/service.py` (`_level` adds `missions_done`, `missions_total`); Tests `tests/curriculum/test_set_summary.py`, progress test.

**Interfaces — Produces:** summary JSON `{"id", "position", "title", "passed", "minutes": int|None, "listened": {"correct", "total"}, "read": {"correct", "total"}, "spoke": {"mean": float|None, "max": 10}, "wrote": {"mean": float|None, "max": float}, "next": {"title", "position", "lock", "opens_at"} | None}`. `correct/total` from the newest run per item; `spoke.mean` = mean `normalised_total` of the newest graded run per task; `wrote.mean` = mean best total; `minutes` = minutes between the set's first and last first-done times, None above 180. 404 for a unit not in the published version.

- [ ] Steps: tests `test_summary_of_a_passed_set`, `test_pending_grades_are_null`, `test_unknown_set_is_404` → FAIL → implement → `uv run pytest -q` PASS → commit `feat: set summary and mission counts in progress`.

### Task B7: Build, publish and mark VIP locally

- [ ] `uv run python -m scripts.content draft sets-v1` then `publish <id>`; `show` prints 30 units / 300 missions for each level with clips (speaking present locally). Mark the person's local accounts VIP with `scripts/vip.py`. Update `docs/billing-v1.md` limits paragraph to point at daily-sets. Commit `docs: limits follow daily sets`.

## App (`~/uyren-mobile`, branch `feat/daily-sets`)

### Task A1: English interface, kk/ru translations

**Files:** Modify `lib/core/locale_controller.dart` (→ translation-language controller: `kk|ru`, store key `uyren.locale`, default from the phone locale), `lib/core/by_lang.dart` (English first, then `ru`/`kk`), `lib/app.dart` (locale fixed `en`; provides a `TranslationScope` inherited widget), `lib/features/shared/language_chips.dart` (two chips, label "Translations"), every `uiLang(context)` caller → `translationLang(context)`, `device_registrar.dart`/`push_bootstrap.dart` (send `en`), writing report requests (`lang=en`), consent screen (translation-language text + "Read in English" quiet button when English exists). Tests: update `test/core/locale_controller_test.dart`, `language_chips_test.dart`, `profile_screen_test.dart`, `device_registration_test.dart`.

- [ ] Tests first: `defaults to Russian on a Russian phone`, `a saved en becomes the default`, `chooser offers only Қазақша and Русский`, `byLang prefers English then the translation language`, `the interface stays English after choosing Русский`. FAIL → implement → `flutter test` PASS → `flutter analyze` clean → commit `feat: English interface; Kazakh or Russian for translations`.

### Task A2: Path and set models

**Files:** Modify `lib/features/path/data/path_models.dart` (`PathMission.round`, `durationMs`; `PathUnit.lock` enum `SetLock {none, tomorrow, plus}`, `opensAt`, `open`; `LearnerPath.done/total`, `currentSet`, `tomorrowSet`), `path_repository.dart` (`setSummary(String unitId)`); Create `lib/features/path/data/set_summary.dart`; Tests `test/features/path/path_models_test.dart`, `set_summary_test.dart`.

- [ ] Tests parse the B3/B4/B6 JSON shapes (missing fields → safe defaults). FAIL → implement → PASS → commit `feat: path reads rounds, locks and set summaries`.

### Task A3: Path screen v3

**Files:** Rewrite `lib/features/path/presentation/path_screen.dart`; Create widgets `set_header.dart`, `story_card.dart`, `round_row.dart` (gem states: done filled `GemTile`; now 1.15× with coloured shadow and bold label; ahead white with 1.5px tint outline), `set_next_button.dart`, `closed_set_row.dart` (tomorrow: moon + "Set N · opens tomorrow"; plus: "Set N · with Plus" opening `/plus`), `past_set_row.dart`; delete `unit_section.dart`, `path_stop_row.dart`, `path_now_card.dart`, `skill_legend.dart` and their tests where nothing else uses them; strings in `app_en.arb` (plus kk/ru copies). Tests `test/features/path/path_screen_test.dart` rewritten.

- [ ] Tests: `shows Set 22 of 30 and no mission count`, `rounds read Read Speak Write left to right`, `no check icons on the path`, `button names the next mission`, `tomorrow row shows when locked tomorrow`, `plus row opens Plus`. FAIL → implement → PASS → commit `feat: the path as daily sets`.

### Task A4: Set complete screen

**Files:** Create `lib/features/path/presentation/set_complete_screen.dart`, `widgets/set_mark.dart` (ten gems settle into the diamond, 60ms stagger, `UyMotion.medium` each, static under reduced motion); Modify `lib/core/router/routes.dart` (`Routes.setComplete(unitId)` = `/set/<id>/complete`), router, `path_screen.dart` (listens to `pathProvider`; when a unit goes from not passed to passed within this session, pushes the route once). Tests `set_complete_screen_test.dart`.

- [ ] Tests: `shows title, subtitle and four results`, `pending grade shows a dash`, `Back to my path pops`, `appears once when a set turns passed`. FAIL → implement → PASS → commit `feat: Set complete screen`.

### Task A5: Paywall follows the sets

**Files:** Modify `billing_models.dart` (`vip`), `mission_gate.dart` (never blocks a path mission; the server decides), `quota_sheet.dart` copy ("This set is part of Plus"), remove `quota_chip.dart` usage, today/next mission card (drop uppercase "now" label; follow lock). Tests updated.

- [ ] Tests → FAIL → implement → `flutter test` PASS, `flutter analyze` clean → commit `feat: Plus offer follows the sets`.

### Task A6: Verify on device and review

- [ ] Run against the local API (:8105) on the person's device or a Studio emulator; screenshot path, a round, tomorrow row, Set complete. Whole-branch review by a fresh reviewer (backend + app). Fix Critical/Important with a failing test first. Report; push/PR only when the person says so.
