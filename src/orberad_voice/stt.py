"""The service `voice.stt`: speech to text through a server of your own or a provider.

Audio is held in memory for one call. Nothing of it, and nothing of what was said, is logged.
"""

from __future__ import annotations

import http.client
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from orberad.kernel import log
from orberad.kernel.clock import SystemClock

from orberad_voice import audio as audio_format
from orberad_voice import http as transport
from orberad_voice import phantoms, providers
from orberad_voice.config import LANGUAGE, Endpoint, Limits, VoiceConfig, one_line
from orberad_voice.errors import VoiceError
from orberad_voice.health import Health
from orberad_voice.slots import Busy, PrioritySlots

Priority = Literal["interactive", "preview", "background"]
PRIORITIES = ("interactive", "preview", "background")
MAX_ANSWER = 256_000
MAX_PROMPT = 500
_log = log.get("voice")

#: publish(kind, down_s): the health of "stt" or "tts" changed.
Publish = Callable[[str, float], None]


@dataclass(frozen=True)
class Transcript:
    text: str  # cleaned; "" when dropped
    dropped: str | None  # None | "empty" | "silence"
    chars: int
    ms: int  # time spent waiting for the server, not for a slot


@dataclass(frozen=True)
class SttStatus:
    configured: bool
    down_s: float  # until a background or preview request is tried again; 0 = up
    slots: int
    busy: int
    max_bytes: int
    max_seconds: int
    live_preview: bool
    provider: str = ""  # "custom" or a name of providers.PRESETS; "" for a name that is neither
    destination: str = ""  # where the audio goes, in words; "" when nothing is sent


def health_of(kind: str, clock: Any, publish: Publish | None) -> Health:
    def changed(up: bool) -> None:
        if publish is not None:
            publish(kind, health.down_s())

    health = Health(clock, on_change=changed)
    return health


def send(
    endpoint: Endpoint,
    health: Health,
    url: str,
    body: bytes,
    content_type: str,
    *,
    kind: str,
    max_answer: int,
    clock: Any,
) -> tuple[transport.Answer, int]:
    """(answer, milliseconds); transport failures become VoiceError and count against health."""
    headers = {"Content-Type": content_type}
    if endpoint.key:
        headers |= providers.key_header(kind, endpoint.provider, endpoint.key)
    started = clock.monotonic()
    try:
        answer = transport.post(
            url, body, headers, timeout_s=endpoint.timeout_s, max_answer=max_answer
        )
    except TimeoutError:
        health.timed_out()
        raise failure("timeout") from None
    except OSError:
        health.unreachable()
        raise failure("unreachable") from None
    except (transport.AnswerTooLarge, http.client.HTTPException, ValueError):
        raise failure("bad_answer") from None
    return answer, int((clock.monotonic() - started) * 1000)


def failure(code: str, status: int = 0) -> VoiceError:
    _log.warning("voice: request failed: %s (status %d)", code, status)
    return VoiceError(code)


def upstream_error(answer: transport.Answer) -> VoiceError:
    """The error for an answer that is not the wanted one."""
    code = providers.refusal(answer.status, answer.body)
    error = failure(code, answer.status)
    if code == "busy":
        error.retry_after = answer.retry_after
    return error


class SttClient:
    """Thread-safe. Unconfigured (off) until `configure`."""

    def __init__(self, clock: Any = None, publish: Publish | None = None) -> None:
        self._clock = clock or SystemClock()
        self._health = health_of("stt", self._clock, publish)
        self._slots = PrioritySlots(2, self._clock)
        self.loaded: VoiceConfig | None = None  # for the plugin's own command line

    def configure(self, config: VoiceConfig) -> None:
        self._slots = PrioritySlots(config.limits.slots, self._clock)
        self.loaded = config

    def available(self) -> bool:
        return self.status().configured and self._health.down_s() == 0

    def status(self) -> SttStatus:
        config = self.loaded
        configured = config is not None and config.stt is not None
        limits = config.limits if config else Limits()
        return SttStatus(
            configured=configured,
            down_s=self._health.down_s(),
            slots=limits.slots,
            busy=self._slots.in_use,
            max_bytes=limits.max_bytes,
            max_seconds=limits.max_seconds,
            live_preview=configured and config.live_preview and limits.slots >= 2,
            provider=config.stt_provider if config else providers.CUSTOM,
            destination=providers.destination(config.stt.url) if configured else "",
        )

    def transcribe(
        self,
        audio: bytes,
        *,
        mime: str = "",
        ms: int = 0,
        language: str | None = None,
        prompt: str | None = None,
        priority: Priority = "interactive",
        wait_s: float = 0.0,
    ) -> Transcript:
        """`mime` is informative only: the container is told from the bytes."""
        config = self.loaded
        if config is None or config.stt is None:
            raise VoiceError("off")
        ext = audio_format.check(audio, config.limits.max_bytes)
        if ms > config.limits.max_seconds * 1000 + 2000:
            raise VoiceError("too_long")
        language, prompt = _words(config, language, prompt)
        if priority not in PRIORITIES:
            raise VoiceError("bad_request", "unknown priority")
        down = self._health.down_s()
        if down and priority != "interactive":
            raise VoiceError("down", retry_after=math.ceil(down))
        try:
            with self._slots.take(priority, wait_s):
                url, body, content_type = providers.stt_request(
                    config.stt.provider,
                    config.stt.url,
                    config.stt.model,
                    audio,
                    ext,
                    language=language,
                    prompt=prompt,
                    query=config.stt.query,
                )
                answer, waited = send(
                    config.stt,
                    self._health,
                    url,
                    body,
                    content_type,
                    kind="stt",
                    max_answer=MAX_ANSWER,
                    clock=self._clock,
                )
        except Busy:
            raise VoiceError("busy", retry_after=1) from None
        found = _text_of(config.stt.provider, answer)
        text, dropped = phantoms.clean(found, config.phantoms_extra)
        self._health.ok()
        return Transcript(text, dropped, len(text), waited)


def _words(config: VoiceConfig, language: str | None, prompt: str | None) -> tuple[str, str]:
    """(language, prompt) of one request, the settings standing in for what was not given."""
    language = config.language if language is None else language
    prompt = config.prompt if prompt is None else prompt
    if len(prompt) > MAX_PROMPT or not one_line(prompt):
        raise VoiceError("bad_request", "the prompt must be one line of at most 500 characters")
    if not LANGUAGE.fullmatch(language):
        raise VoiceError("bad_request", "not a language code")
    return language, prompt


def _text_of(provider: str, answer: transport.Answer) -> str:
    if answer.status != 200:
        raise upstream_error(answer)
    try:
        text = providers.stt_text(provider, json.loads(answer.body))
        text.encode()  # a lone surrogate could not be sent on
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise failure("bad_answer", answer.status) from None
    return text
