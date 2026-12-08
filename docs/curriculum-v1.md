# Curriculum and missions v1

tilmate owns the speaking tasks; Uyren owns how they are grouped, ordered and voiced.

## Content mirror (`content` module)

- `GET /v1/version_writing_speaking` gives `speaking_version`. A sync job compares it with the last
  synced version and, only when it changed, downloads all `speaking_tasks` (550 rows, one request)
  into `tilmate_tasks` (id, level, type, type_ord, theme, title, payload JSONB, source version).
- Tasks that disappear from the API are marked `retired`, never deleted: old runs keep pointing at them.
- Safety: downloads are paged (1000 rows a page). A sync that gets an empty list, or would retire more than
  a fifth of the active tasks at once, is refused and changes nothing; `sync --force` after a human check.
- Missions read the mirror, so a tilmate outage never stops a mission. Draft tasks are allowed in dev;
  `UYREN_TILMATE_PUBLISHED_ONLY=true` (prod) uses only `status=published`.

## Curriculum layer (`curriculum` module)

- `curriculum_versions` (draft → published). Runs record the version they started on.
- `units`: level, order, theme, title kk/ru, can-do kk/ru.
- `missions`: unit, order, kind (`task` | `checkpoint` | `listening` | `reading` | `writing`), and exactly one
  of `tilmate_task_id` (speaking), `library_source` + `library_id` (a tilmate clip or text,
  `docs/listening-reading-v1.md`) or `writing_task_id` (a tilmate writing task, `docs/writing-v1.md`); a check
  constraint keeps them apart.
- Draft builder (deterministic, re-runnable): per level, every theme with ≥ 5 tasks becomes a unit,
  smaller themes merge into "Аралас тақырыптар / Разные темы"; inside a unit, missions follow the
  tilmate type order (easier types first), at most 8; the last one is the unit's checkpoint. Then every unit gets
  one listening mission (3rd) and one reading mission (6th, or just before the checkpoint): the unused clip and
  text of that level whose words best match the unit's theme words. Last, every unit gets one writing mission just
  before its checkpoint, chosen the same way among the level's writing tasks.
- Writing tasks are mirrored like speaking tasks (`writing_tasks`, `writing_reference`; `scripts.content writing`),
  synced when `writing_version` changes. Until tilmate's server is reachable, dev loads a fixture
  (`scripts.content writing --fixture`), which is refused when `UYREN_TILMATE_PUBLISHED_ONLY=true`.
  The admin web (later) edits a draft before publishing.

## Mission from a task

| tilmate field | Mission use |
|---|---|
| `title_en`, `situation_en` | Dana's opening: the title, the situation, then the first point |
| `card_en`, `card_format` | Shown on screen the whole mission (price list, timetable, notes, table) |
| `points_en` | One point per turn: Dana asks for it, the learner answers |
| `instruction_kk` / `_ru` | One-line instruction in the learner's language |
| `speak_min_s` | Sets the minimum words for a point: A1 3, A2 4, B1 5, B2 6, C1 7 |

Until the Claude reply model is connected, a point counts as covered when the learner's turn after
Dana asked for it has at least the minimum English words and is not a rescue (mostly kk/ru).

## Path

`GET /v1/path?level=A1` returns the level's units and missions with each mission's state for the learner:
`done` (a finished run exists, or for listening/reading a finished comprehension run), `now` (the first not
done), `locked` (everything after it: missions open strictly in order, one at a time). `open`: a listening or
reading mission before the learner's furthest done mission (added by a newer curriculum version); it can be
started but never becomes `now`. Listening/reading missions carry `source`, `item_id`, `title_kk/ru`, `genre` and
`n_questions` instead of a task.
A unit is passed when its checkpoint is done; if the checkpoint task was retired, when the unit's last
remaining mission is done. A passed unit opens the next one. A checkpoint passed before it was retired
still counts.

The path also carries the learner's open detour, if any (docs/detours-v1.md).

### The latest result of a done mission (added 8 Dec 2026)

So the app can open a done mission's result instead of starting it again (and offer «retry»), every mission
carries a reference to the learner's latest finished result. All are null until there is one; they are read with
one query per kind for the whole path, whatever its length.

| Mission kind | Field | What it is |
|---|---|---|
| `task`, `checkpoint` | `last_run_id` | the newest finished run on the task whose report is `done`: open `GET /v1/runs/{id}/report`. Null while a done mission's only answers are still being graded (or ended `partial`/`blocked`) |
| `writing` | `last_attempt_id` | the newest graded text on the task: open `GET /v1/writing/attempts/{id}`. Also `max_total` (6.0), what `best_total` is out of |
| `listening`, `reading` | `last_result` | `{run_id, correct, total, answers, finished_at, item_changed}` of the newest run. `answers` is `{"<q_no>": "<answer>"}` as posted (null only if a run kept none); with `GET /v1/comprehension/{source}/{item_id}` it rebuilds the result screen. `item_changed: true` means the clip or text was edited since: show only the score |

Retrying is unchanged: a new run, a new text or a new post of answers, and the reference then moves to it once it
is finished (speaking and writing: graded).

### `learner_level`

`GET /v1/path` also returns `learner_level: {level, source, updated_at}`: the learner's stored level, whatever
`level` was asked for. When every mission of that level is done the learner moves up, and this is where the app
sees it (`docs/placement-v1.md`, "How a level changes").

Progress is keyed by tilmate task id, so publishing a new curriculum version keeps every learner's progress.
Only a draft can be published, and at most one version is published (a unique index enforces it).

## Who can start what

- A path mission (curriculum mission id) only from the published version.
- Free practice (tilmate task id) on any task that is not retired; draft tasks only when
  `UYREN_TILMATE_PUBLISHED_ONLY` is false (development). Locked path missions can still be started by a
  modified client; that only affects that learner's own progress and is accepted for now.

## Open

- The tilmate owner's rule is "one recording, no second interlocutor, human or AI". Running tasks as a
  dialogue with Dana needs the owner's agreement.
- Unit titles and can-do lines in Kazakh need a native-speaker review.
