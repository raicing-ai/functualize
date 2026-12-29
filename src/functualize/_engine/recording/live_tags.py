"""Tags that a job adds to its own run while it works."""

from __future__ import annotations

import logging
import threading
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from functualize._types.tags import LIVE, MAX_TAGS, RunTagError, read_tag

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

__all__ = ["LiveTagLog", "LiveTags"]


class LiveTagLog(Protocol):
    """Where the tags are saved. `RunStore` is the one that ships."""

    def set_live_tags(
        self, run_id: str, entries: Callable[[], Sequence[dict[str, Any]]]
    ) -> bool:
        """Save all live tags of a run; say whether the run is in the log.

        ``entries`` is called when the log is ready to write, so that a save that
        had to wait still writes the newest list.
        """
        ...


class LiveTags:
    """The live tags of one run, and those that its children get.

    There is one for each run, in the map of the run's own objects, next to its
    ``RunContext``. So every way to the run finds the same one.

    A value never changes once it is added. Saving is best effort, like every
    part of a run's record: each save writes all tags, so a later one also saves
    what an earlier one could not.

    The lock guards only what is in memory. It is never held while a store or a
    logger works: both can call a log handler, and a handler may add a tag.
    """

    def __init__(
        self, log: LiveTagLog | None, run_id: str | None, *, logger: logging.Logger
    ) -> None:
        """Start without tags.

        Args:
            log: Where to save, or None when the run could not be recorded.
            run_id: The run in that log, or None for the same reason.
            logger: The job's own logger, for the one warning.
        """
        self._log = log
        self._run_id = run_id
        self._logger = logger
        self._entries: dict[str, dict[str, Any]] = {}
        self._for_children: dict[str, str | None] = {}
        #: How many of the entries are saved. They are only ever added.
        self._saved = 0
        self._warned = False
        self._ended = False
        self._lock = threading.Lock()
        #: Whether this thread is saving right now.
        self._here = threading.local()

    def add(self, *tags: str, children: bool = False) -> None:
        """Add all of ``tags`` and save them, or refuse all of them.

        Raises:
            RunTagError: A tag is not valid, gives another value to a name that
                is there, is one too many, or the run has ended.
        """
        given = _read(tags)
        with self._lock:
            if self._ended:
                raise RunTagError("this run has ended; a tag cannot be added any more")
            self._check(given)
            now = datetime.now(UTC).isoformat()
            for name, value in given.items():
                if name not in self._entries:
                    self._entries[name] = {
                        "name": name,
                        "value": value,
                        "from": LIVE,
                        "at": now,
                    }
            if children:
                self._for_children.update(given)
        self._save()

    def passed_on(self) -> dict[str, str | None]:
        """The tags for children that start now."""
        with self._lock:
            return dict(self._for_children)

    def texts(self) -> list[str]:
        """The tags as ``name`` or ``name=value``, in the order they were added."""
        with self._lock:
            return [_text(e["name"], e["value"]) for e in self._entries.values()]

    def finish(self) -> None:
        """End the run for tags, and save all of them once more.

        Also those that were saved: a writer that did not wait for the lock of
        the log can have put back an older copy since.
        """
        with self._lock:
            self._ended = True
            self._saved = 0
        self._save()

    def _check(self, given: dict[str, str | None]) -> None:
        for name, value in given.items():
            entry = self._entries.get(name)
            if entry is not None and entry["value"] != value:
                raise RunTagError(
                    f"this run already added {_text(name, entry['value'])}; "
                    "a tag's value cannot change"
                )
        if len(self._entries.keys() | given.keys()) > MAX_TAGS:
            raise RunTagError(f"a running job may add at most {MAX_TAGS} tags")

    def _save(self) -> None:
        """Save until nothing is missing, or warn once.

        A log handler can add a tag from inside a save. That tag is not saved
        there, but by the next round of the save that is going on.
        """
        if getattr(self._here, "saving", False):
            return
        self._here.saving = True
        error: Exception | None = None
        try:
            while self._is_missing():
                try:
                    if not self._save_once():
                        break
                except Exception as exc:  # noqa: BLE001 - never worth a run
                    error = exc
                    break
        finally:
            self._here.saving = False
        with self._lock:
            warn = self._saved < len(self._entries) and not self._warned
            self._warned = self._warned or warn
        if warn:
            self._warn(error)

    def _is_missing(self) -> bool:
        with self._lock:
            return self._saved < len(self._entries)

    def _save_once(self) -> bool:
        """Save the tags of this moment; return whether the run is in the log."""
        if self._log is None or self._run_id is None:
            return False
        written: list[dict[str, Any]] = []

        def newest() -> list[dict[str, Any]]:
            with self._lock:
                written[:] = self._entries.values()
            return written

        if not self._log.set_live_tags(self._run_id, newest):
            return False
        with self._lock:
            self._saved = max(self._saved, len(written))
        return True

    def _warn(self, error: Exception | None) -> None:
        # A handler that cannot write either must not fail the job, and one that
        # refuses the details must not cost the warning.
        if error is not None:
            with suppress(Exception):
                self._logger.debug("could not save live tags", exc_info=error)
        with suppress(Exception):
            self._logger.warning(
                "could not save the tags of this run yet; "
                "trying again with the next tag and at its end"
            )


def _read(tags: Sequence[str]) -> dict[str, str | None]:
    if not tags:
        raise RunTagError("rc.tag needs at least one tag")
    given: dict[str, str | None] = {}
    for text in tags:
        name, value = read_tag(text, where="rc.tag")
        if given.setdefault(name, value) != value:
            raise RunTagError(
                f"rc.tag gives '{name}' two values: "
                f"{given[name] or 'none'} and {value or 'none'}"
            )
    return given


def _text(name: str, value: str | None) -> str:
    return name if value is None else f"{name}={value}"
