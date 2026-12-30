from __future__ import annotations

import http.client
import time

import pytest

from fakeservers import closed_port_url, trickle
from orberad_voice import http as transport
from orberad_voice.testing import STT_PATH, FakeSpeechServer


def _post(url: str, timeout_s: float = 5.0, max_answer: int = 100_000) -> transport.Answer:
    headers = {"Content-Type": "application/octet-stream"}
    return transport.post(url, b"body", headers, timeout_s=timeout_s, max_answer=max_answer)


def test_answer() -> None:
    with FakeSpeechServer() as server:
        answer = _post(server.url_stt)
    assert answer.status == 200 and answer.content_type == "application/json"
    assert b"quick test" in answer.body


def test_redirect_is_not_followed() -> None:
    with FakeSpeechServer() as server, FakeSpeechServer() as other:
        server.reply(STT_PATH, redirect_to=other.url_stt)
        assert _post(server.url_stt).status == 302
        assert other.requests == []


def test_answer_too_large() -> None:
    with FakeSpeechServer() as server:
        server.reply(STT_PATH, size=1_000_000)
        with pytest.raises(transport.AnswerTooLarge):
            _post(server.url_stt)


def test_error_status_is_an_answer() -> None:
    with FakeSpeechServer() as server:
        server.reply(STT_PATH, status=500, body={"error": "boom"})
        answer = _post(server.url_stt)
    assert answer.status == 500 and b"boom" in answer.body


@pytest.mark.parametrize(
    ("head", "step"),
    [
        (b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n", b"x"),  # a slow body
        (b"HTTP/1.1 200 OK\r\n", b"X-Slow: 1\r\n"),  # headers that never end
    ],
)
def test_one_deadline_for_everything(head: bytes, step: bytes) -> None:
    with trickle(head, step) as url:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            _post(url, timeout_s=1.0)
    assert time.monotonic() - started < 2.5


def test_short_body_is_not_an_answer() -> None:
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nabc"
    with trickle(head, None) as url, pytest.raises(http.client.HTTPException):
        _post(url)


def test_closed_port() -> None:
    with pytest.raises(OSError):
        _post(closed_port_url())


def test_https_path_checks_the_certificate() -> None:
    with FakeSpeechServer() as server, pytest.raises(OSError):
        _post(server.url_stt.replace("http:", "https:"))


def test_proxies_from_the_environment_are_ignored(monkeypatch) -> None:
    proxy = closed_port_url("")
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, proxy)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    with FakeSpeechServer() as server:
        assert _post(server.url_stt).status == 200
