"""Screenshots of the states of voice input, to be looked at, on a desktop and a phone, light and
dark; and that nothing makes the page scroll sideways or hides the focus."""

from __future__ import annotations

from pathlib import Path

import pytest
from agentctl_core.testing import browser
from playwright.sync_api import expect

from . import audio
from .conftest import STT_PATH, device_settings

pytestmark = pytest.mark.e2e

SHOTS = Path(__file__).resolve().parents[2] / "test-results" / "voice"
SIZES = {"desktop": {"viewport": {"width": 1440, "height": 900}}, "phone": browser.PHONE}

_OVERFLOW = """() => {
  const wide = (el) => el && el.scrollWidth > el.clientWidth + 1;
  return ['html', '.composer', '.composer-row'].filter((s) => wide(document.querySelector(s)));
}"""


def shoot(found, name: str) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    assert found.page.evaluate(_OVERFLOW) == [], name
    found.page.screenshot(path=str(SHOTS / f"{name}.png"))


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_states(voice, speech, size: str, theme: str) -> None:
    speech.reply(STT_PATH, status=500, body={"error": "broken"}, delay_s=2.0)
    settings = device_settings(end_snap="normal", end_clap="normal")
    with voice(size=SIZES[size], theme=theme, scripts=[settings]) as found:
        found.watch.allow("502")
        found.chat()
        found.box.fill("Please ")
        found.box.evaluate("(el) => el.blur()")
        expect(found.mic).to_be_visible()
        shoot(found, f"{size}-{theme}-idle")

        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.page.wait_for_timeout(1600)
        shoot(found, f"{size}-{theme}-recording")
        # the white stop sign needs the filled button under it
        fill = found.mic.evaluate("(el) => getComputedStyle(el).backgroundColor")
        assert fill not in ("rgba(0, 0, 0, 0)", "transparent")
        assert fill != found.box.evaluate("(el) => getComputedStyle(el).backgroundColor")
        assert fill == found.page.locator(".voice-timer").evaluate(
            "(el) => getComputedStyle(el).color"
        )

        found.mic.click()
        expect(found.mic).to_have_attribute("data-state", "sending")
        shoot(found, f"{size}-{theme}-sending")

        expect(found.mic).to_have_attribute("data-offline", "")
        found.page.locator(".toast").first.wait_for()
        shoot(found, f"{size}-{theme}-offline")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_keyboard_focus_shows_on_the_microphone(voice, theme: str) -> None:
    with voice(size=SIZES["desktop"], theme=theme) as found:
        found.chat()
        found.mic.wait_for()
        found.box.focus()
        found.page.keyboard.press("Shift+Tab")
        expect(found.mic).to_be_focused()
        outline = found.mic.evaluate("(el) => getComputedStyle(el).outlineStyle")
        assert outline != "none"
        shoot(found, f"desktop-{theme}-focus")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_the_send_bar_and_the_new_form(voice, size: str, theme: str) -> None:
    settings = device_settings(end_snap="normal")
    wav = audio.speech_then_snaps()
    with voice(wav=wav, size=SIZES[size], theme=theme, scripts=[settings]) as found:
        found.chat()
        found.mic.click()
        expect(found.page.locator(".voice-live")).to_contain_text("Snap heard", timeout=15_000)
        shoot(found, f"{size}-{theme}-heard")
        expect(found.page.locator(".voice-sendbar")).to_be_visible()
        shoot(found, f"{size}-{theme}-sendbar")
        found.page.locator(".voice-sendbar button").click()
        found.page.goto(f"{found.server.url}app/new")
        found.mic.click()
        expect(found.page.locator(".voice-popover .voice-timer")).to_be_visible()
        shoot(found, f"{size}-{theme}-new")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_clap_start_chip(voice, theme: str) -> None:
    with voice(
        size=SIZES["desktop"], theme=theme, scripts=[device_settings(clap_start="normal")]
    ) as found:
        found.chat()
        found.mic.wait_for()
        found.page.locator("[data-log]").click(position={"x": 5, "y": 5})
        expect(found.page.locator(".voice-chip")).to_be_visible()
        shoot(found, f"desktop-{theme}-chip")
