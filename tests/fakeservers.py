"""Shared helpers of this plugin's tests: a slow server, a closed port, a configured client."""

from __future__ import annotations

import contextlib
import socket
import threading
from collections.abc import Iterator
from typing import Any

from orberad_voice import config
from orberad_voice.stt import SttClient
from orberad_voice.testing import FakeSpeechServer
from orberad_voice.tts import TtsClient


def closed_port_url(path: str = "/v1/audio/transcriptions") -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}{path}"


def _read_request(client: socket.socket) -> None:
    """Read one whole request: closing with part of it unread makes the kernel reset the
    connection, and the client would see that reset instead of the answer."""
    data = b""
    while b"\r\n\r\n" not in data:
        part = client.recv(65536)
        if not part:
            return
        data += part
    head, _, body = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(body) < length:
        part = client.recv(65536)
        if not part:
            return
        body += part


@contextlib.contextmanager
def trickle(head: bytes, step: bytes | None = b"x", every: float = 0.2) -> Iterator[str]:
    """A server that sends `head` at once and then `step` every `every` seconds, for ever; with
    no `step` it closes after `head`."""
    stop = threading.Event()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.1)

    def serve() -> None:
        while not stop.is_set():
            try:
                client, _ = listener.accept()
            except OSError:
                continue
            with client, contextlib.suppress(OSError):
                _read_request(client)
                client.sendall(head)
                while step is not None and not stop.wait(every):
                    client.sendall(step)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/"
    finally:
        stop.set()
        thread.join(5)
        listener.close()


def section(server: FakeSpeechServer, **extra: Any) -> dict[str, Any]:
    return {"stt_url": server.url_stt, "tts_url": server.url_tts, **extra}


def clients(
    file_section: dict[str, Any], ui: dict[str, Any] | None = None, **kwargs: Any
) -> tuple[SttClient, TtsClient]:
    """Both services, configured as the plugin configures them."""
    loaded = config.load(file_section, ui or {}, environ=kwargs.pop("environ", {}))
    assert not kwargs.pop("strict", True) or not loaded.problems, loaded.problems
    stt = SttClient(**kwargs)
    tts = TtsClient(**kwargs)
    stt.configure(loaded)
    tts.configure(loaded)
    return stt, tts
