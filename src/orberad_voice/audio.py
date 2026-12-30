"""What a recording is, told from its first bytes, and the multipart body that carries it."""

from __future__ import annotations

import secrets
from collections.abc import Mapping

from orberad_voice.errors import VoiceError

MIN_BYTES = 1000


def sniff(data: bytes) -> str | None:
    """The container by its magic number, whatever the client called it."""
    if data[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if data[:4] == b"OggS":
        return "ogg"
    if len(data) >= 8 and data[4:8] == b"ftyp":
        return "mp4"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    return None


def check(data: bytes, max_bytes: int) -> str:
    """The extension of an acceptable recording."""
    if len(data) > max_bytes:
        raise VoiceError("too_large")
    if len(data) < MIN_BYTES:
        raise VoiceError("too_short")
    ext = sniff(data)
    if ext is None:
        raise VoiceError("not_audio")
    return ext


def multipart(
    fields: Mapping[str, str], data: bytes, ext: str, boundary: str | None = None
) -> tuple[bytes, str]:
    """(body, content type) with the recording as the part "file". The file name is made here,
    never taken from the client."""
    boundary = boundary or secrets.token_hex(16)
    head = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in fields.items()
    ]
    head.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.{ext}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    )
    body = b"".join(["".join(head).encode(), data, f"\r\n--{boundary}--\r\n".encode()])
    return body, f"multipart/form-data; boundary={boundary}"
