"""Signed-in learners with devices, and a push sender that records what it was asked to send."""

import asyncio
import uuid
from dataclasses import dataclass, field

from app.modules.reminders.push import PushMessage, PushResult
from tests.assessment.helpers import signed_in
from tests.review.helpers import fresh_headers

ACCOUNTS = ("learner-7011234567", "learner-7017654321", "learner-7015550000")


@dataclass
class RecordingSender:
    """Answers `SENT` unless a token is listed in `results`; raises for tokens in `explode`. With `delay`
    each send takes that long, and the most sends in flight at once is kept."""

    results: dict[str, PushResult] = field(default_factory=dict)
    explode: set[str] = field(default_factory=set)
    sent: list[tuple[str, PushMessage]] = field(default_factory=list)
    delay: float = 0.0
    in_flight: int = 0
    max_in_flight: int = 0

    async def send(self, token: str, message: PushMessage) -> PushResult:
        if token in self.explode:
            raise RuntimeError("push service down")
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.sent.append((token, message))
        finally:
            self.in_flight -= 1
        return self.results.get(token, PushResult.SENT)


def ios_token(n: int = 1) -> str:
    return f"{n:064x}"


async def learner_with_device(
    app,
    client,
    account=ACCOUNTS[0],
    token="tok-1",  # noqa: S107 (a fake push token)
    platform="android",
    lang="kk",
) -> tuple[uuid.UUID, dict[str, str]]:
    user_id, _ = await signed_in(client, account)
    headers = fresh_headers(app, user_id)
    body = {"token": token, "platform": platform, "lang": lang}
    response = await client.put("/v1/devices", json=body, headers=headers)
    assert response.status_code == 204, response.text
    return user_id, headers


def job_ctx(app, push: RecordingSender, android: RecordingSender | None = None) -> dict:
    return {
        "sessionmaker": app.state.sessionmaker,
        "clock": app.state.clock,
        "push_senders": {"ios": push, "android": android or push},
    }
