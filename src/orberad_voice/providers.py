"""Where speech can be processed: a server of your own, or one of a few hosted providers.

A preset is an address, a model, a voice and a key header. This module also builds each provider's
request and reads its answer; slots, health and limits are the clients' business. Nothing here
falls back from one service to another.
"""

from __future__ import annotations

import ipaddress
import json
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from orberad_voice import audio as audio_format

CUSTOM = "custom"  # an OpenAI-shaped server at an address the person gives
# read on phones and other computers too: "this computer" would name the wrong one there
HERE = "the computer that runs Orberad"
NEARBY = "your own network"
OPENAI_SPEECH_ENDS = (
    "OpenAI ends its speech models (tts-1, tts-1-hd, gpt-4o-mini-tts) on 6 January 2027; "
    "choose another provider or a server of your own"
)


@dataclass(frozen=True)
class Preset:
    name: str  # as people write it
    url: str
    model: str
    header: str = "Authorization"
    scheme: str = "Bearer "
    voice: str = ""


_DEEPGRAM = {"name": "Deepgram", "scheme": "Token "}
_ELEVENLABS = {"name": "ElevenLabs", "header": "xi-api-key", "scheme": ""}

PRESETS: dict[str, dict[str, Preset]] = {
    "stt": {
        "openai": Preset(
            "OpenAI", "https://api.openai.com/v1/audio/transcriptions", "gpt-transcribe"
        ),
        "groq": Preset(
            "Groq",
            "https://api.groq.com/openai/v1/audio/transcriptions",
            "whisper-large-v3-turbo",
        ),
        "deepgram": Preset(url="https://api.deepgram.com/v1/listen", model="nova-3", **_DEEPGRAM),
        "elevenlabs": Preset(
            url="https://api.elevenlabs.io/v1/speech-to-text", model="scribe_v3", **_ELEVENLABS
        ),
    },
    "tts": {
        "deepgram": Preset(
            url="https://api.deepgram.com/v1/speak", model="aura-2-thalia-en", **_DEEPGRAM
        ),
        "elevenlabs": Preset(
            url="https://api.elevenlabs.io/v1/text-to-speech",
            model="eleven_flash_v2_5",
            voice="JBFqnCBsd6RMkjVDRZzb",
            **_ELEVENLABS,
        ),
    },
}


def names(kind: str) -> tuple[str, ...]:
    """What `stt_provider` or `tts_provider` may say."""
    return (CUSTOM, *PRESETS[kind])


def destination(url: str) -> str:
    """Where a request to `url` goes, as far as the address itself tells: no name is looked up."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "localhost":
        return HERE
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        for presets in PRESETS.values():
            for preset in presets.values():
                if urllib.parse.urlsplit(preset.url).hostname == host:
                    return f"{preset.name} ({host})"
        return host
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return HERE
    return host if address.is_global else NEARBY


def key_header(kind: str, provider: str, key: str) -> dict[str, str]:
    preset = PRESETS[kind].get(provider)
    if preset is None:
        return {"Authorization": f"Bearer {key}"}
    return {preset.header: preset.scheme + key}


_AUDIO_TYPES = {
    "webm": "audio/webm",
    "ogg": "audio/ogg",
    "mp4": "audio/mp4",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "mp3": "audio/mpeg",
}


def stt_request(
    provider: str,
    url: str,
    model: str,
    audio: bytes,
    ext: str,
    *,
    language: str,
    prompt: str,
    query: tuple[tuple[str, str], ...] = (),
) -> tuple[str, bytes, str]:
    """(url, body, content type) of one transcription. `ext` is the sniffed container; `query`
    is added to the address (Endpoint.query)."""
    short = language.split("-", 1)[0]  # ISO-639-1, for those that want no region
    if provider == "deepgram":
        # its language tags carry regions; "multi" is its choice for "whatever is spoken"
        asked = {"model": model, "smart_format": "true", "language": language or "multi"}
        return _with(url, {**asked, **dict(query)}), audio, _AUDIO_TYPES[ext]
    if provider == "openai":
        fields = {"response_format": "json"}
        optional = {"model": model, "languages[]": short, "prompt": prompt}
    elif provider == "elevenlabs":
        fields = {"tag_audio_events": "false"}
        optional = {"model_id": model, "language_code": short}
    else:
        fields = {"response_format": "json", "temperature": "0"}
        spoken = language if provider == CUSTOM else short
        optional = {"model": model, "language": spoken, "prompt": prompt}
    fields |= {name: value for name, value in optional.items() if value}
    body, content_type = audio_format.multipart(fields, audio, ext)
    return _with(url, dict(query)), body, content_type


def _with(url: str, query: dict[str, str]) -> str:
    return f"{url}?{urllib.parse.urlencode(query)}" if query else url


def stt_text(provider: str, answer: Any) -> Any:
    """The transcript in a parsed answer; raises KeyError, IndexError or TypeError."""
    if provider == "deepgram":
        return answer["results"]["channels"][0]["alternatives"][0]["transcript"]
    return answer["text"]


_DEEPGRAM_FORMATS = {
    "mp3": {"encoding": "mp3"},
    "wav": {"encoding": "linear16", "container": "wav"},
    "opus": {"encoding": "opus", "container": "ogg"},
}
_ELEVENLABS_FORMATS = {"mp3": "mp3_44100_128", "wav": "wav_24000", "opus": "opus_48000_64"}


def tts_request(
    provider: str,
    url: str,
    model: str,
    *,
    voice: str,
    text: str,
    form: str,
    query: tuple[tuple[str, str], ...] = (),
) -> tuple[str, bytes]:
    """(url, JSON body) of one sentence. Raises ValueError for a voice the provider cannot have."""
    if provider == "deepgram":
        if voice and not voice.startswith("aura-"):  # its voices are its models
            raise ValueError("unknown voice")
        asked = {"model": voice or model, **_DEEPGRAM_FORMATS[form]}
        url = _with(url, {**asked, **dict(query)})
        request = {"text": text}
    elif provider == "elevenlabs":
        if voice in ("", ".", ".."):  # it is a part of the path
            raise ValueError("unknown voice")
        asked = {"output_format": _ELEVENLABS_FORMATS[form], **dict(query)}
        url = _with(f"{url}/{urllib.parse.quote(voice, safe='')}", asked)
        request = {"text": text, "model_id": model}
    else:
        request = {"input": text, "response_format": form}
        optional = {"model": model, "voice": voice}
        request |= {name: value for name, value in optional.items() if value}
    return url, json.dumps(request, ensure_ascii=False).encode()


# ElevenLabs says daily_generation_limit_reached when the day's allowance is used up
_SPENT = re.compile(r"credit|quota|spend|usage[_ ]limit|generation[_ ]limit")
_ABOUT_VOICE = ("voice_not_found", "invalid_voice_id", "voice_access_denied")  # ElevenLabs
_ABOUT_MODEL = re.compile(
    r"no such model|access to (the )?(requested )?model"
    r"|\bmodel\b[^.]{0,80}\b(does not exist|not found|decommissioned|not supported)"
)
_UNDECODABLE = ("conversion", "decode", "corrupt or unsupported data")


def _error_words(body: bytes) -> tuple[str, str, str]:
    """(codes and types, parameter, message) of an error answer, lower case. Providers put them
    under "error", under "detail" or at the top."""
    try:
        found = json.loads(body)
    except (ValueError, RecursionError):
        return "", "", ""
    if not isinstance(found, Mapping):
        return "", "", ""
    inner = found.get("error", found.get("detail", found))
    if isinstance(inner, str):
        return "", "", inner.lower()
    if not isinstance(inner, Mapping):
        return "", "", ""

    def words(*keys: str) -> str:
        return " ".join(str(inner[k]) for k in keys if isinstance(inner.get(k), str)).lower()

    return (
        words("code", "type", "err_code", "category"),
        words("param"),
        words("message", "err_msg", "details"),
    )


def refusal(status: int, body: bytes) -> str:
    """The code of errors.CODES for an answer that is not the wanted one. The server's words
    only choose the code: they go no further."""
    codes, param, message = _error_words(body)
    if status == 402:
        return "quota"
    if status == 429:
        return "quota" if _SPENT.search(codes) else "busy"
    if status in (400, 500) and any(word in message for word in _UNDECODABLE):
        return "undecodable"
    if status == 404:
        return "model"
    if status in (400, 403) and (
        "model" in codes
        or any(word in codes for word in _ABOUT_VOICE)
        or param in ("model", "model_id", "voice", "voice_id")
        or _ABOUT_MODEL.search(message)
    ):
        return "model"
    return "refused" if status in (401, 403) else "bad_answer"
