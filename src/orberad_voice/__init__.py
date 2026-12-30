"""Voice: dictate into message boxes and let other plugins turn speech into text and text into
speech."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from orberad.kernel.contrib import (
    AssetBundle,
    CliCommand,
    RateCategory,
    SettingsSchema,
    SseEvent,
)
from orberad.kernel.types import Event

from orberad_voice import config, routes
from orberad_voice.schema import DEVICE_SCHEMA, server_schema
from orberad_voice.stt import SttClient
from orberad_voice.tts import TtsClient

RATES = {"voice": 40, "voice-preview": 30, "voice-speak": 120}
STATIC = Path(__file__).resolve().parent / "static"


class StatusPublisher:
    """Puts `voice.status` on the bus when a speech server goes down or comes back."""

    def __init__(self, bus: Any, clock: Any) -> None:
        self._bus, self._clock = bus, clock
        self._until = {"stt": 0.0, "tts": 0.0}

    def __call__(self, kind: str, down_s: float) -> None:
        now = self._clock.monotonic()
        self._until[kind] = now + down_s
        left = {name: max(0.0, until - now) for name, until in self._until.items()}
        data: dict[str, Any] = {name: "down" if s else "up" for name, s in left.items()}
        data["retry_s"] = math.ceil(max(left.values()))
        self._bus.publish(Event("voice.status", data, origin="plugin:voice"))


def status_publisher(api: Any) -> StatusPublisher:
    return StatusPublisher(api.bus, api.clock)


def asset_bundle(static_dir: str) -> AssetBundle:
    """The page's files; the page may use the microphone."""
    return AssetBundle(
        "voice",
        static_dir,
        entries=("index.js",),
        surface="app",
        css=("voice.css",),
        permissions=("microphone",),
    )


def configure(
    booted_config: Mapping[str, Any],
    ui: Mapping[str, Any],
    stt: SttClient,
    tts: TtsClient,
    log: Any,
) -> None:
    """Read the config files (the only place for addresses and keys) and switch on what is set."""
    section = booted_config.section("plugins.voice")  # type: ignore[attr-defined]
    loaded = config.load(section, ui)
    for problem in loaded.problems:
        log.warning("voice: %s", problem)
    stt.configure(loaded)
    tts.configure(loaded)


class Voice:
    id = "voice"
    owner = "voice"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        publish = status_publisher(api)
        stt = SttClient(clock=api.clock, publish=publish)
        tts = TtsClient(clock=api.clock, publish=publish)
        api.services.provide("voice.stt", stt, version="1.1")
        api.services.provide("voice.tts", tts, version="1.1")
        for route in routes.build(stt, tts, config.limits(api.settings)):
            api.points.contribute("core.routes", route)
        # read here for the words on the Settings page; `configure` reads again and reports
        server = server_schema(config.load(api.settings, api.settings))
        for scope, schema in (("server", server), ("device", DEVICE_SCHEMA)):
            api.points.contribute("core.settings", SettingsSchema("voice", scope, schema))
        for name, per_minute in RATES.items():
            api.points.contribute("core.rate_limits", RateCategory(name, per_minute))
        api.points.contribute("core.sse_events", SseEvent("voice.status", scope="all"))
        api.points.contribute(
            "core.cli",
            CliCommand(
                "voice",
                "speech to text and text to speech checks",
                "orberad_voice.cli:COMMAND",
                inside_agent="refuse",
            ),
        )
        api.points.contribute("core.assets", asset_bundle(str(STATIC)))
        api.on_ready(
            lambda booted: configure(booted.config, api.settings, stt, tts, api.log),
        )


contributor = Voice()
