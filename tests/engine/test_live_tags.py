"""The rules for tags that a run gets while it works, over a real run log.

How a job reaches them is in ``test_rc_tag.py``, and what its children get is in
``test_live_tags_children.py``.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

import pytest

from functualize._engine.recording.live_tags import LiveTags
from functualize._primitives.run_store import RunStore
from functualize._primitives.substrate import JsonFileSubstrate
from functualize._types.tags import RunTagError

LOGGER = "functualize.job.build"
WARNING = (
    "could not save the tags of this run yet; "
    "trying again with the next tag and at its end"
)


class FlakyLog(RunStore):
    """A real run log that can be switched off, and that counts its saves."""

    def __init__(self, substrate: Any) -> None:
        super().__init__(substrate)
        self.broken = False
        self.loud = 0
        self.saves = 0

    def set_live_tags(self, run_id: str, entries: Any) -> bool:
        self.saves += 1
        if self.broken:
            raise OSError("disk full")
        found = super().set_live_tags(run_id, entries)
        if self.loud:
            self.loud -= 1
            logging.getLogger(LOGGER).warning("the store is busy")
        return found


@pytest.fixture
def log(tmp_path: Path) -> FlakyLog:
    return FlakyLog(JsonFileSubstrate(tmp_path))


@pytest.fixture
def run_id(log: FlakyLog) -> str:
    return log.open_run({"job": "build", "tags": []})


@pytest.fixture
def live(log: FlakyLog, run_id: str) -> LiveTags:
    return LiveTags(log, run_id, logger=logging.getLogger(LOGGER))


def _saved(log: RunStore, run_id: str) -> list[tuple[str, str | None]]:
    record = log.get_run(run_id)
    assert record is not None
    return [(tag["name"], tag["value"]) for tag in record["tags"]]


def test_a_tag_is_saved_before_the_call_returns(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    live.add("quality=suspect")
    record = log.get_run(run_id)
    assert record is not None
    (entry,) = record["tags"]
    assert entry.pop("at").endswith("+00:00")
    assert entry == {"name": "quality", "value": "suspect", "from": "live"}


def test_tags_keep_their_order_and_one_call_saves_once(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    live.add("z", "a:1", 'note=a, "b" c')
    live.add("m")
    assert _saved(log, run_id) == [
        ("z", None),
        ("a", "1"),
        ("note", 'a, "b" c'),
        ("m", None),
    ]
    assert log.saves == 2
    assert live.texts() == ["z", "a=1", 'note=a, "b" c', "m"]


def test_a_tag_that_is_there_already_writes_nothing(
    live: LiveTags, log: FlakyLog
) -> None:
    live.add("quality=suspect")
    live.add("quality=suspect")
    live.add("quality:suspect", children=True)
    assert log.saves == 1


@pytest.mark.parametrize(
    ("tags", "message"),
    [
        ((), "rc.tag needs at least one tag"),
        (
            ("new", "quality=good"),
            "this run already added quality=suspect; a tag's value cannot change",
        ),
        (
            ("new", "quality"),
            "this run already added quality=suspect; a tag's value cannot change",
        ),
        (("new=1", "new=2"), "rc.tag gives 'new' two values: 1 and 2"),
        (("new", "new=2"), "rc.tag gives 'new' two values: none and 2"),
        (("new", 3), "rc.tag: a run tag must be a string."),
        (("new", "x="), "rc.tag 'x=': a run tag needs a value after '='."),
        (
            ("new", "func.job=x"),
            "rc.tag 'func.job=x': names that start with 'func.' belong to Functualize.",
        ),
        (
            ("new", *(f"t{n}" for n in range(31))),
            "a running job may add at most 32 tags",
        ),
    ],
)
def test_a_refused_call_changes_nothing(
    live: LiveTags, log: FlakyLog, run_id: str, tags: tuple[Any, ...], message: str
) -> None:
    live.add("quality=suspect")
    with pytest.raises(RunTagError) as caught:
        live.add(*tags, children=True)
    assert str(caught.value) == message
    assert _saved(log, run_id) == [("quality", "suspect")]
    assert live.passed_on() == {}
    assert log.saves == 1
    live.add("later")
    assert _saved(log, run_id) == [("quality", "suspect"), ("later", None)]


def test_thirty_two_tags_fit_and_one_of_them_again_is_fine(live: LiveTags) -> None:
    live.add(*(f"t{n}" for n in range(32)))
    live.add("t0", "t31")
    with pytest.raises(RunTagError, match="at most 32"):
        live.add("t32")


def test_threads_never_lose_each_others_tags(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    start = threading.Barrier(8)

    def work(worker: int) -> None:
        start.wait()
        for n in range(4):
            live.add(f"w{worker}.{n}")

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(name for name, _ in _saved(log, run_id)) == sorted(
        f"w{worker}.{n}" for worker in range(8) for n in range(4)
    )


def test_a_slow_save_cannot_undo_a_later_one(
    log: FlakyLog, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A save that had to wait writes the newest list, not the one it started with."""
    first_waits, second_saved = threading.Event(), threading.Event()
    save = log.set_live_tags

    def slow(run_id: str, entries: Any) -> bool:
        if threading.current_thread() is first:
            first_waits.set()
            second_saved.wait(5)
        return save(run_id, entries)

    monkeypatch.setattr(log, "set_live_tags", slow)
    live = LiveTags(log, run_id, logger=logging.getLogger(LOGGER))
    first = threading.Thread(target=live.add, args=("a",))
    first.start()
    assert first_waits.wait(5)
    live.add("b")
    assert _saved(log, run_id) == [("a", None), ("b", None)]
    second_saved.set()
    first.join(5)
    assert _saved(log, run_id) == [("a", None), ("b", None)]


def test_the_next_tag_also_saves_one_that_failed(
    live: LiveTags, log: FlakyLog, run_id: str, caplog: pytest.LogCaptureFixture
) -> None:
    log.broken = True
    live.add("a")
    live.add("b")
    log.broken = False
    live.add("a")  # nothing new, but something is missing
    assert _saved(log, run_id) == [("a", None), ("b", None)]
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [(r.name, r.getMessage()) for r in warnings] == [(LOGGER, WARNING)]


def test_the_end_of_the_run_saves_what_is_missing(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    log.broken = True
    live.add("a")
    log.broken = False
    live.finish()
    assert _saved(log, run_id) == [("a", None)]


def test_the_end_of_the_run_restores_what_another_writer_erased(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    """A writer that gave up on the lock can put back a copy without the tag."""
    live.add("a")
    log.set_live_tags(run_id, list)
    assert _saved(log, run_id) == []
    live.finish()
    assert _saved(log, run_id) == [("a", None)]


def test_after_the_end_no_tag_can_be_added(live: LiveTags, log: FlakyLog) -> None:
    live.finish()
    with pytest.raises(RunTagError) as caught:
        live.add("late")
    assert str(caught.value) == "this run has ended; a tag cannot be added any more"
    assert log.saves == 0


def test_a_run_that_is_not_in_the_log_warns_once(
    log: FlakyLog, caplog: pytest.LogCaptureFixture
) -> None:
    for run_id in (None, "run-gone"):
        caplog.clear()
        live = LiveTags(log, run_id, logger=logging.getLogger(LOGGER))
        live.add("a", children=True)
        live.add("b")
        live.finish()
        assert [r.getMessage() for r in caplog.records] == [WARNING]
        assert live.passed_on() == {"a": None}


class Tagging(logging.Handler):
    """A log handler that tags the run, itself or from a thread it waits for."""

    def __init__(self, live: LiveTags, *, in_thread: bool) -> None:
        super().__init__()
        self.live = live
        self.in_thread = in_thread
        self.waited_in_vain = False

    def emit(self, record: logging.LogRecord) -> None:
        if not self.in_thread:
            self.live.add("from-handler")
            return
        worker = threading.Thread(
            target=self.live.add, args=("from-handler",), daemon=True
        )
        worker.start()
        worker.join(5)
        self.waited_in_vain |= worker.is_alive()


@pytest.mark.parametrize("in_thread", [False, True])
@pytest.mark.parametrize("store", ["broken", "loud"])
def test_a_log_handler_may_add_a_tag(
    live: LiveTags,
    log: FlakyLog,
    run_id: str,
    caplog: pytest.LogCaptureFixture,
    store: str,
    in_thread: bool,
) -> None:
    """Our own messages and those of the store both reach handlers like this one."""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    handler = Tagging(live, in_thread=in_thread)
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    log.broken, log.loud = store == "broken", int(store == "loud")
    job = threading.Thread(target=live.add, args=("a",), daemon=True)
    try:
        job.start()
        job.join(20)
        assert not job.is_alive()
    finally:
        logger.removeHandler(handler)
    assert not handler.waited_in_vain
    assert live.texts() == ["a", "from-handler"]
    log.broken = False
    if store == "broken":
        live.finish()
    assert _saved(log, run_id) == [("a", None), ("from-handler", None)]


def test_a_store_that_always_warns_does_not_go_round_forever(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    handler = Tagging(live, in_thread=False)
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    log.loud = 100
    try:
        live.add("a")
    finally:
        logger.removeHandler(handler)
    assert log.saves == 2
    assert _saved(log, run_id) == [("a", None), ("from-handler", None)]


def test_a_log_handler_that_fails_does_not_fail_the_job(
    live: LiveTags, log: FlakyLog, caplog: pytest.LogCaptureFixture
) -> None:
    """Nor does it cost the warning, if it fails only on the details."""

    class Failing(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            raise OSError("disk full")

    caplog.set_level(logging.DEBUG, logger=LOGGER)
    handler = Failing()
    logger = logging.getLogger(LOGGER)
    logger.addHandler(handler)
    log.broken = True
    try:
        live.add("a")
    finally:
        logger.removeHandler(handler)
    assert live.texts() == ["a"]
    # The root's handler comes after the failing one, so it saw neither message.
    refuses_details = Failing()
    refuses_details.addFilter(lambda record: record.levelno == logging.DEBUG)
    again = LiveTags(log, "run-gone", logger=logger)
    logger.addHandler(refuses_details)
    try:
        again.add("a")
    finally:
        logger.removeHandler(refuses_details)
    assert [r.getMessage() for r in caplog.records] == [WARNING]


def test_a_string_that_prints_itself_is_read_as_plain_text(live: LiveTags) -> None:
    class Odd(str):
        def __format__(self, spec: str) -> str:
            raise AssertionError("code of the caller ran")

    live.add(Odd("a"), Odd("b=1"), children=True)
    assert live.texts() == ["a", "b=1"]
    assert {type(text) for text in live.passed_on()} == {str}
    with pytest.raises(RunTagError, match="cannot change"):
        live.add(Odd("b=2"))


def test_only_tags_given_for_children_are_passed_on(live: LiveTags) -> None:
    live.add("a", "b=1")
    assert live.passed_on() == {}
    live.add("b=1", "c", children=True)
    live.add("b=1")
    assert live.passed_on() == {"b": "1", "c": None}
