"""The one exception of the speech services, with a stable code per kind of refusal."""

from __future__ import annotations

CODES: dict[str, tuple[int, str]] = {  # code -> (HTTP status, default message)
    "off": (404, "voice input is off"),
    "bad_request": (400, "bad request"),
    "too_short": (400, "recording too short"),
    "too_large": (413, "recording too large"),
    "too_long": (413, "recording too long"),
    "not_audio": (415, "not an audio recording"),
    "undecodable": (422, "the audio could not be decoded"),
    "busy": (429, "the speech server is busy, try again"),
    "down": (503, "the speech server is unavailable"),
    "unreachable": (502, "the speech server cannot be reached"),
    "refused": (502, "the speech service refused the key"),
    # not 5xx: the page must not take the server for unreachable
    "quota": (402, "the allowance or credit at the speech service is used up"),
    # a mistyped address is answered like an unknown model: the sentence names both
    "model": (424, "the speech service does not know this model or voice, or the address is wrong"),
    "bad_answer": (502, "bad answer from the speech server"),
    "timeout": (504, "the speech server timed out"),
}


class VoiceError(Exception):
    """Every refusal of voice.stt / voice.tts. `code` is stable; `message` is one sentence for
    people; `status` is what the routes answer; `retry_after` is in seconds, 0 = not named."""

    def __init__(self, code: str, message: str | None = None, *, retry_after: int = 0) -> None:
        status, default = CODES[code]
        self.code = code
        self.status = status
        self.message = message or default
        self.retry_after = retry_after
        super().__init__(self.message)
