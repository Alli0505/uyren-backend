"""What may be set from Firebase, and how each value is checked (docs/remote-config-v1.md).

Text typed in a web console is untrusted input. A value that does not parse or is out of range keeps the last
good one, so a typo never opens or closes anything by accident. A parameter that is absent (or "in-app
default") is None: the server's own setting decides.
"""

import json
import logging
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("uyren.remote")
VIP_MAX = 1000
FREE_SETS_RANGE = (1, 100)
DAILY_AUDIO_MINUTES_RANGE = (5, 240)


@dataclass(frozen=True)
class RemoteValues:
    vip_user_ids: frozenset[uuid.UUID] = frozenset()
    free_sets: int | None = None
    daily_audio_minutes: int | None = None
    new_accounts: bool | None = None
    invite_only: bool | None = None


def _ids(raw: str) -> list[str]:
    """Learner ids as sorted text. Takes `{"<id>": "note"}`, `["<id>"]`, or ids split by commas, spaces or
    lines. An entry that is not an id is left out and reported; the rest still count."""
    text = raw.strip()
    entries: list[Any] = [part for part in re.split(r"[\s,;]+", text) if part]
    if text[:1] in ("{", "["):
        entries = list(json.loads(text))
    good: set[str] = set()
    bad = 0
    for entry in entries:
        try:
            good.add(str(uuid.UUID(str(entry))))
        except ValueError:
            bad += 1
    if bad:
        logger.error("Firebase vip_user_ids: %d entries are not learner ids and were left out", bad)
    if entries and not good:
        raise ValueError("no learner id in the list")
    if len(good) > VIP_MAX:
        raise ValueError(f"more than {VIP_MAX} ids")
    return sorted(good)


def _whole(bounds: tuple[int, int]) -> Callable[[str], int]:
    low, high = bounds

    def parse(raw: str) -> int:
        value = int(raw.strip())
        if not low <= value <= high:
            raise ValueError(f"must be {low} to {high}")
        return value

    return parse


def _switch(raw: str) -> bool:
    match raw.strip().lower():
        case "true":
            return True
        case "false":
            return False
    raise ValueError("must be true or false")


PARSERS: dict[str, Callable[[str], Any]] = {
    "vip_user_ids": _ids,
    "free_sets": _whole(FREE_SETS_RANGE),
    "daily_audio_minutes": _whole(DAILY_AUDIO_MINUTES_RANGE),
    "new_accounts": _switch,
    "invite_only": _switch,
}


def checked(raw: Mapping[str, str], last_good: Mapping[str, Any]) -> dict[str, Any]:
    """The values to store. Names we do not know are ignored."""
    result: dict[str, Any] = {}
    for name, parse in PARSERS.items():
        if name not in raw:
            continue
        try:
            result[name] = parse(raw[name])
        except (ValueError, RecursionError) as exc:
            logger.error("Firebase %s is not usable (%s); keeping the last good value", name, exc)
            if name in last_good:
                result[name] = last_good[name]
    return result


def from_stored(stored: Mapping[str, Any]) -> RemoteValues:
    return RemoteValues(
        vip_user_ids=frozenset(uuid.UUID(i) for i in stored.get("vip_user_ids", ())),
        free_sets=stored.get("free_sets"),
        daily_audio_minutes=stored.get("daily_audio_minutes"),
        new_accounts=stored.get("new_accounts"),
        invite_only=stored.get("invite_only"),
    )
