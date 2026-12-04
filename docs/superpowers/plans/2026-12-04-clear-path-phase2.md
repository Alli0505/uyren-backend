# Clear path, phase 2 ("Do and see") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every mission one frame (close, title, skill badge, steps), put the task first on the speaking screen, and make every result lead with the score, the learner's own words and one fix.

**Architecture:** App only. Two small shared layers under `lib/features/shared/`: `mission_frame/` (top bar and step indicator, used by the speaking, writing, listening/reading and practice screens and by the speaking report) and `result/` (score header, marked learner text, collapsed full report, action bar, used by every result). Screens keep their controllers, routes and data; only their layout changes.

**Tech Stack:** Flutter 3.47.7, Riverpod 3, go_router, kk/ru ARB files, `flutter_test` with `test/support/fake_backend.dart`, `pump_app.dart` (`pumpScreen`, `settleNetwork`, `kk()`, `ru()`, `route:<path>` markers) and `no_red.dart`.

**Spec:** `docs/app-clear-path-v1.md` (this repo), sections "One frame for every mission" and "Results". Mockups: https://claude.ai/artifact/HfMihNLPtZ3oEbtyUQeTmP (row A, result).

## Global Constraints

- All code changes are in `~/uyren-mobile`, on a branch `feat/clear-path-2` cut from `origin/main` (`aeb58d4`). No backend change, no API change.
- At most one `PrimaryButton` on any screen. The second action is a `SecondaryButton`, a link a `QuietButton`.
- Skill colours come from `skillStyle(UySkill)` only; a skill's name is written in its `onTint` colour.
- Never colour alone: praise is an **underline**, a fixable span is a **highlight**, and a legend names both.
- No red, no "wrong", no "fail" (`test/support/no_red.dart` on every new screen test).
- Nothing reachable today is lost: every report section, the feedback link, repeat, the writing correction and praise sheets, the model answer.
- Touch targets ≥ 44 px. Text contrast ≥ 4.5:1, marks and icons ≥ 3:1.
- Every new string goes into both `lib/l10n/app_kk.arb` and `lib/l10n/app_ru.arb`, then `flutter gen-l10n`; generated files are committed. A string no code uses any more is removed from both files. Icons from Material `Icons`; no new glyphs in text (`test/font_coverage_test.dart` must pass).
- Existing tests are re-pointed at the new keys, not deleted; tests of a deleted widget move to the widget that replaces it.
- Each task ends with `flutter analyze` clean and `flutter test` green for the whole suite.
- Commits: conventional format, no Claude attribution. Do not push; the owner is asked first.

## Decisions this plan makes (the spec is silent or allows it)

- **Steps go by mission kind.** Speaking shows Дайындық → Тапсырма → Нәтиже; writing, listening, reading and practice show Тапсырма → Нәтиже. A speaking mission with no Get ready (or one the learner skipped) opens on Тапсырма with Дайындық shown as passed. A report opened from history shows no steps.
- **The placement call and the warm-up keep their own top bars.** They are not mission kinds in the spec.
- **The speaking task block is one card:** the task type as a small overline, Uyren's instruction in the learner's language, then the points under «Осылар туралы айтыңыз». tilmate's reference card (price list, timetable) follows it when the task has one.
- **The timing line sits above the mic and counts down:** «Дайындық 0:24 · 45–60 с сөйлеу» while preparing, «45–60 с сөйлеу» afterwards. The spec's static «30 с дайындық» would never be seen: the countdown starts when the card opens.
- **The band chip uses the skill's tint.** The four band colours (mint, blue, sky, peach) go; the word carries the meaning.
- **Praise teal is `#0A7566`** (reading's text teal; the bright `#0E9F8A` is under 3:1 on the app's ground).
- **«Келесі» lands on Жол,** which brings the mission to do now into view. It does not open the next mission by itself.
- **"From a path mission" means the mission id is in the loaded path** (a unit's mission or the open detour). A free topic's result shows «Дайын» instead of «Келесі»; a report from history shows no bottom bar.
- **Practice's summary uses the same header** as listening and reading, and keeps «Дайын».
- **«Пікір қалдыру» moves** from the report's bottom bar to the end of its scroll.
- **Writing's marks stay tappable** (their sheets are the only place a writing correction is explained); speaking's are not, as today.
- **«Толық есеп» lists every correction, the first one included,** so the list reads whole.

## Review Focus

1. A report with no corrections and no praise: no «Былай айтыңыз», no legend, the text plain, «Толық есеп» still opens. (Test in Task 4.)
2. A praise span overlapping a fix span, a span out of range, a span cutting an emoji's surrogate pair: the whole text still renders and the bad span is dropped. (Tests in Task 3.)
3. 320 px wide at text scale 1.3: the frame with a two-line title and three steps, the result header with a long Russian band label, the action bar. No overflow. (Tests in Tasks 1 and 3.)
4. Closing a speaking mission mid-recording from the new close button still asks first; close while sending does nothing. (Existing tests re-pointed in Task 2.)
5. The path not loaded, or failed, when a result opens: the mission is treated as not on the path, so «Дайын», never a crash or a dead «Келесі». (Test in Task 4.)

---

### Task 1: The mission frame

**Files:**
- Create: `lib/features/shared/mission_frame/mission_frame.dart`, `lib/features/shared/mission_frame/step_indicator.dart`
- Modify: `lib/features/practice/presentation/practice_screen.dart`, `lib/features/comprehension/presentation/comprehension_screen.dart`, `lib/features/writing/presentation/writing_screen.dart`, `lib/l10n/app_kk.arb`, `lib/l10n/app_ru.arb`
- Test: `test/features/shared/mission_frame_test.dart` (new); update `test/features/practice/practice_screen_test.dart`, `test/features/comprehension/comprehension_screen_test.dart`, `test/features/writing/writing_screen_test.dart`

**Interfaces:**
- Consumes: `UySkill`, `skillStyle`, `SkillBadge`, `GlassBackground`, `UyColors`, `UyType`, `UySpace`; existing string `missionClose`.
- Produces:
  ```dart
  enum MissionStep { prepare, task, result }
  const kSpeakingSteps = [MissionStep.prepare, MissionStep.task, MissionStep.result];
  const kTaskSteps = [MissionStep.task, MissionStep.result];
  String stepLabel(AppLocalizations l10n, MissionStep step);

  class StepIndicator extends StatelessWidget {            // key 'mission-steps'
    const StepIndicator({super.key, required this.steps, required this.current, required this.color});
    final List<MissionStep> steps; final MissionStep? current; final Color color;
  }                                                        // each segment: key 'step-<name>-<done|now|todo>'

  class MissionFrame extends StatelessWidget {
    const MissionFrame({super.key, required this.skill, required this.title, required this.onClose,
        required this.children, this.steps = const [], this.step, this.badgeIcon, this.bottom});
  }                                                        // keys 'mission-close', 'mission-title'
  ```
- New strings: `stepPrepare` «Дайындық» / «Подготовка»; `stepTask` «Тапсырма» / «Задание»; `stepResult` «Нәтиже» / «Результат»; `stepOf(n, total, name)` «{n} / {total}: {name}» (both languages).

- [ ] **Step 0: Branch.** `cd ~/uyren-mobile && git fetch origin && git switch -c feat/clear-path-2 origin/main`. Expected: on `feat/clear-path-2` at `aeb58d4`.

- [ ] **Step 1: Write the failing frame tests** in `test/features/shared/mission_frame_test.dart`

```dart
Widget frame({List<MissionStep> steps = kTaskSteps, MissionStep? step = MissionStep.task,
    String title = 'An email to a friend', VoidCallback? onClose}) => MissionFrame(
  skill: UySkill.writing, title: title, onClose: onClose ?? () {},
  steps: steps, step: step, children: const [Text('body')]);

testWidgets('shows close, the title, the skill badge and the current step', (tester) async {
  var closed = 0;
  await pumpScreen(tester, frame(onClose: () => closed++), backend: FakeBackend());
  expect(find.text('An email to a friend'), findsOneWidget);
  expect(find.byType(SkillBadge), findsOneWidget);
  expect(find.byKey(const ValueKey('step-task-now')), findsOneWidget);
  expect(find.byKey(const ValueKey('step-result-todo')), findsOneWidget);
  expect(find.text(kk().stepPrepare), findsNothing);
  await tester.tap(find.byKey(const ValueKey('mission-close')));
  expect(closed, 1);
});
testWidgets('steps before the current one read as done', (tester) async {
  await pumpScreen(tester, frame(steps: kSpeakingSteps, step: MissionStep.result), backend: FakeBackend());
  expect(find.byKey(const ValueKey('step-prepare-done')), findsOneWidget);
  expect(find.byKey(const ValueKey('step-task-done')), findsOneWidget);
  expect(find.byKey(const ValueKey('step-result-now')), findsOneWidget);
});
testWidgets('no current step: every step is still to do', (tester) async {
  await pumpScreen(tester, frame(steps: kSpeakingSteps, step: null), backend: FakeBackend());
  expect(find.byKey(const ValueKey('step-prepare-todo')), findsOneWidget);
});
testWidgets('no steps, no indicator', (tester) async {
  await pumpScreen(tester, frame(steps: const []), backend: FakeBackend());
  expect(find.byKey(const ValueKey('mission-steps')), findsNothing);
});
testWidgets('the indicator is read out as one line', (tester) async {
  await pumpScreen(tester, frame(steps: kSpeakingSteps), backend: FakeBackend());
  expect(find.bySemanticsLabel(kk().stepOf(2, 3, kk().stepTask)), findsOneWidget);
});
for (final scale in [1.0, 1.3])
  testWidgets('no overflow at 320 px wide, text scale $scale', (tester) async {
    // set tester.view / textScaleFactorTestValue as test/features/home/today_layout_test.dart does
    await pumpScreen(tester, frame(steps: kSpeakingSteps,
        title: 'Describe the best trip you have ever taken with your family'),
        backend: FakeBackend(), locale: AppLocales.ru);
    expect(tester.takeException(), isNull);
  });
```

- [ ] **Step 2: Run** `flutter test test/features/shared/mission_frame_test.dart`. Expected: FAIL, `MissionFrame` is not defined.

- [ ] **Step 3: Add the four strings** to both ARB files and run `flutter gen-l10n`.

- [ ] **Step 4: Implement `StepIndicator`** in `step_indicator.dart`. Equal `Expanded` segments, so three labels can never overflow: a 4 px bar (done and now in `color`, todo in `UyColors.glassRim`) with the label under it in `UyType.label`, one line, ellipsis (now: ink, weight 600; done: ink-soft; todo: ink-faint). The whole row is one `Semantics(label: l10n.stepOf(index + 1, steps.length, name))` over `ExcludeSemantics`; with no current step the label is the step names joined by «, ».

- [ ] **Step 5: Implement `MissionFrame`** in `mission_frame.dart`. `Scaffold` on `UyColors.ground` → `GlassBackground` → `SafeArea` → `Column`: a top row (close `IconButton` with `Icons.close_rounded` and tooltip `missionClose`; the title in `UyType.headline`, centred, two lines at most, ellipsis; a 48 px box holding `SkillBadge(skill: skill, size: 32, icon: badgeIcon)`), the `StepIndicator` in the skill's `color` when `steps` is not empty, an `Expanded` `ListView` of `children` padded by `UySpace.screen`, then `bottom` padded as `GlassScaffold` pads it.

- [ ] **Step 6: Run** the frame tests. Expected: PASS.

- [ ] **Step 7: Write the failing screen tests.** In each of the three screen test files add one test and re-point any lookup of the old back arrow at `ValueKey('mission-close')`:

| Screen test | Asserts |
|---|---|
| practice | title is the topic's name; `step-task-now` while answering; after the last answer `step-result-now`; no `step-prepare-*` |
| comprehension (listening and reading) | title is `titleEn`; the badge's skill is listening / reading (`tester.widget<SkillBadge>(...).skill`); `step-task-now`, then `step-result-now` when done |
| writing | title is the task's `titleEn`; `step-task-now` while editing, waiting and not graded; `step-result-now` on the report |

Run them. Expected: FAIL, no `mission-close` key.

- [ ] **Step 8: Adopt the frame** in the three screens, replacing `GlassScaffold`:

| Screen | `skill` | `title` | `step` is `result` when | Body lines removed (the frame says them) |
|---|---|---|---|---|
| `PracticeScreen` | `practice`, `badgeIcon: Icons.checklist_rounded` | topic name, else `practiceTitle` | `PracticePhase.done` | the `practiceTitle` label and the topic title |
| `ComprehensionScreen` | `listening` / `reading` by `source` | `item.titleEn`, else the skill's name | `ComprehensionPhase.done` | the skill label and the `titleEn` title (the translated title line stays) |
| `WritingScreen` | `writing` | `view.task.titleEn`, else `writingType` | `WritingPhase.report` | the `writingType` label |

All three pass `steps: kTaskSteps`; `onClose` is each screen's existing `close`.

- [ ] **Step 9: Run** `flutter analyze && flutter test`. Expected: analyzer clean, whole suite green.

- [ ] **Step 10: Commit**

```bash
git add -A && git commit -m "feat: one frame for every mission — close, title, skill badge and steps"
```

---

### Task 2: The speaking screen and Get ready

**Files:**
- Create: `lib/features/answer/presentation/widgets/speaking_task_card.dart`
- Modify: `lib/features/answer/presentation/answer_screen.dart`, `lib/features/answer/presentation/widgets/answer_panels.dart`, `lib/features/answer/presentation/widgets/get_ready_panel.dart`, both ARB files
- Test: `test/features/answer/answer_screen_test.dart`

**Interfaces:**
- Consumes: `MissionFrame`, `kSpeakingSteps`, `MissionStep` (Task 1); `MissionInfo` (`typeName`, `instruction`, `points`, `card`), `AnswerState`, `AnswerPhase`, `TaskCardView`, `MissionMicButton`, `clockText`.
- Produces:
  ```dart
  class SpeakingTaskCard extends StatelessWidget {          // key 'answer-task'; the points keep key 'answer-goals'
    const SpeakingTaskCard({super.key, required this.info, required this.lang});
  }
  class AnswerTimingLine extends StatelessWidget {          // key 'answer-timing'; replaces AnswerTimingRow
    const AnswerTimingLine({super.key, required this.state});
  }
  ```
- New strings: `answerPointsLabel` «Осылар туралы айтыңыз» / «Расскажите об этом»; `answerTimingPrep(time, min, max)` «Дайындық {time} · {min}–{max} с сөйлеу» / «Подготовка {time} · говорите {min}–{max} с»; `answerTimingSpeak(min, max)` «{min}–{max} с сөйлеу» / «Говорите {min}–{max} с».
- Changed strings: `getReadyStarters` → «Сөзді осылай бастаңыз» / «Начните так»; `getReadyWords` → «Керек сөздер» / «Нужные слова».
- Removed once unused: `answerSpeakFor`, `answerPrepLeft`. (`missionPointsTitle` stays: the placement screen uses it.)

- [ ] **Step 1: Write the failing tests** (use the file's existing fakes and pump helper; re-point the three `answer-close` taps at `mission-close` and any `answer-prep` lookup at `answer-timing`)

```dart
testWidgets('the task comes first, then the timing line, the mic and its caption', (tester) async {
  await pumpAnswer(tester);                                  // answerTaskJson(): points, a card, no Get ready
  expect(find.byType(GlassChip), findsNothing);
  expect(find.text(kk().answerPointsLabel), findsOneWidget);
  double top(Finder f) => tester.getTopLeft(f).dy;
  final task = top(find.byKey(const ValueKey('answer-task')));
  final timing = top(find.byKey(const ValueKey('answer-timing')));
  final mic = top(find.byType(MissionMicButton));
  final caption = top(find.text(kk().answerOneTake));
  expect(task < timing && timing < mic && mic < caption, isTrue);
  expectNoRed(tester);
});
testWidgets('the timing line counts the preparation down, then keeps only the speaking time', (tester) async {
  backend.reply(kTaskRoute, FakeReply.ok(answerTaskJson(prepS: 30)));   // speak 45–60 s
  await pumpAnswer(tester);
  expect(find.text(kk().answerTimingPrep('0:30', 45, 60)), findsOneWidget);
  await tester.pump(const Duration(seconds: 31));
  await tester.pump();
  expect(find.text(kk().answerTimingSpeak(45, 60)), findsOneWidget);
});
testWidgets('a task with no preparation time shows only the speaking time', ...);   // answerTaskJson(prepS: 0)
testWidgets('the reference card follows the task card', ...);                         // 'answer-task' above 'task-card'
testWidgets('a task with no Get ready opens on Тапсырма with Дайындық passed', ...);  // 'step-prepare-done', 'step-task-now'
testWidgets('steps: Дайындық on Get ready, Тапсырма on the card', (tester) async {
  backend.reply(kTaskRoute, FakeReply.ok(answerTaskJson(getReady: getReadyJson())));
  await pumpAnswer(tester);
  expect(find.byKey(const ValueKey('step-prepare-now')), findsOneWidget);
  await tester.tap(find.byKey(const ValueKey('get-ready-go')));
  await settleNetwork(tester);
  expect(find.byKey(const ValueKey('step-prepare-done')), findsOneWidget);
  expect(find.byKey(const ValueKey('step-task-now')), findsOneWidget);
});
testWidgets('Get ready sections carry the speaking badge and the new titles', (tester) async {
  backend.reply(kTaskRoute, FakeReply.ok(answerTaskJson(getReady: getReadyJson())));
  await pumpAnswer(tester);
  expect(find.text(kk().getReadyStarters), findsOneWidget);
  expect(find.descendant(of: find.byKey(const ValueKey('get-ready')), matching: find.byType(SkillBadge)),
      findsNWidgets(2));
});
```

- [ ] **Step 2: Run** `flutter test test/features/answer/answer_screen_test.dart`. Expected: the new tests FAIL (no `answer-task`, no `mission-close`).

- [ ] **Step 3: Strings.** Add, change and remove as listed; `flutter gen-l10n`.

- [ ] **Step 4: Implement `SpeakingTaskCard`.** One `GlassCard`: the task type (`info.typeName(lang)`) as an overline in `UyType.label` and the speaking `onTint` colour, when not empty; the instruction in `UyType.body`, when not empty; then `answerPointsLabel` in `UyType.label` and the points as today's `_Goals` rows (moved here with their `answer-goals` key). A task with no points shows no label.

- [ ] **Step 5: Implement `AnswerTimingLine`** in `answer_panels.dart`, replacing `AnswerTimingRow`: one centred `Text` in `UyType.label`; `answerTimingPrep(clockText(prepLeftS), min, max)` while `phase == ready && prepLeftS > 0`, else `answerTimingSpeak(min, max)`; nothing when the task has no timing.

- [ ] **Step 6: Rebuild the screen.** `AnswerScreen` uses `MissionFrame(skill: UySkill.speaking, title: task?.info.title ?? '', steps: kSpeakingSteps, step: …, onClose: close, bottom: …)` inside its `PopScope`; `step` is null until the task loads, `prepare` in `AnswerPhase.getReady`, else `task`. `_Body` returns a list: `SpeakingTaskCard`, then `TaskCardView` when the task has a card. `MissionHeader`, the one-take label and the chips leave the body. In `AnswerControls`' ready state the column is: the existing note (mic denied, empty take, prep over), `AnswerTimingLine`, the mic, then `answerOneTake` as a centred caption in `UyType.label`.

- [ ] **Step 7: Get ready.** `GetReadyPanel` becomes a `Column` (the frame scrolls), keeps key `get-ready`; each section's header is a row of `SkillBadge(skill: UySkill.speaking, size: 28)` and the title in `UyType.headline`.

- [ ] **Step 8: Run** `flutter analyze && flutter test`. Expected: clean and green (the leave-confirmation and sending tests pass through `mission-close`).

- [ ] **Step 9: Commit**

```bash
git add -A && git commit -m "feat: speaking screen leads with the task; Get ready sections wear the speaking badge"
```

---

### Task 3: Shared result pieces

**Files:**
- Create: `lib/features/shared/result/result_header.dart`, `learner_text.dart`, `correction_tile.dart`, `full_report.dart`, `result_actions.dart` (same folder); `lib/features/path/presentation/next_on_path.dart`
- Modify: `lib/design/tokens.dart` (`UyColors.praise`), `lib/features/path/data/path_models.dart`, `lib/features/report/presentation/widgets/report_sections.dart` (`CorrectionTile`, `TopicPractiseRow`, `TextMark` and `markedSpans` move out), every importer of those (`grep -rn "CorrectionTile\|TopicPractiseRow\|markedSpans" lib test`), both ARB files
- Test: `test/features/shared/result_header_test.dart`, `learner_text_test.dart`, `full_report_test.dart`, `result_actions_test.dart` (new); `test/features/path/path_models_test.dart`; the existing `markedSpans` tests move to `learner_text_test.dart`

**Interfaces:**
- Consumes: `SkillBadge`, `skillStyle`, `contrastRatio`, `PrimaryButton`, `SecondaryButton`, `GlassCard`, `pathProvider`, `progressProvider`, `billingStatusProvider`, `Routes.path`; existing string `practiceDone` («Дайын»).
- Produces:
  ```dart
  // tokens.dart
  static const praise = Color(0xFF0A7566);

  // result_header.dart
  @immutable class ResultBar { const ResultBar(this.label, this.value); final String label; final double? value; } // 0–1; null = not scored
  class ResultHeader extends StatelessWidget {
    const ResultHeader({super.key, required this.skill, required this.score, required this.outOf,
        this.scoreLabel, this.band, this.bars = const [], this.notScoredLabel = '', this.caption, this.footer});
  }   // keys: 'result-total' (one Text.rich reading "<score> / <outOf>"), 'result-band', 'result-bar-<i>'

  // learner_text.dart
  enum MarkKind { praise, fix }
  @immutable class LearnerMark {
    const LearnerMark(this.start, this.end, this.kind, {this.onTap});
    final int? start; final int? end; final MarkKind kind; final VoidCallback? onTap;
  }
  TextStyle markStyle(MarkKind kind);  // praise: solid underline, UyColors.praise, thickness 2; fix: background UyColors.marker at 55 %
  List<TextSpan> learnerSpans(String text, List<LearnerMark> marks,
      {Map<int, GestureRecognizer> recognizers = const {}});
  class LearnerText extends StatefulWidget {                // owns one TapGestureRecognizer per tappable mark
    const LearnerText({super.key, required this.text, required this.marks});
  }
  class MarkLegend extends StatelessWidget {                // key 'mark-legend'; only the kinds present; nothing when neither
    const MarkLegend({super.key, required this.praise, required this.fix});
  }

  // correction_tile.dart: CorrectionTile and TopicPractiseRow, moved unchanged

  // full_report.dart
  class FullReport extends StatefulWidget {                 // key 'result-full'; header key 'result-full-toggle'
    const FullReport({super.key, required this.children});  // closed at first; children are built only when open
  }

  // result_actions.dart
  class ResultActions extends StatelessWidget {
    const ResultActions({super.key, this.onNext, this.onDone, this.onRetry, this.retryLabel = ''});
  }   // onNext → PrimaryButton «Келесі», key 'result-next'; else onDone → PrimaryButton «Дайын», key 'result-done';
      // onRetry → SecondaryButton(retryLabel), key 'result-retry'. Asserts onNext != null || onDone != null.

  // path_models.dart, on LearnerPath
  bool holds(String missionId);        // a mission of any unit, or the open detour's startId

  // next_on_path.dart
  bool isOnPath(WidgetRef ref, String? missionId);            // watches pathProvider; false for null, and while it is loading or failed
  void goToNextOnPath(BuildContext context, WidgetRef ref);   // refresh billing, invalidate path and progress, context.go(Routes.path)
  ```
- New strings: `resultYouSaid` «Сіз айттыңыз» / «Вы сказали»; `resultYouWrote` «Сіз жаздыңыз» / «Вы написали»; `resultSayItThisWay` «Былай айтыңыз» / «Скажите так»; `resultWriteItThisWay` «Былай жазыңыз» / «Напишите так»; `resultFull` «Толық есеп» / «Полный отчёт»; `resultNext` «Келесі» / «Дальше»; `resultSayAgain` «Қайта айту» / «Сказать ещё раз»; `resultWriteAgain` «Қайта жазу» / «Написать заново»; `resultLegendPraise` «жақсы шықты» / «получилось хорошо»; `resultLegendFix` «былай жақсырақ» / «можно лучше»; `resultCorrect` «дұрыс» / «верно».

- [ ] **Step 1: Write the failing tests**

```dart
// learner_text_test.dart (plus the moved markedSpans cases, rewritten on learnerSpans)
test('praise is underlined, a fix is highlighted', () {
  final spans = learnerSpans('I goed home fast', const [
    LearnerMark(2, 6, MarkKind.fix), LearnerMark(12, 16, MarkKind.praise)]);
  expect(spans.map((s) => s.text), ['I ', 'goed', ' home ', 'fast']);
  expect(spans[1].style?.backgroundColor, isNotNull);
  expect(spans[1].style?.decoration, isNull);
  expect(spans[3].style?.decoration, TextDecoration.underline);
  expect(spans[3].style?.decorationColor, UyColors.praise);
});
test('an overlapping, out-of-range or pair-cutting mark is dropped and the text stays whole', () {
  const text = 'I like 🍕 a lot';
  final spans = learnerSpans(text, const [
    LearnerMark(2, 6, MarkKind.praise), LearnerMark(4, 9, MarkKind.fix),   // overlaps the first
    LearnerMark(8, 10, MarkKind.fix),                                       // cuts the emoji
    LearnerMark(10, 99, MarkKind.fix), LearnerMark(null, 3, MarkKind.fix)]);
  expect(spans.map((s) => s.text).join(), text);
  expect(spans.where((s) => s.style != null), hasLength(1));
});
test('the praise underline is visible on the ground and on a card', () {
  expect(contrastRatio(UyColors.praise, UyColors.ground), greaterThanOrEqualTo(3.0));
  expect(contrastRatio(UyColors.praise, const Color(0xFFFFFFFF)), greaterThanOrEqualTo(3.0));
});
testWidgets('tapping a mark calls its handler', ...);       // LearnerMark(..., onTap: () => taps++), tester.tapAt on the span
testWidgets('the legend names only the marks that are there', (tester) async {
  await pumpScreen(tester, const Scaffold(body: MarkLegend(praise: true, fix: false)), backend: FakeBackend());
  expect(find.text(kk().resultLegendPraise), findsOneWidget);
  expect(find.text(kk().resultLegendFix), findsNothing);
});
testWidgets('no marks, no legend', ...);                    // MarkLegend(praise: false, fix: false) → key 'mark-legend' absent

// result_header_test.dart
testWidgets('score, band and bars without numbers', (tester) async {
  await pumpScreen(tester, const Scaffold(body: ResultHeader(skill: UySkill.speaking, score: '4.2', outOf: '6',
      band: 'Деңгейге сай', bars: [ResultBar('Тапсырма', 0.8), ResultBar('Айтылым', null)],
      notScoredLabel: 'бағаланбады')), backend: FakeBackend());
  expect(find.text('4.2 / 6'), findsOneWidget);
  expect(find.byKey(const ValueKey('result-band')), findsOneWidget);
  expect(tester.widget<LinearProgressIndicator>(find.descendant(
      of: find.byKey(const ValueKey('result-bar-0')), matching: find.byType(LinearProgressIndicator))).value, 0.8);
  expect(find.descendant(of: find.byKey(const ValueKey('result-bar-1')),
      matching: find.byType(LinearProgressIndicator)), findsNothing);
  expect(find.text('бағаланбады'), findsOneWidget);
  expect(find.textContaining('1.5'), findsNothing);
  expectNoRed(tester);
});
testWidgets('no band and no bars: only the score and its label', ...);   // score '4', outOf '5', scoreLabel kk().resultCorrect
for (final scale in [1.0, 1.3])
  testWidgets('no overflow at 320 px, text scale $scale, long Russian band', ...);  // band 'Почти на уровне B1', four bars

// full_report_test.dart
testWidgets('closed at first; a tap opens it, another closes it', (tester) async {
  await pumpScreen(tester, const Scaffold(body: FullReport(children: [Text('inside')])), backend: FakeBackend());
  expect(find.text(kk().resultFull), findsOneWidget);
  expect(find.text('inside'), findsNothing);
  await tester.tap(find.byKey(const ValueKey('result-full-toggle')));
  await tester.pumpAndSettle();
  expect(find.text('inside'), findsOneWidget);
});

// result_actions_test.dart
testWidgets('«Келесі» is the one primary button; retry is secondary', ...);  // onNext + onRetry → one PrimaryButton, one SecondaryButton
testWidgets('without a next step the primary is «Дайын»', ...);              // onDone only → 'result-done', no 'result-next'
testWidgets('no overflow at 320 px, text scale 1.3, Russian', ...);

// path_models_test.dart
test('holds: a unit mission and the open detour, nothing else', () {
  final path = LearnerPath.fromJson(pathJson(/* with a detour */));
  expect(path.holds(path.units.first.missions.first.id), isTrue);
  expect(path.holds(path.detour!.startId), isTrue);
  expect(path.holds('S-A1-FREE-07'), isFalse);
});
```

- [ ] **Step 2: Run** `flutter test test/features/shared test/features/path/path_models_test.dart`. Expected: FAIL, the new names are not defined.

- [ ] **Step 3: Strings and the token.** Add the eleven strings; `flutter gen-l10n`; add `UyColors.praise`.

- [ ] **Step 4: Move** `CorrectionTile` and `TopicPractiseRow` to `correction_tile.dart` unchanged, and fix imports.

- [ ] **Step 5: Implement `learner_text.dart`.** `learnerSpans` is today's `markedSpans` (same validity rules: non-null, in range, not empty, not cutting a surrogate pair, no overlap with an earlier mark) with `markStyle(kind)` in place of a colour and `recognizers[start]` attached. `LearnerText` builds and disposes the recognizers as `MarkedText` does today and renders `UyType.body` at line height 1.6. `MarkLegend` is a `Wrap` of up to two samples: the word «Aa» in each `markStyle`, followed by its label in `UyType.label`. Delete `TextMark` and `markedSpans`.

- [ ] **Step 6: Implement `ResultHeader`.** One `GlassCard`: `SkillBadge(skill, size 44)` beside one `Text.rich` (score in `UyType.display`, « / outOf» in `UyType.title` ink-soft); `scoreLabel` under it in `UyType.label`; the band as a pill in the skill's `tint` with `onTint` text, weight 600; `caption` in `UyType.body`; each bar as a row of its label (`UyType.label`, ink) over an 8 px bar in the skill's `color`, or `notScoredLabel` in `UyType.label` when `value` is null; then `footer`.

- [ ] **Step 7: Implement `FullReport`, `ResultActions`, `LearnerPath.holds`, `isOnPath`, `goToNextOnPath`.** `FullReport` is a `GlassCard` whose header row (title `resultFull` in `UyType.headline`, an expand icon, `Semantics(button: true, expanded: …)`) toggles the children with `AnimatedSize` over `UyMotion.medium`.

- [ ] **Step 8: Run** `flutter analyze && flutter test`. Expected: clean and green.

- [ ] **Step 9: Commit**

```bash
git add -A && git commit -m "feat: shared result pieces — score header, marked learner text, full report, actions"
```

---

### Task 4: The speaking report

**Files:**
- Modify: `lib/features/report/presentation/report_screen.dart`, `lib/features/report/presentation/widgets/report_sections.dart` (`ReportTranscript`), `lib/features/report/presentation/report_format.dart` (gets `bandLabel`), `lib/features/path/presentation/path_screen.dart`, `lib/features/path/presentation/widgets/unit_section.dart`, both ARB files
- Delete: `lib/features/report/presentation/widgets/report_header.dart`
- Test: `test/features/report/report_screen_test.dart`, `test/features/path/path_screen_test.dart`

**Interfaces:**
- Consumes: everything Task 3 produces; `MissionFrame`, `kSpeakingSteps` (Task 1); `Report`, `AreaCard`, `areaName`, `LanguageShare`, `ReportPoints`, `ReportPraiseList`, `ReportCorrections`, `ReportPriorities`, `ReportPronunciationWords`, `ReportPractiseWords`, `ensureMissionAllowed`, `showFeedbackSheet`.
- Produces: `UnitSection({…, Key? nowKey})`, put on the `PathNowCard`; `bandLabel(l10n, band)` in `report_format.dart`. New keys on the report: `result-first-fix`; kept: `report-retry`, `report-feedback`, `report-turn-<i>`, `report-facts`.
- Removed strings once unused: `reportContinue`, `reportRepeat`, `reportTranscriptTitle`. (`reportCorrectionsTitle` stays: the full report's list uses it.)

- [ ] **Step 1: Write the failing tests** in `report_screen_test.dart` (existing cases stay; where one looks inside a section that moved, it first taps `result-full-toggle`; `report-continue` and `report-repeat` lookups become `result-next` / `result-done` and `result-retry`). Give `pumpReport` a `missionId` parameter and stub the path the way `path_screen_test.dart` does, with a path that holds `kMissionId`.

```dart
testWidgets('headline first: score, the learner\'s words, one fix; the rest is closed', (tester) async {
  backend.reply(reportRoute, runStatus('done', doneReportJson()));
  await pumpReport(tester);
  expect(find.text('4.2 / 6'), findsOneWidget);
  expect(find.text(kk().reportBandAt), findsOneWidget);
  expect(find.text('1.2 / 1.5'), findsNothing);                       // bars carry no numbers
  expect(find.text(kk().resultYouSaid), findsOneWidget);
  expect(find.byKey(const ValueKey('mark-legend')), findsOneWidget);
  expect(find.descendant(of: find.byKey(const ValueKey('result-first-fix')),
      matching: find.byType(CorrectionTile)), findsOneWidget);
  expect(find.text(kk().reportPointsTitle), findsNothing);            // inside the closed full report
  await reveal(tester, find.byKey(const ValueKey('result-full-toggle')));
  await tester.tap(find.byKey(const ValueKey('result-full-toggle')));
  await tester.pumpAndSettle();
  await reveal(tester, find.text(kk().reportPointsTitle));
  expect(find.text('1.2 / 1.5'), findsOneWidget);                     // the area cards, numbers and notes
  expectNoRed(tester);
});
testWidgets('no corrections and no praise: no fix card, no legend, plain text', ...);
testWidgets('a path mission: «Келесі» is the one primary and goes to Жол', (tester) async {
  backend.reply(reportRoute, runStatus('done', doneReportJson()));
  await pumpReport(tester);
  expect(find.byType(PrimaryButton), findsOneWidget);
  await tester.tap(find.byKey(const ValueKey('result-next')));
  await tester.pumpAndSettle();
  expect(find.byKey(const ValueKey('route:/home/path')), findsOneWidget);
});
testWidgets('a mission that is not on the path: «Дайын», not «Келесі»', ...);       // path stub without kMissionId
testWidgets('the path failed to load: «Дайын», not «Келесі»', ...);                  // FakeReply.error on GET /v1/path
testWidgets('opened from history: no steps, no bottom bar, close only', (tester) async {
  backend.reply(reportRoute, runStatus('done', doneReportJson()));
  await pumpReport(tester, missionId: null);
  expect(find.byKey(const ValueKey('mission-steps')), findsNothing);
  expect(find.byType(PrimaryButton), findsNothing);
  expect(find.byKey(const ValueKey('result-retry')), findsNothing);
  expect(find.byKey(const ValueKey('mission-close')), findsOneWidget);
});
testWidgets('«Қайта айту» opens the mission again', ...);                             // 'result-retry' → route:mission:<id>
testWidgets('while waiting there is no bottom bar; a failed report has only «Қайталап көру»', ...);
testWidgets('feedback is still reachable, at the end of the report', ...);            // reveal + tap 'report-feedback'
testWidgets('steps read Нәтиже for a mission', ...);                                   // 'step-result-now', 'step-task-done'

// path_screen_test.dart
testWidgets('after a mission is done, the next one\'s «Бастау» is brought into view', (tester) async {
  // a level whose current unit is long enough that the last stop starts below the fold;
  // pump Жол, scroll to the top, reply a path whose next is that last stop, invalidate pathProvider
  await settleNetwork(tester);
  final start = tester.getRect(find.byKey(const ValueKey('path-start')));
  expect(start.bottom, lessThanOrEqualTo(tester.view.physicalSize.height / tester.view.devicePixelRatio));
  expect(start.top, greaterThanOrEqualTo(0));
});
```

- [ ] **Step 2: Run** `flutter test test/features/report/report_screen_test.dart test/features/path/path_screen_test.dart`. Expected: the new tests FAIL.

- [ ] **Step 3: Rebuild `ReportScreen`** on `MissionFrame(skill: UySkill.speaking, title: l10n.reportTitle, steps: missionId == null ? const [] : kSpeakingSteps, step: MissionStep.result, onClose: close)`, where `close` pops when it can and otherwise goes to `Routes.today`. For a done report the children are, in order:
  1. `ResultHeader`: score `formatScore(total)`, outOf `formatScore(maxTotal)`, band `bandLabel`, one `ResultBar(areaName, score / max)` per area (null when not scored or `max == 0`), `notScoredLabel: l10n.reportPronNotScored`, caption `praiseLine(lang)`, footer the provisional note row when `report.provisional`.
  2. `ReportTranscript` with title `resultYouSaid`, built on `learnerSpans` (corrections → `MarkKind.fix`, praise → `MarkKind.praise`, by turn) with a `MarkLegend` under the turns.
  3. When there is a correction: a `ReportSection` keyed `result-first-fix`, title `resultSayItThisWay`, holding the first correction's `CorrectionTile`.
  4. `FullReport`: the facts line (word count, earlier results; key `report-facts`), the `AreaCard`s, `LanguageShare`, `ReportPoints`, `ReportPraiseList`, `ReportCorrections`, `ReportPriorities`, `ReportPronunciationWords`, `ReportPractiseWords`, each only when it has content, as today.
  5. `QuietButton` keyed `report-feedback`.

  Blocked and partial reports keep today's content inside the frame. The bottom bar exists only when the view is `ReportReady` and `missionId` is not empty: `ResultActions(onNext: isOnPath(ref, missionId) ? () => goToNextOnPath(context, ref) : null, onDone: isOnPath(...) ? null : close, onRetry: <today's repeat: ensureMissionAllowed, then pushReplacement(Routes.mission(id))>, retryLabel: l10n.resultSayAgain)`.

- [ ] **Step 4: Жол brings the mission to do now into view.** In `path_screen.dart`, `_showCurrent` remembers `path.next?.id` instead of the unit id and, after the frame, makes the `PathNowCard` (through `nowKey`) fully visible: `Scrollable.ensureVisible` with `ScrollPositionAlignmentPolicy.keepVisibleAtEnd`, then again with `keepVisibleAtStart`, so a card already on screen does not move. The first-unit shortcut goes; a path with no `next` does nothing.

- [ ] **Step 5: Strings.** Remove the ones nothing reads any more; `flutter gen-l10n`.

- [ ] **Step 6: Run** `flutter analyze && flutter test`. Expected: clean and green (`app_flow_test.dart` and the today/path reload tests included).

- [ ] **Step 7: Commit**

```bash
git add -A && git commit -m "feat: speaking report leads with the score, your words and one fix; «Келесі» returns to Жол"
```

---

### Task 5: Writing, listening, reading and practice results

**Files:**
- Modify: `lib/features/writing/presentation/widgets/writing_report_view.dart`, `lib/features/writing/presentation/writing_screen.dart`, `lib/features/comprehension/presentation/comprehension_screen.dart`, `lib/features/practice/presentation/practice_screen.dart`, both ARB files; `docs/app-clear-path-v1.md` in `~/uyren-backend` (status line)
- Delete: `lib/features/writing/presentation/widgets/score_header.dart`, `lib/features/writing/presentation/widgets/marked_text.dart`
- Test: `test/features/writing/writing_report_test.dart`, `writing_screen_test.dart`, `test/features/comprehension/comprehension_screen_test.dart`, `test/features/practice/practice_screen_test.dart`

**Interfaces:**
- Consumes: everything Task 3 produces; `WritingReport` (`total`, `maxTotal`, `bandLabel`, `scores`, `delta`, `corrections`, `praise`, …), `criteriaOrder`, `criterionMax`, `formatWritingScore`, `CriterionTiles`, `ModelAnswer`, `ComprehensionState.score`, `PracticeSummary`.
- Produces: `WritingReportView` keeps its constructor. Keys: `writing-fix-again` → `result-retry`; `comprehension-done` → `result-next` / `result-done`; `comprehension-score` and `practice-summary` stay, now on a `ResultHeader`; `practice-done` stays.
- Removed strings once unused: `writingOutOf`, `writingFixAgain`, `writingYourText`, `comprehensionScore`, `practiceSummary`.

- [ ] **Step 1: Write the failing tests** (the `MarkedText` span cases in `writing_report_test.dart` are already covered by `learner_text_test.dart`; keep here only what is the report's own)

```dart
// writing_report_test.dart
testWidgets('headline first: score, band, four bars; your text with its legend; one fix', (tester) async {
  await pumpReport(tester);                                            // the file's helper, reportJson()
  expect(find.byKey(const ValueKey('result-total')), findsOneWidget);
  expect(find.byKey(const ValueKey('result-band')), findsOneWidget);
  for (var i = 0; i < 4; i++) expect(find.byKey(ValueKey('result-bar-$i')), findsOneWidget);
  expect(find.text(kk().resultYouWrote), findsOneWidget);
  expect(find.byKey(const ValueKey('mark-legend')), findsOneWidget);
  expect(find.text(kk().resultWriteItThisWay), findsOneWidget);
  expect(find.byType(CriterionTiles), findsNothing);                   // inside the closed full report
  expect(find.text(kk().writingImproved), findsNothing);
});
testWidgets('the full report holds the criteria, next steps, the improved text and the model', ...);  // tap 'result-full-toggle'
testWidgets('tapping a marked phrase still opens its explanation', ...);                               // correction sheet, praise sheet
testWidgets('the change since last time shows under the score', ...);                                  // reportJson(history: [3.9])
testWidgets('a report with no corrections has no fix card', ...);

// writing_screen_test.dart
testWidgets('on the report, «Келесі» goes to Жол and «Қайта жазу» reopens the editor', (tester) async {
  // path stub holds the mission id; pump with missionId; reach the report phase
  expect(find.byType(PrimaryButton), findsOneWidget);
  await tester.tap(find.byKey(const ValueKey('result-retry')));
  await tester.pumpAndSettle();
  expect(find.byKey(const ValueKey('writing-send')), findsOneWidget);
  // again to the report, then:
  await tester.tap(find.byKey(const ValueKey('result-next')));
  await tester.pumpAndSettle();
  expect(find.byKey(const ValueKey('route:/home/path')), findsOneWidget);
});
testWidgets('opened without a path mission, the report\'s primary is «Дайын»', ...);

// comprehension_screen_test.dart
testWidgets('the result shows correct / total in the shared header, no band, no bars', (tester) async {
  // answer every question
  final header = find.byKey(const ValueKey('comprehension-score'));
  expect(tester.widget(header), isA<ResultHeader>());
  expect(find.descendant(of: header, matching: find.text('2 / 3')), findsOneWidget);
  expect(find.text(kk().resultCorrect), findsOneWidget);
  expect(find.byKey(const ValueKey('result-band')), findsNothing);
});
testWidgets('a path mission ends on «Келесі», which goes to Жол', ...);
testWidgets('when saving failed the note is still shown', ...);        // comprehensionSaveFailed under the score

// practice_screen_test.dart
testWidgets('the summary uses the shared header and keeps «Дайын»', ...);   // 'practice-summary' is a ResultHeader; 'practice-done'
```

- [ ] **Step 2: Run** the four test files. Expected: the new tests FAIL.

- [ ] **Step 3: Rebuild `WritingReportView`.** In order:
  1. `ResultHeader(skill: UySkill.writing, score: formatWritingScore(total), outOf: formatWritingScore(maxTotal), band: bandLabel, bars: one per criteriaOrder entry with its localized name and scores[c] / criterionMax, footer: today's "+0,3 since last time" row when delta > 0)`.
  2. A section titled `resultYouWrote`: `LearnerText` (corrections → `fix` marks whose `onTap` opens today's correction sheet; praise → `praise` marks opening today's praise sheet) and a `MarkLegend`.
  3. When there is a correction: a section titled `resultWriteItThisWay` with `CorrectionTile(original, better: suggestion, why: explanation, topic: topicName ?? '', topicId)` for the first one.
  4. `FullReport`: what went well (summary and strengths), `CriterionTiles` (tilmate's colours, unchanged), next steps, the improved text, the model answer.

  Delete `score_header.dart` and `marked_text.dart`.

- [ ] **Step 4: Writing's bottom bar** in the report phase: `ResultActions(onNext: isOnPath(ref, widget.missionId) ? () => goToNextOnPath(context, ref) : null, onDone: isOnPath(...) ? null : close, onRetry: controller.fixAgain, retryLabel: l10n.resultWriteAgain)`.

- [ ] **Step 5: Listening and reading.** `_Score` becomes `ResultHeader(key: ValueKey('comprehension-score'), skill: <listening | reading>, score: '${score.correct}', outOf: '${score.total}', scoreLabel: l10n.resultCorrect, footer: the save-failed note when postFailed)`. In the done phase the bottom is `ResultActions(onNext: isOnPath(ref, missionId) ? … : null, onDone: isOnPath(...) ? null : close)`.

- [ ] **Step 6: Practice.** `_Summary` becomes `ResultHeader(key: ValueKey('practice-summary'), skill: UySkill.practice, score, outOf, scoreLabel: l10n.resultCorrect, caption: mastered or keep-going line)`. The bottom is unchanged.

- [ ] **Step 7: Strings.** Remove the ones nothing reads any more; `flutter gen-l10n`.

- [ ] **Step 8: Run** `flutter analyze && flutter test`. Expected: clean and green.

- [ ] **Step 9: Look at it.** Build for the iPhone 16 Pro simulator against the dev API (`--dart-define=API_BASE_URL=http://localhost:8105 --dart-define=DEV_SIGN_IN=true`) and screenshot: Get ready, the speaking card, a speaking report closed and open, a writing report, a listening result. Expected: one primary button on each, no clipped text.

- [ ] **Step 10: Commit**

```bash
git add -A && git commit -m "feat: writing, listening, reading and practice results share the headline-first layout"
```

- [ ] **Step 11: Status line.** In `~/uyren-backend/docs/app-clear-path-v1.md`, say phase 2 is built on `uyren-mobile` branch `feat/clear-path-2` (not pushed) and link this plan beside the phase 1 one.
