"""Measures real mission turns end to end: a synthetic learner speaks into the mission socket.

Usage:  uv run python scripts/turn_probe.py --token <access token> [--url ws://localhost:8100/v1/missions/ws]

Speech is made with macOS `say` (16 kHz PCM) and streamed in 100 ms frames at real-time pace, so
Soniox sees the same timing as a phone. Prints the server's timings plus what the client observed.
"""

import argparse
import asyncio
import json
import statistics
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import websockets

TURNS = [
    ("Samantha", "Hello! I would like plov and green tea, please."),
    ("Milena", "Мне чай, пожалуйста."),
    ("Samantha", "For my friend, pasta with cheese, please."),
    ("Samantha", "Can I have the bill, please?"),
]
FRAME_BYTES = 3200  # 100 ms of 16 kHz mono PCM16


def speak_pcm(voice: str, text: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "learner.wav"
        subprocess.run(["say", "-v", voice, "-o", str(out), "--data-format=LEI16@16000", text], check=True)  # noqa: S603, S607
        with wave.open(str(out), "rb") as w:
            return w.readframes(w.getnframes())


async def next_text(ws) -> dict:
    while True:
        message = await ws.recv()
        if isinstance(message, str):
            return json.loads(message)


async def run(url: str, token: str) -> None:
    rows = []
    async with websockets.connect(url, max_size=2**23) as ws:
        await ws.send(json.dumps({"type": "auth", "access_token": token}))
        await ws.send(json.dumps({"type": "start", "mission": "a1-cafe"}))
        while (await next_text(ws))["type"] != "dana_audio":
            pass
        await ws.recv()  # Dana's opening audio
        for voice, text in TURNS:
            pcm = speak_pcm(voice, text)
            await ws.send(json.dumps({"type": "turn_start"}))
            for i in range(0, len(pcm), FRAME_BYTES):
                await ws.send(pcm[i : i + FRAME_BYTES])
                await asyncio.sleep(0.1)
            await ws.send(b"\x00" * FRAME_BYTES * 3)  # 300 ms of silence, as a real learner pauses
            await asyncio.sleep(0.3)
            sent_end = time.perf_counter()
            await ws.send(json.dumps({"type": "turn_end"}))
            row = {"said": text}
            while True:
                message = await ws.recv()
                if isinstance(message, bytes):
                    row["client_audio_ms"] = round((time.perf_counter() - sent_end) * 1000)
                    continue
                data = json.loads(message)
                if data["type"] == "error":
                    raise SystemExit(f"server error: {data}")
                if data["type"] == "heard":
                    row.update(heard=data["text"], languages=data["languages"], rescue=data["rescue"])
                elif data["type"] == "dana" and data["final"]:
                    row["dana"] = data["text"]
                elif data["type"] == "timing":
                    row.update({k: v for k, v in data.items() if k.endswith("_ms")})
                elif data["type"] == "mission_end":
                    row["mission_end"] = data["points_covered"]
                if data["type"] == "timing" and "client_audio_ms" in row:
                    break
                if data["type"] == "timing" and not row.get("dana"):
                    break
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False))
    for key in ("stt_final_ms", "reply_first_ms", "tts_ms", "total_ms", "client_audio_ms"):
        values = [r[key] for r in rows if isinstance(r.get(key), int)]
        if values:
            print(f"{key:>16}: median {statistics.median(values):>5.0f}  max {max(values):>5}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--token", required=True)
    parser.add_argument("--url", default="ws://localhost:8100/v1/missions/ws")
    args = parser.parse_args()
    asyncio.run(run(args.url, args.token))
