from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from agentctl_core import entry
from agentctl_core.agents import rails

from actl_voice.testing import (
    DEEPGRAM_STT_PATH,
    DEEPGRAM_TTS_PATH,
    STT_PATH,
    FakeSpeechServer,
    tone_wav,
)
from fakeservers import closed_port_url


@pytest.fixture(autouse=True)
def person(monkeypatch):
    """The tests may run inside an agent, which may not use the command: they stand in for the
    person."""
    monkeypatch.setenv("ACTL_CONTRIB", "actl_voice:contributor")
    monkeypatch.setattr(rails, "_under_harness", lambda pid, proc: False)


@pytest.fixture
def fake():
    with FakeSpeechServer() as found:
        yield found


def _configure(tmp_path: Path, **values) -> None:
    folder = tmp_path / "actl" / "config"
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"{name} = {json.dumps(value)}" for name, value in values.items()]
    (folder / "config.toml").write_text("\n".join(["[plugins.voice]", *lines]) + "\n")


def _recording(tmp_path: Path) -> str:
    path = tmp_path / "tone.wav"
    path.write_bytes(tone_wav(0.5))
    return str(path)


def test_transcribe(tmp_path, fake, capsys) -> None:
    _configure(tmp_path, stt_url=fake.url_stt)
    assert entry.main(["voice", "transcribe", _recording(tmp_path), "--language", "en"]) == 0
    assert capsys.readouterr().out == "the quick test sentence\n"
    assert fake.requests[0]["fields"]["language"] == "en"
    assert entry.main(["voice", "transcribe", _recording(tmp_path), "--json"]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {"text", "chars", "ms", "dropped"}


def test_transcribe_failures(tmp_path, fake, capsys) -> None:
    recording = _recording(tmp_path)
    assert entry.main(["voice", "transcribe", recording]) == 3
    _configure(tmp_path, stt_url=fake.url_stt)
    assert entry.main(["voice", "transcribe", str(tmp_path / "missing")]) == 2
    short = tmp_path / "short"
    short.write_bytes(b"x")
    assert entry.main(["voice", "transcribe", str(short)]) == 2
    fake.reply(STT_PATH, status=401)
    assert entry.main(["voice", "transcribe", recording]) == 3
    fake.reply(STT_PATH, status=502)
    capsys.readouterr()
    assert entry.main(["voice", "transcribe", recording, "--json"]) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "bad_answer"


def test_say_to_a_file(tmp_path, fake, capsys) -> None:
    _configure(tmp_path, tts_url=fake.url_tts)
    out = tmp_path / "out.mp3"
    out.write_bytes(b"old")
    out.chmod(0o644)
    assert entry.main(["voice", "say", "the quick test sentence", "-o", str(out), "--json"]) == 0
    assert out.read_bytes().startswith(b"ID3")
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    found = json.loads(capsys.readouterr().out)
    assert set(found) == {"mime", "bytes", "ms", "file"}
    assert found["bytes"] == out.stat().st_size


def test_say_needs_a_way_out(tmp_path, fake, capsys) -> None:
    _configure(tmp_path, tts_url=fake.url_tts)
    assert entry.main(["voice", "say", "hi"]) == 2
    assert "give -o FILE or --play" in capsys.readouterr().err
    assert entry.main(["voice", "say", "hi", "--play"]) == 2
    assert "set [plugins.voice] player" in capsys.readouterr().err
    assert fake.requests == []


def test_say_play(tmp_path, fake) -> None:
    heard = tmp_path / "heard"
    code = f"import sys; open({str(heard)!r}, 'wb').write(sys.stdin.buffer.read())"
    _configure(tmp_path, tts_url=fake.url_tts, player=[sys.executable, "-c", code])
    assert entry.main(["voice", "say", "hi", "--play"]) == 0
    assert heard.read_bytes().startswith(b"ID3")


def test_check(tmp_path, fake, capsys) -> None:
    assert entry.main(["voice", "check", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    off = {"state": "off", "provider": "custom", "destination": ""}
    assert found == {"stt": off, "tts": off, "problems": []}
    _configure(tmp_path, stt_url=fake.url_stt, tts_url=fake.url_tts)
    assert entry.main(["voice", "check", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["stt"]["state"] == found["tts"]["state"] == "ok"
    assert fake.requests[0]["fields"]["file"][:4] == b"RIFF"
    assert fake.requests[1]["json"]["input"] == "the quick test sentence"


def test_check_fails(tmp_path, capsys) -> None:
    _configure(tmp_path, stt_url=closed_port_url(), tts_url="ftp://example.com/x")
    assert entry.main(["voice", "check"]) == 1
    out = capsys.readouterr().out
    assert "cannot be reached" in out and "tts_url is not a valid URL" in out
    assert "example.com" not in out


def test_check_says_where_and_what_to_look_at(tmp_path, fake, capsys, monkeypatch) -> None:
    monkeypatch.setenv("VOICE_TEST_KEY", "made-up-key")
    _configure(
        tmp_path,
        stt_provider="groq",
        stt_url=fake.url_stt,
        stt_key_env="VOICE_TEST_KEY",
        tts_provider="elevenlabs",
    )
    fake.reply(STT_PATH, status=401)
    assert entry.main(["voice", "check"]) == 1
    out = capsys.readouterr().out
    assert (
        "stt: fail [groq, the computer that runs agentctl] (the speech service refused the key); "
        "look at stt_key_file or stt_key_env" in out
    )
    assert "tts: fail [elevenlabs] (not usable, see the problems)" in out
    assert "tts_provider elevenlabs needs a key" in out


def test_check_asks_deepgram_not_to_train(tmp_path, fake, capsys, monkeypatch) -> None:
    monkeypatch.setenv("VOICE_TEST_KEY", "made-up-key")
    _configure(
        tmp_path,
        stt_provider="deepgram",
        stt_url=fake.url + DEEPGRAM_STT_PATH,
        stt_key_env="VOICE_TEST_KEY",
        tts_provider="deepgram",
        tts_url=fake.url + DEEPGRAM_TTS_PATH,
        tts_key_env="VOICE_TEST_KEY",
    )
    assert entry.main(["voice", "check"]) == 0
    capsys.readouterr()
    assert [sent["path"] for sent in fake.requests] == [DEEPGRAM_STT_PATH, DEEPGRAM_TTS_PATH]
    assert all(sent["query"]["mip_opt_out"] == "true" for sent in fake.requests)


def test_check_help_warns_of_charges(capsys) -> None:
    assert entry.main(["voice", "check", "--help"]) == 0
    assert "may charge" in capsys.readouterr().out


def test_refused_inside_an_agent(monkeypatch, capsys) -> None:
    monkeypatch.setattr(rails, "_under_harness", lambda pid, proc: True)
    assert entry.main(["voice", "check"]) == 3
    assert "agent" in capsys.readouterr().err
