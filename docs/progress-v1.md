# Progress and history v1

Days are counted in Kazakhstan time (`Asia/Almaty`, UTC+5 since 1 March 2024; a test guards the offset).
A "mission done" is a finished run.

## `GET /v1/runs?limit=20&before=<run id>`

The learner's finished runs, newest first, for the history list:
`{ "items": [{ "id", "task_id", "title", "level", "finished_at", "report_status", "total", "max_total", "band" }], "next": <run id> | null }`.
`report_status` is the assessment status (`queued` … `done`); `total`/`max_total`/`band` only when `done`
(else null). `total` is the report's own, out of its own `max_total`: 6.0 for answers graded before 8 Dec 2026,
10.0 since. Show «total / max_total»; never assume the maximum.
A `before` that is unknown, another learner's, or an unfinished run is refused with `invalid_cursor` (422).

## `GET /v1/runs/{run_id}/turns/{index}/audio`

The learner's own recording of one turn (`audio/wav`). Owner only; `not_found` otherwise.

## `GET /v1/progress?level=A1`

```json
{
  "streak": { "days": 3, "today_done": true, "best": 5 },
  "week": [{ "date": "2026-11-12", "missions": 0 }, … 7 days, oldest first, last = today ],
  "totals": { "missions": 12, "minutes_spoken": 34 },
  "trend": [{ "run_id", "finished_at", "total" }],          // last 10 done reports, oldest first; out of scale.max_total
  "areas": { "task": 2.0, "fluency": 1.7, "language": 1.8, "pronunciation": null },  // mean over those; out of scale.area_max
  "scale": { "max_total": 10.0, "area_max": 2.5 },          // what trend and areas are out of
  "learner_level": { "level": "A2" | null, "source": "placement" | "chosen" | "path_completed" | null, "updated_at": … | null },
  "level": { "code": "A1", "units_passed": 4, "units_total": 15, "completed": false, "next": "A2",
             "clips": null | { "first": {"run_id", "index", "date"}, "latest": {"run_id", "index", "date"} } }
}
```

- **Streak:** consecutive local days with at least one mission done, ending today, or yesterday if
  today has none yet (a streak is not lost until the day is over). `best` is the longest run of days ever.
  Listening and reading missions count, in the streak, the week and `totals.missions` (since 2 Dec 2026,
  `docs/listening-reading-v1.md`); reminders still check whether the learner spoke today. A graded text counts too
  (on the day it was graded, `docs/writing-v1.md`), and a text sent today silences the reminder.
- **Minutes spoken:** the sum of the learner's turn durations, rounded down.
- **Areas:** the mean of each area over the last 10 `done` reports, ignoring areas that were not scored.
- **Scale:** `trend[].total` and `areas` mix reports, so each report is first brought to the current speaking
  scale (total out of 10, area out of 2.5) by its own maximum; an answer graded 4.5 / 6 before 8 Dec 2026 shows as
  7.5 in the trend (`docs/assessment-v1.md`, "The scale"). `scale` says what they are out of.
- **`learner_level`:** the learner's stored level, which may differ from the `level` asked for. Reading progress
  (like the path and `GET /v1/level`) moves the learner up when every mission of their level is done
  (`docs/placement-v1.md`, "How a level changes").
- **Level:** a unit is passed by the same rule as the path (checkpoint done, or the last mission when the
  checkpoint was retired). `completed` when every unit of the level is passed. Then `clips` names the
  learner's first English turn of their first-ever mission and the first English turn of their latest
  mission at this level, so the app plays two mission openings, "day 1" and "today", side by side.

## Not in v1

Push reminders are built in docs/reminders-v1.md. Detours and the warm-up are built in docs/detours-v1.md;
the placement call and the server-side level in docs/placement-v1.md.

## Skills (added 1 Dec 2026)

`skills.grammar` = `{level, mastered, total, earlier_mastered}` (the current level only; topics below it count
in `earlier_mastered` once mastered through practice) and `skills.vocabulary` = `{seen, used, known}`. See
`docs/practice-v1.md`. `skills.listening` and `skills.reading` = `{done, recent_score}`: distinct clips/texts
finished, and the share of right answers over the last five runs (null before any); see
`docs/listening-reading-v1.md`. `skills.writing` = `{done, recent_total, max_total}`: distinct tasks with a graded
text, and the mean total of the last five graded texts (null before any), out of `max_total` = 6.0 (tilmate's
Writing scale, unchanged); see `docs/writing-v1.md`.
`skills.speaking` = `{done, recent_total, max_total}`: distinct tasks with a graded answer, and the mean total
of the last five graded answers (null before any, and skipping a report with no total), out of `max_total` =
10.0; answers graded on the old 6 scale are brought to 10 first. The level check never counts. See
`docs/app-clear-path-v1.md`. The two skills have different maximums: the app reads `max_total`, never assumes one
(added 8 Dec 2026).

## Passed sessions (added 14 Dec 2026)

`sessions` = `{pass_score: 60, speaking: {passed, total}, listening: {…}, reading: {…}, writing: {…}}`.
`total` is how many missions of that skill the published path has at the level asked for (retired ones left
out); `passed` is how many of them the learner's **best** result brings to 60 of 100 or more: the report's
total for speaking (an old report by its own maximum), the share of right answers for listening and reading,
the total for writing. The app draws each skill's bar from it: `10 / 90`. The pass mark was 80 until 15 Dec 2026 (owner: 60).
