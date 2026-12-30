from __future__ import annotations

import threading

import pytest
from agentctl_core.kernel.clock import FakeClock

from actl_voice.health import Health
from actl_voice.slots import Busy, PrioritySlots


def test_unreachable_is_down_for_a_minute() -> None:
    clock, seen = FakeClock(), []
    health = Health(clock, on_change=seen.append)
    health.unreachable()
    assert health.down_s() == 60
    health.unreachable()
    clock.advance(61)
    assert health.down_s() == 0
    assert seen == [False]
    health.unreachable()  # down again after it was thought up
    assert seen == [False, False]


def test_two_timeouts_within_the_window() -> None:
    clock = FakeClock()
    health = Health(clock)
    health.timed_out()
    assert health.down_s() == 0
    clock.advance(31)
    health.timed_out()
    assert health.down_s() == 0
    clock.advance(29)
    health.timed_out()
    assert health.down_s() == 60


def test_ok_clears_and_tells() -> None:
    clock, seen = FakeClock(), []
    health = Health(clock, on_change=seen.append)
    health.ok()
    health.timed_out()
    health.ok()
    health.timed_out()
    assert health.down_s() == 0 and seen == []
    health.unreachable()
    health.ok()
    assert health.down_s() == 0 and seen == [False, True]


def _refused(slots: PrioritySlots, priority: str) -> bool:
    try:
        with slots.take(priority):
            return False
    except Busy:
        return True


def test_preview_never_takes_the_last_slot() -> None:
    slots = PrioritySlots(2, FakeClock())
    with slots.take("preview"):
        assert _refused(slots, "preview")
    assert _refused(PrioritySlots(1, FakeClock()), "preview")


def test_interactive_takes_the_last_and_the_third_is_busy() -> None:
    slots = PrioritySlots(2, FakeClock())
    with slots.take("interactive"), slots.take("interactive"):
        assert slots.in_use == 2
        assert _refused(slots, "interactive")
    assert slots.in_use == 0


def test_background_yields_to_people() -> None:
    clock = FakeClock()
    slots = PrioritySlots(2, clock)
    assert not _refused(slots, "background")
    with slots.take("interactive"):
        assert _refused(slots, "background")
    assert _refused(slots, "background")
    clock.advance(2.9)
    assert _refused(slots, "background")
    clock.advance(0.2)
    assert not _refused(slots, "background")
    with slots.take("background"):
        assert _refused(slots, "background")  # never the last slot
    assert not _refused(PrioritySlots(1, clock), "background")


def test_background_waits_for_its_turn() -> None:
    clock = FakeClock()
    slots = PrioritySlots(2, clock)
    got, waiting = threading.Event(), threading.Event()

    def background() -> None:
        waiting.set()
        with slots.take("background", wait_s=10):
            got.set()

    with slots.take("interactive"):
        thread = threading.Thread(target=background, daemon=True)
        thread.start()
        assert waiting.wait(5)
        assert not got.wait(0.4)
    assert not got.wait(0.4)  # still within the yield
    clock.advance(3)
    assert got.wait(5)
    thread.join(5)


def test_wait_ends_in_busy() -> None:
    slots = PrioritySlots(1, _Ticking())
    with slots.take("interactive"), pytest.raises(Busy), slots.take("interactive", wait_s=1):
        pass
    assert slots.in_use == 0


class _Ticking(FakeClock):
    """Every look at the clock takes half a second."""

    def monotonic(self) -> float:
        self.advance(0.5)
        return super().monotonic()
