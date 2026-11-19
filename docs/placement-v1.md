# Placement and learner level v1

The learner's level (A1–C1) lives on the server, one per account. It is set by a short placement call with
Dana or chosen by hand, and the app opens the path at that level.

## Learner level

- `GET /v1/level` → `{"level": "B1" | null, "source": "placement" | "chosen" | null, "updated_at": … | null,
  "placement_available": true}`. `level: null` means never set: the app offers the placement call (or A1).
  `placement_available` is false once today's placement is used (see limits).
- `PUT /v1/level` with `{"level": "A2"}` → the same object, `source: "chosen"`. Any of A1, A2, B1, B2, C1.
- A finished placement sets the level with `source: "placement"`, replacing any earlier level: taking the
  check is an explicit request.
- Account deletion erases the level.

## Placement call

The app starts it on the mission socket with `{"type": "start", "mission": "placement"}`. It is a mission
like any other (Dana's voice, turns, transcript), with these differences:

- Five questions, one per level, from easy to hard:

  | Point | Level | Dana asks | English words to pass |
  |---|---|---|---|
  | p1 | A1 | Tell me your name and where you are from. | 3 |
  | p2 | A2 | What do you usually do at the weekend? | 6 |
  | p3 | B1 | Tell me about a trip or a day you remember well. What happened? | 10 |
  | p4 | B2 | Some people say phones make us less social. Do you agree? Why? | 15 |
  | p5 | C1 | If you could change one thing about schools in Kazakhstan, what would it be and how would it work? | 20 |

- Every answer moves on to the next question, whatever its length or language ("I don't know" counts as an
  answer). An empty turn (no speech) is asked again, as in missions.
- **Placed level:** the highest level reached by passing every question from A1 up; a question passes when
  the answer is mostly English (not a rescue) and has at least that many English words. If A1 does not pass,
  the level is A1. This is a rough, provisional estimate until the Claude grader judges the answers.
- It is not a mission: it is not graded, has no report (`/report` answers 404), is not in the history, the
  path, streaks, weekly counts, minutes spoken or level-up clips, and never opens a detour.
- The level is set when the call finishes, before `mission_end` is sent. If that write fails, the worker's
  sweeper writes it within a few minutes (for calls finished in the last day). A call never overwrites a
  level chosen or placed after it finished.
- `GET /v1/runs/{run_id}/placement` → `{"level": "B1", "provisional": true, "steps": [{"level": "A1",
  "point_id": "p1", "words": 7, "passed": true}, …]}` for the learner's own finished placement run;
  `404 not_found` otherwise (someone else's run, not a placement, unfinished).

## Limits

- Placement never uses the free daily mission.
- One finished placement per Almaty day; a call that was cut off before the end may be started again, up to 3
  tries that day (counted from the first spoken turn, as missions are). Beyond that the socket closes with
  `4409 placement_used`.
- Known gap: two sockets started at the same moment can both finish a placement that day (as with missions);
  the later call's level wins.
