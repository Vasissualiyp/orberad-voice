"""Whether a speech server is worth asking: down for a while after it failed to answer."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


class Health:
    def __init__(
        self,
        clock: Any,
        *,
        down_s: float = 60.0,
        window_s: float = 30.0,
        on_change: Callable[[bool], None] | None = None,
    ) -> None:
        """`on_change(up)` is called when the server goes down and when it is back."""
        self._clock = clock
        self._down_for, self._window = down_s, window_s
        self._on_change = on_change
        self._lock = threading.Lock()
        self._until = 0.0
        self._marked = False  # told "down" and not yet "up"
        self._timeouts: list[float] = []

    def unreachable(self) -> None:
        with self._lock:
            now = self._clock.monotonic()
            changed = self._down(now)
        self._tell(changed, False)

    def timed_out(self) -> None:
        """One slow answer is nothing; two within the window mean down."""
        with self._lock:
            now = self._clock.monotonic()
            self._timeouts = [t for t in self._timeouts if now - t <= self._window]
            self._timeouts.append(now)
            changed = len(self._timeouts) >= 2 and self._down(now)
        self._tell(changed, False)

    def ok(self) -> None:
        with self._lock:
            changed, self._marked = self._marked, False
            self._until = 0.0
            self._timeouts.clear()
        self._tell(changed, True)

    def down_s(self) -> float:
        with self._lock:
            return max(0.0, self._until - self._clock.monotonic())

    def _down(self, now: float) -> bool:
        """Mark down (lock held); True when it was not down a moment ago."""
        changed = self._until <= now
        self._until = now + self._down_for
        self._marked = True
        self._timeouts.clear()
        return changed

    def _tell(self, changed: bool, up: bool) -> None:
        if changed and self._on_change is not None:
            self._on_change(up)
