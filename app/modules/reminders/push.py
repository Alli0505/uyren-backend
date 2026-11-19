"""The push port and the development log sender."""

import logging
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

logger = logging.getLogger("uyren.reminders")
TOKEN_PREFIX_LOGGED = 8


class PushResult(StrEnum):
    SENT = "sent"
    INVALID = "invalid"  # the token is dead: disable the device
    FAILED = "failed"  # anything else: try again another day


@dataclass(frozen=True)
class PushMessage:
    title: str
    body: str
    data: dict[str, str] = field(default_factory=dict)


class PushSender(Protocol):
    async def send(self, token: str, message: PushMessage) -> PushResult: ...


class LogPushSender:
    """Development: writes the reminder to the log and treats it as delivered."""

    async def send(self, token: str, message: PushMessage) -> PushResult:
        logger.info(
            "Push to %s…: %s / %s %s", token[:TOKEN_PREFIX_LOGGED], message.title, message.body, message.data
        )
        return PushResult.SENT


class UnconfiguredPushSender:
    """Production without credentials for a platform: nothing is delivered, so nothing counts as sent."""

    async def send(self, token: str, message: PushMessage) -> PushResult:
        return PushResult.FAILED
