from __future__ import annotations

import email.parser
import email.policy

import pytest

from orberad_voice import audio
from orberad_voice.errors import VoiceError
from orberad_voice.testing import (
    FakeStt,
    FakeTts,
    bursts_wav,
    noise_wav,
    silence_wav,
    tone_wav,
    webm_like,
)

HEADERS = {
    "webm": b"\x1aE\xdf\xa3",
    "ogg": b"OggS",
    "mp4": b"\x00\x00\x00\x20ftypisom",
    "wav": b"RIFF\x00\x00\x00\x00WAVE",
    "flac": b"fLaC",
}


@pytest.mark.parametrize("ext", sorted(HEADERS))
def test_sniff_containers(ext: str) -> None:
    assert audio.sniff(HEADERS[ext] + bytes(16)) == ext


def test_sniff_mp3_and_garbage() -> None:
    for head in (b"ID3\x04", b"\xff\xfb\x90", b"\xff\xe3\x18"):
        assert audio.sniff(head) == "mp3"
    for garbage in (b"", b"hello world", b"\xff\x10", b"RIFF\x00\x00\x00\x00AVI "):
        assert audio.sniff(garbage) is None


def test_generated_audio_passes() -> None:
    assert audio.check(tone_wav(0.2), 1_000_000) == "wav"
    assert audio.check(webm_like(), 1_000_000) == "webm"


@pytest.mark.parametrize(
    ("data", "code"),
    [(webm_like(999), "too_short"), (webm_like(2001), "too_large"), (bytes(1500), "not_audio")],
)
def test_check_refuses(data: bytes, code: str) -> None:
    with pytest.raises(VoiceError) as found:
        audio.check(data, 2000)
    assert found.value.code == code


def test_multipart_round_trip() -> None:
    data = webm_like() + bytes(range(256)) + b"\r\n--x\r\n"
    body, content_type = audio.multipart({"temperature": "0"}, data, "webm")
    head = f"Content-Type: {content_type}\r\n\r\n".encode()
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
    field, file = list(message.iter_parts())
    assert field.get_payload(decode=True) == b"0"
    assert file.get_filename() == "audio.webm"
    assert file.get_content_type() == "application/octet-stream"
    assert file.get_payload(decode=True) == data


def test_generators_make_wav_of_the_named_length() -> None:
    for data in (tone_wav(0.5), silence_wav(0.5), noise_wav(0.5)):
        assert audio.sniff(data) == "wav" and len(data) == 44 + 16000
    for kind in ("snap", "clap", "knock"):
        data = bursts_wav([0.1, 0.4], kind=kind, seconds=0.6, rate=48000)
        assert audio.sniff(data) == "wav" and len(data) == 44 + 57600
        assert data == bursts_wav([0.1, 0.4], kind=kind, seconds=0.6, rate=48000)


def test_fake_services() -> None:
    stt = FakeStt()
    assert stt.transcribe(b"abc", ms=5).text == "the quick test sentence"
    assert stt.calls == [
        {"bytes": 3, "mime": "", "ms": 5, "priority": "interactive", "language": None}
    ]
    assert FakeTts().speak("hi").mime == "audio/mpeg"
    for fake, call in ((FakeStt(error="busy"), "transcribe"), (FakeTts(error="down"), "speak")):
        with pytest.raises(VoiceError):
            getattr(fake, call)(b"abc")
