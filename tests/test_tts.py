from __future__ import annotations

import pytest
from orberad.kernel.clock import FakeClock

from fakeservers import clients, closed_port_url, section
from orberad_voice.errors import VoiceError
from orberad_voice.testing import TTS_PATH, FakeSpeechServer

SENTENCE = "the quick test sentence"


@pytest.fixture
def server():
    with FakeSpeechServer() as found:
        yield found


def _code(tts, text: str = SENTENCE, **kwargs) -> str:
    with pytest.raises(VoiceError) as found:
        tts.speak(text, **kwargs)
    return found.value.code


def test_speech_and_the_request(server) -> None:
    _, tts = clients(section(server))
    speech = tts.speak(SENTENCE)
    assert speech.mime == "audio/mpeg" and speech.audio.startswith(b"ID3")
    assert speech.chars == len(SENTENCE)
    assert server.requests[0]["json"] == {"input": SENTENCE, "response_format": "mp3"}


def test_model_voice_and_key(server) -> None:
    _, tts = clients(
        section(server, tts_model="m1", tts_voices=["v2"], tts_key_env="K"),
        {"tts_voice": "v1"},
        environ={"K": "made-up-key"},
    )
    tts.speak(SENTENCE)
    tts.speak(SENTENCE, voice="v2", format="wav")
    first, second = server.requests
    assert first["json"]["model"] == "m1" and first["json"]["voice"] == "v1"
    assert second["json"]["voice"] == "v2" and second["json"]["response_format"] == "wav"
    assert first["headers"]["authorization"] == "Bearer made-up-key"
    assert _code(tts, voice="v3") == "bad_request"
    assert _code(tts, format="exe") == "bad_request"
    assert tts.status().voices == ("v2",) and tts.status().default_voice == "v1"
    assert len(server.requests) == 2


def test_text_is_cleaned_and_redacted(server) -> None:
    _, tts = clients(section(server))
    token = "sk-" + "a1B2" * 8
    tts.speak(f"run\tthe\x07 tests\nwith {token} \ud800")
    sent = server.requests[0]["json"]["input"]
    assert token not in sent and sent.startswith("run the tests with ‹redacted:")


def test_empty_and_too_long(server) -> None:
    _, tts = clients(section(server))
    assert _code(tts, " \n\t ") == "bad_request"
    assert _code(tts, "a" * 401) == "bad_request"
    assert server.requests == []
    assert tts.speak("a" * 400).chars == 400


@pytest.mark.parametrize(
    "reply",
    [
        {"content_type": "text/html"},
        {"body": b"ID3 short"},
        {"size": 2_100_000},
        {"status": 500},
    ],
)
def test_bad_answers(server, reply) -> None:
    _, tts = clients(section(server))
    server.reply(TTS_PATH, **reply)
    assert _code(tts) == "bad_answer"


def test_mp3_type_is_normalised(server) -> None:
    _, tts = clients(section(server))
    server.reply(TTS_PATH, content_type="Audio/MP3; rate=1")
    assert tts.speak(SENTENCE).mime == "audio/mpeg"


def test_down_refuses_without_a_request(server) -> None:
    clock = FakeClock()
    _, tts = clients({"tts_url": closed_port_url(TTS_PATH)}, clock=clock)
    assert _code(tts) == "unreachable"
    tts.loaded = clients(section(server))[1].loaded
    with pytest.raises(VoiceError) as found:
        tts.speak(SENTENCE)
    assert (found.value.code, found.value.retry_after) == ("down", 60)
    assert server.requests == [] and not tts.available()
    clock.advance(61)
    assert tts.speak(SENTENCE).audio
    assert tts.available()


def test_off_and_busy(server) -> None:
    assert _code(clients({})[1]) == "off"
    loaded = clients(section(server))[1].loaded
    from orberad_voice.tts import TtsClient

    tts = TtsClient(slot_wait_s=0)
    tts.configure(loaded)
    with tts._slots.take("interactive"), tts._slots.take("interactive"):
        assert _code(tts) == "busy"
    assert server.requests == []
