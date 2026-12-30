from __future__ import annotations

import json
import threading

import pytest
from agentctl_core.kernel.clock import FakeClock
from agentctl_core.testing.web import InProcessServer

from actl_voice import contributor
from actl_voice.testing import STT_PATH, TTS_PATH, FakeSpeechServer, webm_like
from fakeservers import closed_port_url

AUDIO = webm_like()
BINARY = {"content-type": "application/octet-stream"}
TRANSCRIBE = "/api/x/voice/transcribe?mime=audio%2Fwebm&ms=1500"


@pytest.fixture
def fake():
    with FakeSpeechServer() as found:
        yield found


def _server(clock=None, **voice) -> InProcessServer:
    settings = {"plugins": {"voice": voice}}
    return InProcessServer([contributor], settings=settings, clock=clock)


@pytest.fixture
def server(fake):
    with _server(stt_url=fake.url_stt, tts_url=fake.url_tts, max_bytes=100_000) as found:
        yield found


def _upload(session, path: str = TRANSCRIBE, body: bytes = AUDIO, headers=None):
    return session.raw("POST", path, body, {**session.headers(), **(headers or BINARY)})


def test_owner_gets_text(server, fake) -> None:
    session = server.session()
    for path in (TRANSCRIBE, "/api/x/voice/preview?ms=10"):
        reply = _upload(session, path)
        assert reply.status == 200, reply.body
        found = reply.json()
        assert found["text"] == "the quick test sentence" and found["chars"] == 23
        assert set(found) == {"text", "chars", "ms", "dropped"}
    assert _upload(session, headers={"content-type": "audio/webm;codecs=opus"}).status == 200
    assert fake.requests[0]["fields"]["file"] == AUDIO


def test_state(server) -> None:
    reply = server.session().get("/api/x/voice/state")
    assert reply.json() == {
        "v": 1,
        "stt": True,
        "tts": True,
        "live": False,
        "max_s": 120,
        "max_bytes": 100_000,
        "voices": [],
        "default_voice": "",
        "stt_provider": "custom",
        "stt_destination": "the computer that runs agentctl",
        "tts_provider": "custom",
        "tts_destination": "the computer that runs agentctl",
        "stt_down_s": 0.0,
        "tts_down_s": 0.0,
    }


def test_off() -> None:
    with _server() as server:
        session = server.session()
        found = session.get("/api/x/voice/state").json()
        assert found["stt"] is False and found["tts"] is False
        for reply in (_upload(session), session.post("/api/x/voice/speak", {"text": "hi"})):
            assert (reply.status, reply.json()["code"]) == (404, "off")


def test_viewer_and_csrf(server, fake) -> None:
    viewer = server.session(role="viewer")
    reply = viewer.get("/api/x/voice/state")
    assert (reply.status, reply.json()["code"]) == (403, "viewer")
    assert _upload(viewer).status == 403
    session = server.session()
    headers = {**session.headers(), **BINARY}
    del headers["x-actl-csrf"]
    assert session.raw("POST", TRANSCRIBE, AUDIO, headers).status == 403
    assert fake.requests == []


def test_bad_requests(server, fake) -> None:
    session = server.session()
    reply = _upload(session, headers={"content-type": "application/json"})
    assert (reply.status, reply.json()["code"]) == (415, "not_audio")
    assert reply.json()["error"] == "content type must be audio or octet-stream"
    for query in ("mime=" + "a" * 81, "mime=%0A", "ms=abc", "ms=-1", "ms=10000001"):
        assert _upload(session, f"/api/x/voice/transcribe?{query}").status == 400, query
    assert _upload(session, body=webm_like(100_001)).status == 413
    assert _upload(session, body=bytes(2000)).status == 415
    assert fake.requests == []


def test_rate(fake) -> None:
    # A clock that stands still: the bucket does not refill between the requests.
    with _server(clock=FakeClock(), stt_url=fake.url_stt) as server:
        session = server.session()
        body = webm_like(1000)
        replies = [_upload(session, body=body) for _ in range(41)]
        assert [r.status for r in replies[:40]] == [200] * 40
        assert replies[40].status == 429 and int(replies[40].headers["retry-after"]) >= 1
        # its own bucket: previews are not used up with it
        assert _upload(session, "/api/x/voice/preview").status == 200


def test_busy(server, fake) -> None:
    session = server.session()
    stt = server.booted.services.require("voice.stt")
    with stt._slots.take("interactive"), stt._slots.take("interactive"):
        reply = _upload(session)
    assert (reply.status, reply.json()["code"]) == (429, "busy")
    assert reply.headers["retry-after"] == "1"
    assert fake.requests == []


def test_two_at_once(server, fake) -> None:
    fake.reply(STT_PATH, delay_s=0.5)
    session, found = server.session(), []
    threads = [threading.Thread(target=lambda: found.append(_upload(session))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert [r.status for r in found] == [200, 200]


def test_speak(server, fake) -> None:
    session = server.session()
    reply = session.post("/api/x/voice/speak", {"text": "the quick test sentence"})
    assert reply.status == 200 and reply.body.startswith(b"ID3")
    assert reply.headers["content-type"].startswith("audio/mpeg")
    assert reply.headers["cache-control"] == "no-store"
    for body in ({}, {"text": 3}, {"text": "x", "voice": 1}, {"text": "x", "url": "y"}, ["x"]):
        reply = session.post("/api/x/voice/speak", json.dumps(body).encode())
        assert reply.status == 400, body
    assert session.post("/api/x/voice/speak", {"text": "a" * 9000}).status == 413
    assert len(fake.requests) == 1
    assert fake.requests[0]["path"] == TTS_PATH


def test_down_is_announced() -> None:
    with _server(tts_url=closed_port_url(TTS_PATH)) as server:
        seen: list = []
        server.booted.bus.subscribe("voice.status", seen.append)
        session = server.session()
        first = session.post("/api/x/voice/speak", {"text": "hi"})
        second = session.post("/api/x/voice/speak", {"text": "hi"})
        assert (first.status, first.json()["code"]) == (502, "unreachable")
        assert (second.status, second.json()["code"]) == (503, "down")
        assert int(second.headers["retry-after"]) > 50
        assert server.booted.bus.drain()
        assert [e.data for e in seen] == [{"stt": "up", "tts": "down", "retry_s": 60}]
