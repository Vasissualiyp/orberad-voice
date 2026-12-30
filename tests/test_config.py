from __future__ import annotations

import os

import pytest

from orberad_voice import config

SECRET = "made-up-key-0123"


def test_empty_config_is_off() -> None:
    loaded = config.load({}, {}, environ={})
    assert loaded.stt is None and loaded.tts is None
    assert loaded.limits == config.Limits()
    assert loaded.problems == ()


@pytest.mark.parametrize(
    "url",
    [
        "ftp://x",
        "http://u:p@h/x",
        "http://h/x?y=1",
        "http://h/x#f",
        "http://h /x",
        "",
        "http://",
        "http://h:99999/x",
    ],
)
def test_refused_urls(url: str) -> None:
    assert not config.valid_url(url)


@pytest.mark.parametrize(
    "url", ["https://example.com/v1/audio/transcriptions", "http://192.0.2.10:8178/x"]
)
def test_accepted_urls(url: str) -> None:
    assert config.valid_url(url)


def test_loopback() -> None:
    for url in ("http://127.0.0.1:1/x", "http://127.8.8.8/x", "http://[::1]/x", "http://localhost"):
        assert config.is_loopback(url)
    assert not config.is_loopback("http://192.0.2.10/x")
    assert not config.is_loopback("http://localhost.example.com/x")


def test_limits_clamp_and_wrong_types() -> None:
    found = config.limits({"max_bytes": 1, "max_seconds": 10_000, "slots": 99})
    assert found == config.Limits(100_000, 600, 8)
    assert config.limits({"max_bytes": "9", "slots": True}) == config.Limits()


def _key_file(tmp_path, mode: int = 0o600, text: str = SECRET + "\n") -> str:
    path = tmp_path / "key"
    path.write_text(text)
    path.chmod(mode)
    return str(path)


def test_key_from_env_wins(tmp_path) -> None:
    file = _key_file(tmp_path, text="from-the-file")
    assert config.read_key("K", file, environ={"K": SECRET}) == (SECRET, None)
    assert config.read_key("K", file, environ={}) == ("from-the-file", None)
    assert config.read_key("", "", environ={}) == (None, None)


@pytest.mark.parametrize("mode", [0o600, 0o400])
def test_key_file_private(tmp_path, mode: int) -> None:
    assert config.read_key("", _key_file(tmp_path, mode), environ={}) == (SECRET, None)


def test_key_file_refused(tmp_path) -> None:
    open_file = _key_file(tmp_path, 0o644)
    assert config.read_key("", open_file, environ={})[0] is None
    os.chmod(open_file, 0o600)
    link = tmp_path / "link"
    link.symlink_to(open_file)
    assert config.read_key("", str(link), environ={})[0] is None
    big = _key_file(tmp_path, text="k" * 5000)
    assert config.read_key("", big, environ={})[0] is None
    assert config.read_key("", "relative/key", environ={})[0] is None
    assert config.read_key("K", "", environ={"K": "two words"})[0] is None


def test_a_refused_key_switches_the_service_off(tmp_path) -> None:
    section = {"stt_url": "https://example.com/s", "stt_key_file": _key_file(tmp_path, 0o644)}
    loaded = config.load(section, {}, environ={})
    assert loaded.stt is None
    assert loaded.problems


def test_key_never_over_plain_http_to_another_machine() -> None:
    env = {"K": SECRET}
    url = "http://192.0.2.10:8178/x"
    loaded = config.load({"stt_url": url, "stt_key_env": "K"}, {}, environ=env)
    assert loaded.stt is None
    assert loaded.problems == ("stt: a key is never sent over plain http",)
    assert SECRET not in str(loaded.problems) and "192.0.2.10" not in str(loaded.problems)
    near = config.load(
        {"stt_url": "http://127.0.0.1:8178/x", "stt_key_env": "K"}, {}, environ=env
    ).stt
    assert near is not None and near.key == SECRET
    assert SECRET not in repr(near) and "127.0.0.1" not in repr(near)


def test_problems_never_hold_values() -> None:
    section = {"stt_url": f"http://u:{SECRET}@host.example.com/x", "tts_voices": ["ok", "no way"]}
    loaded = config.load(section, {}, environ={})
    assert loaded.voices == ("ok",)
    assert "stt_url is not a valid URL" in loaded.problems
    assert SECRET not in str(loaded.problems) and "example.com" not in str(loaded.problems)


def test_newlines_in_language_and_prompt_refused() -> None:
    loaded = config.load({}, {"stt_language": "en\n", "stt_prompt": "a\nb"}, environ={})
    assert loaded.language == "" and loaded.prompt == ""
    assert len(loaded.problems) == 2


def test_values_and_clamps() -> None:
    section = {"stt_url": "http://127.0.0.1:1/s", "tts_url": "http://127.0.0.1:1/t"}
    ui = {
        "stt_language": "en",
        "stt_timeout_s": 1,
        "tts_timeout_s": 99,
        "tts_voice": "v1",
        "live_preview": True,
    }
    loaded = config.load(section, ui, environ={})
    assert loaded.stt is not None and loaded.tts is not None
    assert (loaded.stt.timeout_s, loaded.tts.timeout_s) == (5.0, 30.0)
    assert (loaded.language, loaded.voice, loaded.live_preview) == ("en", "v1", True)
