# Recorded answers v1

From 30 Nov 2026 a mission is one recorded answer, not a talk with Dana. The learner reads the task card,
records one answer (re-recording as often as they like on the phone), sends it, and gets a full report.
Dana does not speak. The report is the last screen of a mission.

The mission socket (`docs/mission-ws-v1.md`) stays only for the level check until that moves to recordings
too; the app stops using it for missions.

## Flow

```
app                                                       server
 |-- GET /v1/missions/{ref} ---------------------------->|  the task: card, points, kk/ru instruction, limits
 |   (learner records, listens back, re-records on the phone; nothing is sent)
 |-- PUT /v1/answers/{answer_id}?mission={ref}  body: WAV ->|  checks, counts today's mission, stores, queues
 |<-- 202 {run_id, status:"queued"} ----------------------|
 |-- GET /v1/runs/{run_id}/report  (every 2 s) ---------->|  queued → running → done | partial | blocked
```

- `answer_id` is a UUID the app makes once per *sent* take and reuses on retries. It becomes the run id, so
  sending the same answer twice (lost response, retry) creates one run and counts one mission. The same id
  from another learner, or for another mission, is `409 answer_conflict`.
- Re-recording on the phone is free: only a sent take is stored, graded and counted.

## Timing and audio

Each speaking task has its own timing from tilmate: `prep_s` (preparation), `speak_min_s` and `speak_max_s`
(expected length). The app stops recording at `speak_max_s + 30 s` (tilmate's rule), and that is also the longest
answer the server accepts. An answer shorter than half of `speak_min_s` earns a warning in the app, but may
still be sent; the server's own floor is 3 s. Tasks without timing fall back to tilmate's level ranges.

The app sends AAC in `.m4a` (`Content-Type: audio/mp4`, mono 16 kHz, 48–64 kbit/s ≈ 0.5 MB a minute). The
server converts it with ffmpeg to WAV 16 kHz 16-bit for the speech services. A 16 kHz mono 16-bit WAV
(`audio/wav`) is accepted as is. ffmpeg reads local files only, with the demuxer fixed by the content type,
a 30 s time limit and at most 4 conversions at once per process.

## `GET /v1/missions/{ref}`

`ref` is a path mission id or a tilmate task id, as before. Answer:

```json
{"id": "…", "task_id": "S-A1-PL-01", "title": "At the café", "level": "A1",
 "type_name_kk": "…", "type_name_ru": "…", "instruction_kk": "…", "instruction_ru": "…", "type_name_en": "…", "instruction_en": "…",
 "card": {"title": "…", "situation": "…", "lines": ["…"], "format": "menu"},
 "points": [{"id": "p1", "goal": "say hello"}],
 "timing": {"prep_s": 60, "speak_min_s": 45, "speak_max_s": 60},
 "answer": {"min_s": 3, "warn_below_s": 22, "max_s": 90, "formats": ["audio/mp4", "audio/wav"],
            "sample_rate": 16000, "channels": 1, "bits": 16},
 "get_ready": {"starters": [{"en": "Hello! Can I have …, please?", "kk": "…", "ru": "…"}],
               "words": [{"id": "1158-1", "english": "tea", "meaning_kk": "шай", "meaning_ru": "чай"}]}}
```

`get_ready` (`docs/get-ready-v1.md`): sentence starters for the task's type and level, and up to six theme words
for this learner (words they know are skipped). `null` when the task has neither.

`instruction_kk`/`instruction_ru` are the task's own tilmate instruction («answer in one recording»), not the
socket's "answer Dana" line; tasks without one get a one-recording fallback.

`404 mission_not_found` for unknown refs and for `placement`.

## `POST /v1/missions/{ref}/get-ready`

Body `{"word_ids": ["1158-1", …]}` (at most 12, else `422`): the learner tapped "I'm ready". Each id that is one of
this task's Get ready words joins the word list (`source = get_ready`, first review a day later); words already on
the list are left as they are, other ids are ignored. Answer `{"added": 2}`. Same refs and `404` as `GET`; shares
the practice write limit; never counts a mission.

## `PUT /v1/answers/{answer_id}?mission={ref}`

Body: the recording, `Content-Type: audio/mp4` (.m4a) or `audio/wav`. Checks, in order:

| Check | Error |
|---|---|
| signed in | `401 token_invalid` |
| whole upload within 120 s | `408 upload_timeout` |
| per-learner limit (20 sends per hour) | `429 rate_limited` |
| recording consent granted | `403 consent_required` |
| known mission (not `placement`) | `404 mission_not_found` |
| a supported content type; body within the size for `max_s` (WAV: 32 KB/s + 4 KB; .m4a: 24 KB/s + 64 KB) | `415 answer_format` / `413 answer_too_large` |
| .m4a converts (needs ffmpeg on the server) | `415 answer_format` / `503 audio_unavailable` |
| the (converted) WAV is PCM 16-bit, 16 kHz, mono | `415 answer_format` |
| at least `min_s` seconds, at most `max_s` | `422 answer_too_short` / `answer_too_long` |
| daily audio budget (60 min per Almaty day, shared with the socket) | `429 daily_audio_limit` |
| free tier: today's mission not used (Plus: always) | `402 quota_exceeded` |

Quota, run, turn and the assessment row are written in one transaction under the learner's row lock, so two
sends at once never both use the free mission. The audio file is written first and deleted again if the
transaction fails. Then grading is queued (the sweeper re-queues it if Redis is down).

Answer length: 3 s to the task's `speak_max_s + 30 s`.

## Run and turn

A recorded answer is a finished run (`started_at = finished_at = counted_at = now`, `turns = 1`) with one
turn: `index 1`, `point_id null`, empty `text`, `needs_transcript = true`, the WAV as `audio_key`.
It marks the mission done on the path and counts for streaks and history exactly like a socket run.

## Grading (worker)

1. **Transcribe** turns with `needs_transcript` (Soniox async, language per token). Stores text and
   language share; `rescue` = less than half English. A failure retries the job (3 retries, then `partial`).
2. **Safety**, as before.
3. **Pronunciation** (Azure, unscripted, en-US) on the English answer; `not_scored` without a key.
4. **Grade** (Claude Sonnet): which points were covered, 4 area scores with kk/ru/en notes, corrections quoted
   from the transcript, praise, words to practise. `StubGrader` without a key.
5. **Store** the report; corrections go to the mistake bank (warm-ups) as before.

### Report (aligned with tilmate's Writing report, API_WRITING_SPEAKING_RU §4.4)

The report keeps the `docs/assessment-v1.md` shape and adds what tilmate's Writing report has:

- `corrections[]`: `start`/`end` (UTF-16 positions in that turn's text, so `text.slice(start, end) == original`),
  `kind` (grammar · vocabulary · other), `topic_id` + `topic_name_ru`/`topic_name_kk` (a tilmate grammar topic
  at or below the task's level, from the library copy; null if none fits). The topic is kept on the mistake.
- `praise[]`: up to 3 phrases that went well, located the same way, never overlapping a correction, with a
  comment in kk/ru.
- `priorities[]`: up to 3 next steps in kk/ru, each with its grammar `topic_id` when there is one.
- `word_count`, and `history`: totals of the learner's earlier graded answers to the same task, oldest first,
  computed when the report is read.

The model's output is never trusted: a quote that is not in the transcript is dropped, a `topic_id` that was not
offered becomes null, scores are clamped, and all feedback text passes the profanity check.

 `points[].covered` comes from the grader; `turns` holds
the one transcript; `corrections[].turn` is 1. New field `pronunciation_words`: up to 10 words Azure flagged,
`{word, accuracy (0–100), error}`. The Claude prompt fences the transcript (angle brackets neutralised) and
every model field is re-checked: scores clamped, unknown points dropped, corrections must quote the
transcript, feedback text passes the same profanity check as answers (else the job retries).

## Settings

| Setting | Meaning |
|---|---|
| `UYREN_SONIOX_API_KEY` | transcription (`stt-async-v6`); without it grading ends `partial` |
| `UYREN_ANTHROPIC_API_KEY`, `UYREN_GRADER_MODEL` | Claude grader (default `claude-sonnet-5-5`, server-side fallback on); without a key the stub grader |
| `UYREN_AZURE_SPEECH_KEY`, `UYREN_AZURE_SPEECH_REGION` | pronunciation (REST, ≤ 28 s parts, duration-weighted); without them, or on any Azure error, `not_scored` |
| `UYREN_SPEECH_PROVIDER=fake` | a fixed transcript, no vendors (tests, load tests; refused in prod) |
