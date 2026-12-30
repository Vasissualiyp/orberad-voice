"""The service `voice.tts`: text to speech through a server of your own or a provider.

The text is redacted before it leaves and is never logged or stored.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from typing import Any

from orberad.kernel import redact
from orberad.kernel.clock import SystemClock

from orberad_voice import http as transport
from orberad_voice import providers
from orberad_voice.config import VoiceConfig
from orberad_voice.errors import VoiceError
from orberad_voice.slots import Busy, PrioritySlots
from orberad_voice.stt import Publish, failure, health_of, send, upstream_error

MAX_CHARS = 400
MAX_ANSWER = 2_000_000
MIN_AUDIO = 100
SLOTS = 2
FORMATS = ("mp3", "wav", "opus")
MIMES = ("audio/mpeg", "audio/wav", "audio/ogg", "audio/opus", "audio/aac", "audio/flac")


@dataclass(frozen=True)
class Speech:
    audio: bytes
    mime: str  # one of MIMES
    chars: int
    ms: int


@dataclass(frozen=True)
class TtsStatus:
    configured: bool
    down_s: float
    voices: tuple[str, ...]  # allowed voice names; () = only the default
    default_voice: str
    max_chars: int
    provider: str = ""  # as SttStatus.provider
    destination: str = ""  # where the text goes, in words; "" when nothing is sent


def clean_text(text: str) -> str:
    """Control characters to spaces, whitespace collapsed, secrets redacted."""
    spaced = "".join(" " if unicodedata.category(c) in ("Cc", "Cs") else c for c in text)
    return redact.text(" ".join(spaced.split()))


class TtsClient:
    """Thread-safe. Unconfigured (off) until `configure`."""

    def __init__(
        self, clock: Any = None, publish: Publish | None = None, *, slot_wait_s: float | None = None
    ) -> None:
        """A call waits `slot_wait_s` for one of the two slots (default: the server timeout),
        because a speaker fetches a few sentences ahead."""
        self._clock = clock or SystemClock()
        self._health = health_of("tts", self._clock, publish)
        self._slots = PrioritySlots(SLOTS, self._clock)
        self._slot_wait = slot_wait_s
        self.loaded: VoiceConfig | None = None

    def configure(self, config: VoiceConfig) -> None:
        self.loaded = config

    def available(self) -> bool:
        return self.status().configured and self._health.down_s() == 0

    def status(self) -> TtsStatus:
        config = self.loaded
        on = config is not None and config.tts is not None
        return TtsStatus(
            configured=on,
            down_s=self._health.down_s(),
            voices=config.voices if config else (),
            default_voice=config.voice if config else "",
            max_chars=MAX_CHARS,
            provider=config.tts_provider if config else providers.CUSTOM,
            destination=providers.destination(config.tts.url) if on else "",
        )

    def speak(self, text: str, *, voice: str | None = None, format: str = "mp3") -> Speech:
        config = self.loaded
        if config is None or config.tts is None:
            raise VoiceError("off", "speech output is off")
        endpoint = config.tts
        text = clean_text(text)
        if not text:
            raise VoiceError("bad_request", "nothing to say")
        if len(text) > MAX_CHARS:
            raise VoiceError("bad_request", "sentence too long")
        if voice is None:
            voice = config.voice
        elif voice != config.voice and voice not in config.voices:
            raise VoiceError("bad_request", "unknown voice")
        if format not in FORMATS:
            raise VoiceError("bad_request", "unknown format")
        try:
            url, body = providers.tts_request(
                endpoint.provider,
                endpoint.url,
                endpoint.model,
                voice=voice,
                text=text,
                form=format,
                query=endpoint.query,
            )
        except ValueError:
            raise VoiceError("bad_request", "unknown voice") from None
        self._refuse_when_down()
        wait = endpoint.timeout_s if self._slot_wait is None else self._slot_wait
        try:
            with self._slots.take("interactive", wait):
                self._refuse_when_down()  # it may have failed while this call waited
                answer, waited = send(
                    endpoint,
                    self._health,
                    url,
                    body,
                    "application/json",
                    kind="tts",
                    max_answer=MAX_ANSWER,
                    clock=self._clock,
                )
        except Busy:
            raise VoiceError("busy", retry_after=1) from None
        mime = _mime_of(answer)
        self._health.ok()
        return Speech(answer.body, mime, len(text), waited)

    def _refuse_when_down(self) -> None:
        down = self._health.down_s()
        if down:
            raise VoiceError("down", retry_after=math.ceil(down))


def _mime_of(answer: transport.Answer) -> str:
    if answer.status != 200:
        raise upstream_error(answer)
    mime = answer.content_type.split(";", 1)[0].strip().lower()
    mime = "audio/mpeg" if mime == "audio/mp3" else mime
    if mime not in MIMES or len(answer.body) < MIN_AUDIO:
        raise failure("bad_answer", answer.status)
    return mime
