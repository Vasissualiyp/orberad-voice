"""The four routes under /api/x/voice/. Core's pipeline has checked the device, CSRF, the body
size and the rate before a handler runs."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from orberad.kernel.contrib import Policy, Route
from orberad.web.http import Request, Response

from orberad_voice.config import Limits
from orberad_voice.errors import VoiceError
from orberad_voice.stt import Priority, SttClient
from orberad_voice.tts import TtsClient

MAX_MIME = 80
MAX_MS = 10_000_000
SPEAK_BODY = 8192
_MS = re.compile(r"[0-9]{1,8}")


def _answer_errors(handler: Callable[[Request], Any]) -> Callable[[Request], Any]:
    def run(req: Request) -> Any:
        try:
            return handler(req)
        except VoiceError as error:
            response = Response.error(error.status, error.message, error.code)
            if error.retry_after:
                response.headers["retry-after"] = str(error.retry_after)
            return response

    return run


def _upload_arguments(req: Request) -> tuple[str, int]:
    """(mime, ms) of an audio upload, after the checks that need no service."""
    kind = req.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if kind != "application/octet-stream" and not kind.startswith("audio/"):
        raise VoiceError("not_audio", "content type must be audio or octet-stream")
    mime = req.arg("mime", "") or ""
    if len(mime) > MAX_MIME or not mime.isascii() or not mime.isprintable():
        raise VoiceError("bad_request", "bad mime")
    ms = req.arg("ms", "0") or "0"
    if not _MS.fullmatch(ms) or int(ms) > MAX_MS:
        raise VoiceError("bad_request", "bad ms")
    return mime, int(ms)


def _transcribe(stt: SttClient, priority: Priority) -> Callable[[Request], Any]:
    def handler(req: Request) -> Any:
        if not stt.status().configured:
            raise VoiceError("off")
        mime, ms = _upload_arguments(req)
        done = stt.transcribe(req.body, mime=mime, ms=ms, priority=priority)
        return {"text": done.text, "chars": done.chars, "ms": done.ms, "dropped": done.dropped}

    return _answer_errors(handler)


def _speak(tts: TtsClient) -> Callable[[Request], Any]:
    def handler(req: Request) -> Any:
        if not tts.status().configured:
            raise VoiceError("off", "speech output is off")
        body = req.json
        if not isinstance(body, dict) or set(body) - {"text", "voice", "format"}:
            raise VoiceError("bad_request", "send text, and optionally voice and format")
        text, voice = body.get("text"), body.get("voice")
        form = body.get("format", "mp3")
        if not isinstance(text, str) or not isinstance(form, str):
            raise VoiceError("bad_request", "text and format must be strings")
        if voice is not None and not isinstance(voice, str):
            raise VoiceError("bad_request", "voice must be a string")
        speech = tts.speak(text, voice=voice, format=form)
        return Response(
            status=200,
            body=speech.audio,
            content_type=speech.mime,
            headers={"cache-control": "no-store"},
        )

    return _answer_errors(handler)


def _state(stt: SttClient, tts: TtsClient) -> Callable[[Request], Any]:
    def handler(req: Request) -> Any:
        heard, said = stt.status(), tts.status()
        return {
            "v": 1,
            "stt": heard.configured,
            "tts": said.configured,
            "live": heard.live_preview,
            "max_s": heard.max_seconds,
            "max_bytes": heard.max_bytes,
            "voices": list(said.voices),
            "default_voice": said.default_voice,
            "stt_provider": heard.provider,
            "stt_destination": heard.destination,
            "tts_provider": said.provider,
            "tts_destination": said.destination,
            "stt_down_s": heard.down_s,
            "tts_down_s": said.down_s,
        }

    return handler


def build(stt: SttClient, tts: TtsClient, limits: Limits) -> list[Route]:
    def upload(rate: str, audit: str | None) -> Policy:
        return Policy(
            role="owner",
            rate=rate,
            own_rate=True,
            audit=audit,
            body="bytes",
            max_body=limits.max_bytes,
        )

    base = "/api/x/voice"
    return [
        Route("GET", f"{base}/state", _state(stt, tts), Policy(role="owner"), "what is configured"),
        Route(
            "POST",
            f"{base}/transcribe",
            _transcribe(stt, "interactive"),
            upload("voice", "voice.transcribe"),
            "speech to text",
        ),
        Route(
            "POST",
            f"{base}/preview",
            _transcribe(stt, "preview"),
            upload("voice-preview", None),
            "text of a recording that still runs",
        ),
        Route(
            "POST",
            f"{base}/speak",
            _speak(tts),
            Policy(role="owner", rate="voice-speak", own_rate=True, max_body=SPEAK_BODY),
            "text to speech",
        ),
    ]
