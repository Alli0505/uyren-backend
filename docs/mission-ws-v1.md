# Mission WebSocket v1 — voice turn spike

`GET ws://localhost:8100/v1/missions/ws` (dev). One socket per mission run. Text frames are JSON;
binary frames are audio. The access token is sent in the first message, never in the URL.

## Flow

```
app                                   server
 |-- {"type":"auth","access_token":…} -->|  (must arrive within 5 s; consent must be "granted")
 |-- {"type":"start","mission":"a1-cafe"} ->|
 |<-- {"type":"mission", id, title, level, points:[{id, goal}], next_point} --|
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
 |<-- {"type":"mission_end", turns:N, points_covered:[…]} --|  after the last point is covered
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
- One user may hold at most 2 mission sockets. A socket with no message for 120 s is closed.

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
| `internal_error` | 4500 | Unexpected server failure |
| `stt_unavailable` | — (stays open) | The speech service failed; the turn is dropped, start a new one |

## Mission for the spike

`a1-cafe` — "At the café" (tilmate task S-A1-PL-01): say hello, order for yourself, order for a friend
who doesn't eat meat, ask for the bill. Dana is scripted in this spike (no LLM key yet); her lines live
on the server.
