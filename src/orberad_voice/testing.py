"""Fakes and synthetic audio for tests, also for the tests of plugins that use voice.

Everything here is made by code: no recording of anyone is involved.
"""

from __future__ import annotations

import email.parser
import email.policy
import io
import json
import math
import random
import struct
import threading
import time
import urllib.parse
import wave
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal

from orberad_voice.errors import VoiceError
from orberad_voice.stt import SttStatus, Transcript
from orberad_voice.tts import Speech, TtsStatus

SENTENCE = "the quick test sentence"
STT_PATH = "/v1/audio/transcriptions"
TTS_PATH = "/v1/audio/speech"
# the shapes of the hosted providers; point `*_url` here to try a preset
DEEPGRAM_STT_PATH = "/v1/listen"
DEEPGRAM_TTS_PATH = "/v1/speak"
ELEVENLABS_STT_PATH = "/v1/speech-to-text"
ELEVENLABS_TTS_PATH = "/v1/text-to-speech"  # followed by /{voice}


def _wav(samples: Sequence[float], rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        pcm = [int(32767 * max(-1.0, min(1.0, s))) for s in samples]
        handle.writeframes(struct.pack(f"<{len(pcm)}h", *pcm))
    return out.getvalue()


def tone_wav(
    seconds: float = 1.0, freq: float = 440.0, rate: int = 16000, amplitude: float = 0.3
) -> bytes:
    step = 2 * math.pi * freq / rate
    return _wav([amplitude * math.sin(step * i) for i in range(int(seconds * rate))], rate)


def silence_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    return _wav([0.0] * int(seconds * rate), rate)


def noise_wav(
    seconds: float = 1.0, rate: int = 16000, amplitude: float = 0.05, seed: int = 1
) -> bytes:
    noise = random.Random(seed)  # noqa: S311 - repeatable test audio
    return _wav([noise.uniform(-amplitude, amplitude) for _ in range(int(seconds * rate))], rate)


def _snap(rate: int, noise: random.Random) -> list[float]:
    """4 ms rise, high-pass noise (differences of white noise), gone within 25 ms."""
    out, previous = [], 0.0
    for i in range(int(0.025 * rate)):
        t = i / rate
        envelope = t / 0.004 if t < 0.004 else math.exp(-(t - 0.004) / 0.005)
        white = noise.uniform(-1, 1)
        out.append(0.4 * envelope * (white - previous))
        previous = white
    return out


def _clap(rate: int, noise: random.Random) -> list[float]:
    """60 ms of noise in the 300-3000 Hz band, strongest low down: a body, then it fades."""
    low_a = 1 - math.exp(-2 * math.pi * 1350 / rate)
    high_a = 1 - math.exp(-2 * math.pi * 300 / rate)
    first = second = slow = 0.0
    out = []
    for i in range(int(0.06 * rate)):
        t = i / rate
        white = noise.uniform(-1, 1)
        first += low_a * (white - first)
        second += low_a * (first - second)
        slow += high_a * (second - slow)
        envelope = min(1.0, t / 0.002) * (1.0 if t < 0.042 else math.exp(-(t - 0.042) / 0.005))
        out.append(1.1 * envelope * (second - slow))
    return out


def _knock(rate: int, noise: random.Random) -> list[float]:
    """80 ms of a decaying 150 Hz thump."""
    out = []
    for i in range(int(0.08 * rate)):
        t = i / rate
        envelope = min(1.0, t / 0.006) * math.exp(-t / 0.022)
        out.append(0.45 * envelope * math.sin(2 * math.pi * 150 * t))
    return out


_BURSTS = {"snap": _snap, "clap": _clap, "knock": _knock}


def bursts_wav(
    times_s: Sequence[float],
    *,
    kind: Literal["snap", "clap", "knock"],
    seconds: float,
    rate: int = 48000,
    background: float = 0.002,
    seed: int = 1,
) -> bytes:
    """A quiet room with one snap, clap or knock starting at each of `times_s`."""
    noise = random.Random(seed)  # noqa: S311 - repeatable test audio
    samples = [noise.uniform(-background, background) for _ in range(int(seconds * rate))]
    for at in times_s:
        start = int(at * rate)
        for i, value in enumerate(_BURSTS[kind](rate, noise)):
            if 0 <= start + i < len(samples):
                samples[start + i] += value
    return _wav(samples, rate)


def webm_like(size: int = 2000) -> bytes:
    """Passes for a WebM recording by its first bytes; no decoder accepts it."""
    return b"\x1aE\xdf\xa3" + bytes(max(0, size - 4))


class FakeStt:
    """Stands in for the service `voice.stt`. `error` is a code of errors.CODES."""

    def __init__(
        self, text: str = SENTENCE, *, error: str | None = None, delay_s: float = 0.0
    ) -> None:
        self.text, self.error, self.delay_s = text, error, delay_s
        self.calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return self.error not in ("off", "down")

    def status(self) -> SttStatus:
        return SttStatus(self.error != "off", 0.0, 2, 0, 8_000_000, 120, False)

    def transcribe(
        self,
        audio: bytes,
        *,
        mime: str = "",
        ms: int = 0,
        language: str | None = None,
        prompt: str | None = None,
        priority: str = "interactive",
        wait_s: float = 0.0,
    ) -> Transcript:
        self.calls.append(
            {
                "bytes": len(audio),
                "mime": mime,
                "ms": ms,
                "priority": priority,
                "language": language,
            }
        )
        time.sleep(self.delay_s)
        if self.error:
            raise VoiceError(self.error)
        dropped = None if self.text else "empty"
        return Transcript(self.text, dropped, len(self.text), int(self.delay_s * 1000))


class FakeTts:
    """Stands in for the service `voice.tts`."""

    def __init__(self, *, error: str | None = None, delay_s: float = 0.0) -> None:
        self.error, self.delay_s = error, delay_s
        self.calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return self.error not in ("off", "down")

    def status(self) -> TtsStatus:
        return TtsStatus(self.error != "off", 0.0, (), "", 400)

    def speak(self, text: str, *, voice: str | None = None, format: str = "mp3") -> Speech:
        self.calls.append({"text": text, "voice": voice, "format": format})
        time.sleep(self.delay_s)
        if self.error:
            raise VoiceError(self.error)
        return Speech(b"ID3" + bytes(200), "audio/mpeg", len(text), int(self.delay_s * 1000))


def _multipart_fields(content_type: str, body: bytes) -> dict[str, Any]:
    """Text fields as str, the file as bytes (its name under "filename")."""
    head = f"Content-Type: {content_type}\r\n\r\n".encode()
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
    fields: dict[str, Any] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True)
        if part.get_filename():
            fields[name], fields["filename"] = data, part.get_filename()
        else:
            fields[name] = data.decode()
    return fields


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        headers = {name.lower(): value for name, value in self.headers.items()}
        kind = headers.get("content-type", "")
        fake = self.server.fake
        path, _, query = self.path.partition("?")
        fake.requests.append(
            {
                "path": path,
                "query": dict(urllib.parse.parse_qsl(query)),
                "body": body,
                "headers": headers,
                "fields": _multipart_fields(kind, body) if kind.startswith("multipart/") else {},
                "json": json.loads(body) if kind.startswith("application/json") else None,
            }
        )
        reply = fake._replies.get(path) or fake._default(path)
        if fake._closing.wait(reply["delay_s"]):
            return
        self.send_response(reply["status"])
        if reply["retry_after"] is not None:
            self.send_header("Retry-After", reply["retry_after"])
        if reply["redirect_to"]:
            self.send_header("Location", reply["redirect_to"])
        self.send_header("Content-Type", reply["content_type"])
        self.send_header("Content-Length", str(len(reply["body"])))
        self.end_headers()
        self.wfile.write(reply["body"])

    def log_message(self, format: str, *args: Any) -> None:
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    fake: FakeSpeechServer

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass  # a client that gave up is part of the tests


class FakeSpeechServer:
    """A real HTTP server on 127.0.0.1 that plays both speech servers and the providers."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self._replies: dict[str, dict[str, Any]] = {}
        self._closing = threading.Event()
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.fake = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self.url_stt, self.url_tts = self.url + STT_PATH, self.url + TTS_PATH
        self._thread = threading.Thread(
            target=self._server.serve_forever, args=(0.05,), daemon=True
        )
        self._thread.start()

    def reply(
        self,
        path: str,
        *,
        status: int = 200,
        body: bytes | dict[str, Any] | None = None,
        content_type: str = "",
        delay_s: float = 0.0,
        redirect_to: str | None = None,
        size: int | None = None,
        retry_after: str | None = None,
    ) -> None:
        """What `path` answers from now on; `size` cuts or pads the body to that many bytes."""
        usual = self._default(path)
        if redirect_to and status == 200:
            status = 302
        if body is None:
            body = usual["body"] if status == 200 else {"error": "fake failure"}
        if isinstance(body, dict):
            body, content_type = json.dumps(body).encode(), content_type or "application/json"
        if size is not None:
            body = body[:size] + bytes(max(0, size - len(body)))
        self._replies[path] = {
            "status": status,
            "body": body,
            "content_type": content_type or usual["content_type"],
            "delay_s": delay_s,
            "redirect_to": redirect_to,
            "retry_after": retry_after,
        }

    def _default(self, path: str) -> dict[str, Any]:
        speech = path.startswith(ELEVENLABS_TTS_PATH + "/")
        if speech or path in (TTS_PATH, DEEPGRAM_TTS_PATH):
            body, kind = b"ID3" + bytes(400), "audio/mpeg"
        elif path == DEEPGRAM_STT_PATH:
            heard = {"channels": [{"alternatives": [{"transcript": SENTENCE}]}]}
            body, kind = json.dumps({"results": heard}).encode(), "application/json"
        else:
            body, kind = json.dumps({"text": SENTENCE}).encode(), "application/json"
        return {
            "status": 200,
            "body": body,
            "content_type": kind,
            "delay_s": 0.0,
            "redirect_to": None,
            "retry_after": None,
        }

    def close(self) -> None:
        self._closing.set()
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> FakeSpeechServer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
