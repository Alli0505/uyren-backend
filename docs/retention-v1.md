# Retention: learner content is erased after 12 months (v1)

The privacy policy (section 4) and the consent text promise that what a learner says and writes is kept for
12 months. A nightly worker job keeps that promise. Scope chosen by the owner on 21 Dec 2026: erase content,
keep progress, keep unused accounts.

## What goes and what stays

A row's age is counted from the start of the run, or from when the text, answer or feedback was sent.

| Data | After the period | Kept until the account is deleted |
|---|---|---|
| Speaking runs, level checks and unfinished runs included | audio files, transcripts, timed words, language shares | dates, minutes spoken, points covered (ids) |
| Speaking reports | everything not listed on the right | total, band, level, skill scores, which skills were best and weakest |
| Saved mistakes | deleted | – |
| Texts (`writing_attempts`) | the text, all comments, corrections, the improved text | status, total, band, criterion scores, word count |
| Listening and reading (`comprehension_runs`) | the learner's answers | correct, total, date |
| Feedback messages | deleted | – |
| Recordings no run points at | deleted, by file date | – |

Not touched: account, profile, level, consent history, mastered topics, practice results (right or wrong only), word
list, reminders and billing. They hold nothing the learner said or wrote as an answer. Reports are cut down by
a list of what **stays** (`app/modules/retention/scores.py`), so a field added to reports later is erased unless
someone decides to keep it.

An account nobody uses stays, without its old content. Erasing idle accounts would need a warning first, and the
app has no address to send one to.

## The job

`erase_expired_job` in `app/worker.py`, 03:30 Almaty (22:30 UTC) every night, one hour at most. The work is in
`app/modules/retention/erase.py`.

- **Setting:** `UYREN_RETENTION_DAYS`, default 365, from 30 to 365. Longer is refused at startup: it would break the
  promise in the texts. Change the texts first (a new consent version), then the limit in `app/core/config.py`.
  Lowering it erases more on the next night, and erased content cannot be brought back.
- **Batches:** 200 ids at a time, oldest first; each row in its own transaction.
- **Order:** a run's files first, then its rows. `content_erased_at` is set only at the end, so a run that failed or was
  cut short is found again. A file that is already missing is not an error.
- **Failures:** one row's failure is logged with its id (`uyren.retention`, never its content) and the rest goes on. The job
  is then tried again after 5, 30 and 120 seconds; after the fourth try it logs "Expired content was not fully
  erased" as an error and the next night starts over. Watch for that line.
- **Log:** every try writes counts per kind, for example
  `Retention job (try 1): {'runs': 3, 'texts': 1, 'answers': 2, 'feedback': 0, 'orphan_recordings': 0, 'failed': 0}`.

## What the app sees

- `GET /v1/runs/{id}/report` and `GET /v1/writing/attempts/{id}` carry `content_erased`. When true, the report has
  scores only: show the score and say that the details are no longer kept.
- The turn audio answers `not_found`; `last_text` of a writing task is null; `answers` of a listening or reading result
  is null; the mistakes are gone from `GET /v1/mistakes`.
- `GET /v1/runs/{id}/placement` answers `not_found` for an erased level check; the level itself stays.
- The "first and latest recording" clips of a completed level (`level.clips` in `GET /v1/progress`) use the recordings
  that are left, and are null when there are none.
- Path, sets, level, streak, totals, passed sessions and history scores do not change.

## Backups

A database backup or a copy of the audio volume still holds what was erased after it was taken. Keep backups less
than 30 days, the time the policy gives. After a restore nothing special is needed: restored rows are unmarked,
and the next night erases them again.
