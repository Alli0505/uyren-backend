"""The Soniox adapter is checked against a local fake server that follows Soniox's documented protocol."""

import asyncio
import json

import pytest
import websockets

from app.modules.speech.soniox import SonioxStt


class FakeSoniox:
    def __init__(self, tokens_after_finalize, fail_with=None, on_finalize=None):
        self.on_finalize = on_finalize
        self.tokens_after_finalize = tokens_after_finalize
        self.fail_with = fail_with
        self.headers = {}
        self.config = None
        self.audio = bytearray()
        self.got_finalize = False
        self.got_end = False

    async def handler(self, ws):
        self.headers = dict(ws.request.headers)
        self.config = json.loads(await ws.recv())
        if self.fail_with:
            await ws.send(
                json.dumps({"error_code": 401, "error_type": "unauthorized", "error_message": "bad key"})
            )
            await ws.close()
            return
        async for message in ws:
            if isinstance(message, bytes):
                self.audio.extend(message)
                await ws.send(json.dumps({"tokens": [{"text": " hel", "is_final": False, "language": "en"}]}))
            elif message == "":
                self.got_end = True
                await ws.send(json.dumps({"tokens": [], "finished": True}))
                await ws.close()
                return
            elif json.loads(message).get("type") == "finalize":
                self.got_finalize = True
                if self.on_finalize == "close":
                    await ws.close()
                    return
                if self.on_finalize == "garbage":
                    await ws.send("not json at all")
                    continue
                tokens = [*self.tokens_after_finalize, {"text": "<fin>", "is_final": True}]
                await ws.send(json.dumps({"tokens": tokens}))


@pytest.fixture
async def soniox_server():
    servers = []

    async def start(fake):
        server = await websockets.serve(fake.handler, "127.0.0.1", 0)
        servers.append(server)
        port = server.sockets[0].getsockname()[1]
        return f"ws://127.0.0.1:{port}"

    yield start
    for server in servers:
        server.close()
        await server.wait_closed()


async def test_streams_audio_finalizes_and_returns_tagged_words(soniox_server):
    fake = FakeSoniox(
        [
            {"text": "Hello", "is_final": True, "language": "en"},
            {"text": " сәлем", "is_final": True, "language": "kk"},
        ]
    )
    url = await soniox_server(fake)
    partials = []
    stt = SonioxStt(api_key="test-key", url=url)

    stream = await stt.open(on_partial=partials.append)
    await stream.send(b"\x00\x01" * 1600)
    await asyncio.sleep(0.05)
    transcript = await stream.finalize()
    await stream.close()

    assert fake.headers["authorization"] == "Bearer test-key"
    assert "api_key" not in fake.config
    assert fake.config["model"] == "stt-rt-v6"
    assert fake.config["audio_format"] == "pcm_s16le"
    assert fake.config["sample_rate"] == 16000 and fake.config["num_channels"] == 1
    assert fake.config["enable_language_identification"] is True
    assert fake.config["language_hints"] == ["en", "kk", "ru"]
    assert len(fake.audio) == 3200
    assert fake.got_finalize and fake.got_end
    assert partials and partials[-1] == "hel"
    assert transcript.text == "Hello сәлем"
    assert transcript.languages == {"en": 0.5, "kk": 0.5}


async def test_one_stream_handles_several_turns(soniox_server):
    fake = FakeSoniox([{"text": "Hi", "is_final": True, "language": "en"}])
    url = await soniox_server(fake)
    stream = await SonioxStt(api_key="k", url=url).open(on_partial=lambda _: None)

    first = await stream.finalize()
    second = await stream.finalize()
    await stream.close()

    assert first.text == "Hi"
    assert second.text == "Hi"


async def test_server_error_becomes_stt_unavailable(soniox_server):
    from app.modules.speech.ports import SttUnavailable

    url = await soniox_server(FakeSoniox([], fail_with="unauthorized"))
    stream = await SonioxStt(api_key="bad", url=url).open(on_partial=lambda _: None)

    with pytest.raises(SttUnavailable, match="unauthorized"):
        await stream.finalize()
    await stream.close()


async def test_unreachable_server_is_stt_unavailable():
    from app.modules.speech.ports import SttUnavailable

    with pytest.raises(SttUnavailable):
        await SonioxStt(api_key="k", url="ws://127.0.0.1:9", connect_timeout_s=1).open(
            on_partial=lambda _: None
        )


@pytest.mark.parametrize("behaviour", ["close", "garbage"])
async def test_a_dropped_or_garbled_stream_fails_fast(soniox_server, behaviour):
    import time

    from app.modules.speech.ports import SttUnavailable

    url = await soniox_server(FakeSoniox([], on_finalize=behaviour))
    stream = await SonioxStt(api_key="k", url=url).open(on_partial=lambda _: None)

    started = time.perf_counter()
    with pytest.raises(SttUnavailable):
        await stream.finalize()
    await stream.close()

    assert time.perf_counter() - started < 1.0
