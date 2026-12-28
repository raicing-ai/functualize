"""Tags that a job adds to its own run while it works."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from functualize._types.tags import LIVE, MAX_TAGS, RunTagError, read_tag

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["LiveTagLog", "LiveTags"]


class LiveTagLog(Protocol):
    """Where the tags are saved. `RunStore` is the one that ships."""

    def set_live_tags(self, run_id: str, entries: Sequence[dict[str, Any]]) -> bool:
        """Save all live tags of a run; say whether the run is in the log."""
        ...


class LiveTags:
    """The live tags of one run, and those that its children get.

    There is one for each run, in the map of the run's own objects, next to its
    ``RunContext``. So every way to the run finds the same one.

    A value never changes once it is added. Saving is best effort, like every
    part of a run's record: each save writes all tags, so a later one also saves
    what an earlier one could not.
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
        self._unsaved = False
        self._warned = False
        self._ended = False
        #: Also held while saving. Otherwise a thread could save an older list
        #: over a newer one.
        self._lock = threading.Lock()

    def add(self, *tags: str, children: bool = False) -> None:
        """Add all of ``tags`` and save them, or refuse all of them.

        Raises:
            RunTagError: A tag is not valid, gives another value to a name that
                is there, is one too many, or the run has ended.
        """
        with self._lock:
            if self._ended:
                raise RunTagError("this run has ended; a tag cannot be added any more")
            given = self._checked(tags)
            now = datetime.now(UTC).isoformat()
            for name, value in given.items():
                if name not in self._entries:
                    self._entries[name] = {
                        "name": name,
                        "value": value,
                        "from": LIVE,
                        "at": now,
                    }
                    self._unsaved = True
            if children:
                self._for_children.update(given)
            warn, error = self._save()
        if warn:
            self._warn(error)

    def passed_on(self) -> dict[str, str | None]:
        """The tags for children that start now."""
        with self._lock:
            return dict(self._for_children)

    def texts(self) -> list[str]:
        """The tags as ``name`` or ``name=value``, in the order they were added."""
        with self._lock:
            return [_text(e["name"], e["value"]) for e in self._entries.values()]

    def finish(self) -> None:
        """End the run for tags, and save what is still missing."""
        with self._lock:
            self._ended = True
            warn, error = self._save()
        if warn:
            self._warn(error)

    def _checked(self, tags: Sequence[str]) -> dict[str, str | None]:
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
        for name, value in given.items():
            entry = self._entries.get(name)
            if entry is not None and entry["value"] != value:
                raise RunTagError(
                    f"this run already added {_text(name, entry['value'])}; "
                    "a tag's value cannot change"
                )
        if len(self._entries.keys() | given.keys()) > MAX_TAGS:
            raise RunTagError(f"a running job may add at most {MAX_TAGS} tags")
        return given

    def _save(self) -> tuple[bool, Exception | None]:
        """Save if something is missing; return whether to warn, and the error.

        It logs nothing itself: the lock is held, and a log handler may use
        this run's tags too.
        """
        if not self._unsaved:
            return False, None
        error: Exception | None = None
        try:
            if self._log is not None and self._run_id is not None:
                entries = list(self._entries.values())
                self._unsaved = not self._log.set_live_tags(self._run_id, entries)
        except Exception as exc:  # noqa: BLE001 - an observation is never worth a run
            error = exc
        if not self._unsaved or self._warned:
            return False, None
        self._warned = True
        return True, error

    def _warn(self, error: Exception | None) -> None:
        if error is not None:
            self._logger.debug("could not save live tags", exc_info=error)
        self._logger.warning(
            "could not save the tags of this run yet; "
            "trying again with the next tag and at its end"
        )


def _text(name: str, value: str | None) -> str:
    return name if value is None else f"{name}={value}"
