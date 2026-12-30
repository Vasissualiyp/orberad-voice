"""Voice in a real browser: the fixture fleet of core, a fake server and microphone."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from orberad.testing import browser, plugins, web
from orberad.web.fixture import agent_refs
from playwright.sync_api import sync_playwright

from orberad_voice.testing import FakeSpeechServer

from . import audio

ROOT = Path(__file__).resolve().parents[2]  # the plugin tree, with its plugin.toml
STT_PATH = "/v1/audio/transcriptions"
SPOKEN = "the quick test sentence"
WEBM = b"\x1aE\xdf\xa3"

# what the page asks of the browser, so that a test can count it
_COUNT = """(() => {
  window.__voice = {captures: 0, worklets: 0, processors: 0};
  const devices = navigator.mediaDevices;
  if (devices) {
    const real = devices.getUserMedia.bind(devices);
    devices.getUserMedia = (c) => { window.__voice.captures += 1; return real(c); };
  }
  if (window.AudioWorklet) {
    const add = AudioWorklet.prototype.addModule;
    AudioWorklet.prototype.addModule = function (...args) {
      return add.apply(this, args).then((done) => { window.__voice.worklets += 1; return done; });
    };
    const make = BaseAudioContext.prototype.createScriptProcessor;
    BaseAudioContext.prototype.createScriptProcessor = function (...args) {
      window.__voice.processors += 1;
      return make.apply(this, args);
    };
  }
})();"""


def device_settings(**values: Any) -> str:
    """An init script that sets this device's voice settings before the page starts."""
    body = json.dumps(json.dumps(values))
    return f"localStorage.setItem('orberad.settings.voice', {body});"


@dataclass
class Voice:
    """One page on a running server, with what it asked the server and the speech server."""

    page: Any
    server: Any
    speech: FakeSpeechServer
    watch: Any
    requests: list[str] = field(default_factory=list)

    def chat(self, name: str = "marked", *, box: bool = True) -> None:
        """Open one agent of the fixture fleet."""
        self.page.goto(f"{self.server.url}app/agents/{agent_refs()[name]}")
        self.page.locator(".chat-title").first.wait_for()
        if box:
            self.page.locator("[data-composer]").wait_for()

    @property
    def mic(self) -> Any:
        return self.page.locator(".voice-mic")

    @property
    def box(self) -> Any:
        return self.page.locator("[data-composer]")

    def posted(self, part: str) -> list[str]:
        return [url for url in self.requests if url.endswith(part)]

    def transcriptions(self) -> list[dict]:
        return [r for r in self.speech.requests if r["path"] == STT_PATH]

    def count(self, name: str) -> int:
        return self.page.evaluate("name => window.__voice[name]", name)


@pytest.fixture
def speech() -> Iterator[FakeSpeechServer]:
    with FakeSpeechServer() as server:
        yield server


def configure(home: Path, speech: FakeSpeechServer, stt: bool = True) -> Path:
    """An ORBERAD_HOME that loads this tree and names the stand-in speech server."""
    lines = ["[plugins.voice]", f'tts_url = "{speech.url_tts}"']
    if stt:
        lines.append(f'stt_url = "{speech.url_stt}"')
    plugins.home_with(ROOT, home)
    config = home / "config"
    config.mkdir(parents=True, exist_ok=True, mode=0o700)
    (config / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return home


def launch(driver: Any, heard: Path) -> Any:
    """A Chromium whose microphone plays the file `heard`."""
    return driver.chromium.launch(
        args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={heard}%noloop",
            "--autoplay-policy=no-user-gesture-required",
        ]
    )


@pytest.fixture
def voice(tmp_path: Path, speech: FakeSpeechServer) -> Iterator[Callable[..., Any]]:
    """`with voice(wav=...) as v:` a paired page whose microphone hears `wav`."""
    runs = 0

    @contextlib.contextmanager
    def open_page(
        *,
        wav: bytes | None = None,
        size: dict[str, Any] = browser.DESKTOP,
        theme: str = "light",
        stt: bool = True,
        scripts: Sequence[str] = (),
        check: bool = True,
    ) -> Iterator[Voice]:
        nonlocal runs
        runs += 1
        home = configure(tmp_path / f"orberad{runs}", speech, stt)
        heard = audio.write(tmp_path, f"heard{runs}", wav or audio.speech())
        env = {"ORBERAD_HOME": str(home)}
        with (
            web.ServerProcess("--fixture", "--seed", "0", env=env) as server,
            sync_playwright() as p,
        ):
            chromium = launch(p, heard)
            try:
                context = chromium.new_context(**size, color_scheme=theme)
                context.set_default_timeout(10_000)
                context.grant_permissions(["microphone"], origin=server.url.rstrip("/"))
                page = context.new_page()
                watch = browser.watch_console(page)
                page.add_init_script(_COUNT)
                for script in scripts:
                    page.add_init_script(script)
                found = Voice(page, server, speech, watch)
                page.on("request", lambda r: found.requests.append(r.url))
                browser.paired_page(server, page)
                yield found
                if check:
                    browser.assert_clean(watch)
            finally:
                chromium.close()

    yield open_page
