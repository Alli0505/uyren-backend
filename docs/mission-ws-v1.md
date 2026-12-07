# Mission WebSocket v1 — voice turn spike

> Since 30 Nov 2026 missions are one recorded answer (`docs/answers-v1.md`). This socket stays only for the
> level check (`placement`) until that moves to recordings too.

`GET ws://localhost:8100/v1/missions/ws` (dev). One socket per mission run. Text frames are JSON;
binary frames are audio. The access token is sent in the first message, never in the URL.

## Flow

```
app                                   server
 |-- {"type":"auth","access_token":…} -->|  (must arrive within 5 s; consent must be "granted")
 |-- {"type":"start","mission":"<curriculum mission id | tilmate task id>"} ->|
 |<-- {"type":"mission", id, task_id, title, level, type_name_kk, type_name_ru, type_name_en, instruction_kk, instruction_ru, instruction_en,
 |       card:{title, situation, lines[], format}, points:[{id, goal}], next_point} --|
 |<-- {"type":"dana", turn:0, text, final:true} --|        Dana's opening line
 |<-- {"type":"dana_audio", turn:0, format:"wav", bytes:N} + 1 binary frame (N bytes WAV) --|
 |                                                                 
 |-- {"type":"turn_start"} ---------------->|  learner taps the mic
 |-- binary PCM frames (pcm_s16le, 16 kHz, mono, ~100 ms each) -->|
 |<-- {"type":"partial", text} ----------------|  live transcript while speaking (repeated)
 |-- {"type":"turn_end"} ------------------>|  learner taps stop — the latency clock starts here
 |<-- {"type":"heard", turn, text, languages:{"en":0.86,"ru":0.14}, rescue:false, covered:[ids], next_point} --|
 |<-- {"type":"dana", turn, text, final:false} … {"type":"dana", turn, text, final:true} --|  reply, streamed
 |<-- {"type":"dana_audio", turn, format:"wav", bytes:N} + binary frame --|
 |<-- {"type":"timing", turn, stt_final_ms, reply_first_ms, reply_done_ms, tts_ms, total_ms} --|
 |      … more turns …
 |<-- {"type":"mission_end", turns:N, points_covered:[…], run_id} --|  after the last point; then poll the report
```

- `covered` lists point ids done so far, in mission order; `next_point` is the id to underline next
  (`null` once all are covered). `mission_end.points_covered` is a list of point ids.
- There is no resume: a new socket starts the mission again from Dana's opening line.
- `dana.text` with `final:false` carries the reply so far (cumulative), so the app can show it as it grows.
- `languages` is the share of words Soniox tagged per language. `rescue:true` means most words were
  not English; Dana then answers with a short Kazakh/Russian hint and the English phrase to try.
- All `*_ms` timings are measured on the server from the moment `turn_end` arrives.
- A turn with no speech returns `heard` with empty `text`, and Dana asks again.
- Audio limits: a turn is at most 30 s; longer audio is cut and the server ends the turn itself. A binary
  frame is at most 32 000 bytes (1 s) and a text message at most 64 KB.
- `turn_start` while a turn is already open is ignored (it does not restart the 30 s budget).
- When the server ended a turn itself (length cap, speech failure), the learner's own `turn_end` for that
  turn is ignored rather than treated as an error.
- One user may hold at most 2 mission sockets. A socket with no message for 120 s is closed. More limits: "Limits".

## Errors

`{"type":"error","code","message"}`. Every error closes the socket except `stt_unavailable`.

| Code | Close | Meaning |
|---|---|---|
| `auth_required` | 4401 | First message was not `auth`, or none came within 5 s |
| `token_invalid` / `token_expired` | 4401 | Sign in again or refresh the token, then reconnect |
| `consent_required` | 4403 | Recording consent is not `granted` |
| `mission_not_found` | 4404 | Unknown mission id |
| `bad_message` | 4400 | Not JSON, unknown type, or too large |
| `idle_timeout` | 4408 | No message for 120 s |
| `turn_not_started` | 4409 | `turn_end` with no open turn |
| `too_many_sessions` | 4429 | The user already has 2 mission sockets open |
| `quota_exceeded` | 4402 | Free learner already spoke today's mission (checked at `start` and at the first `turn_start`); see `docs/billing-v1.md` |
| `internal_error` | 4500 | Unexpected server failure |
| `run_limit` | 4429 | The run hit a cap (see Limits): too many turns, too much audio, too long, or audio sent too fast a second time. Start a new mission. |
| `audio_too_fast` | — (stays open) | Audio arrived far faster than real time; that turn is dropped (its `turn_end` is ignored), start a new one. A second time ends the run with `run_limit`. |
| `daily_audio_limit` | 4429 | The learner has spoken their daily audio budget (60 min per Almaty day); try tomorrow |
| `rate_limited` | 4429 | Too many mission connections (30 per learner per hour) or missions started (20 per learner per hour) |
| `server_busy` | 1013 | Too many learners are speaking right now (speech streams are capped); try again in a minute |

A connection refused for its address (more than 300 connects per address per minute, a flood guard: carriers put
many learners behind one address) never opens: the handshake
answers HTTP 429 with the usual error envelope (`rate_limited`) and `Retry-After`.

## Limits

| Limit | Value | When it bites |
|---|---|---|
| Turns per run | 3 × the mission's points, at most 40 | the next `turn_start` → `run_limit` |
| Learner audio per run | 600 s | the frame that passes it → `run_limit` |
| Wall time per run | 900 s from the socket opening | → `run_limit` |
| Audio pacing | all audio of the run at most 1.5 × the time since the socket opened, plus 8 s | first time → `audio_too_fast` (turn dropped), second → `run_limit` |
| Idle | 120 s without a JSON message or in-turn audio (stray audio outside a turn is dropped and does not count) | → `idle_timeout` |
| Sockets per learner | 2 at once, across all API processes (Redis) | at `auth` → `too_many_sessions` |
| Connects | 300 per address per minute (before the handshake), 30 per learner per hour (after `auth`) | HTTP 429 / `rate_limited` |
| Missions started | 20 per learner per hour | at `start` → `rate_limited` |
| Speech streams | `UYREN_STT_MAX_STREAMS` (default 1000) at once, across all processes | first `turn_start` → `server_busy` |
| Daily audio | `UYREN_DAILY_AUDIO_MINUTES` (default 60) per learner per Almaty day, free and Plus | `turn_start` → `daily_audio_limit` |

The socket cap and speech streams are Redis slots that expire by themselves 16 minutes after they were taken (the
longest run plus a minute), so a crashed API process frees them without help. Audio counts toward the daily
budget at the end of each turn (and when a turn is dropped or the socket closes mid-turn); the turn that crosses
it is finished, the next one is refused. If Redis is unavailable these cross-socket limits let learners through.
| `stt_unavailable` | — (stays open) | The speech service failed; the turn is dropped, start a new one |

## Missions

`start.mission` is either a curriculum mission id (a uuid from `GET /v1/path`) or a tilmate speaking task id
such as `S-A1-PL-01` (free practice). Retired or unknown refs return `mission_not_found`.

A mission is built from one tilmate task (see `docs/curriculum-v1.md`):

- Dana's opening is the task's title and situation, then the first point.
- Points are `p1`, `p2`, …; `goal` is tilmate's English wording ("say hello"). Dana asks one point per turn.
- Until the Claude reply model is connected, a point counts as covered when the learner's answer to it has
  at least the level's minimum of English words (A1 3, A2 4, B1 5, B2 6, C1 7) and is not a rescue.
- `card` must stay visible during the whole mission. `format: "list"`: one block per line, the text before the
  first colon in bold, `·` separates items. `format: "table"`: lines with ` | ` form the table (the first is
  the header); other lines are captions and must be shown (e.g. "(not real data)").
- `instruction_*` is Uyren's dialogue instruction, not tilmate's single-recording one.
- A run is recorded when the mission starts and marked finished at `mission_end`; finished runs mark the
  mission `done` on the path.
