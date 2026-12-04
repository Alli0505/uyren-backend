# Clear path, phase 3 ("See progress") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Прогресс say what it means before it shows numbers: the level first, then one row per skill, then the streak, then recent results; and give speaking its own skill figures from the backend.

**Architecture:** One additive backend field, then app layout. The backend adds `skills.speaking` `{done, recent_total}` to `GET /v1/progress`, computed like `skills.writing`. The app parses it (tolerating a server that does not send it), draws every skill with one `SkillRow` widget, and reorders the existing Прогресс cards; controllers, providers and routes stay as they are.

**Tech Stack:** Backend: FastAPI, SQLAlchemy async, pytest (`uv run pytest`, needs the compose Postgres on :5441). App: Flutter 3.47.7, Riverpod 3, kk/ru ARB files, `flutter_test` with `test/support/fake_backend.dart`, `pump_app.dart` and `no_red.dart`.

**Spec:** `docs/app-clear-path-v1.md` (this repo), sections "Прогресс (phase 3)" and "Жаттығу". Progress contract: `docs/progress-v1.md`.

## Global Constraints

- Backend: branch `feat/progress-speaking-skill` in `~/uyren-backend`, cut from `origin/main` (`50d4385`). The change is additive: no field is renamed or removed, no migration. The untracked files under `docs/` stay untracked.
- App: branch `feat/clear-path-3` in `~/uyren-mobile`, cut from `origin/main` (`75449bf`, which has phases 1 and 2).
- The app must work against a server without `skills.speaking`, and without `skills` at all.
- Skill colours come from `skillStyle(UySkill)` only; a skill's name is written in its `onTint` colour; never colour alone (badge, name and count together).
- Bars carry no numbers beside them. A count («12 тапсырма») is a fact, not a score, and stays.
- At most one `PrimaryButton` on Прогресс (the level-up button, only when the level is completed).
- No red (`test/support/no_red.dart`). Text contrast ≥ 4.5:1, bars and icons ≥ 3:1. Touch targets ≥ 44 px.
- Every new string goes into both `lib/l10n/app_kk.arb` and `lib/l10n/app_ru.arb`, then `flutter gen-l10n`; generated files are committed; a string nothing reads any more is removed from both. No new glyphs in text (`test/font_coverage_test.dart`).
- Existing tests are re-pointed, not deleted. Each app task ends with `flutter analyze` clean and `flutter test` green; the backend task ends with `uv run ruff check .`, `uv run ruff format --check .` and `uv run pytest --cov` green.
- Commits: conventional format, no Claude attribution. Do not push; the owner is asked first.

## Decisions this plan makes (the spec is silent or allows it)

- **`skills.speaking` counts graded answers only:** `done` is the number of distinct tasks with a done assessment, `recent_total` the mean total of the last five (out of 6), `null` before any. The level check never counts. This mirrors `skills.writing`.
- **All four skill rows always show,** a skill with nothing done as «0 тапсырма» with no bar. Today a skill appears only after its first task, so a new learner cannot see what exists. The speaking row is hidden only when the server does not send `skills.speaking`.
- **The skill rows drop their percentages and averages** («соңғы 5-те 80%», «орташа 4,3 / 6»): the bar says it. Grammar and vocabulary keep their words, since those are counts.
- **The four area bars sit in the recent-results card, under the trend line.** Both are speaking results; the spec lists the trend and run list as "recent results" and does not place the areas.
- **Empty states become one line.** With no graded mission yet, one sentence replaces the empty trend card and the empty areas card.
- **The two big totals tiles go.** Missions done sits beside the streak; minutes spoken is a line under it, hidden at zero.
- **The level card shows A1 → A2 with an arrow icon** and «4 / 15 бөлім» under the bar; the last level shows its code alone.
- **"Жаттығу polish" is one thing:** the Грамматика entry shows the learner's own count («A2 · 4 / 36 тақырып») once progress is loaded, instead of its fixed line. The free-topics screen already got its lead line, shuffle label and theme filter in phase 1. Phase 1's deferred missing `mounted` checks on this tab are fixed while the file is open.

## Review Focus

1. A server without `skills.speaking`, or without `skills`: no speaking row, or no skills card; nothing throws. (Tests in Tasks 2 and 3.)
2. A brand-new learner: the level card, four rows at «0 тапсырма» with no bars, one empty sentence, no «0 минут», no empty cards. (Test in Task 4.)
3. 320 px wide at text scale 1.3 in Russian: skill rows with plural counts, the level row, the streak card with its totals. No overflow. (Tests in Tasks 3 and 4.)
4. A figure out of range or missing (`recent_total` 6.4 or null, `recent_score` 1.2, a report with no `total`): the bar is clamped or absent, the backend mean skips the missing one. (Tests in Tasks 1 and 3.)
5. The last level (`next` is null) and a completed level: no arrow to nothing; the level-up button is the only primary button. (Test in Task 4.)

---

### Task 1: `skills.speaking` in `GET /v1/progress` (backend)

**Files:**
- Create: `app/modules/assessment/skills.py`
- Modify: `app/modules/practice/skills.py` (the `skills()` dict), `docs/progress-v1.md` (the `skills` paragraph)
- Test: `tests/progress/test_progress_api.py`

**Interfaces:**
- Consumes: `Assessment`, `DONE` (`app/modules/assessment/models.py`); `MissionRun` (`app/modules/mission/runs.py`); `PLACEMENT_TASK_ID` (`app/modules/mission/script.py`); the test helpers `finish_at`, `NOW`, `signed_in` already in `tests/progress/test_progress_api.py`.
- Produces:
  ```python
  RECENT_ANSWERS = 5


  async def speaking_skill(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
      """{"done": int, "recent_total": float | None}"""
  ```
  and `GET /v1/progress` → `data.skills.speaking = {"done": int, "recent_total": float | null}`.

- [ ] **Step 0: Branch.** `cd ~/uyren-backend && git fetch origin && git switch -c feat/progress-speaking-skill origin/main`. Expected: on the new branch at `50d4385`, the untracked docs still listed by `git status`.

- [ ] **Step 1: Write the failing tests** in `tests/progress/test_progress_api.py`

```python
async def _speaking(client, headers):
    return (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]["skills"]["speaking"]


async def test_speaking_skill_before_any_answer(client, sender):
    _, headers = await signed_in(client, sender)
    assert await _speaking(client, headers) == {"done": 0, "recent_total": None}


async def test_speaking_skill_counts_graded_answers_only(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    for days in (3, 2, 1):
        await finish_at(app, user_id, NOW - timedelta(days=days))
    await finish_at(app, user_id, NOW, grade=False)  # finished, never graded
    data = (await client.get("/v1/progress?level=A1", headers=headers)).json()["data"]
    totals = [point["total"] for point in data["trend"]]
    assert len(totals) == 3
    # The helper answers the same task each time: one distinct task.
    assert data["skills"]["speaking"] == {"done": 1, "recent_total": round(sum(totals) / 3, 2)}


async def test_speaking_skill_averages_the_last_five(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    ids = [await finish_at(app, user_id, NOW - timedelta(days=d)) for d in range(6, 0, -1)]
    async with app.state.sessionmaker() as session:  # the oldest answer scored far lower
        row = await session.scalar(select(Assessment).where(Assessment.run_id == ids[0]))
        row.report = {**row.report, "total": 1.0}
        await session.commit()
    recent = (await _speaking(client, headers))["recent_total"]
    assert recent is not None and recent > 1.5  # the 1.0 is the sixth: not in the mean


async def test_speaking_skill_skips_a_report_without_a_total(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finish_at(app, user_id, NOW)
    async with app.state.sessionmaker() as session:
        row = await session.scalar(select(Assessment).where(Assessment.run_id == run_id))
        row.report = {k: v for k, v in row.report.items() if k != "total"}
        await session.commit()
    assert await _speaking(client, headers) == {"done": 1, "recent_total": None}
```

- [ ] **Step 2: Run** `uv run pytest tests/progress/test_progress_api.py -q`. Expected: the four new tests FAIL with `KeyError: 'speaking'`.

- [ ] **Step 3: Implement `speaking_skill`** in `app/modules/assessment/skills.py`. Two queries over `Assessment` joined to `MissionRun` for this user, where the assessment is `DONE`, the run is finished and is not the level check: the count of distinct `MissionRun.tilmate_task_id`, and the `report` of the newest `RECENT_ANSWERS` by `MissionRun.finished_at` (ties by run id). The mean is over the reports that have a numeric `total`, rounded to 2 places; `None` when there is none.

- [ ] **Step 4: Add it to `skills()`** in `app/modules/practice/skills.py`: `"speaking": await speaking_skill(session, user_id)`, first among the four skills.

- [ ] **Step 5: Document it.** In `docs/progress-v1.md`, after the `skills.writing` sentence: `skills.speaking` = `{done, recent_total}`: distinct tasks with a graded answer, and the mean total of the last five graded answers out of 6 (`null` before any); the level check never counts.

- [ ] **Step 6: Run** `uv run ruff check . && uv run ruff format --check . && uv run pytest --cov`. Expected: all green, coverage at or above the repo's floor. (If a test in `tests/practice`, `tests/writing` or `tests/comprehension` compares the whole `skills` dict, add the new key to its expectation.)

- [ ] **Step 7: Commit**

```bash
git add app/modules/assessment/skills.py app/modules/practice/skills.py docs/progress-v1.md tests/progress/test_progress_api.py
git commit -m "feat: skills.speaking in the progress response"
```

---

### Task 2: The app reads `skills.speaking`

**Files:**
- Modify: `lib/features/practice/data/practice_models.dart`
- Test: `test/features/practice/practice_models_test.dart`, `test/features/practice/practice_fixture.dart` (`skillsJson`)

**Interfaces:**
- Consumes: the private parsers already in `practice_models.dart` (`_optObj`, `_int`).
- Produces:
  ```dart
  @immutable class SpeakingSkill {
    const SpeakingSkill({required this.done, this.recentTotal});
    static SpeakingSkill? fromJson(Object? data);   // null when the server sends no `speaking`
    final int done;
    final double? recentTotal;                       // out of 6; null before any graded answer
  }
  // Skills gains: final SpeakingSkill? speaking;   (constructor: this.speaking)
  ```
  `skillsJson()` in `practice_fixture.dart` gains `Map<String, dynamic>? speaking = const {'done': 7, 'recent_total': 4.2}`; passing `null` leaves the key out (an older server).

- [ ] **Step 0: Branch.** `cd ~/uyren-mobile && git fetch origin && git switch -c feat/clear-path-3 origin/main`. Expected: on the new branch at `75449bf`.

- [ ] **Step 1: Write the failing tests** in `practice_models_test.dart`

```dart
test('skills.speaking: done and the recent total', () {
  final skills = Skills.fromJson({
    'grammar': <String, dynamic>{}, 'vocabulary': <String, dynamic>{},
    'speaking': {'done': 7, 'recent_total': 4.2},
  })!;
  expect(skills.speaking?.done, 7);
  expect(skills.speaking?.recentTotal, 4.2);
});
test('skills.speaking before any graded answer', () {
  final skills = Skills.fromJson({'speaking': {'done': 0, 'recent_total': null}})!;
  expect(skills.speaking?.done, 0);
  expect(skills.speaking?.recentTotal, isNull);
});
test('an older server sends no speaking: null, not zero', () {
  expect(Skills.fromJson({'grammar': <String, dynamic>{}})!.speaking, isNull);
  expect(Skills.fromJson({'speaking': 'soon'})!.speaking, isNull);
});
test('a malformed total is no total', () {
  final skills = Skills.fromJson({'speaking': {'done': '3', 'recent_total': 'high'}})!;
  expect(skills.speaking?.done, 0);
  expect(skills.speaking?.recentTotal, isNull);
});
```

- [ ] **Step 2: Run** `flutter test test/features/practice/practice_models_test.dart`. Expected: FAIL, `speaking` is not defined.

- [ ] **Step 3: Implement** `SpeakingSkill` beside `WritingSkill` and the `speaking` field on `Skills`; update `skillsJson()`.

- [ ] **Step 4: Run** `flutter analyze && flutter test`. Expected: clean and green.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: read skills.speaking from progress"
```

---

### Task 3: One row per skill

**Files:**
- Create: `lib/features/progress/presentation/widgets/skill_row.dart`
- Modify: `lib/features/progress/presentation/widgets/progress_cards.dart` (`SkillsSection`; `_comprehension` and `_writing` go), both ARB files
- Test: `test/features/progress/skill_row_test.dart` (new), `test/features/progress/progress_tab_test.dart` (the skills group)

**Interfaces:**
- Consumes: `Skills`, `SpeakingSkill`, `ComprehensionSkill`, `WritingSkill`, `GrammarSkill`, `VocabularySkill`; `UySkill`, `skillStyle`, `SkillBadge`; `skillLabel` (`lib/features/path/presentation/mission_skill.dart`); existing strings `progressSkillsTitle`, `progressGrammar`, `progressGrammarLine`, `progressGrammarEarlier`, `progressVocabulary`, `progressVocabularyLine`, `progressPractiseTopic`; the test helpers `pumpTab` and `replyAll` in `progress_tab_test.dart`.
- Produces:
  ```dart
  class SkillRow extends StatelessWidget {          // key 'skill-row-<name>'; its bar: key 'skill-bar-<name>'
    const SkillRow({super.key, required this.name, required this.skill, required this.title,
        required this.line, this.value, this.icon, this.note});
    final String name;       // 'speaking', 'listening', 'reading', 'writing', 'grammar', 'vocabulary'
    final UySkill skill;
    final String title;      // the skill's name, drawn in its onTint colour
    final String line;       // «12 тапсырма», «A2 · 4 / 36 тақырып»
    final double? value;     // 0–1; null draws no bar
    final IconData? icon;    // practice rows differ by icon
    final String? note;      // a small line under the bar
  }
  const kTotalMax = 6.0;     // the scale of speaking and writing totals
  ```
- New string: `skillTasks(n)`: kk «{n} тапсырма»; ru `{n, plural, one{{n} задание} few{{n} задания} many{{n} заданий} other{{n} задания}}`.
- Removed once unused: `skillComprehensionLine`, `skillComprehensionDone`, `skillWritingLine`, `skillWritingDone`.

- [ ] **Step 1: Write the failing tests**

```dart
// skill_row_test.dart
testWidgets('badge, name in the skill colour, count and a bar with no number', (tester) async {
  await pumpScreen(tester, Scaffold(body: SkillRow(name: 'listening', skill: UySkill.listening,
      title: kk().skillListening, line: kk().skillTasks(12), value: 0.8)), backend: FakeBackend());
  expect(tester.widget<SkillBadge>(find.byType(SkillBadge)).skill, UySkill.listening);
  expect(tester.widget<Text>(find.text(kk().skillListening)).style!.color, skillStyle(UySkill.listening).onTint);
  expect(find.text(kk().skillTasks(12)), findsOneWidget);
  final bar = tester.widget<LinearProgressIndicator>(find.descendant(
      of: find.byKey(const ValueKey('skill-bar-listening')), matching: find.byType(LinearProgressIndicator)));
  expect(bar.value, 0.8);
  expect(bar.color, skillStyle(UySkill.listening).color);
  expect(find.textContaining('%'), findsNothing);
  expectNoRed(tester);
});
testWidgets('no value, no bar', ...);                       // value: null → 'skill-bar-…' absent
testWidgets('a value out of range is clamped', ...);        // 1.2 → 1.0, -0.1 → 0.0
testWidgets('read out as one line', ...);                   // bySemanticsLabel('<title>, <line>')
for (final scale in [1.0, 1.3])
  testWidgets('no overflow at 320 px, text scale $scale, Russian', ...);  // ru().skillTasks(21), a long note

// progress_tab_test.dart, the skills group (re-point the old line assertions)
testWidgets('four skills in order, then grammar and vocabulary', (tester) async {
  replyAll(progress: {...progressJson(), 'skills': skillsJson()});   // speaking 7 tasks, 4.2 of 6
  await pumpTab(tester);
  double top(String name) => tester.getTopLeft(find.byKey(ValueKey('skill-row-$name'), skipOffstage: false)).dy;
  final order = ['speaking', 'listening', 'reading', 'writing', 'grammar', 'vocabulary'].map(top).toList();
  expect(order, orderedEquals([...order]..sort()));
  expect(find.text(kk().skillTasks(7), skipOffstage: false), findsOneWidget);
  final speaking = tester.widget<LinearProgressIndicator>(find.descendant(
      of: find.byKey(const ValueKey('skill-bar-speaking'), skipOffstage: false),
      matching: find.byType(LinearProgressIndicator, skipOffstage: false)));
  expect(speaking.value, closeTo(4.2 / 6, 0.001));
  expect(find.textContaining('%', skipOffstage: false), findsNothing);
  expect(find.textContaining('/ 6', skipOffstage: false), findsNothing);
});
testWidgets('a skill with nothing done: «0 тапсырма» and no bar', ...);          // listening done 0
testWidgets('a server without skills.speaking: no speaking row, the rest stay', ...);  // skillsJson(speaking: null)
testWidgets('a server without skills: no skills card', ...);                       // existing case, kept
testWidgets('a writing total above 6 fills the bar and no more', ...);            // recent_total 6.4 → value 1.0
testWidgets('«Тақырыпты жаттығу» still opens the topic list', ...);               // 'progress-practise-topic'
```

- [ ] **Step 2: Run** `flutter test test/features/progress`. Expected: the new tests FAIL (`SkillRow` is not defined; the row keys are absent).

- [ ] **Step 3: Add `skillTasks`**, run `flutter gen-l10n`.

- [ ] **Step 4: Implement `SkillRow`.** A row: `SkillBadge(skill, icon)` on the left; to its right the title (`UyType.label`, weight 600, the skill's `onTint`) and the line (`UyType.body`) in a `Wrap`, then an 8 px bar in the skill's `color` on `UyColors.glassRim` when `value` is not null (clamped to 0–1), then the note in `UyType.label`. The whole row is one `Semantics(label: '$title, $line')` over `ExcludeSemantics`.

- [ ] **Step 5: Rebuild `SkillsSection`.** Under the `progressSkillsTitle` heading, in order:

| Row | Shown | `line` | `value` |
|---|---|---|---|
| speaking | when `skills.speaking != null` | `skillTasks(done)` | `recentTotal / kTotalMax` |
| listening, reading | always | `skillTasks(done)` | `recentScore` |
| writing | always | `skillTasks(done)` | `recentTotal / kTotalMax` |
| grammar (`UySkill.practice`, `Icons.checklist_rounded`) | always | `progressGrammarLine(level, mastered, total)` | `mastered / total` (null when `total == 0`); note `progressGrammarEarlier(n)` when `n > 0` |
| vocabulary (`UySkill.practice`, `Icons.sort_by_alpha_rounded`) | always | `progressVocabularyLine(used, known, seen)` | none |

then the `progress-practise-topic` button as today. Titles come from `skillLabel` for the four skills and from `progressGrammar` / `progressVocabulary`.

- [ ] **Step 6: Remove the four unused strings**, `flutter gen-l10n`.

- [ ] **Step 7: Run** `flutter analyze && flutter test`. Expected: clean and green.

- [ ] **Step 8: Commit**

```bash
git add -A && git commit -m "feat: one row per skill on Прогресс, with speaking"
```

---

### Task 4: Прогресс in its new order

**Files:**
- Modify: `lib/features/progress/presentation/progress_tab.dart`, `widgets/level_card.dart`, `widgets/streak_card.dart`, `widgets/progress_cards.dart` (`TrendSection` and `AreaAveragesSection` merge into `RecentResultsSection`; `TotalsRow` goes), both ARB files
- Test: `test/features/progress/progress_tab_test.dart`

**Interfaces:**
- Consumes: `Progress` (`level`, `skills`, `streak`, `week`, `totals`, `trend`, `areas`), `LevelProgress.next`, `TrendChart`, `areaName`, `kAreaMax`, `WeekStrip`; the fixtures `progressJson`, `newLearnerProgressJson`, `skillsJson`.
- Produces:
  ```dart
  class LevelCard …                                   // key 'progress-level'; unchanged constructor
  class StreakCard extends StatelessWidget {
    const StreakCard({super.key, required this.streak, required this.week, required this.totals});
  }                                                   // keys 'streak-card', 'streak-missions', 'streak-minutes'
  class RecentResultsSection extends StatelessWidget {  // key 'progress-recent'; the empty line: key 'progress-empty'
    const RecentResultsSection({super.key, required this.trend, required this.areas});
  }
  ```
- New strings: `progressUnits(passed, total)`: «{passed} / {total} бөлім» / «{passed} из {total} разделов»; `progressMinutesLine(n)`: «{n} минут сөйледіңіз» / «Вы говорили {n} мин»; `progressEmpty`: «Алғашқы бағаланған миссиядан кейін нәтижелеріңіз осында көрінеді.» / «После первой оценённой миссии здесь появятся ваши результаты.»
- Removed once unused: `progressLevelUnits`, `progressMinutesSpoken`, `progressTrendEmpty`, `progressAreasEmpty`, `progressAreasTitle`.

- [ ] **Step 1: Write the failing tests** in `progress_tab_test.dart` (existing cases stay, re-pointed: the totals move into the streak card, area numbers go)

```dart
testWidgets('order: level, skills, streak and week, recent results', (tester) async {
  replyAll(progress: {...progressJson(), 'skills': skillsJson()});
  await pumpTab(tester);
  double top(String key) => tester.getTopLeft(find.byKey(ValueKey(key), skipOffstage: false)).dy;
  final order = [top('progress-level'), top('progress-skills'), top('streak-card'), top('progress-recent')];
  expect(order, orderedEquals([...order]..sort()));
});
testWidgets('the level card reads the level, an arrow, the next level; units under the bar', (tester) async {
  replyAll();                                                   // progressJson(): 4 of 15 units, next 'A2'
  await pumpTab(tester);
  final card = find.byKey(const ValueKey('progress-level'));
  expect(find.descendant(of: card, matching: find.byIcon(Icons.arrow_forward_rounded)), findsOneWidget);
  expect(find.descendant(of: card, matching: find.text('A2')), findsOneWidget);
  expect(find.text(kk().progressUnits(4, 15)), findsOneWidget);
});
testWidgets('the last level stands alone: no arrow', ...);                      // level.next == null
testWidgets('a completed level offers level-up, the only primary button', ...); // 'level-up-cta'; PrimaryButton findsOneWidget
testWidgets('missions done sits beside the streak; minutes under it', (tester) async {
  replyAll();
  await pumpTab(tester);
  final streak = find.byKey(const ValueKey('streak-card'), skipOffstage: false);
  expect(find.descendant(of: streak, matching: find.byKey(const ValueKey('streak-missions'), skipOffstage: false)),
      findsOneWidget);
  expect(find.text(kk().progressMinutesLine(34), skipOffstage: false), findsOneWidget);   // the fixture's 34 minutes
});
testWidgets('zero minutes spoken is not shown', ...);           // minutes_spoken 0 → 'streak-minutes' absent
testWidgets('area averages are bars without numbers', (tester) async {
  replyAll();
  await pumpTab(tester);
  for (final id in ['task', 'fluency', 'language']) {
    expect(find.byKey(ValueKey('area-bar-$id'), skipOffstage: false), findsOneWidget);
  }
  expect(find.textContaining('/ 1.5', skipOffstage: false), findsNothing);
  expect(find.text(kk().progressPronNotScored, skipOffstage: false), findsOneWidget);
});
testWidgets('a new learner: one empty sentence, no empty cards, no bars', (tester) async {
  replyAll(
    progress: {
      ...newLearnerProgressJson(),
      'skills': {
        ...skillsJson(mastered: 0, earlier: 0, seen: 0, used: 0, known: 0, speaking: const {'done': 0, 'recent_total': null}),
        for (final skill in ['listening', 'reading', 'writing']) skill: {'done': 0},
      },
    },
    runs: const [],
  );
  await pumpTab(tester);
  expect(find.byKey(const ValueKey('progress-level')), findsOneWidget);
  expect(find.text(kk().progressHistoryTitle, skipOffstage: false), findsNothing);   // no empty history card either
  expect(find.text(kk().progressEmpty, skipOffstage: false), findsOneWidget);
  expect(find.byKey(const ValueKey('progress-recent'), skipOffstage: false), findsNothing);
  expect(find.byKey(const ValueKey('streak-minutes'), skipOffstage: false), findsNothing);
  expect(find.text(kk().skillTasks(0), skipOffstage: false), findsNWidgets(4));
  expect(find.byType(PrimaryButton, skipOffstage: false), findsNothing);
  expectNoRed(tester);
});
testWidgets('one graded mission: the area bars show, the trend line waits for a second', ...);
for (final scale in [1.0, 1.3])
  testWidgets('no overflow at 320 px, text scale $scale, Russian', ...);   // scroll the whole tab
```

- [ ] **Step 2: Run** `flutter test test/features/progress/progress_tab_test.dart`. Expected: the new tests FAIL.

- [ ] **Step 3: Strings.** Add the three, run `flutter gen-l10n`.

- [ ] **Step 4: `LevelCard`.** Key `progress-level`. First row: the level code in `UyType.title`, then, when `level.next` is not null, `Icons.arrow_forward_rounded` (ink-soft) and the next code in `UyType.title` ink-soft. Then the bar, `progressUnits(passed, total)` in `UyType.label`, the existing `progressLevelLine`, and the level-up button when completed, as today.

- [ ] **Step 5: `StreakCard`.** It takes `totals`. Beside the streak text, right-aligned: the missions count in `UyType.title` over `progressMissionsDone` in `UyType.label` (key `streak-missions`). Under the row, when `totals.minutesSpoken > 0`: `progressMinutesLine(n)` in `UyType.label` (key `streak-minutes`). The week strip stays last. `TotalsRow` is deleted.

- [ ] **Step 6: `RecentResultsSection`.** With no trend point and no area average it is one `Text(progressEmpty)` in `UyType.bodySoft` (key `progress-empty`), no card. Otherwise a `ProgressSection` (key `progress-recent`, title `progressTrendTitle`): the `TrendChart` when there are at least two points; then the four areas, each as its name (`UyType.label`, ink) over an 8 px bar in the speaking `color` (key `area-bar-<id>`), with `progressPronNotScored` in place of the bar for an area with no value. No numbers.

- [ ] **Step 7: `ProgressTab._content`** becomes: `LevelCard`, `SkillsSection` (when the server sent skills), `StreakCard`, `RecentResultsSection`, `_RecentHistory`. `_RecentHistory` draws nothing when the runs loaded and there are none (today it is a titled card holding one sentence); `progressHistoryEmpty` is removed if nothing else reads it. While loading or after an error it shows as today.

- [ ] **Step 8: Remove the unused strings**, `flutter gen-l10n`.

- [ ] **Step 9: Run** `flutter analyze && flutter test`. Expected: clean and green (Бүгін uses `WeekStrip` and `progressProvider`, not `StreakCard`; its tests must stay green untouched).

- [ ] **Step 10: Commit**

```bash
git add -A && git commit -m "feat: Прогресс leads with the level and the skills; totals join the streak"
```

---

### Task 5: Жаттығу shows the learner's grammar count

**Files:**
- Modify: `lib/features/practice/presentation/practice_tab.dart`, `lib/features/home/tabs/today_tab.dart` (the warm-up tap only)
- Test: `test/features/practice/practice_tab_test.dart`

**Interfaces:**
- Consumes: `progressProvider`, `Skills.grammar`, `progressGrammarLine`, `practiceGrammarLine`; the test helper `pumpPractice`.
- Produces: no new API. The `practice-grammar` entry's line is `progressGrammarLine(level, mastered, total)` when progress has data, is not reloading or failed, and the server sent skills with `total > 0`; otherwise `practiceGrammarLine`.

- [ ] **Step 1: Write the failing tests**

```dart
testWidgets('the grammar entry shows the learner\'s own count', (tester) async {
  backend.reply('GET /v1/progress', FakeReply.ok({...progressJson(), 'skills': skillsJson()}));
  await pumpPractice(tester);
  expect(find.descendant(of: find.byKey(const ValueKey('practice-grammar')),
      matching: find.text(kk().progressGrammarLine('A2', 4, 36))), findsOneWidget);
});
testWidgets('without progress the grammar entry keeps its fixed line', (tester) async {
  backend.reply('GET /v1/progress', FakeReply.error(500, 'internal_error'));
  await pumpPractice(tester);
  expect(find.text(kk().practiceGrammarLine), findsOneWidget);
  expect(tester.takeException(), isNull);
});
testWidgets('a level with no grammar topics keeps the fixed line', ...);      // skillsJson(total: 0)
testWidgets('leaving the tab while the warm-up is open does not throw', ...);  // unmount the tab, then pop the warm-up
```

- [ ] **Step 2: Run** `flutter test test/features/practice/practice_tab_test.dart`. Expected: the first and the last FAIL.

- [ ] **Step 3: Implement.** `PracticeTab` reads `progressProvider` the way `TodayTab._progress` does (null while reloading or failed). In both warm-up taps (`practice_tab.dart`, `today_tab.dart`), check `context.mounted` after `await context.push` before `ref.invalidate`.

- [ ] **Step 4: Run** `flutter analyze && flutter test`. Expected: clean and green.

- [ ] **Step 5: Look at it.** With the backend branch running locally (`uv run uvicorn app.main:app_from_env --factory --port 8105`) and the app built for the iPhone 16 Pro simulator against it, screenshot Прогресс (top and scrolled) and Жаттығу. Expected: the speaking row with a real count, four rows in their colours, no numbers beside bars, no clipped text.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: Жаттығу shows the grammar count; mounted checks after the warm-up"
```

- [ ] **Step 7: Status line.** In `~/uyren-backend/docs/app-clear-path-v1.md`, say phase 3 is built on `uyren-backend` branch `feat/progress-speaking-skill` and `uyren-mobile` branch `feat/clear-path-3` (not pushed) and link this plan.
