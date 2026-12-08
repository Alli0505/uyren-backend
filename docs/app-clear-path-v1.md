# App redesign v1: "Clear path"

Status: design approved by the owner, 3 Dec 2026. Phase 1 is merged (`uyren-mobile` PR #20, 3 Dec). Phase 2 is
merged (`uyren-mobile` PR #21, 4 Dec). Phase 3 is merged (`uyren-backend` PR #20 and
`uyren-mobile` PR #22, 4 Dec). Plans:
`docs/superpowers/plans/2026-12-03-clear-path-phase1.md`, `docs/superpowers/plans/2026-12-04-clear-path-phase2.md`,
`docs/superpowers/plans/2026-12-04-clear-path-phase3.md`. App (`~/uyren-mobile`); phases 1 and 2 need no backend
change, phase 3 adds one field to `/v1/progress`.
Mockups (direction A, three screens): https://claude.ai/artifact/HfMihNLPtZ3oEbtyUQeTmP

## Why

The app works end to end, but it is hard to read (owner: "can be somehow confusing"). Every screen gives everything
the same weight, so nothing says what to do next:

1. Бүгін has two «Бастау» buttons: the review card on top and the real next mission halfway down the path.
2. All five mission kinds look the same on the path (one blue tick); the skill is small grey text, and speaking
   missions show the task type instead of the skill.
3. The Тақырыптар tab (tilted card deck, shuffle button, chip row) does not say how it differs from the path.
4. Прогресс leads with numbers that mean little («1.5 / 1.5», «0 минут») and empty cards; skills are far down.
5. The speaking screen puts three chips and two lines of instructions before the task, then a bare word list.
6. One blue and glass cards everywhere: nothing is colour-coded, so the eye has nowhere to land.

## Goals

- **One next step.** Each screen has at most one primary button, and Бүгін answers "what do I do now" at a glance.
- **Skills are recognisable.** Speaking, listening, reading and writing each have one colour, one icon and one
  name, used the same way on every screen.
- **Headline first.** A result shows the score and one word, then the learner's own words with highlights, then one
  fix. Everything else is one tap away.
- **Meaning before numbers** on Прогресс: level and skills first.
- Keep today's look: cobalt, glass cards, soft background, Geologica. (Owner chose direction A over a new palette.)

## Non-goals (v1)

- A new palette, illustrations or a character (directions B and C, shown and declined).
- New content or new features. This is the same app, rearranged and colour-coded. The only API change is one
  progress field in phase 3 (see Прогресс).
- Leagues, XP, gems or other game mechanics seen in the research.
- Tablet layouts, dark mode.

## Anti-goals

- Never two primary buttons competing on one screen.
- Never lose a feature: everything reachable today stays reachable in at most two taps from a tab.
- Never red, never shame (the existing tone rules stay: no "wrong", no "fail").
- Never rely on colour alone: every skill colour comes with its icon and its name.
- Never hide the free daily limit: the quota chip stays visible on Бүгін for free learners.

## Decisions taken with the owner

- Direction A "Clear path" (3 Dec), from three mocked-up directions.

## Approaches considered

For the look: A keep today's look and fix the structure (**chosen**); B new warm illustrated look; C B plus a
character. B and C need art we do not have; A fixes the confusion with what exists.

For rolling it out:

1. **Three phases, each shippable on its own (chosen, builder's call).** Navigation and the path first, then the
   mission and result screens, then Прогресс. Each is one plan and one PR; the app is coherent after each.
2. One big change. Fewer intermediate states, but a very large review and nothing usable until the end.
3. Behind a switch, old and new side by side. Safest, but doubles the screens to maintain for an app not yet
   released.

## Design

### The skill system (phase 1; everything else builds on it)

| Skill | Name (kk / ru) | Colour | Tint | Text on tint | Icon |
|---|---|---|---|---|---|
| Speaking | Сөйлеу / Говорение | cobalt `#2F5BFF` | `#DFE7FF` | `#1F45D6` | microphone |
| Listening | Тыңдау / Аудирование | amber `#E08A00` | `#FFF0C7` | `#8A5A00` | headphones |
| Reading | Оқу / Чтение | teal `#0E9F8A` | `#D8F3EC` | `#0B7A6B` | open book |
| Writing | Жазу / Письмо | violet `#7A4DFF` | `#EDE7FF` | `#5B2FE0` | pencil |
| Checkpoint | Тақырып сынағы / Проверка темы | ink | white, dashed rim | ink | flag |
| Practice (outside the path) | Жаттығу / Практика | ink soft | `#E3E8F5` | ink | one per entry, below |

- One `SkillStyle` per mission kind in `lib/design/` (colour, tint, text colour, icon, label), and one `SkillBadge`
  widget (icon tile) used by every screen. `MissionNode.iconFor` and the per-screen chips are replaced by it.
- A speaking mission is labelled «Сөйлеу» everywhere; its task type («Біреуді таныстырыңыз») becomes the second
  line where there is room, not the label.
- The four skill colours belong to the four skills only. Practice entries are neutral and differ by icon: Жылыну
  repeat arrows, Грамматика checklist, Қателер банкі list. Еркін тақырып is speaking, so it wears the speaking
  badge. *(Builder's call.)*
- Contrast: text 4.5:1, icons 3:1. A skill's name is written in its "text on tint" colour, never in the bright
  colour. A filled badge takes a white icon only where that passes (cobalt, violet); amber and teal badges use
  the tint with the dark icon. The builder may nudge a hex to pass (reading text on its tint is 4.48:1 as listed).

### Navigation (phase 1)

Four tabs: **Бүгін · Жол · Жаттығу · Прогресс**. *(Builder's call, shown in the mockups; the owner chose A with it.)*

- **Жол** is today's «Бүкіл жол» screen (`/path`) promoted to a tab.
- **Жаттығу** replaces Тақырыптар: one list of everything outside the path (see below).
- **Profile** leaves the tab bar: the avatar on Бүгін opens it as a pushed screen (today's Мен tab, unchanged
  inside). Reminders, level, plan, mistakes bank and delete account stay where they are in it.

### Бүгін (phase 1)

Top to bottom:

1. Greeting and title; a streak chip (flame + days, from `/v1/progress` `streak.days`, hidden at 0); the avatar.
2. **The next mission card**, the only primary button on the screen: skill badge, «ҚАЗІР · <skill>», the title,
   the unit name with `done / total` and a bar, «Бастау». The quota chip sits in this card for free learners.
   When the path is finished or empty: today's message cards instead.
3. The week strip (seven days, from `/v1/progress` `week`), with «N күн қатарынан».
4. «Жылдам жаттығу», none of it a primary button:
   - a slim Жылыну row («Сөздер мен қысқа грамматика, 2 минут»), shown only when the warm-up has something due
     (fixes, words or the grammar mini-set: today's `Warmup.hasDue`);
   - three tiles that are always there: Грамматика (the topic list), Еркін тақырып (the speaking deck), Қателер
     (the mistakes bank).
   *(The mockup showed four tiles with «Сөздер» and an always-on Жылыну. There is no word-list screen today, and
   a warm-up with nothing due is a dead end, so it is three tiles plus the row. Builder's call.)*
5. An open detour, when there is one, as a secondary card under the tiles.

The unit journey (the winding line) is no longer on Бүгін; it lives on Жол.

### Жол (phase 1)

- Header: level, unit name, `done / total` with a bar; a one-line legend of the four skills.
- The current unit as a straight list on a rail: each stop is a `SkillBadge`, the title and the skill name in the
  skill colour; done stops carry a small tick; the checkpoint is a dashed flag.
- The stop to do now is a raised card with «ҚАЗІР · <skill>», the title and «Бастау».
- Stops marked `open` (added to an already-passed unit) look like not-done stops and can be started.
- Every other unit of the level stays listed, as today, as a collapsed row: done units ticked (tap to open), the
  next unit with a lock and «Алдыңғы тақырыпты аяқтасаңыз ашылады», later units with a lock only.
- The winding journey line, its intro animation and its geometry code are removed.

### Жаттығу (phase 1: simple; phase 3: polish)

One screen, four entries, each with a `SkillBadge` and one line of explanation:

- Жылыну: «Сөздер мен қысқа грамматика, 2 минут» (only when something is due).
- Грамматика: the topic list (today's `/practice/topics`).
- Еркін тақырып: free speaking topics. Today's deck moves here as its own screen; the chip row becomes a plain
  theme filter, and the shuffle button gets a label. A new line under the title says what it is: free speaking
  outside the path, and that it counts toward the daily mission (nothing on the deck says so today).
- Қателер банкі: today's `/mistakes`.

### One frame for every mission (phase 2)

Speaking, writing, listening, reading and practice share one top bar: close, the title, the skill badge, and a
three-step indicator **Дайындық → Тапсырма → Нәтиже** (steps a kind does not have are simply absent).

Speaking screen, in order: the task card first (situation, then the points to cover under a label «Осылар туралы
айтыңыз»); one quiet line for timing («30 с дайындық · 45–60 с сөйлеу») replacing the two chips; the mic. The
one-recording explanation moves under the mic as a caption.

Get ready keeps its content; starters and words get the speaking badge and clearer section titles.

### Results (phase 2)

(Since 8 Dec 2026 speaking is out of 10 and writing out of 6: the header shows «/ max_total» from the report,
`docs/assessment-v1.md` "The scale".)
One header for speaking and writing reports: the total as a big number with «/ 6», the band word as a chip (the
existing band labels; writing uses tilmate's `band_label`), and the areas or criteria as plain bars without
«1.5 / 1.5» numbers. Then:

1. «Сіз айттыңыз» / «Сіз жаздыңыз»: the learner's text with praise underlined in teal and fixable spans marked
   in marker yellow, with a two-item legend.
2. «Былай айтыңыз»: the first correction as "was → better", its grammar topic as a chip, and a «Жаттығу» link to
   that topic's practice.
3. «Толық есеп»: everything else that exists today (all corrections, area notes, language share, priorities,
   words to practise, the criteria and model answer for writing), collapsed by default. Inside it the writing
   criteria keep tilmate's own colours (their guide fixes them); the headline above uses only teal and marker
   yellow, so criterion colours never sit next to skill colours.

Bottom: «Қайта айту» / «Қайта жазу» (secondary) and «Келесі» (primary), which returns to Жол with the next stop
ready. «Келесі» shows only when the result came from a path mission; opened from history, the report has just
its close button. Listening and reading results use the same header with `correct / total` and no band.

This is one shared header and one shared section pattern, not one screen: speaking keeps its report route, and
writing, listening and reading keep their result as the last step inside their own screens, as today.

### Прогресс (phase 3)

Order: the level card (A1 → A2 as a bar of units passed), then skills, then the streak and week, then recent
results (the trend chart and the run list, as today). Area averages become four bars without numbers. Empty cards
(«Екі бағаланған миссиядан кейін…») collapse to one line. «0 минут сөйледіңіз» is hidden at zero; the missions
total stays beside the streak.

Skills: one row per skill with its badge, «N тапсырма» and a bar of the recent result (listening and reading:
`recent_score`; writing and speaking: recent total out of 6). Grammar and vocabulary keep their two lines under
the four skills, in the neutral practice style.

`/v1/progress` `skills` has no speaking entry today, and it cannot be derived in the app (`totals.missions`
counts every kind). Phase 3 therefore adds `skills.speaking` `{done, recent_total}` to the backend, built the
same way as `skills.writing`. *(Builder's call; the only API change in this design.)*

## Constraints

- Phases 1 and 2 change no API: Бүгін additionally reads `/v1/progress` (already loaded by the Прогресс tab;
  share the provider). If it fails, the streak chip and week strip are simply absent; the next mission card must
  not wait for it.
- kk and ru strings for every new label; the font-coverage test must pass (icons from the Material set, no new
  glyphs in text).
- Route changes (`/home/topics` → `/home/practice`, `/home/me` → pushed `/profile`, `/path` → `/home/path`) need
  new entries in the redirect allowlist. Reminders link only to `/warmup` and `/home/today`, which do not move, so
  no old path needs a redirect.
- Existing widget and controller tests are updated, not deleted; each phase ends with the suite green.
- Touch targets ≥ 44 pt; contrast as in the skill table.

## Left to the builder

- Exact spacing, card radii and motion within today's tokens.
- Whether «Келесі» opens the next mission directly or lands on Жол with it highlighted.
- How collapsed units on Жол animate open.
- The Kazakh and Russian wording of new labels (owner reviews the copy before release, as for Get ready).

## Phases

1. **Find your way:** skill system, four tabs, Бүгін, Жол, a simple Жаттығу.
2. **Do and see:** the mission frame, the speaking screen, results.
3. **See progress:** Прогресс, Жаттығу polish.
