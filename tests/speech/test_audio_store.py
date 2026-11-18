import uuid
import wave
from io import BytesIO

import pytest

from app.modules.speech.audio_store import LocalAudioStore, pcm_to_wav


def test_pcm_becomes_a_16k_mono_wav():
    wav = pcm_to_wav(b"\x01\x00" * 1600)

    with wave.open(BytesIO(wav)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (16000, 1, 2, 1600)


async def test_local_store_writes_under_its_root_and_reads_back(tmp_path):
    store = LocalAudioStore(tmp_path)
    run_id = uuid.uuid4()

    key = await store.save_turn(run_id, 3, b"RIFFdata")

    assert key == f"runs/{run_id}/turn-03.wav"
    assert (tmp_path / key).read_bytes() == b"RIFFdata"
    assert await store.read(key) == b"RIFFdata"


@pytest.mark.parametrize("key", ["../etc/passwd", "/abs/path.wav", "runs/../../x.wav"])
async def test_keys_cannot_escape_the_root(tmp_path, key):
    with pytest.raises(ValueError):
        await LocalAudioStore(tmp_path).read(key)


async def test_deleting_a_run_removes_its_audio(tmp_path):
    store = LocalAudioStore(tmp_path)
    run_id = uuid.uuid4()
    await store.save_turn(run_id, 1, b"a")
    await store.save_turn(run_id, 2, b"b")

    await store.delete_run(run_id)

    assert not (tmp_path / "runs" / str(run_id)).exists()


async def test_deleting_a_run_without_recordings_is_fine(tmp_path):
    await LocalAudioStore(tmp_path).delete_run(uuid.uuid4())


async def test_a_failed_delete_is_reported_not_ignored(tmp_path):
    store = LocalAudioStore(tmp_path)
    run_id = uuid.uuid4()
    key = await store.save_turn(run_id, 1, b"RIFF")
    run_dir = (tmp_path / key).parent
    run_dir.chmod(0o500)  # its files cannot be removed
    try:
        with pytest.raises(OSError):
            await store.delete_run(run_id)
    finally:
        run_dir.chmod(0o700)

    assert (tmp_path / key).exists()
