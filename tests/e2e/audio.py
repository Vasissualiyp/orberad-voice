"""What the fake microphone of the browser hears: made-up sounds, built from the public helpers.

Chromium plays the file once from the start of every capture, then silence (`%noloop`).
"""

from __future__ import annotations

import io
import wave
from collections.abc import Sequence
from pathlib import Path

from orberad_voice.testing import bursts_wav, silence_wav, tone_wav

RATE = 48000


def join(*parts: bytes) -> bytes:
    """WAV files of one format, one after the other."""
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        for index, part in enumerate(parts):
            with wave.open(io.BytesIO(part)) as source:
                if not index:
                    target.setparams(source.getparams())
                target.writeframes(source.readframes(source.getnframes()))
    return out.getvalue()


def quiet(seconds: float) -> bytes:
    return silence_wav(seconds, rate=RATE)


def tone(seconds: float) -> bytes:
    return tone_wav(seconds, rate=RATE)


def bursts(kind: str, times_s: Sequence[float], seconds: float) -> bytes:
    return bursts_wav(times_s, kind=kind, seconds=seconds, rate=RATE)


def speech(seconds: float = 8.0) -> bytes:
    """Half a second of quiet, then something loud enough to count as speech."""
    return join(quiet(0.5), tone(seconds))


def silence(seconds: float = 8.0) -> bytes:
    return quiet(seconds)


def speech_then_snaps() -> bytes:
    """A second of speech, a pause, then two snaps a third of a second apart."""
    return join(quiet(0.5), tone(1.0), bursts("snap", [1.0, 1.35], 5.0))


def two_claps() -> bytes:
    """Two claps for a listening page; a capture that starts later hears them as its own start."""
    return join(bursts("clap", [1.5, 1.85], 4.0), quiet(8.0))


def write(folder: Path, name: str, data: bytes) -> Path:
    path = folder / f"{name}.wav"
    path.write_bytes(data)
    return path
