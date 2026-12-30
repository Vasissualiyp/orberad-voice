"""The settings of the plugin, checked: where the speech servers are and what goes to them.

Addresses and keys come from the config file only. Problem texts name a setting and what is wrong
with it, never its value.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
import stat
import unicodedata
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from orberad_voice import providers

MAX_KEY_BYTES = 4096
LANGUAGE = re.compile(r"[a-z]{0,3}(-[A-Za-z]{2,4})?")
VOICE_NAME = re.compile(r"[A-Za-z0-9_.+-]{1,40}")


@dataclass(frozen=True)
class Endpoint:
    url: str
    model: str
    key: str | None
    timeout_s: float
    provider: str = providers.CUSTOM
    query: tuple[
        tuple[str, str], ...
    ] = ()  # added to every request: the provider's privacy switches

    def __repr__(self) -> str:  # neither the address nor the key belongs in a log
        return f"Endpoint(timeout_s={self.timeout_s})"


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 8_000_000
    max_seconds: int = 120
    slots: int = 2


@dataclass(frozen=True)
class VoiceConfig:
    stt: Endpoint | None
    tts: Endpoint | None
    limits: Limits
    language: str
    prompt: str
    voice: str
    voices: tuple[str, ...]
    live_preview: bool
    phantoms_extra: tuple[str, ...]
    player: tuple[str, ...]
    problems: tuple[str, ...]
    stt_provider: str = providers.CUSTOM  # "" for a name that is not a provider
    tts_provider: str = providers.CUSTOM


def one_line(value: str) -> bool:
    """No control characters, line breaks or lone surrogates."""
    return all(unicodedata.category(c) not in ("Cc", "Cs", "Zl", "Zp") for c in value)


def valid_url(url: str) -> bool:
    if not isinstance(url, str) or not url or not url.isascii() or not url.isprintable():
        return False
    if any(c in url for c in " ?#\\"):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname or port == 0:
        return False
    return "@" not in parts.netloc


def is_loopback(url: str) -> bool:
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_key(
    env_name: str, file: str, *, environ: Mapping[str, str] | None = None
) -> tuple[str | None, str | None]:
    """(key, problem). The environment variable wins over the file; neither named: (None, None)."""
    environ = os.environ if environ is None else environ
    value = environ.get(env_name, "").strip() if env_name else ""
    if not value:
        if file:
            value, problem = _read_key_file(file)
            if problem:
                return None, problem
        elif env_name:
            return None, "the environment variable for the key is not set"
        else:
            return None, None
    if not value or len(value) > MAX_KEY_BYTES:
        return None, "the key is empty or too long"
    if not value.isascii() or not value.isprintable() or " " in value:
        return None, "the key has characters a header cannot carry"
    return value, None


def _read_key_file(file: str) -> tuple[str, str | None]:
    if not os.path.isabs(file):
        return "", "the key file path must be absolute"
    try:
        # O_NONBLOCK: a pipe under that name must not hang the start.
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        return "", "the key file cannot be opened (missing, or a symlink)"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return "", "the key file is not a regular file"
        if info.st_uid != os.geteuid():
            return "", "the key file belongs to another user"
        if info.st_mode & 0o077:
            return "", "the key file must not be open to group or others (use mode 0600)"
        if info.st_size > MAX_KEY_BYTES:
            return "", "the key file is larger than 4 KB"
        data = os.read(fd, MAX_KEY_BYTES)
    except OSError:
        return "", "the key file cannot be read"
    finally:
        os.close(fd)
    return data.decode("utf-8", "replace").strip(), None


def limits(section: Mapping[str, Any]) -> Limits:
    default = Limits()

    def number(name: str, low: int, high: int) -> int:
        value = section.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            return getattr(default, name)
        return max(low, min(high, value))

    return Limits(
        max_bytes=number("max_bytes", 100_000, 25_000_000),
        max_seconds=number("max_seconds", 10, 600),
        slots=number("slots", 1, 8),
    )


class _Reader:
    """Typed reads of one mapping that note what they refuse."""

    def __init__(self, data: Mapping[str, Any], problems: list[str]) -> None:
        self.data, self.problems = data, problems

    def text(
        self, name: str, max_length: int = 2048, pattern: re.Pattern[str] | None = None
    ) -> str:
        value = self.data.get(name, "")
        if (
            not isinstance(value, str)
            or len(value) > max_length
            or not one_line(value)
            or (value and pattern is not None and not pattern.fullmatch(value))
        ):
            self.problems.append(f"{name} is not a valid value")
            return ""
        return value

    def seconds(self, name: str, default: float, low: float, high: float) -> float:
        value = self.data.get(name, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
            self.problems.append(f"{name} is not a number")
            return default
        return float(max(low, min(high, value)))

    def texts(
        self, name: str, *, count: int, length: int, pattern: re.Pattern[str] | None = None
    ) -> tuple[str, ...]:
        value = self.data.get(name, [])
        if not isinstance(value, list):
            self.problems.append(f"{name} is not a list")
            return ()
        kept = tuple(
            item
            for item in value
            if isinstance(item, str)
            and 0 < len(item) <= length
            and one_line(item)
            and (pattern is None or pattern.fullmatch(item))
        )
        if len(kept) != len(value) or len(kept) > count:
            self.problems.append(f"{name} has entries that are left out")
        return kept[:count]


def _provider(kind: str, reader: _Reader) -> str:
    """The chosen provider of "stt" or "tts"; "" when the setting names none that can be used."""
    value = reader.data.get(f"{kind}_provider", "")
    if value == "":
        return providers.CUSTOM
    if kind == "tts" and value == "openai":
        reader.problems.append(providers.OPENAI_SPEECH_ENDS)
    elif value in providers.names(kind):
        return value
    else:
        known = ", ".join(providers.names(kind))
        reader.problems.append(f"{kind}_provider must be one of: {known}")
    return ""


def _endpoint(
    kind: str,
    provider: str,
    reader: _Reader,
    timeout_s: float,
    environ: Mapping[str, str] | None,
) -> Endpoint | None:
    """The server of "stt" or "tts", or None when it is off or must not be used."""
    if not provider:
        return None
    preset = providers.PRESETS[kind].get(provider)
    url = reader.data.get(f"{kind}_url", "")
    if url == "":
        if preset is None:
            return None
        url = preset.url
    if not valid_url(url):
        reader.problems.append(f"{kind}_url is not a valid URL")
        return None
    env_name = reader.text(f"{kind}_key_env", 200)
    file = reader.text(f"{kind}_key_file")
    named = any(reader.data.get(f"{kind}_key_{what}") for what in ("env", "file"))
    key, problem = read_key(env_name, file, environ=environ)
    if named and key is None:
        reader.problems.append(f"{kind} key: {problem or 'the setting is not valid'}")
        return None
    if preset is not None and key is None:
        reader.problems.append(
            f"{kind}_provider {provider} needs a key: set {kind}_key_file or {kind}_key_env"
        )
        return None
    if key is not None and url.lower().startswith("http:") and not is_loopback(url):
        reader.problems.append(f"{kind}: a key is never sent over plain http")
        return None
    model = reader.text(f"{kind}_model", 200) or (preset.model if preset else "")
    return Endpoint(url, model, key, timeout_s, provider, _privacy(provider, reader))


def _switch(reader: _Reader, name: str) -> bool:
    value = reader.data.get(name, False)
    if not isinstance(value, bool):
        reader.problems.append(f"{name} is not true or false")
        return False
    return value


def _privacy(provider: str, reader: _Reader) -> tuple[tuple[str, str], ...]:
    """The query that keeps a request out of the provider's own use; the private way is the
    default. Deepgram trains on what is not opted out; ElevenLabs' zero retention is for
    enterprise accounts only, so it is sent only when asked for."""
    if provider == "deepgram" and not _switch(reader, "deepgram_model_improvement"):
        return (("mip_opt_out", "true"),)
    if provider == "elevenlabs" and _switch(reader, "elevenlabs_zero_retention"):
        return (("enable_logging", "false"),)
    return ()


def load(
    file_section: Mapping[str, Any],
    ui: Mapping[str, Any],
    *,
    environ: Mapping[str, str] | None = None,
) -> VoiceConfig:
    """`file_section` is [plugins.voice] of the config files, `ui` the settings the page edits."""
    problems: list[str] = []
    files, page = _Reader(file_section, problems), _Reader(ui, problems)
    chosen = {kind: _provider(kind, files) for kind in ("stt", "tts")}
    stt_s = page.seconds("stt_timeout_s", 60.0, 5.0, 300.0)
    tts_s = page.seconds("tts_timeout_s", 5.0, 2.0, 30.0)
    stt = _endpoint("stt", chosen["stt"], files, stt_s, environ)
    tts = _endpoint("tts", chosen["tts"], files, tts_s, environ)
    voice = page.text("tts_voice", 40, VOICE_NAME)
    if tts is not None and tts.provider in providers.PRESETS["tts"]:
        voice = voice or providers.PRESETS["tts"][tts.provider].voice
    live = ui.get("live_preview", False)
    if not isinstance(live, bool):
        problems.append("live_preview is not true or false")
    return VoiceConfig(
        stt=stt,
        tts=tts,
        limits=limits(file_section),
        language=page.text("stt_language", 16, LANGUAGE),
        prompt=page.text("stt_prompt", 500),
        voice=voice,
        voices=files.texts("tts_voices", count=200, length=40, pattern=VOICE_NAME),
        live_preview=live is True,
        phantoms_extra=files.texts("phantoms_extra", count=50, length=80),
        player=files.texts("player", count=32, length=1024),
        problems=tuple(dict.fromkeys(problems)),  # a switch read for both directions
        stt_provider=chosen["stt"],
        tts_provider=chosen["tts"],
    )
