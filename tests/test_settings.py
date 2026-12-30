"""What only the config file may set: the settings route refuses it, on a real server too."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from orberad.testing import plugins, web

from orberad_voice.schema import FILE_ONLY

ROOT = Path(__file__).resolve().parents[1]

# a value of the right type for each, so that only the mark can refuse it
VALUES = {"string": "http://127.0.0.1:9/x", "integer": 3, "array": ["x"], "boolean": True}


def test_every_address_key_program_and_limit_is_file_only() -> None:
    assert set(FILE_ONLY) == {
        "stt_provider", "tts_provider",
        "deepgram_model_improvement", "elevenlabs_zero_retention",
        "stt_url", "stt_model", "stt_key_env", "stt_key_file",
        "tts_url", "tts_model", "tts_key_env", "tts_key_file", "tts_voices",
        "max_seconds", "max_bytes", "slots", "phantoms_extra", "player",
    }  # fmt: skip


@pytest.mark.parametrize("args", [(), ("--fixture",)], ids=["real", "fixture"])
def test_the_web_cannot_set_them(args: tuple[str, ...]) -> None:
    home = plugins.home_with(ROOT, Path(os.environ["ORBERAD_HOME"]))
    with web.ServerProcess(*args, env={"ORBERAD_HOME": str(home)}) as server:
        session = web.pair(server.url, server.pair_link)
        for name, rule in FILE_ONLY.items():
            value = rule["enum"][-1] if "enum" in rule else VALUES[rule["type"]]
            body = {"owner": "voice", "values": {name: value}}
            reply = session.post("/api/settings", body)
            assert reply.status == 400, (name, reply.body)
            assert "config file" in reply.json()["error"], name
        allowed = session.post("/api/settings", {"owner": "voice", "values": {"stt_prompt": "x"}})
        assert allowed.status == 200, allowed.body
        assert not set(FILE_ONLY) & set(allowed.json()["values"].get("voice", {}))
