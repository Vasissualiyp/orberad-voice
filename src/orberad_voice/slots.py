"""A limited number of parallel requests, where a person waiting goes before background work."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

POLL_S = 0.25


class Busy(Exception):
    """No slot became free in time."""


class PrioritySlots:
    """ "interactive" takes any free slot; "preview" and "background" leave one free.
    "background" also waits until no interactive request has run for `yield_s`."""

    def __init__(self, total: int, clock: Any, *, yield_s: float = 3.0) -> None:
        self._total, self._clock, self._yield = total, clock, yield_s
        self._cond = threading.Condition()
        self._interactive = 0  # running or waiting
        self._last_interactive: float | None = None
        self.in_use = 0

    @contextmanager
    def take(self, priority: str, wait_s: float = 0.0) -> Iterator[None]:
        interactive = priority == "interactive"
        with self._cond:
            if interactive:
                self._note(+1)
            try:
                self._wait(priority, wait_s)
            except BaseException:
                if interactive:
                    self._note(-1)
                raise
            self.in_use += 1
        try:
            yield
        finally:
            with self._cond:
                self.in_use -= 1
                if interactive:
                    self._note(-1)
                self._cond.notify_all()

    def _note(self, change: int) -> None:
        self._interactive += change
        self._last_interactive = self._clock.monotonic()

    def _free_for(self, priority: str) -> bool:
        free = self._total - self.in_use
        if priority == "interactive":
            return free >= 1
        if priority == "preview":
            return free >= 2
        last = self._last_interactive
        quiet = last is None or self._clock.monotonic() - last >= self._yield
        return free >= min(2, self._total) and not self._interactive and quiet

    def _wait(self, priority: str, wait_s: float) -> None:
        deadline = self._clock.monotonic() + wait_s
        while not self._free_for(priority):
            left = deadline - self._clock.monotonic()
            if left <= 0:
                raise Busy
            self._cond.wait(min(POLL_S, left))
