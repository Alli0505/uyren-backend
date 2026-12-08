# Warm-up and detours v1

The loop is «Айт · Түзе · Қайта айт»: say it, see the fix, say it again. Two things close it:

- **Warm-up:** before today's mission, the learner says again up to 3 fixes from the mistake bank that are due.
- **Detours:** when the reports show the same weak spot, a yellow detour mission appears on the path before
  the next mission. It is optional: the learner can do it or skip it.

## Warm-up (spaced review of the mistake bank)

A mistake is due when `next_review_at` has passed and it is not mastered. Each review moves it along fixed
steps:

| Step | After «right», next review in | After «again» |
|---|---|---|
| 0 (new) | 3 days | back to step 0, again in 1 day |
| 1 | 7 days | back to step 0, again in 1 day |
| 2 | 21 days | back to step 0, again in 1 day |
| 3 | mastered, never due again | back to step 0, again in 1 day |

A new mistake is first due 1 day after its mission (unchanged from assessment v1).

The learner grades themselves for now: the card shows what they said and why it can be better, they say
the better version aloud, reveal it, and tap «Дұрыс айттым» (right) or «Қайталаймын» (again). Checking the
spoken take with speech recognition comes later, with the Soniox key.

- `GET /v1/warmup` → `{"items": [mistake…], "due": N}`: at most 3 due mistakes, the longest-due first;
  `due` counts all due mistakes.
- `POST /v1/mistakes/{id}/review` with `{"result": "right" | "again"}` → `{"item": mistake}`.
  - `404 not_found`: not the learner's mistake.
  - `409 not_due`: not due yet, or mastered. A double tap therefore never moves a mistake two steps.
- `GET /v1/mistakes` items gain `step` (0–3) and `mastered` (bool).

Mistake JSON: `id, run_id, turn, original, better, why_kk, why_ru, next_review_at, step, mastered`.

The stub grader writes no corrections, so the warm-up stays empty until the Claude grader is connected.

## Detours

At most one detour is open per learner. It points at a tilmate task to do again, with a reason:

| Reason | When it opens (checked after each graded run) | Task to redo |
|---|---|---|
| `mistakes` | the run's report has ≥ 3 corrections | that run's task |
| `task`, `language`, `fluency`, `pronunciation` | the learner's 2 latest `done` reports (by finish time, then run id; whatever order they were graded in) both scored that area below 0.4667 of its maximum: under 1.17 of 2.5 (a score of 1.1 or less), which is the old "below 0.7 of 1.5"; each report is read by its own `max`, so an old report and a new one compare fairly (`docs/assessment-v1.md`, "The scale") | the newer of those runs' task |

- When several apply, the order above picks one: `mistakes`, then `task`, `language`, `fluency`,
  `pronunciation`.
- No new detour while one is open, and none for a reason that already had a detour opened in the last 3 days
  (done or skipped), so a learner who stays weak is not sent round the same loop every day.
- A run graded `blocked` (safety stop) or `partial` (no scores) never opens a detour.
- Only a run that finished within the last day may open a detour, so a late grading retry never sends the
  learner back to an old weak spot.
- A detour is **done** when the learner finishes any run on its task that started after the detour opened
  (whatever the grade). Then the next graded run may open a new one.
- Grading the same run twice never opens a second detour (one detour per source run).
- A detour is a spoken mission: for a free learner it uses the daily mission like any other.

### API

- `GET /v1/path` gains `"detour": null | {…}`:

```json
{
  "id": "…", "reason": "fluency", "task_id": "S-A1-PL-01",
  "mission_id": "…" | null,
  "title_en": "At the café", "type_name_kk": "…", "type_name_ru": "…",
  "opened_at": "2026-11-19T09:00:00+00:00"
}
```

  `mission_id` is the task's mission in the published curriculum (null if the task is not on it). The app
  starts the mission with `mission_id`, or with `task_id` when it is null. The detour is shown on any level's
  path: it belongs to the learner, not to a level.
- `POST /v1/detours/{id}/skip` → `{"status": "skipped"}`. `404 not_found` (not the learner's),
  `409 not_open` (already done or skipped).

## Storage

- `mistakes` gains `review_step` (0–3), `mastered_at`, `last_reviewed_at`; index on
  `(user_id, next_review_at)` for unmastered rows.
- `detours`: user, task, reason, source run (unique; set null if the run is erased), status
  `open | done | skipped`, `opened_at`, `closed_at`, closing run. A partial unique index allows one open
  detour per learner. Account deletion erases them.
