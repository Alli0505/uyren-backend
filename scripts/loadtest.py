"""Mission socket load test (docs/hardening-v1.md): N simulated learners each run one whole path mission.

    uv run python -m scripts.load_seed --users 500
    uv run python -m scripts.loadtest --url ws://127.0.0.1:8102 --users 500 --ramp-s 30

Prints a report and exits 1 when a pass threshold fails. Run it against an API started with
UYREN_SPEECH_PROVIDER=fake; never against production.
"""

import argparse
import asyncio
import contextlib
import json
import math
import resource
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import websockets

SOCKET_PATH = "/v1/missions/ws"
FRAME = b"\x00" * 3200  # 100 ms of 16 kHz mono PCM16 silence
DEFAULT_TOKENS = Path("var/loadtest/tokens.json")
EXTRA_TURNS = 3  # turns allowed beyond the mission's points before giving up
OPEN_FILES_WANTED = 8192


@dataclass(frozen=True)
class Thresholds:
    turn_p95_s: float = 2.5
    turn_p99_s: float = 4.0
    error_rate: float = 0.01
    start_p95_s: float = 3.0


@dataclass
class LearnerResult:
    completed: bool
    error: str | None
    connect_s: float | None
    start_s: float | None
    turn_s: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class Summary:
    users: int
    completed: int
    errors: dict[str, int]
    error_rate: float
    turns: int
    wall_s: float
    turns_per_s: float
    turn_p50_s: float | None
    turn_p95_s: float | None
    turn_p99_s: float | None
    turn_max_s: float | None
    start_p50_s: float | None
    start_p95_s: float | None
    start_p99_s: float | None
    connect_p50_s: float | None
    connect_p95_s: float | None
    peak_open: int = 0  # most mission sockets open at once


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (numpy's default); None for no values."""
    if not 0 <= q <= 100:
        raise ValueError("q must be within 0..100")
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * q / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def summarize(results: Sequence[LearnerResult], wall_s: float, peak_open: int = 0) -> Summary:
    turns = [t for r in results for t in r.turn_s]
    starts = [r.start_s for r in results if r.start_s is not None]
    connects = [r.connect_s for r in results if r.connect_s is not None]
    completed = sum(r.completed for r in results)
    users = len(results)
    return Summary(
        users=users,
        completed=completed,
        errors=dict(Counter(r.error for r in results if r.error is not None)),
        error_rate=(users - completed) / users if users else 0.0,
        turns=len(turns),
        wall_s=wall_s,
        turns_per_s=len(turns) / wall_s if wall_s > 0 else 0.0,
        turn_p50_s=percentile(turns, 50),
        turn_p95_s=percentile(turns, 95),
        turn_p99_s=percentile(turns, 99),
        turn_max_s=max(turns, default=None),
        start_p50_s=percentile(starts, 50),
        start_p95_s=percentile(starts, 95),
        start_p99_s=percentile(starts, 99),
        connect_p50_s=percentile(connects, 50),
        connect_p95_s=percentile(connects, 95),
        peak_open=peak_open,
    )


def check(summary: Summary, limits: Thresholds) -> list[str]:
    """The thresholds that failed, as readable lines; empty when the run passes."""
    failures: list[str] = []
    if summary.turns == 0:
        failures.append("no turn completed")
    for label, measured, limit in (
        ("p95 turn", summary.turn_p95_s, limits.turn_p95_s),
        ("p99 turn", summary.turn_p99_s, limits.turn_p99_s),
        ("p95 start", summary.start_p95_s, limits.start_p95_s),
    ):
        if measured is not None and measured >= limit:
            failures.append(f"{label} {measured:.2f} s >= {limit:.2f} s")
    if summary.error_rate >= limits.error_rate:
        failures.append(f"error rate {summary.error_rate:.2%} >= {limits.error_rate:.2%}")
    return failures


def _s(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f} s"


def format_report(summary: Summary, failures: Sequence[str]) -> str:
    errors = ", ".join(f"{code}: {n}" for code, n in sorted(summary.errors.items())) or "none"
    lines = [
        f"users {summary.users}, completed {summary.completed}, error rate {summary.error_rate:.2%}",
        f"errors: {errors}",
        f"turns {summary.turns} in {summary.wall_s:.1f} s ({summary.turns_per_s:.1f}/s), "
        f"peak open sockets {summary.peak_open}",
        f"turn latency  p50 {_s(summary.turn_p50_s)}  p95 {_s(summary.turn_p95_s)}  "
        f"p99 {_s(summary.turn_p99_s)}  max {_s(summary.turn_max_s)}",
        f"start         p50 {_s(summary.start_p50_s)}  p95 {_s(summary.start_p95_s)}  "
        f"p99 {_s(summary.start_p99_s)}",
        f"connect       p50 {_s(summary.connect_p50_s)}  p95 {_s(summary.connect_p95_s)}",
    ]
    verdict = "PASS" if not failures else "FAIL\n  " + "\n  ".join(failures)
    return "\n".join([*lines, verdict])


def http_base(ws_url: str) -> str:
    parts = urlsplit(ws_url)
    schemes = {"ws": "http", "wss": "https"}
    if parts.scheme not in schemes:
        raise ValueError("the URL must start with ws:// or wss://")
    return urlunsplit((schemes[parts.scheme], parts.netloc, "", "", "")).rstrip("/")


def path_missions(path: dict[str, Any]) -> list[str]:
    return [mission["id"] for unit in path.get("units", []) for mission in unit.get("missions", [])]


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default="ws://127.0.0.1:8102")
    parser.add_argument("--users", type=int, default=500)
    parser.add_argument("--ramp-s", type=float, default=30)
    parser.add_argument("--tokens", type=Path, default=DEFAULT_TOKENS)
    parser.add_argument("--level", default="A1")
    parser.add_argument("--mission")
    parser.add_argument("--frames", type=int, default=5)
    parser.add_argument("--frame-ms", type=int, default=100)
    parser.add_argument("--timeout-s", type=float, default=30)
    parser.add_argument("--json", type=Path)
    return parser.parse_args(argv)


class ProtocolError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class OpenSockets:
    """Counts learners connected right now and the most at once."""

    def __init__(self) -> None:
        self.now = 0
        self.peak = 0

    def __enter__(self) -> None:
        self.now += 1
        self.peak = max(self.peak, self.now)

    def __exit__(self, *_exc: object) -> None:
        self.now -= 1


class Learner:
    """One simulated learner speaking one mission over the real socket protocol."""

    def __init__(self, args: argparse.Namespace, token: str, mission: str, gauge: "OpenSockets") -> None:
        self._args = args
        self._gauge = gauge
        self._token = token
        self._mission = mission
        self.result = LearnerResult(completed=False, error=None, connect_s=None, start_s=None)

    async def run(self) -> LearnerResult:
        url = self._args.url.rstrip("/") + SOCKET_PATH
        started = time.perf_counter()
        try:
            async with websockets.connect(url, open_timeout=self._args.timeout_s, max_size=2**20) as ws:
                self.result.connect_s = time.perf_counter() - started
                with self._gauge:
                    await self._speak(ws)
        except ProtocolError as exc:
            self.result.error = exc.code
        except TimeoutError:
            self.result.error = "timeout"
        except websockets.ConnectionClosed:
            self.result.error = "closed"
        except (OSError, websockets.InvalidHandshake):
            self.result.error = "connect_failed" if self.result.connect_s is None else "closed"
        return self.result

    async def _next(self, ws: Any) -> dict[str, Any]:
        """The next JSON message, skipping binary audio frames; an `error` raises."""
        while True:
            raw = await asyncio.wait_for(ws.recv(), self._args.timeout_s)
            if isinstance(raw, bytes):
                continue
            message = json.loads(raw)
            if message.get("type") == "error":
                raise ProtocolError(str(message.get("code")))
            return message

    async def _until(self, ws: Any, kind: str, turn: int | None = None) -> dict[str, Any]:
        while True:
            message = await self._next(ws)
            if message.get("type") == kind and (turn is None or message.get("turn") == turn):
                return message
            if message.get("type") == "mission_end":
                raise ProtocolError("protocol")

    async def _speak(self, ws: Any) -> None:
        sent_auth = time.perf_counter()
        await ws.send(json.dumps({"type": "auth", "access_token": self._token}))
        await ws.send(json.dumps({"type": "start", "mission": self._mission}))
        mission = await self._until(ws, "mission")
        self.result.start_s = time.perf_counter() - sent_auth
        await self._until(ws, "dana_audio", turn=0)
        for turn in range(1, len(mission["points"]) + EXTRA_TURNS + 1):
            if await self._turn(ws, turn):
                self.result.completed = True
                return
        raise ProtocolError("protocol")  # the mission never ended

    async def _turn(self, ws: Any, turn: int) -> bool:
        """One spoken turn; True when the mission ended with it."""
        await ws.send(json.dumps({"type": "turn_start"}))
        for _ in range(self._args.frames):
            await ws.send(FRAME)
            await asyncio.sleep(self._args.frame_ms / 1000)
        await ws.send(json.dumps({"type": "turn_end"}))
        ended = time.perf_counter()
        last = False
        while True:
            message = await self._next(ws)
            kind = message.get("type")
            if kind == "heard" and message.get("turn") == turn:
                last = message.get("next_point") is None  # every point covered: mission_end follows
            elif kind == "dana" and message.get("turn") == turn and message.get("final"):
                self.result.turn_s.append(time.perf_counter() - ended)
            elif kind == "mission_end":
                return True
            elif kind == "timing" and message.get("turn") == turn:
                if last:
                    await self._until(ws, "mission_end")
                return last


def _raise_open_files_limit() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = OPEN_FILES_WANTED if hard == resource.RLIM_INFINITY else min(OPEN_FILES_WANTED, hard)
    if soft < wanted:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))


def _load_tokens(path: Path, users: int) -> list[str]:
    tokens = json.loads(path.read_text())["tokens"]
    if len(tokens) < users:
        raise SystemExit(f"{path} holds {len(tokens)} tokens; seed at least {users} (scripts/load_seed.py)")
    return tokens[:users]


async def _missions(args: argparse.Namespace, token: str) -> list[str]:
    if args.mission:
        return [args.mission]
    async with httpx.AsyncClient(base_url=http_base(args.url), timeout=args.timeout_s) as client:
        response = await client.get(
            "/v1/path", params={"level": args.level}, headers={"Authorization": f"Bearer {token}"}
        )
    response.raise_for_status()
    missions = path_missions(response.json()["data"])
    if not missions:
        raise SystemExit(f"No published {args.level} path missions; pass --mission")
    return missions


async def run(args: argparse.Namespace) -> Summary:
    tokens = _load_tokens(args.tokens, args.users)
    missions = await _missions(args, tokens[0])
    gap = args.ramp_s / args.users if args.users else 0
    gauge = OpenSockets()

    async def learner(i: int) -> LearnerResult:
        await asyncio.sleep(i * gap)
        return await Learner(args, tokens[i], missions[i % len(missions)], gauge).run()

    started = time.perf_counter()
    results = await asyncio.gather(*(learner(i) for i in range(args.users)))
    return summarize(results, time.perf_counter() - started, gauge.peak)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    _raise_open_files_limit()
    summary = asyncio.run(run(args))
    failures = check(summary, Thresholds())
    print(format_report(summary, failures))  # noqa: T201 (a command-line report)
    if args.json:
        with contextlib.suppress(OSError):
            args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({**asdict(summary), "failures": failures}, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
