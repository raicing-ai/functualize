"""What each Ctrl+C means, by the clock."""

from __future__ import annotations

import pytest

from functualize.ui._session.stop_policy import Press, StopPolicy


class Clock:
    now = 50.0

    def __call__(self) -> float:
        return self.now


def presses(*times: float) -> list[Press]:
    clock = Clock()
    policy = StopPolicy(clock)
    policy.run_started()
    out = []
    for at in times:
        clock.now = 50.0 + at
        out.append(policy.press())
    return out


def test_without_a_job_the_screen_gets_it():
    assert StopPolicy(Clock()).press() is Press.TO_SCREEN


@pytest.mark.parametrize(
    ("times", "last"),
    [
        ((0,), Press.CANCEL),
        ((0, 0.2), Press.REMIND),
        ((0, 0.999), Press.REMIND),
        ((0, 1.0), Press.FORCE),
        ((0, 1.2), Press.FORCE),
        (tuple(i / 30 for i in range(24)), Press.REMIND),  # held for 0.8 s
        (tuple(i / 30 for i in range(91)), Press.FORCE),  # held for 3 s
        ((0, 0.2, 0.4, 0.6, 0.8, 1.0), Press.FORCE),  # tapped by hand
    ],
)
def test_the_time_since_the_cancel_decides(times, last):
    result = presses(*times)
    assert result[0] is Press.CANCEL
    assert result[-1] is last
    assert result.count(Press.CANCEL) == 1


def test_the_next_run_starts_again():
    clock = Clock()
    policy = StopPolicy(clock)
    policy.run_started()
    policy.press()
    policy.run_ended()
    clock.now += 5
    assert policy.press() is Press.TO_SCREEN
    policy.run_started()
    assert policy.press() is Press.CANCEL
