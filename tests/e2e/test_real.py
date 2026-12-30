"""Over a real server: real agent records, the fake harness in a real tmux, the stand-in speech
server. Dictate, insert, send."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from agentctl_core import agents
from agentctl_core.agents import records
from agentctl_core.model.types import Actor, StartSpec
from agentctl_core.testing import browser, web
from playwright.sync_api import expect, sync_playwright

from . import audio
from .conftest import SPOKEN, configure, launch

pytestmark = pytest.mark.e2e


@pytest.fixture
def agent(
    real_tmux_bin: str, speech, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[str]:
    """The reference of a fake agent in the home that also loads the plugin."""
    configure(Path(os.environ["ACTL_HOME"]), speech)
    monkeypatch.setattr(records, "_current", None)  # built from this test's environment
    context = records.context()
    try:
        spec = StartSpec(kind="fake", cwd=str(tmp_path), actor=Actor("cli", human=True))
        yield f"box1/{agents.start(spec).key}"
    finally:
        context.tmux().kill_server()


def test_dictate_insert_and_send(agent: str, speech, tmp_path: Path) -> None:
    heard = audio.write(tmp_path, "heard", audio.speech())
    with web.ServerProcess() as server, sync_playwright() as driver:
        chromium = launch(driver, heard)
        try:
            context = chromium.new_context(**browser.DESKTOP)
            context.set_default_timeout(10_000)
            context.grant_permissions(["microphone"], origin=server.url.rstrip("/"))
            page = context.new_page()
            watch = browser.watch_console(page)
            browser.paired_page(server, page)
            page.goto(f"{server.url}app/agents/{agent}")
            mic = page.locator(".voice-mic")
            mic.click()
            expect(mic).to_have_attribute("aria-pressed", "true")
            page.wait_for_timeout(1600)
            mic.click()
            box = page.get_by_role("textbox", name="Message")
            expect(box).to_have_value(f"{SPOKEN} ")
            assert len(speech.requests) == 1
            box.press("Enter")
            expect(page.locator(".turns")).to_contain_text(f"reply: {SPOKEN}", timeout=20_000)
            browser.assert_clean(watch)
        finally:
            chromium.close()
