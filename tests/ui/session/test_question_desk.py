"""One question, one outcome, whichever screen shows it."""

from __future__ import annotations

import threading
import time

import pytest

from functualize._primitives.run_control import RunControl
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize.types import RunStopped
from functualize.ui._session.question_desk import Question, QuestionDesk

YES = PromptResponse(value=True, source="user")
NO = PromptResponse(value=False, source="user")


class Clock:
    now = 10.0

    def __call__(self) -> float:
        return self.now


class Host:
    def __init__(self) -> None:
        self.shown: list[Question] = []
        self.withdrawn: list[Question] = []
        self.got = threading.Event()

    def show_question(self, question: Question) -> None:
        self.shown.append(question)
        self.got.set()

    def withdraw_question(self, question: Question) -> None:
        self.withdrawn.append(question)


class Asker(threading.Thread):
    """A job that asks one question."""

    def __init__(self, desk: QuestionDesk, control: RunControl, **request) -> None:
        super().__init__(daemon=True)
        self.outcome: object = None
        self._desk = desk
        self._request = PromptRequest(
            "Deploy?", PromptIntent.CONFIRM_NEUTRAL, **request
        )
        self.start()

    def run(self) -> None:
        try:
            self.outcome = self._desk.collect(self._request)
        except BaseException as exc:  # noqa: BLE001
            self.outcome = exc

    def result(self) -> object:
        self.join(5)
        assert not self.is_alive()
        return self.outcome


@pytest.fixture
def control() -> RunControl:
    return RunControl()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def desk(control, clock) -> QuestionDesk:
    return QuestionDesk(control, clock)


@pytest.fixture
def host() -> Host:
    return Host()


def asked(desk, control, host, **request) -> tuple[Asker, Question]:
    asker = Asker(desk, control, **request)
    assert host.got.wait(5)
    return asker, host.shown[-1]


def test_an_answer(desk, control, host):
    desk.attach(host)
    asker, question = asked(desk, control, host)
    assert desk.answer(host, question, YES)
    assert asker.result() is YES
    assert host.withdrawn == [question]


def test_a_question_between_two_screens_waits_for_the_next(desk, control, host):
    asker = Asker(desk, control)
    time.sleep(0.02)
    desk.attach(host)
    assert host.got.wait(5)
    assert len(host.shown) == 1
    assert desk.answer(host, host.shown[0], YES)
    assert asker.result() is YES


def test_only_the_ready_screen_answers(desk, control, host):
    desk.attach(host)
    asker, question = asked(desk, control, host)
    desk.detach()
    assert not desk.answer(host, question, NO)
    new = Host()
    desk.attach(new)
    assert new.shown == [question]
    assert not desk.answer(host, question, NO)
    assert desk.answer(new, question, YES)
    assert asker.result() is YES


def test_an_answer_to_an_earlier_question(desk, control, host):
    desk.attach(host)
    asker, first = asked(desk, control, host)
    desk.answer(host, first, YES)
    asker.result()
    host.got.clear()
    asker, second = asked(desk, control, host)
    assert not desk.answer(host, first, NO)
    assert desk.answer(host, second, YES)
    assert asker.result() is YES


class TestDeadline:
    def test_passes_between_two_screens(self, desk, control, clock, host):
        asker = Asker(desk, control, timeout=5, default=False)
        time.sleep(0.02)
        clock.now += 5
        response = asker.result()
        assert (response.value, response.source) == (False, "timeout")

    def test_a_late_answer_loses_before_the_job_noticed(
        self, control, clock, host, monkeypatch
    ):
        monkeypatch.setattr("functualize.ui._session.question_desk._WAKE_EVERY", 60)
        desk = QuestionDesk(control, clock)
        desk.attach(host)
        asker, question = asked(desk, control, host, timeout=5, default=False)
        time.sleep(0.02)
        clock.now += 5
        assert not desk.answer(host, question, YES)
        assert asker.result().source == "timeout"

    def test_an_answer_just_before_it_wins(self, desk, control, clock, host):
        desk.attach(host)
        asker, question = asked(desk, control, host, timeout=5, default=False)
        clock.now += 4.999
        assert desk.answer(host, question, YES)
        clock.now += 1
        assert asker.result() is YES


class TestCancel:
    def test_ends_an_open_question(self, desk, control, host):
        desk.attach(host)
        asker, question = asked(desk, control, host)
        control.stop("cancelled")
        assert not desk.answer(host, question, YES)
        outcome = asker.result()
        assert isinstance(outcome, RunStopped)
        assert outcome.reason == "cancelled"

    def test_hides_a_question_the_job_reaches_later(self, desk, control, host):
        desk.attach(host)
        control.stop("cancelled")
        assert isinstance(Asker(desk, control).result(), RunStopped)
        assert host.shown == []

    def test_shows_the_questions_of_its_cleanup(self, desk, control, host):
        desk.attach(host)
        control.stop("cancelled")
        Asker(desk, control).result()
        asker, question = asked(desk, control, host)
        assert desk.answer(host, question, YES)
        assert asker.result() is YES


class TestBrokenTerminal:
    @pytest.mark.parametrize("when", ["before", "during"])
    def test_never_uses_the_default(self, desk, control, host, when):
        desk.attach(host)
        if when == "before":
            desk.terminal_broken()
            asker = Asker(desk, control, default=True)
        else:
            asker, _ = asked(desk, control, host, default=True)
            desk.terminal_broken()
        outcome = asker.result()
        assert isinstance(outcome, RunStopped)
        assert outcome.reason == "not_answered"
        assert desk.unasked == "Deploy?"
        assert control.unanswered

    def test_nor_for_the_second_question(self, desk, control):
        desk.terminal_broken()
        for _ in range(2):
            outcome = Asker(desk, control, default=True).result()
            assert isinstance(outcome, RunStopped)
            assert outcome.reason == "not_answered"

    def test_a_deadline_from_before_stays(self, desk, control, clock, host):
        desk.attach(host)
        clock.now += 1
        asker, _ = asked(desk, control, host, timeout=5, default=False)
        clock.now += 5
        desk.terminal_broken()
        assert asker.result().source == "timeout"

    def test_a_repair_lets_the_next_host_ask(self, desk, control, host):
        desk.terminal_broken()
        desk.terminal_repaired()
        desk.attach(host)
        asker, question = asked(desk, control, host)
        assert desk.answer(host, question, YES)
        assert asker.result() is YES


def test_a_second_question_at_the_same_time_is_refused(desk, control, host):
    desk.attach(host)
    asker, question = asked(desk, control, host)
    assert isinstance(Asker(desk, control).result(), InputNotAvailable)
    assert Asker(desk, control, default=False).result().source == "default"
    desk.answer(host, question, YES)
    assert asker.result() is YES


def test_answer_deadline_and_cancel_at_once_give_one_outcome(host):
    seen = set()
    for _ in range(150):
        control, clock, host = RunControl(), Clock(), Host()
        desk = QuestionDesk(control, clock)
        desk.attach(host)
        asker, question = asked(desk, control, host, timeout=5, default=False)
        gate = threading.Barrier(3)
        accepted = []

        def late(clock=clock, gate=gate):
            gate.wait()
            clock.now += 5

        def cancel(control=control, gate=gate):
            gate.wait()
            control.stop("cancelled")

        def reply(desk=desk, question=question, host=host, gate=gate, a=accepted):
            gate.wait()
            a.append(desk.answer(host, question, YES))

        threads = [threading.Thread(target=t) for t in (late, cancel, reply)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        outcome = asker.result()
        assert accepted[0] == (outcome is YES)
        seen.add(type(outcome).__name__)
    assert seen
