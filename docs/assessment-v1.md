# Assessment and report v1

Every finished mission is graded once, in the background, and the app shows the report on the screen
the mission ends on. Speaking scoring is not decided by the tilmate owner yet, so the scale below is
provisional until it is calibrated against teachers' marks.

## Pipeline (one job per finished run)

1. **Collect** the run's turns: transcript, per-language word shares, rescue flag, covered point, audio file.
2. **Safety:** a profanity hit in any language (en/kk/ru list) stops grading. The report says only that the
   answer could not be scored; it never repeats the word.
3. **Pronunciation:** English turns go to the `PronunciationScorer` (Azure later). Kazakh/Russian words are
   left out. With no scorer configured the area is `not_scored`.
4. **Grade:** the `Grader` reads the task (points, card), the turns and the pronunciation result, never the
   audio, and returns the report. `StubGrader` today; `ClaudeGrader` (Sonnet) once there is a key.
5. **Store** the report; corrections become rows in the mistake bank.

Retries: 3 attempts with backoff (5 s, 30 s, 2 min). After that the run gets a `partial` report: the
transcript and language share, no scores. A run is graded at most once (unique on `run_id`).

## Report (`report` JSON, stored and returned as is)

```json
{
  "status": "done" | "partial" | "blocked",
  "grader": "stub-v1",
  "provisional": true,
  "level": "A1",
  "total": 7.1, "max_total": 10.0,
  "band": "almost",
  "areas": [
    {"id": "task", "score": 2.0, "max": 2.5, "note_kk": "…", "note_ru": "…"},
    {"id": "fluency", "score": 1.7, "max": 2.5, "note_kk": "…", "note_ru": "…"},
    {"id": "language", "score": 1.6, "max": 2.5, "note_kk": "…", "note_ru": "…"},
    {"id": "pronunciation", "score": null, "max": 2.5, "not_scored": true}
  ],
  "languages": {"en": 0.92, "kk": 0.08},
  "points": [{"id": "p1", "goal": "say hello", "covered": true}],
  "turns": [{"index": 1, "point_id": "p1", "text": "…", "rescue": false}],
  "corrections": [{"turn": 2, "original": "I want tea", "better": "I'd like tea, please", "why_kk": "…", "why_ru": "…"}],
  "praise_kk": "…", "praise_ru": "…",
  "practise_words": ["although", "calmer"]
}
```

- Bands (provisional; tilmate Writing's thresholds on the 10 scale): `above` ≥ 9.0, `at` ≥ 7.5, `almost` ≥ 6.0,
  else `below`. The total is the sum of scored areas, scaled to 10 when pronunciation is not scored.
- `GET /v1/runs/{id}/report` adds `history` (totals of the learner's earlier graded answers to the same task,
  oldest first) and `history_max_total` (10.0): the history is always on the current scale, also when the report
  itself is an old one out of 6. See "The scale".
- Tone follows the approved Writing rules: positive first, a next goal instead of a verdict, no red.
- `partial`: `total`, `band` are null, `areas` and `corrections` empty; `languages`, `points` and `turns` are
  filled. `blocked`: only `status`, `grader`, `level`; `areas`, `points`, `turns` are empty (the transcript is
  never shown). On `done`, `total` and `band` are null only if no area could be scored.
- Only `pronunciation` is `not_scored` today. `languages` can contain other codes Soniox detects; show en/kk/ru.
- A report is computed once: running the job again returns the stored report and never duplicates mistakes.
- Stuck jobs (Redis down at enqueue, timeout, worker killed) are re-queued by a sweeper every minute; after the
  last try the run gets a `partial` report.
- `provisional: true` while the stub grader or the uncalibrated scale is in use; the app shows a small note.

## The scale (changed 8 Dec 2026)

Four areas, each 0–2.5 in steps of 0.1, total out of 10 (owner: "make the maximum 2.5 not 1.5 so the max is 10
for 4 parts"). Before that it was 4 × 1.5 = 6. Writing reports are not affected: they stay on tilmate's own
scale, out of 6 (`docs/writing-v1.md`).

| | until 8 Dec 2026 | now | rule |
|---|---|---|---|
| area maximum (`areas[].max`) | 1.5 | 2.5 | |
| total maximum (`max_total`) | 6.0 | 10.0 | |
| band `above` from | 5.4 | 9.0 | × 10/6 |
| band `at` from | 4.5 | 7.5 | × 10/6 |
| band `almost` from | 3.6 | 6.0 | × 10/6 |
| "good" note for an area (stub grader, pronunciation) from | 1.2 | 2.0 | 0.8 of the area's maximum |
| "next step" note / weak area (detours) below | 0.7 | 1.17 (a score of 1.1 or less) | 0.4667 of the area's maximum |

- **Stored reports are never rewritten.** Every report carries its own `max_total` and each area its own `max`,
  so a report graded before the change still reads «4.5 / 6» with its band as graded. A stored report without
  those fields is read as an old one (6 and 1.5).
- **Whatever mixes reports brings each one to the 10 scale first, by its own maximum** (`total × 10 /
  max_total`, one decimal; an area `score × 2.5 / max`): the `history` of a task, `skills.speaking.recent_total`,
  the `trend` and `areas` of `GET /v1/progress`. Code: `normalised_total`, `normalised_area_score` in
  `app/modules/assessment/report.py`.
- Rules that compare one area with a threshold (weak areas for detours, the note tiers) use the score as a share
  of that area's own maximum, so an old report and a new one are judged alike.
- The Claude grader's prompt asks for scores "from 0 to 2.5 in steps of 0.1"; it never had per-score descriptors
  (the areas are described, not anchored), so nothing else in it changed. Model scores are clamped to 0–2.5 and
  rounded to one decimal; Azure's 0–100 pronunciation score becomes `score / 100 × 2.5`.
- The level check is not graded on this scale at all: it counts English words per question
  (`docs/placement-v1.md`), so it needed no change.

## Stub grader (until Claude)

| Area | What it measures |
|---|---|
| task | share of the task's points covered |
| fluency | English words per second of speech, against a level target (A1 0.8 … C1 2.0) |
| language | vocabulary range: distinct English words per turn, against a level target |
| pronunciation | not scored |

No corrections; practise words are empty. This is enough to build and test the whole flow.

## API

- `GET /v1/runs/{run_id}/report` → `{status: "queued" | "running" | "done" | "partial" | "blocked", report?}`;
  the app polls every 2 s for up to 60 s after `mission_end` (which now carries `run_id`).
- `GET /v1/mistakes` → the learner's mistake bank, newest first.

## Storage

- `mission_turns`: run, index, point asked, transcript, languages, rescue, covered, audio key, duration.
- Turn audio: 16 kHz mono WAV through an `AudioStore` (local folder in dev, S3-compatible storage in
  Kazakhstan in production), deleted with the account, kept 12 months.
- `assessments`: one per run, status, attempts, report JSON, grader name, timestamps.
- `mistakes`: user, run, turn, original, better, why kk/ru, next review date, status.
