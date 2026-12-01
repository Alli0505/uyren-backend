"""`.m4a` answers are converted with ffmpeg; what is not real audio of the declared type is refused."""

import shutil
import subprocess
import uuid

import pytest
from sqlalchemy import select

from app.modules.answers.audio import NotAnswerAudio, Transcoder
from app.modules.mission.runs import MissionTurn
from app.modules.mission.script import script_from_task
from tests.answers.helpers import learner, send, wav
from tests.content.fixtures import task

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def m4a(seconds: float, tmp_path) -> bytes:
    source, target = tmp_path / "in.wav", tmp_path / "out.m4a"
    source.write_bytes(wav(seconds, rate=44_100))
    subprocess.run(  # noqa: S603  (fixed arguments, test files only)
        [FFMPEG, "-loglevel", "error", "-y", "-i", str(source), "-c:a", "aac", "-b:a", "64k", str(target)],
        check=True,
    )
    return target.read_bytes()


async def _send_m4a(client, headers, body, answer_id=None):
    answer_id = answer_id or uuid.uuid4()
    return await client.put(
        f"/v1/answers/{answer_id}",
        params={"mission": "S-A1-PL-01"},
        headers={**headers, "Content-Type": "audio/mp4"},
        content=body,
    ), answer_id


async def test_m4a_answer_is_stored_as_16khz_wav(app, client, sender, tmp_path):
    _, headers = await learner(app, client, sender)

    response, answer_id = await _send_m4a(client, headers, m4a(6, tmp_path))

    assert response.status_code == 202
    async with app.state.sessionmaker() as session:
        turn = await session.scalar(select(MissionTurn).where(MissionTurn.run_id == answer_id))
    stored = await app.state.audio_store.read(turn.audio_key)
    assert stored[:4] == b"RIFF" and 5900 <= turn.duration_ms <= 6100


async def test_m4a_longer_than_the_task_allows_is_refused(app, client, sender, tmp_path):
    _, headers = await learner(app, client, sender)  # the task allows 60 s + 30 s

    response, _ = await _send_m4a(client, headers, m4a(93, tmp_path))

    assert (response.status_code, response.json()["error"]["code"]) == (422, "answer_too_long")


async def test_garbage_declared_as_m4a_or_unknown_types_are_refused(app, client, sender):
    _, headers = await learner(app, client, sender)

    garbage, _ = await _send_m4a(client, headers, b"\x00ftypM4A " + b"x" * 5000)
    ogg = await send(client, {**headers}, b"OggS" * 100)
    unknown = await client.put(
        f"/v1/answers/{uuid.uuid4()}",
        params={"mission": "S-A1-PL-01"},
        headers={**headers, "Content-Type": "audio/ogg"},
        content=b"OggS" * 100,
    )

    assert garbage.json()["error"]["code"] == "answer_format"
    assert ogg.json()["error"]["code"] == "answer_format"  # declared WAV, is not
    assert unknown.status_code == 415


async def test_no_ffmpeg_means_audio_unavailable(app, client, sender, tmp_path):
    _, headers = await learner(app, client, sender)
    app.state.transcoder = Transcoder(ffmpeg="")
    app.state.transcoder._ffmpeg = None

    response, _ = await _send_m4a(client, headers, m4a(5, tmp_path))

    assert (response.status_code, response.json()["error"]["code"]) == (503, "audio_unavailable")


async def test_transcoder_refuses_types_it_does_not_know():
    with pytest.raises(NotAnswerAudio):
        await Transcoder().to_wav(b"x", "audio/ogg", 60)


def test_scripts_carry_the_tasks_own_timing_with_level_fallbacks():
    own = script_from_task(task("S-B2-OP-01", level="B2", speak_min_s=80, speak_max_s=110, prep_s=90))
    fallback = script_from_task(task("S-C1-OP-01", level="C1", speak_min_s=None, speak_max_s="x", prep_s=0))

    assert (own.prep_s, own.speak_min_s, own.speak_max_s) == (90, 80, 110)
    assert (fallback.prep_s, fallback.speak_min_s, fallback.speak_max_s) == (60, 100, 150)
