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
        self.saves = 0

    def set_live_tags(self, run_id: str, entries: Any) -> bool:
        self.saves += 1
        if self.broken:
            raise OSError("disk full")
        return super().set_live_tags(run_id, entries)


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
    """The second thread has to wait, or the first would write its old list last."""
    first_is_saving, second_saved = threading.Event(), threading.Event()
    save = log.set_live_tags

    def slow(run_id: str, entries: Any) -> bool:
        if len(entries) == 1:
            first_is_saving.set()
            second_saved.wait(0.3)
            return save(run_id, entries)
        found = save(run_id, entries)
        second_saved.set()
        return found

    monkeypatch.setattr(log, "set_live_tags", slow)
    live = LiveTags(log, run_id, logger=logging.getLogger(LOGGER))
    first = threading.Thread(target=live.add, args=("a",))
    first.start()
    assert first_is_saving.wait(5)
    live.add("b")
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


def test_the_end_of_the_run_saves_what_is_missing_and_nothing_else(
    live: LiveTags, log: FlakyLog, run_id: str
) -> None:
    log.broken = True
    live.add("a")
    log.broken = False
    live.finish()
    assert _saved(log, run_id) == [("a", None)]
    assert log.saves == 2
    live.finish()
    assert log.saves == 2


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


def test_a_log_handler_may_add_a_tag(
    live: LiveTags, log: FlakyLog, caplog: pytest.LogCaptureFixture
) -> None:
    """Every message leaves after the lock is free, or this would never end."""
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    class Tagging(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            worker = threading.Thread(target=live.add, args=("from-handler",))
            worker.start()
            worker.join(5)
            assert not worker.is_alive()

    logger = logging.getLogger(LOGGER)
    handler = Tagging()
    logger.addHandler(handler)
    try:
        log.broken = True
        live.add("a")
    finally:
        logger.removeHandler(handler)
    assert live.texts() == ["a", "from-handler"]


def test_only_tags_given_for_children_are_passed_on(live: LiveTags) -> None:
    live.add("a", "b=1")
    assert live.passed_on() == {}
    live.add("b=1", "c", children=True)
    live.add("b=1")
    assert live.passed_on() == {"b": "1", "c": None}
