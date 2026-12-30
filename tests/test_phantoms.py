from __future__ import annotations

import pytest

from orberad_voice import phantoms


def test_segments_are_joined() -> None:
    assert phantoms.clean(" run the\n tests\nnow ") == ("run the tests now", None)


@pytest.mark.parametrize("raw", [" Thank you.\n", "you", "Bye!", "THANK  YOU SO MUCH..."])
def test_phantoms_dropped(raw: str) -> None:
    assert phantoms.clean(raw) == ("", "silence")


@pytest.mark.parametrize(
    "raw", ["", "   ", " .", "...", "♪ ♪", "[BLANK_AUDIO]", "(music) [noise]", "*snap*."]
)
def test_nothing_said(raw: str) -> None:
    assert phantoms.clean(raw) == ("", "empty")


@pytest.mark.parametrize(
    "raw",
    ["thank you for the report", "(maybe) run the tests", "say thank you"],
)
def test_real_text_is_kept(raw: str) -> None:
    assert phantoms.clean(raw) == (raw, None)


def test_extra_phrases() -> None:
    assert phantoms.clean("See you next time.", ["see you next time"]) == ("", "silence")
