from __future__ import annotations

import ast
import logging
from pathlib import Path

from orberad.kernel.paths import Paths
from orberad.testing.web import InProcessServer

import orberad_voice
from orberad_voice import contributor
from orberad_voice.testing import STT_PATH, FakeSpeechServer, webm_like

HEARD = "zebra quartz dictation"
SPOKEN = "violet harbour reply"
KEY = "made-up-bearer-value-4711"
MARK = b"AUDIOMARKER"


def test_nothing_said_or_secret_is_kept(monkeypatch, caplog) -> None:
    monkeypatch.setenv("VOICE_TEST_KEY", KEY)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="orberad")
    audio = webm_like() + MARK * 3
    with FakeSpeechServer() as fake:
        voice = {
            "stt_url": fake.url_stt,
            "tts_url": fake.url_tts,
            "stt_key_env": "VOICE_TEST_KEY",
        }
        with InProcessServer([contributor], settings={"plugins": {"voice": voice}}) as server:
            session = server.session()
            headers = {**session.headers(), "content-type": "application/octet-stream"}
            path = "/api/x/voice/transcribe?ms=900"
            fake.reply(STT_PATH, body={"text": HEARD})
            assert session.raw("POST", path, audio, headers).json()["text"] == HEARD
            assert session.post("/api/x/voice/speak", {"text": SPOKEN}).status == 200
            fake.reply(STT_PATH, status=500, body={"error": f"{HEARD} {KEY}"})
            assert session.raw("POST", path, audio, headers).status == 502
        assert fake.requests[0]["headers"]["authorization"] == f"Bearer {KEY}"
    paths = Paths.from_env()
    written = "".join(
        file.read_text(errors="replace")
        for file in [*paths.auth_dir.glob("audit*"), *paths.journal_dir.rglob("*")]
        if file.is_file()
    )
    assert "voice.transcribe" in written and "voice.speak" not in written
    everything = written + caplog.text
    assert "request failed: bad_answer" in caplog.text
    for secret in (HEARD, SPOKEN, KEY, MARK.decode()):
        assert secret not in everything


def test_only_the_command_line_prints() -> None:
    package = Path(orberad_voice.__file__).parent
    for source in package.rglob("*.py"):
        if source.name == "cli.py":
            continue
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", f"{source.name}:{node.lineno}"
