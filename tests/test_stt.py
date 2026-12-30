from __future__ import annotations

import pytest
from orberad.kernel.clock import FakeClock, SystemClock

from fakeservers import clients, closed_port_url, section
from orberad_voice.errors import VoiceError
from orberad_voice.testing import STT_PATH, FakeSpeechServer, webm_like

AUDIO = webm_like()


@pytest.fixture
def server():
    with FakeSpeechServer() as found:
        yield found


def _code(stt, audio: bytes = AUDIO, **kwargs) -> str:
    with pytest.raises(VoiceError) as found:
        stt.transcribe(audio, **kwargs)
    return found.value.code


def test_fields_sent_by_default(server) -> None:
    stt, _ = clients(section(server))
    done = stt.transcribe(AUDIO, mime="audio/webm")
    assert (done.text, done.dropped, done.chars) == ("the quick test sentence", None, 23)
    sent = server.requests[0]
    assert set(sent["fields"]) == {"response_format", "temperature", "file", "filename"}
    assert sent["fields"]["response_format"] == "json" and sent["fields"]["temperature"] == "0"
    assert sent["fields"]["file"] == AUDIO and sent["fields"]["filename"] == "audio.webm"
    assert "authorization" not in sent["headers"]


def test_fields_from_settings_and_arguments(server) -> None:
    stt, _ = clients(
        section(server, stt_model="small", stt_key_env="K"),
        {"stt_language": "en", "stt_prompt": "tests"},
        environ={"K": "made-up-key"},
    )
    stt.transcribe(AUDIO)
    stt.transcribe(AUDIO, language="", prompt="other words")
    first, second = server.requests
    assert first["headers"]["authorization"] == "Bearer made-up-key"
    fields = first["fields"]
    assert (fields["model"], fields["language"], fields["prompt"]) == ("small", "en", "tests")
    assert "language" not in second["fields"] and second["fields"]["prompt"] == "other words"


def test_off() -> None:
    stt, _ = clients({})
    assert not stt.available() and not stt.status().configured
    assert _code(stt) == "off"


def test_refused_before_any_request(server) -> None:
    stt, _ = clients(section(server, max_seconds=10))
    assert _code(stt, webm_like(500)) == "too_short"
    assert _code(stt, bytes(2000)) == "not_audio"
    assert _code(stt, ms=12_001) == "too_long"
    assert _code(stt, prompt="a\nb") == "bad_request"
    assert _code(stt, prompt="a" * 501) == "bad_request"
    assert _code(stt, language="en\r\n") == "bad_request"
    assert server.requests == []
    stt.transcribe(AUDIO, ms=12_000)


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ({"status": 500, "body": {"error": "FFmpeg conversion failed"}}, "undecodable"),
        ({"status": 400, "body": {"error": {"message": "could not decode"}}}, "undecodable"),
        ({"status": 500, "body": {"error": "out of memory"}}, "bad_answer"),
        ({"status": 401}, "refused"),
        ({"status": 403}, "refused"),
        ({"status": 502}, "bad_answer"),
        ({"body": b"not json"}, "bad_answer"),
        ({"body": {"words": "x"}}, "bad_answer"),
        ({"body": b'["text"]'}, "bad_answer"),
        ({"body": {"text": 3}}, "bad_answer"),
        ({"redirect_to": "http://127.0.0.1:1/"}, "bad_answer"),
        ({"size": 300_000}, "bad_answer"),
    ],
)
def test_error_mapping(server, reply, code: str) -> None:
    stt, _ = clients(section(server))
    server.reply(STT_PATH, **reply)
    assert _code(stt) == code
    assert stt.status().down_s == 0


def test_timeouts_put_the_server_down(server) -> None:
    stt, _ = clients(section(server))
    object.__setattr__(stt.loaded.stt, "timeout_s", 0.3)
    server.reply(STT_PATH, delay_s=2)
    assert _code(stt) == "timeout"
    assert stt.available()
    assert _code(stt) == "timeout"
    assert not stt.available()


def test_unreachable_and_the_negative_cache(server) -> None:
    clock = FakeClock()
    stt, _ = clients({"stt_url": closed_port_url()}, clock=clock)
    assert _code(stt) == "unreachable"
    with pytest.raises(VoiceError) as found:
        stt.transcribe(AUDIO, priority="background")
    assert (found.value.code, found.value.retry_after) == ("down", 60)
    assert _code(stt, priority="preview") == "down"
    assert _code(stt) == "unreachable"  # a person waiting is tried anyway
    stt.loaded = clients(section(server))[0].loaded
    assert stt.transcribe(AUDIO).text
    assert stt.status().down_s == 0
    clock.advance(3)
    assert stt.transcribe(AUDIO, priority="background").text


def test_dropped_and_extra_phrases(server) -> None:
    stt, _ = clients(section(server, phantoms_extra=["the quick test sentence"]))
    done = stt.transcribe(AUDIO)
    assert (done.text, done.dropped, done.chars) == ("", "silence", 0)


def test_ms_is_the_server_time(server) -> None:
    stt, _ = clients(section(server), clock=SystemClock())
    server.reply(STT_PATH, delay_s=0.2)
    assert 180 <= stt.transcribe(AUDIO).ms < 3000


def test_status(server) -> None:
    stt, _ = clients(section(server, slots=1), {"live_preview": True})
    status = stt.status()
    assert (status.slots, status.busy, status.live_preview) == (1, 0, False)
    assert clients(section(server), {"live_preview": True})[0].status().live_preview
