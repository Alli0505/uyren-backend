"""Signed-in learner with consent, seeded tasks, and WAV bodies, for answer tests."""

import io
import uuid
import wave

from tests.assessment.helpers import signed_in
from tests.billing.helpers import seed_tasks

TASK = "S-A1-PL-01"
OTHER_TASK = "S-A1-PL-02"


def wav(seconds: float, rate: int = 16_000, channels: int = 1, width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds) * channels * (width // 2))
    return buffer.getvalue()


async def learner(app, client, sender, phone="+77011234567", consent=True):
    await seed_tasks(app)
    user_id, headers = await signed_in(client, sender, phone)
    if consent:
        version = (await client.get("/v1/consent/current")).json()["data"]["version"]
        await client.post(
            "/v1/consent/accept", headers=headers, json={"version": version, "birth_year": 2000}
        )
    return user_id, headers


async def send(client, headers, body, answer_id=None, mission=TASK):
    answer_id = answer_id or uuid.uuid4()
    return await client.put(
        f"/v1/answers/{answer_id}",
        params={"mission": mission},
        headers={**headers, "Content-Type": "audio/wav"},
        content=body,
    )
