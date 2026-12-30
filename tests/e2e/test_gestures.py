"""Ending a dictation with the hands, and starting one with a double clap."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from . import audio
from .conftest import SPOKEN, device_settings

pytestmark = pytest.mark.e2e

SNAPS = audio.speech_then_snaps()


def bar(page):
    return page.locator(".voice-sendbar")


def test_double_snap_ends_a_dictation_and_offers_to_send(voice) -> None:
    with voice(wav=SNAPS, scripts=[device_settings(end_snap="normal")]) as found:
        found.chat()
        found.mic.click()
        expect(found.page.locator(".voice-label")).to_contain_text("snap twice to send")
        # nobody presses the button again: the snaps end it, and the line says so
        expect(found.page.locator(".voice-live")).to_contain_text("Snap heard", timeout=15_000)
        expect(found.box).to_have_value(re.compile(SPOKEN), timeout=15_000)
        expect(bar(found.page)).to_contain_text("Heard: sending")
        with found.page.expect_request(lambda r: r.url.endswith("/send")) as sent:
            pass
        assert SPOKEN in sent.value.post_data_json["text"]
        expect(bar(found.page)).to_have_count(0)


@pytest.mark.parametrize("how", ["button", "escape", "typing"])
def test_the_send_bar_can_be_stopped(voice, how: str) -> None:
    with voice(wav=SNAPS, scripts=[device_settings(end_snap="normal")]) as found:
        found.chat()
        found.mic.click()
        expect(bar(found.page)).to_be_visible(timeout=15_000)
        if how == "button":
            bar(found.page).get_by_role("button", name="Cancel").click()
        elif how == "escape":
            found.page.keyboard.press("Escape")
        else:
            found.box.press_sequentially("x")
        expect(bar(found.page)).to_have_count(0)
        found.page.wait_for_timeout(2000)
        assert found.posted("/send") == []
        expect(found.box).to_have_value(re.compile(SPOKEN))


def test_a_gesture_never_sends_when_the_setting_is_off(voice) -> None:
    settings = device_settings(end_snap="normal", send_after_gesture=False)
    with voice(wav=SNAPS, scripts=[settings]) as found:
        found.chat()
        found.mic.click()
        expect(found.page.locator(".voice-label")).to_contain_text("snap twice to stop")
        expect(found.box).to_have_value(re.compile(SPOKEN), timeout=15_000)
        expect(bar(found.page)).to_have_count(0)


def test_a_gesture_does_not_answer_a_prompt(voice) -> None:
    with voice(wav=SNAPS, scripts=[device_settings(end_snap="normal")]) as found:
        found.chat("permission")
        found.mic.click()
        expect(found.box).to_have_value(re.compile(SPOKEN), timeout=15_000)
        expect(bar(found.page)).to_have_count(0)
        found.page.wait_for_timeout(2000)
        assert found.posted("/send") == []


def test_with_clap_start_on_a_clap_also_ends_unless_turned_off(voice) -> None:
    for values, label in (
        ({"clap_start": "normal"}, "clap twice"),
        ({"clap_start": "normal", "end_clap": "off"}, ""),
    ):
        with voice(scripts=[device_settings(**values)]) as found:
            found.chat()
            found.mic.click()
            expect(found.mic).to_have_attribute("aria-pressed", "true")
            expect(found.page.locator(".voice-label")).to_contain_text(label)
            if not label:
                expect(found.page.locator(".voice-label")).to_have_text("")


def test_clap_start_is_off_by_default(voice) -> None:
    with voice() as found:
        found.chat()
        found.mic.wait_for()
        found.page.locator("[data-log]").click(position={"x": 5, "y": 5})
        found.page.wait_for_timeout(1500)
        assert found.count("captures") == 0
        expect(found.page.locator(".voice-chip:visible")).to_have_count(0)


def test_a_double_clap_starts_and_the_chip_turns_it_off(voice) -> None:
    with voice(wav=audio.two_claps(), scripts=[device_settings(clap_start="normal")]) as found:
        found.chat()
        found.mic.wait_for()
        found.page.locator("[data-log]").click(position={"x": 5, "y": 5})
        # the claps of the listening capture start a dictation
        expect(found.page.locator(".voice-heard")).to_contain_text("Clap heard", timeout=15_000)
        expect(found.mic).to_have_attribute("aria-pressed", "true", timeout=15_000)
        found.page.get_by_role("button", name="Cancel dictation").click()
        chip = found.page.get_by_role("button", name="Listening for a double clap")
        expect(chip).to_be_visible()
        chip.click()
        expect(chip).to_be_hidden()
        stored = found.page.evaluate("localStorage.getItem('orberad.settings.voice')")
        assert '"clap_start":"off"' in stored
