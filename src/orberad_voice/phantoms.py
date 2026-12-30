"""Whisper-like models hear words in silence and noise; this drops those."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

PHANTOMS: frozenset[str] = frozenset(
    {
        "thank you",
        "thank you so much",
        "thanks for watching",
        "thank you for watching",
        "you",
        "bye",
        "please subscribe",
        "subtitles by the amara.org community",
        "продолжение следует",
    }
)

_NOTE = re.compile(r"\[[^\[\]]{0,30}\]|\([^()]{0,30}\)|\*[^*]{1,30}\*")


def normalise(text: str) -> str:
    return " ".join(text.lower().split()).strip(" .!?…")


def _no_words(text: str) -> bool:
    """Only punctuation, symbols and space."""
    return all(c.isspace() or unicodedata.category(c)[0] in "PS" for c in text)


def clean(raw: str, extra: Iterable[str] = ()) -> tuple[str, str | None]:
    """(text, dropped): the segments joined to one line; "" with "empty" or "silence"."""
    text = " ".join(raw.split())
    if _no_words(text) or _no_words(_NOTE.sub(" ", text)):
        return "", "empty"
    said = normalise(text)
    if said in PHANTOMS or said in {normalise(phrase) for phrase in extra}:
        return "", "silence"
    return text, None
