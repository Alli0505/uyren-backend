# Clear path, phase 1 ("Find your way") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the app one colour-and-icon system for skills, four tabs (Бүгін · Жол · Жаттығу · Прогресс), a Бүгін with one next step, and a colour-coded Жол.

**Architecture:** App only. A small skill layer in `lib/design/` (style table + badge) that every screen reads; the router's shell gets new branches; Бүгін and Жол are rebuilt from existing providers (`pathProvider`, `warmupProvider`, `progressProvider`, `billingStatusProvider`) with no new data. The winding journey is deleted once nothing uses it.

**Tech Stack:** Flutter 3.47.7, Riverpod 3, go_router (StatefulShellRoute), kk/ru ARB files, `flutter_test` with `test/support/fake_backend.dart` and `pump_app.dart`.

**Spec:** `docs/app-clear-path-v1.md` (this repo). Mockups: https://claude.ai/artifact/HfMihNLPtZ3oEbtyUQeTmP (row A).

## Global Constraints

- All code changes are in `~/uyren-mobile`, on a branch `feat/clear-path-1` cut from `origin/main` (`7cc1375`). No backend change in this phase.
- Colours, exactly: speaking `#2F5BFF` / tint `#DFE7FF` / text `#1F45D6`; listening `#E08A00` / `#FFF0C7` / `#8A5A00`; reading `#0E9F8A` / `#D8F3EC` / `#0A7566` (nudged from the spec's `#0B7A6B`, which is 4.48:1); writing `#7A4DFF` / `#EDE7FF` / `#5B2FE0`; checkpoint ink / white / ink; practice ink-soft / `#E3E8F5` / ink.
- A skill's name is written in its text colour, never its bright colour. Text contrast ≥ 4.5:1, icons ≥ 3:1.
- Never colour alone: a skill colour always comes with its icon and its name.
- At most one `PrimaryButton` on any screen.
- No red anywhere new (`test/support/no_red.dart`). Touch targets ≥ 44 px.
- Every new string goes into both `lib/l10n/app_kk.arb` and `lib/l10n/app_ru.arb`, then `flutter gen-l10n`; the generated files are committed. Icons come from Material `Icons`; no new glyphs in text (`test/font_coverage_test.dart` must pass).
- Each task ends with `flutter analyze` clean and `flutter test` green for the whole suite.
- Commits: conventional format, no Claude attribution. Do not push; the owner is asked first.

## Decisions this plan makes (the spec is silent or allows it)

- **Detours stay on Жол.** The spec's Жол section does not mention them; today the detour row sits right before the `now` mission (`PathUnit.detourSlot`). It keeps that place, as a row with the speaking badge and the existing `DetourChip`.
- **Tests of deleted code are deleted.** The spec says tests are "updated, not deleted"; that holds for behaviour that survives. The journey line, its geometry and its intro are removed by the spec, so their tests go with them.
- **Checkpoint badge has a solid thin rim, not a dashed one.** Dashes need a custom painter for no gain in clarity.
- **The warm-up is called «Жылыну» / «Разминка»** on the new surfaces (the spec's word); the warm-up screen itself keeps its own title.
- **`todayTitle` becomes «Бүгін» / «Сегодня»** (the mockup's title; today's «Бүгінгі сабақ» promised one lesson above two buttons).

## Review Focus

1. `/v1/progress` slow or failing on Бүгін: the next-mission card must appear without it, with no streak chip and no week strip. (Test in Task 3.)
2. 320 px wide at text scale 1.3 on Бүгін, Жол and Жаттығу: no overflow. (Tests in Tasks 2, 3, 4.)
3. A three-line English mission title in the next-mission card and in a Жол row: wraps, never pushes «Бастау» off the card. (Tests in Tasks 3, 4.)
4. A unit with `total == 0`: progress bars show empty, nothing divides by zero. (Test in Task 4.)
5. Logging out from the pushed profile screen: lands on Welcome, not on a dead shell. (Test in Task 2.)

---

### Task 1: The skill system

**Files:**
- Create: `lib/design/skill.dart`, `lib/design/components/skill_badge.dart`, `lib/features/path/presentation/mission_skill.dart`
- Modify: `lib/design/design.dart` (export both design files), `lib/l10n/app_kk.arb`, `lib/l10n/app_ru.arb`
- Test: `test/design/skill_test.dart`, `test/design/skill_badge_test.dart`, `test/features/path/mission_skill_test.dart`

**Interfaces:**
- Consumes: `PathMission`, `PathMissionKind` (`lib/features/path/data/path_models.dart`); existing strings `skillListening`, `skillReading`, `skillWriting`, `journeyCheckpoint`.
- Produces:
  ```dart
  enum UySkill { speaking, listening, reading, writing, checkpoint, practice }
  @immutable class SkillStyle { Color color; Color tint; Color onTint; Color onColor; IconData icon; }
  SkillStyle skillStyle(UySkill skill);
  double contrastRatio(Color a, Color b);            // WCAG 2 ratio
  class SkillBadge extends StatelessWidget {
    const SkillBadge({super.key, required this.skill, this.size = 44,
        this.filled = false, this.done = false, this.icon});
  }
  UySkill skillOf(PathMission mission);              // checkpoint → checkpoint, task → speaking, …
  String skillLabel(AppLocalizations l10n, UySkill skill);
  ```

- [ ] **Step 1: Write the failing tests**

```dart
// test/design/skill_test.dart
test('every skill name is readable on its tint, every icon on its colour', () {
  for (final s in UySkill.values) {
    final st = skillStyle(s);
    expect(contrastRatio(st.onTint, st.tint), greaterThanOrEqualTo(4.5), reason: s.name);
    expect(contrastRatio(st.onColor, st.color), greaterThanOrEqualTo(3.0), reason: s.name);
  }
});
test('the four skills have four colours and four icons', () {
  final four = [UySkill.speaking, UySkill.listening, UySkill.reading, UySkill.writing];
  expect({for (final s in four) skillStyle(s).color}.length, 4);
  expect({for (final s in four) skillStyle(s).icon}.length, 4);
});
test('colours are the design table', () {
  expect(skillStyle(UySkill.speaking).color, const Color(0xFF2F5BFF));
  expect(skillStyle(UySkill.listening).tint, const Color(0xFFFFF0C7));
  expect(skillStyle(UySkill.reading).onTint, const Color(0xFF0A7566));
  expect(skillStyle(UySkill.writing).onTint, const Color(0xFF5B2FE0));
  expect(skillStyle(UySkill.practice).tint, const Color(0xFFE3E8F5));
});
test('contrastRatio: black on white is 21', () {
  expect(contrastRatio(const Color(0xFF000000), const Color(0xFFFFFFFF)), closeTo(21, 0.01));
});
```

```dart
// test/design/skill_badge_test.dart  (pump inside MaterialApp)
testWidgets('shows the skill icon on its tint', …      // Icons.headphones_rounded for listening; box colour == tint
testWidgets('filled: the bright colour behind the icon', …
testWidgets('done adds the tick', …                    // find.byKey(ValueKey('skill-done')) findsOneWidget
testWidgets('icon override replaces the skill icon', … // practice + Icons.checklist_rounded
testWidgets('is decorative: no semantics of its own', …
```

```dart
// test/features/path/mission_skill_test.dart
test('kind → skill', () {  // build missions with the path fixture's JSON, one per kind
  expect(skillOf(task), UySkill.speaking);
  expect(skillOf(checkpoint), UySkill.checkpoint);
  expect(skillOf(listening), UySkill.listening);
  expect(skillOf(reading), UySkill.reading);
  expect(skillOf(writing), UySkill.writing);
});
test('labels', () {
  expect(skillLabel(kk(), UySkill.speaking), 'Сөйлеу');
  expect(skillLabel(kk(), UySkill.checkpoint), kk().journeyCheckpoint);
  expect(skillLabel(ru(), UySkill.speaking), 'Говорение');
});
```

- [ ] **Step 2: Run them, watch them fail**

Run: `flutter test test/design/skill_test.dart test/design/skill_badge_test.dart test/features/path/mission_skill_test.dart`
Expected: FAIL to compile, "Undefined name 'UySkill'".

- [ ] **Step 3: Add the strings**

`skillSpeaking`: «Сөйлеу» / «Говорение». `skillPractice`: «Жаттығу» / «Практика». Run `flutter gen-l10n`.

- [ ] **Step 4: Implement `skill.dart`, `skill_badge.dart`, `mission_skill.dart`**

Icons: speaking `mic_rounded`, listening `headphones_rounded`, reading `menu_book_rounded`, writing `edit_rounded`, checkpoint `flag_rounded`, practice `replay_rounded`. `onColor` is white where white passes 3:1 on `color`, else `UyColors.ink`. Badge: rounded square (radius `size * 0.32`), icon `size * 0.5`; plain = `tint` + `onTint` icon; `filled` = `color` + `onColor` icon; checkpoint plain adds a 1.5 px `UyColors.inkFaint` rim; `done` adds an ink circle with a white check at the bottom-right corner, `ValueKey('skill-done')`; the whole badge is wrapped in `ExcludeSemantics`.

- [ ] **Step 5: Run the tests, then the suite**

Run: `flutter test test/design/skill_test.dart test/design/skill_badge_test.dart test/features/path/mission_skill_test.dart` → PASS. Then `flutter analyze && flutter test` → no issues, all green.

- [ ] **Step 6: Commit**

`git commit -m "feat: skill colours, icons and badge"`

---

### Task 2: Four tabs, the profile screen and Жаттығу

**Files:**
- Modify: `lib/core/router/routes.dart`, `lib/core/router/app_router.dart`, `lib/core/router/redirect.dart`, `lib/features/home/home_shell.dart`, `lib/features/home/tabs/today_avatar_button.dart`, `lib/features/path/presentation/path_screen.dart`, `lib/features/home/tabs/today_tab.dart` (the «Бүкіл жол» link only), `lib/features/topics/presentation/widgets/topic_deck.dart` and `shuffle_button.dart` (visible label), ARB files, `test/support/pump_app.dart`
- Move: `lib/features/home/tabs/me_tab.dart` → `lib/features/home/profile_screen.dart` (class `MeTab` → `ProfileScreen`); `lib/features/topics/presentation/topics_tab.dart` → `free_topics_screen.dart` (class `TopicsTab` → `FreeTopicsScreen`)
- Create: `lib/features/practice/presentation/practice_tab.dart`, `lib/features/practice/presentation/widgets/practice_entry.dart`
- Back targets: `mistakes_screen.dart`, `practice/presentation/topics_screen.dart` fall back to `Routes.practice`; `profile_edit_screen.dart`, `delete_account_screen.dart` fall back to `Routes.profile`
- Test: `test/core/router/redirect_test.dart`, `test/app_flow_test.dart`, `test/features/home/today_greeting_test.dart`, `test/features/home/me_tab_test.dart` → `profile_screen_test.dart`, `test/features/topics/topics_tab_test.dart` → `free_topics_screen_test.dart`, `test/features/onboarding/profile_edit_screen_test.dart`, new `test/features/practice/practice_tab_test.dart`, new `test/features/home/home_shell_test.dart`

**Interfaces:**
- Consumes: `SkillBadge`, `UySkill` (Task 1); `warmupProvider` and `Warmup.hasDue`; `TabPage`; `GlassScaffold(onBack:)`; `popOr`.
- Produces:
  ```dart
  // Routes
  static const path = '/home/path';          // was '/path'
  static const practice = '/home/practice';  // replaces topics
  static const profile = '/profile';         // replaces me (pushed, above the shell)
  static const freeTopics = '/topics';       // pushed
  // removed: Routes.topics, Routes.me
  class ProfileScreen extends ConsumerStatefulWidget   // today's Мен content in a GlassScaffold, back → popOr(context, Routes.today)
  class FreeTopicsScreen extends ConsumerWidget         // today's deck in a GlassScaffold, back → popOr(context, Routes.practice)
  class PracticeTab extends ConsumerWidget
  class PracticeEntry extends StatelessWidget {
    const PracticeEntry({super.key, required this.badge, required this.title,
        required this.line, required this.onTap});
  }
  ```
  Shell branches, in order: `TodayTab`, `PathScreen`, `PracticeTab`, `ProgressTab`. Tab icons: `wb_sunny_rounded`, `route_rounded`, `checklist_rounded`, `show_chart_rounded`.

- [ ] **Step 1: Write the failing tests**

```dart
// test/features/home/home_shell_test.dart (pump the real router, signed in, as app_flow_test does)
testWidgets('four tabs in order: Бүгін, Жол, Жаттығу, Прогресс', …
    // texts kk().tabToday, tabPath, tabPractice, tabProgress; kk().tabMe gone
testWidgets('the avatar opens the profile above the tabs; back returns to Бүгін', …
testWidgets('logging out from the profile lands on Welcome', …          // Review Focus 5

// test/features/practice/practice_tab_test.dart
testWidgets('three entries always: Грамматика, Еркін тақырып, Қателер банкі', …
    // keys practice-grammar, practice-topics, practice-mistakes; each has a one-line explanation
testWidgets('Жылыну shows only when the warm-up has something due', …   // key practice-warmup; fixes, words or grammar
testWidgets('each entry opens its screen', …
    // route:/practice/topics, route:/topics, route:/mistakes, route:/warmup
testWidgets('coming back from the warm-up reloads it', …                // second GET /v1/warmup
testWidgets('no PrimaryButton on the screen', …
testWidgets('no overflow at 320 px wide, text scale 1.3', …             // Review Focus 2

// test/core/router/redirect_test.dart: a signed-in, onboarded learner stays at
//   Routes.path, Routes.practice, Routes.profile, Routes.freeTopics
// test/features/topics/free_topics_screen_test.dart: every existing deck test kept, plus
testWidgets('says what it is: free speaking that counts toward the day', …  // kk().topicsLead
testWidgets('the shuffle button shows its label', …                        // find.text(kk().topicsShuffle)
// today_greeting_test: the avatar opens route:/profile (was route:/home/me)
// profile_edit_screen_test: falls back to route:/profile
```

- [ ] **Step 2: Run them, watch them fail**

Run: `flutter test test/features/home test/features/practice/practice_tab_test.dart test/core/router/redirect_test.dart test/features/topics`
Expected: FAIL to compile ("PracticeTab", "Routes.practice" undefined).

- [ ] **Step 3: Add the strings**

| key | kk | ru |
|---|---|---|
| `tabPath` | Жол | Путь |
| `tabPractice` | Жаттығу | Практика |
| `practiceWarmup` | Жылыну | Разминка |
| `practiceGrammar` | Грамматика | Грамматика |
| `practiceGrammarLine` | Тақырып бойынша қысқа жаттығулар | Короткие упражнения по темам |
| `practiceFreeTopics` | Еркін тақырып | Свободная тема |
| `practiceFreeTopicsLine` | Жолдан тыс еркін сөйлеу | Свободная речь вне пути |
| `practiceMistakesLine` | Бұрынғы түзетулеріңіз | Ваши прошлые исправления |
| `topicsLead` | Жолдан тыс еркін сөйлеу. Күнделікті миссияға есептеледі. | Свободная речь вне пути. Засчитывается как миссия дня. |

Remove `tabTopics` and `tabMe`. The warm-up entry's line is the existing `warmupCardBodyPractice`; the mistakes entry's title is the existing `meMistakes`.

- [ ] **Step 4: Routes, redirect, shell**

Change `Routes` as in Interfaces. In `redirect.dart` the `/home/` prefix already admits the tabs; add `Routes.profile` and `Routes.freeTopics` to the allowlist and drop the `Routes.path` line. `PathScreen` becomes a tab body: `TabPage(title: l10n.pathTitle, onRefresh: …)` instead of `GlassScaffold(onBack: …)`; its content is unchanged in this task. Бүгін's «Бүкіл жол» link uses `context.go(Routes.path)`. Add the new routes to `_stubRouter` in `test/support/pump_app.dart`.

- [ ] **Step 5: `ProfileScreen`, `FreeTopicsScreen`, `PracticeTab`**

`ProfileScreen`: the same children as `MeTab`, in a `GlassScaffold`. `TodayAvatarButton` calls `context.push(Routes.profile)`. `FreeTopicsScreen`: title, then `topicsLead` in `UyType.bodySoft`, then the deck and the theme chips; the shuffle button shows `topicsShuffle` as text under its icon. `PracticeTab`: `TabPage(title: l10n.tabPractice)` with `PracticeEntry` rows: warm-up (`SkillBadge(skill: practice)`), grammar (`icon: Icons.checklist_rounded`), free topics (`SkillBadge(skill: speaking)`), mistakes (`icon: Icons.list_alt_rounded`). A row is a `GlassCard` with the badge, title, one line and a chevron, min height 64.

- [ ] **Step 6: Run the tests, then the suite**

Run the Step 2 command → PASS. Then `flutter analyze && flutter test` → green (fix `app_flow_test.dart`'s tab taps: Мен is reached through the avatar now).

- [ ] **Step 7: Commit**

`git commit -m "feat: four tabs with profile behind the avatar and a practice hub"`

---

### Task 3: Бүгін with one next step

**Files:**
- Modify: `lib/features/home/tabs/today_tab.dart`, `lib/features/path/presentation/widgets/detour_card.dart` (its start button), `lib/design/components/primary_button.dart` (add `SecondaryButton`), ARB files
- Create: `lib/features/home/tabs/widgets/next_mission_card.dart`, `streak_chip.dart`, `today_week_card.dart`, `quick_practice.dart` (same folder)
- Test: `test/features/path/today_tab_test.dart`, `today_detour_test.dart`, `today_theme_test.dart`, `today_reload_test.dart`, `test/features/billing/today_quota_test.dart`, `test/features/level/level_today_test.dart`, `test/features/home/today_greeting_test.dart`, new `test/features/home/today_layout_test.dart`

**Interfaces:**
- Consumes: Task 1's `SkillBadge`, `skillOf`, `skillLabel`; `Routes.practiceTopics`, `Routes.freeTopics`, `Routes.mistakes`, `Routes.warmup`, `Routes.path`; `progressProvider` (`Progress.streak.days`, `Progress.week`); `WeekStrip` (`lib/features/progress/presentation/widgets/streak_card.dart`); `QuotaChip`; `openPathMission`.
- Produces:
  ```dart
  class NextMissionCard extends StatelessWidget {       // keys kept: today-hero, today-hero-title, today-start
    const NextMissionCard({super.key, required this.mission, required this.unit,
        required this.lang, required this.onStart});
    final PathMission mission; final PathUnit? unit; final String lang; final VoidCallback onStart;
  }
  class StreakChip extends StatelessWidget { const StreakChip({super.key, required this.days}); }   // key today-streak
  class TodayWeekCard extends StatelessWidget {                                                    // key today-week
    const TodayWeekCard({super.key, required this.streak, required this.week});
  }
  class QuickPractice extends StatelessWidget {          // keys today-warmup, quick-grammar, quick-topics, quick-mistakes
    const QuickPractice({super.key, required this.warmupDue, required this.onWarmup});
  }
  class SecondaryButton extends StatelessWidget {        // cobalt outline, same height as PrimaryButton
    const SecondaryButton({super.key, required this.label, required this.onPressed, this.loading = false});
  }
  ```

- [ ] **Step 1: Write the failing tests**

```dart
// test/features/home/today_layout_test.dart
testWidgets('one primary button, with a warm-up due and a detour open', (tester) async {
  // path with next + detour, warm-up with due items
  expect(find.byType(PrimaryButton), findsOneWidget);
  expect(find.byKey(const ValueKey('today-start')), findsOneWidget);
});
testWidgets('the next mission card names its skill', …
    // writing next: «ҚАЗІР · ЖАЗУ», pencil badge; speaking next: «ҚАЗІР · СӨЙЛЕУ» and the task type as a second line
testWidgets('the card shows the unit and its progress', …       // 'Отбасы және адамдар', kk().pathUnitProgress(2, 9), a bar
testWidgets('streak chip and week strip come from progress', …  // GET /v1/progress streak.days 2 → today-streak «2 күн», today-week
testWidgets('no streak chip at zero days', …
testWidgets('progress failing: the card is there, chip and strip are not', …        // Review Focus 1
testWidgets('progress slow: the card does not wait for it', …   // hold the progress reply; today-hero already found
testWidgets('quick practice: three tiles open grammar, free topics, mistakes', …
testWidgets('the warm-up row shows only when something is due and opens the warm-up', …
testWidgets('the journey is not on Бүгін', …                    // find.byKey(ValueKey('today-journey')) findsNothing
testWidgets('a three-line title keeps Бастау on the card', …    // Review Focus 3
testWidgets('no overflow at 320 px wide, text scale 1.3', …     // Review Focus 2
```

Existing files: keep every test whose behaviour survives and re-point it (hero title, type name in ru, Бастау opens the mission, refresh on return, pull to refresh, empty path, all done, load error, the reminder question, level loading, quota chip and gating, detour copy, start, skip and its errors). Warm-up tests tap `today-warmup` (the row) instead of `warmup-start`. Delete tests about the journey on Бүгін: "journey shows the current unit…", "the whole current theme is on Бүгін…", "a locked preview of the next theme…" and its ru twin, "the last theme has no preview", "a passed theme leaves Бүгін…", "a long theme scrolls…", "the journey draws itself once per unit…", "journey strip missions are gated too", "sits right before the now mission and starts the detour" (that behaviour is covered on Жол in Task 4). In `today_reload_test.dart`, "keeps the journey on screen" becomes "keeps the next mission card on screen".

- [ ] **Step 2: Run them, watch them fail**

Run: `flutter test test/features/home/today_layout_test.dart`
Expected: FAIL to compile ("NextMissionCard" undefined).

- [ ] **Step 3: Add the strings**

`todayTitle`: «Бүгін» / «Сегодня». `todayNow` (placeholder `skill`): «Қазір · {skill}» / «Сейчас · {skill}» (shown upper-cased). `todayStreak` (placeholder `days`): «{days} күн» / «{days} дн.». `todayQuick`: «Жылдам жаттығу» / «Быстрая практика».

- [ ] **Step 4: Implement the four widgets and `SecondaryButton`**

`NextMissionCard`: a `GlassCard` with, top to bottom: `SkillBadge` + `todayNow` in the skill's `onTint`; the title (max 3 lines); for speaking, `mission.typeName(lang)` in `UyType.bodySoft`; the unit title with `pathUnitProgress(done, total)` and a 6 px bar (empty when `total == 0`); `QuotaChip`; the `PrimaryButton`. `QuickPractice`: «Жылдам жаттығу», then the warm-up row when `warmupDue` (`PracticeEntry` from Task 2 with `practiceWarmup` and `warmupCardBodyPractice`), then three equal tiles in a row (badge above a label, min 44 px tall, `Semantics(button: true)`). `DetourCard`'s start button becomes a `SecondaryButton`.

- [ ] **Step 5: Rebuild `TodayTab._content`**

Order: next-mission card (or the all-done / empty message cards as today), `TodayWeekCard`, `QuickPractice`, the detour card. Title row trailing: `StreakChip` (when `days > 0`) then the avatar. `progressProvider` is watched with `switch` on `AsyncData` only: loading and error both mean "no chip, no strip". Pull to refresh also refreshes `progressProvider`, swallowing its error like the warm-up. Remove `UnitHeader`, `UnitJourney`, `NextUnitPreview`, `journeyIntroProvider` and the top-level `QuotaChip` from this file. The "orphan" case (a next mission outside every unit) passes `unit: null`.

- [ ] **Step 6: Run the tests, then the suite**

Run: `flutter test test/features/home test/features/path test/features/billing test/features/level` → PASS. Then `flutter analyze && flutter test` → green.

- [ ] **Step 7: Commit**

`git commit -m "feat: Бүгін with one next step, week strip and quick practice"`

---

### Task 4: Жол as a colour-coded list

**Files:**
- Modify: `lib/features/path/presentation/path_screen.dart`, ARB files
- Create: `lib/features/path/presentation/widgets/path_stop_row.dart`, `path_now_card.dart`, `unit_section.dart`, `skill_legend.dart`
- Delete: `lib/features/path/presentation/widgets/journey/` (all files), `mission_node.dart`, `detour_node.dart`, `lib/features/path/application/journey_intro.dart`; tests `test/features/path/journey/`, `test/features/path/mission_node_test.dart`
- Test: `test/features/path/path_screen_test.dart`, `test/features/billing/today_quota_test.dart` ("path screen missions are gated too")

**Interfaces:**
- Consumes: Task 1; `LearnerPath.units`, `currentUnit`, `next`, `detour`; `PathUnit.done/total/passed/isLocked/detourSlot`; `PathMission.state/canStart`; `openPathMission`, `openMission`; `DetourChip`; strings `pathStateDone/Now/Open/Locked`, `journeyNextLocked`, `pathUnitProgress`.
- Produces:
  ```dart
  class PathStopRow extends StatelessWidget {     // key 'stop-${mission.id}'
    const PathStopRow({super.key, required this.mission, required this.lang, required this.onOpen});
  }
  class PathNowCard extends StatelessWidget {     // key 'path-now'; button key 'path-start'
    const PathNowCard({super.key, required this.mission, required this.lang, required this.onStart});
  }
  class UnitSection extends StatelessWidget {     // key 'unit-${unit.id}'
    const UnitSection({super.key, required this.unit, required this.lang, required this.expanded,
        required this.onToggle, required this.onOpen, this.nextMissionId, this.detour, this.onDetour,
        this.showLockedHint = false});
  }
  class SkillLegend extends StatelessWidget { const SkillLegend({super.key}); }   // key 'skill-legend'
  ```

- [ ] **Step 1: Write the failing tests** (replace `path_screen_test.dart`'s cases)

```dart
testWidgets('every unit of the level is listed; the current one is open', …
    // all unit titles found; stops of the current unit found; stops of other units not found
testWidgets('the legend names the four skills', …
    // inside skill-legend: Сөйлеу, Тыңдау, Оқу, Жазу, each next to its icon
testWidgets('a stop shows its badge, title and skill name', …
    // listening stop: Icons.headphones_rounded and 'Тыңдау'; speaking stop: 'Сөйлеу', not its type name
testWidgets('done stops carry the tick', …          // skill-done count == number of done missions shown
testWidgets('the now stop is a card with the only primary button', …
    // path-now contains the title and path-start; find.byType(PrimaryButton) findsOneWidget
testWidgets('Бастау and a tap on a done stop open their missions; a locked stop does nothing', …
testWidgets('an open stop in a passed unit can be started', …   // expand the passed unit, tap the open stop
testWidgets('a passed unit is ticked and opens on tap; tap again closes it', …
testWidgets('locked units do not open; the first one explains why', …
    // kk().journeyNextLocked once; later locked units show a lock only
testWidgets('the detour row sits right before the now stop', …  // key path-detour, DetourChip, opens by startId
testWidgets('no detour row without a detour', …
testWidgets('a unit with no missions shows an empty bar', …     // Review Focus 4: total 0, no exception
testWidgets('a three-line title wraps in a row and in the now card', …           // Review Focus 3
testWidgets('no overflow at 320 px wide, text scale 1.3', …                      // Review Focus 2
testWidgets('rows read as "title, skill, state" to a screen reader', …
    // Semantics label contains titleEn, the skill label and pathStateDone/Open/Locked
testWidgets('empty path placeholder', …  // kept
testWidgets('load error offers a retry', …
```

- [ ] **Step 2: Run them, watch them fail**

Run: `flutter test test/features/path/path_screen_test.dart`
Expected: FAIL (keys `skill-legend`, `path-now` not found).

- [ ] **Step 3: Add the strings**

`pathLevel` (placeholder `level`): «{level} деңгейі» / «Уровень {level}».

- [ ] **Step 4: Implement the widgets and rebuild `PathScreen`**

Header: `pathLevel`, then `SkillLegend` (one wrapping line: for each of the four skills a 10 px swatch in `color`, the icon and the label in `UyColors.ink`). Then one `UnitSection` per unit. `PathScreen` becomes a `ConsumerStatefulWidget` holding the set of expanded unit ids; the current unit starts expanded; passed units toggle; locked units never expand. `UnitSection` header: title, `pathUnitProgress`, a 6 px bar, and a tick (passed) or lock (locked); the first locked unit after the current one gets `showLockedHint` and shows `journeyNextLocked`. Expanded body: a 2 px `UyColors.glassRim` rail behind the badges, then per mission a `PathStopRow` (plain badge, `done:` tick for done; title `UyType.body`; `skillLabel` in the style's `onTint`; locked rows at 0.55 opacity), except the mission whose id is `nextMissionId`, which is a `PathNowCard` (filled badge, `todayNow`, title, `PrimaryButton`). The detour row goes at `unit.detourSlot` of the current unit: speaking badge, title, `DetourChip`, key `path-detour`.

- [ ] **Step 5: Delete the journey**

Remove the files listed under Delete. `grep -rn "journey\|MissionNode\|DetourNode" lib test` must return only ARB keys still in use (`journeyCheckpoint`, `journeyNextLocked`); remove ARB keys that nothing references any more.

- [ ] **Step 6: Run the tests, then the suite**

Run: `flutter test test/features/path test/features/billing` → PASS. Then `flutter analyze && flutter test` → green.

- [ ] **Step 7: Commit**

`git commit -m "feat: Жол as a colour-coded list; remove the winding journey"`

---

## After the last task

Before the final review, look at it running: iOS simulator against the dev API on `:8105`, as Sado (kk) and once in ru. Walk Бүгін → «Бастау», the avatar → profile → back, Жол (open a passed unit, start the now stop), Жаттығу (all four entries). Screenshot each of the four tabs for the owner.
