"""Over a real server: the microphone's title and the Settings page say where speech goes.

The speech-to-text side points at the stand-in server. The speech output side is a preset with its
own address and a made-up key; nothing here ever speaks, so nothing is sent to it.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from agentctl_core.testing import browser, web
from playwright.sync_api import expect, sync_playwright

from . import audio
from .conftest import configure, launch
from .test_look import SIZES, shoot

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_where_speech_goes(
    speech, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: str, theme: str
) -> None:
    home = configure(Path(os.environ["ACTL_HOME"]), speech)
    config = home / "config" / "config.toml"
    lines = config.read_text().replace(f'tts_url = "{speech.url_tts}"\n', "")
    config.write_text(lines + 'tts_provider = "elevenlabs"\ntts_key_env = "MADE_UP_KEY"\n')
    monkeypatch.setenv("MADE_UP_KEY", "made-up-key")
    heard = audio.write(tmp_path, "heard", audio.speech())
    with web.ServerProcess() as server, sync_playwright() as driver:
        chromium = launch(driver, heard)
        try:
            context = chromium.new_context(**SIZES[size], color_scheme=theme)
            context.set_default_timeout(10_000)
            page = context.new_page()
            watch = browser.watch_console(page)
            browser.paired_page(server, page)
            found = type("Found", (), {"page": page})

            page.goto(f"{server.url}app/new")
            mic = page.locator(".voice-mic")
            expect(mic).to_have_attribute(
                "title", "Dictate (v): audio stays on the computer that runs agentctl"
            )
            mic.hover()
            shoot(found, f"{size}-{theme}-hint")

            page.goto(f"{server.url}app/settings#voice")
            part = page.locator('form.setting-part[data-owner="voice"]')
            expect(part).to_contain_text("Dictated audio stays on the computer that runs agentctl.")
            expect(part).to_contain_text(
                "Text to be spoken goes to ElevenLabs (api.elevenlabs.io)."
            )
            part.scroll_into_view_if_needed()
            shoot(found, f"{size}-{theme}-settings")
            # five providers wrap; none leaves the column
            assert part.evaluate(
                "el => [...el.querySelectorAll('.seg')].every("
                "s => s.getBoundingClientRect().right <= s.parentElement.getBoundingClientRect()"
                ".right + 1)"
            )
            browser.assert_clean(watch)
            assert speech.requests == []
        finally:
            chromium.close()
