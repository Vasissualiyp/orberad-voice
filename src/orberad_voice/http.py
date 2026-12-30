"""The network seam: every outgoing request of the plugin goes through `post()`.

No proxy from the environment, no redirect, a capped answer, and one deadline for the whole
exchange: a server that sends one byte now and then does not get more time.
"""

from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

CHUNK = 64 * 1024
MAX_RETRY_AFTER_S = 60


@dataclass(frozen=True)
class Answer:
    status: int
    content_type: str
    body: bytes
    retry_after: int = 0  # seconds the server asked to wait, capped; 0 = not named


def _seconds(value: str) -> int:
    """Retry-After in seconds; the form with a date is passed over."""
    value = value.strip()
    if not (value.isascii() and value.isdigit()):
        return 0
    return min(int(value[:6]), MAX_RETRY_AFTER_S)


class AnswerTooLarge(Exception):
    """The answer is longer than the caller accepts."""


class _Watch:
    """Shuts the connection down when the time is up, which ends whatever is blocked on it."""

    def __init__(self, seconds: float) -> None:
        self.expired = False
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def attach(self, sock: socket.socket) -> None:
        with self._lock:
            self._sock = sock
            if self.expired:
                self._shut()

    def cancel(self) -> None:
        self._timer.cancel()
        with self._lock:
            self._sock = None

    def _expire(self) -> None:
        with self._lock:
            self.expired = True
            self._shut()

    def _shut(self) -> None:
        if self._sock is not None:
            with contextlib.suppress(OSError):  # already closed
                self._sock.shutdown(socket.SHUT_RDWR)


def _watched(kind: type, watch: _Watch) -> Callable[..., Any]:
    """A connection factory whose sockets the watch knows."""

    def make(*args: Any, **kwargs: Any) -> Any:
        connection = kind(*args, **kwargs)
        connect = connection.connect

        def connect_and_attach() -> None:
            connect()
            watch.attach(connection.sock)

        connection.connect = connect_and_attach
        return connection

    return make


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any) -> None:
        return None  # urllib then raises HTTPError with the 3xx status


class _Http(urllib.request.HTTPHandler):
    def __init__(self, watch: _Watch) -> None:
        super().__init__()
        self.watch = watch

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_watched(http.client.HTTPConnection, self.watch), req)


class _Https(urllib.request.HTTPSHandler):
    def __init__(self, watch: _Watch) -> None:
        self.context = ssl.create_default_context()
        super().__init__(context=self.context)
        self.watch = watch

    def https_open(self, req: urllib.request.Request) -> Any:
        make = _watched(http.client.HTTPSConnection, self.watch)
        return self.do_open(make, req, context=self.context)


def _read(response: Any, watch: _Watch, max_answer: int) -> bytes:
    parts: list[bytes] = []
    size = 0
    while True:
        part = response.read1(CHUNK)
        if watch.expired:
            raise TimeoutError("the answer took too long")
        if not part:
            break
        size += len(part)
        if size > max_answer:
            raise AnswerTooLarge(f"more than {max_answer} bytes")
        parts.append(part)
    if getattr(response, "length", None):  # closed before Content-Length was reached
        raise http.client.IncompleteRead(b"")
    return b"".join(parts)


def post(
    url: str, body: bytes, headers: Mapping[str, str], *, timeout_s: float, max_answer: int
) -> Answer:
    """POST `body` to an http(s) URL. An HTTP error status is an Answer. Raises TimeoutError,
    OSError (cannot connect), http.client.HTTPException (broken answer) or AnswerTooLarge."""
    watch = _Watch(timeout_s)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect(), _Http(watch), _Https(watch)
    )
    # The scheme was checked by config.valid_url before the address got here.
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")  # noqa: S310
    try:
        try:
            response = opener.open(request, timeout=timeout_s)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            raw = _read(response, watch, max_answer)
            got = response.headers or {}
            wait = _seconds(got.get("Retry-After", ""))
            return Answer(response.status, got.get("Content-Type", ""), raw, wait)
    except (OSError, http.client.HTTPException) as error:
        if watch.expired or isinstance(getattr(error, "reason", None), TimeoutError):
            raise TimeoutError("the request took too long") from None
        raise
    finally:
        watch.cancel()
