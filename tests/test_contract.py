from __future__ import annotations

import os
from pathlib import Path

import pytest
from agentctl_core import builtin, entry
from agentctl_core.kernel import config as core_config
from agentctl_core.kernel.boot import boot
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import plugins

from actl_voice import config
from actl_voice.schema import DEVICE_SCHEMA, FILE_ONLY, SERVER_SCHEMA, server_schema

ENTRY = "actl_voice:contributor"


@pytest.fixture
def booted(monkeypatch):
    monkeypatch.setenv("ACTL_CONTRIB", ENTRY)
    paths = Paths.from_env()
    paths.ensure()
    data = core_config.load(paths)
    found = builtin.contributors(config=data, env=dict(os.environ))
    result = boot(found, paths=paths, config=data, surface="web")
    yield result
    result.bus.close()


def test_boot(booted) -> None:
    report = {entry.owner: entry for entry in booted.report}
    assert report["voice"].status == "ok", report["voice"].reason
    for name in ("voice.stt", "voice.tts"):
        assert booted.services.version(name) == "1.1"
        assert not booted.services.require(name).available()


def test_points(booted) -> None:
    routes = [
        r for r in booted.points.items("core.routes")
        if booted.points.owner_of("core.routes", f"{r.method} {r.path}") == "voice"
    ]  # fmt: skip
    assert sorted(r.path for r in routes) == [
        f"/api/x/voice/{name}" for name in ("preview", "speak", "state", "transcribe")
    ]
    assert all(r.policy.role == "owner" and r.policy.csrf for r in routes)
    schemas = {(s.owner, s.scope): s.schema for s in booted.points.items("core.settings")}
    assert schemas["voice", "server"] == server_schema(config.load({}, {}))
    assert schemas["voice", "device"] == DEVICE_SCHEMA
    server = SERVER_SCHEMA["properties"]
    assert {name for name, rule in server.items() if rule.get("x-file-only")} == set(FILE_ONLY)
    rates = {r.name: r.per_minute for r in booted.points.items("core.rate_limits")}
    assert (rates["voice"], rates["voice-preview"], rates["voice-speak"]) == (40, 30, 120)
    assert booted.points.get("core.sse_events", "voice.status").scope == "all"
    assert booted.points.get("core.cli", "voice").inside_agent == "refuse"


def test_asset_bundle(booted) -> None:
    bundles = [b for b in booted.points.items("core.assets") if b.owner == "voice"]
    assert [(b.entries, b.css, b.surface) for b in bundles] == [
        (("index.js",), ("voice.css",), "app")
    ]
    assert bundles[0].permissions == ("microphone",)


def test_asset_files_exist(booted) -> None:
    bundle = next(b for b in booted.points.items("core.assets") if b.owner == "voice")
    for name in (*bundle.entries, *bundle.css):
        assert (Path(bundle.directory) / name).is_file(), name


def test_help_lists_the_subcommands(monkeypatch, capsys) -> None:
    monkeypatch.setenv("ACTL_CONTRIB", ENTRY)
    assert entry.main(["voice", "--help"]) == 0
    text = capsys.readouterr().out
    for name in ("transcribe", "say", "check"):
        assert name in text


def test_the_tree_is_a_good_plugin() -> None:
    assert plugins.contract(Path(__file__).resolve().parents[1]) == []
