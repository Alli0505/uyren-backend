# Progress and history v1

Days are counted in Kazakhstan time (`Asia/Almaty`, UTC+5 since 1 March 2024; a test guards the offset).
A "mission done" is a finished run.

## `GET /v1/runs?limit=20&before=<run id>`

The learner's finished runs, newest first, for the history list:
`{ "items": [{ "id", "task_id", "title", "level", "finished_at", "report_status", "total", "band" }], "next": <run id> | null }`.
`report_status` is the assessment status (`queued` … `done`); `total`/`band` only when `done`.
A `before` that is unknown, another learner's, or an unfinished run is refused with `invalid_cursor` (422).

## `GET /v1/runs/{run_id}/turns/{index}/audio`

The learner's own recording of one turn (`audio/wav`). Owner only; `not_found` otherwise.

## `GET /v1/progress?level=A1`

```json
{
  "streak": { "days": 3, "today_done": true, "best": 5 },
  "week": [{ "date": "2026-11-12", "missions": 0 }, … 7 days, oldest first, last = today ],
  "totals": { "missions": 12, "minutes_spoken": 34 },
  "trend": [{ "run_id", "finished_at", "total" }],          // last 10 done reports, oldest first
  "areas": { "task": 1.2, "fluency": 1.0, "language": 1.1, "pronunciation": null },  // mean over those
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
`docs/listening-reading-v1.md`. `skills.writing` = `{done, recent_total}`: distinct tasks with a graded text, and
the mean total (out of 6) of the last five graded texts (null before any); see `docs/writing-v1.md`.
`skills.speaking` = `{done, recent_total}`: distinct tasks with a graded answer, and the mean total (out of 6)
of the last five graded answers (null before any, and skipping a report with no total); the level check never
counts. See `docs/app-clear-path-v1.md`.
