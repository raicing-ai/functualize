"""Stop one run from another thread, without breaking what Functualize is doing.

A terminal host cancels a job that runs in a thread of its own. Python can raise
an exception in another thread, but it lands wherever that thread is, and that may
be the code that saves the run. So :class:`RunControl` opens a *window* around the
job's own body and asks for the exception only while no Functualize code runs
above it.

The exception arrives at once in a loop. In a call that waits, such as
``time.sleep``, it arrives when the call returns.

Stdlib only; no module-level mutable state.
"""

from __future__ import annotations

import ctypes
import os
import signal
import sys
import threading
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Literal

from functualize._types.errors import RunStopped

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable, Mapping
    from types import FrameType

__all__ = ["RunControl", "RunTree", "StopReason"]

StopReason = Literal["cancelled", "not_answered"]

_LOOK_EVERY = 0.002
"""Seconds between two looks at where the job's thread is."""


class _NotAnswered(RunStopped):
    """Python makes the exception it raises in a thread itself, from a class."""

    def __init__(self) -> None:
        super().__init__("not_answered")


_NotAnswered.__name__ = _NotAnswered.__qualname__ = "RunStopped"


class RunTree:
    """What a forced stop reaches: one run, and every run it started.

    A forced stop may not wait for a lock. Every step here is therefore one
    operation on a dict or a flag, which Python does not interrupt.
    """

    def __init__(self) -> None:
        self._commands: dict[int, tuple[subprocess.Popen[Any], str]] = {}
        self._frozen = False

    def freeze(self) -> None:
        """From now on nothing is saved, and no command starts."""
        self._frozen = True

    def may_save(self) -> bool:
        """Whether a result may still be saved."""
        return not self._frozen

    def wait_if_frozen(self) -> None:
        """Hold the calling thread for good once the process is about to end."""
        while self._frozen:
            time.sleep(1)

    def start(
        self, begin: Callable[[], subprocess.Popen[Any]], label: str
    ) -> subprocess.Popen[Any]:
        """Start a command and remember it. ``label`` names it in a message."""
        self.wait_if_frozen()
        process = begin()
        for key, (earlier, _) in list(self._commands.items()):
            if earlier.returncode is not None:
                self._commands.pop(key, None)
        self._commands[id(process)] = (process, label)
        if self._frozen:  # it started while the others were being killed
            self.kill()
            self.wait_if_frozen()
        return process

    def kill(self) -> tuple[int, list[str]]:
        """Send every running command the kill signal, and wait for none.

        Returns:
            How many signals were sent, and the labels of the commands that could
            not be sent one. A command that already ended counts as neither.
        """
        sent = 0
        failed: list[str] = []
        for process, label in list(self._commands.values()):
            if process.returncode is not None:
                continue
            try:
                if sys.platform == "win32":
                    process.kill()
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                continue
            except OSError:
                failed.append(label)
            else:
                sent += 1
        return sent, failed


class RunControl:
    """The way to stop one run, shared by its host, the engine and ``Shell``."""

    def __init__(self) -> None:
        self.tree = RunTree()
        # Reentrant: the exception can arrive in the job's thread right after it
        # took the lock, and that thread must then be able to take it again.
        self._lock = threading.RLock()
        #: The run's id, once it is recorded.
        self.run_id: str | None = None
        #: The result, once it is saved.
        self.saved: str | None = None
        self._reason: StopReason | None = None
        self._unanswered = False
        self._raised = False
        self._open = False
        self._thread = 0

    # ── The host ─────────────────────────────────────────────────────────

    @property
    def reason(self) -> StopReason | None:
        """Why the run is stopping, or None."""
        return self._reason

    @property
    def pending(self) -> bool:
        """Whether a stop was asked for and the job has not seen it yet."""
        return self._reason is not None and not self._raised

    @property
    def unanswered(self) -> bool:
        """Whether a question of this run could not be asked."""
        return self._unanswered

    def stop(self, reason: StopReason) -> bool:
        """Ask the job to stop. The first call counts; say whether this was it."""
        if reason == "not_answered":
            self._unanswered = True
        with self._lock:
            if self._reason is not None:
                return False
            self._reason = reason
        # Before the window opens there is nobody to watch: ``call`` looks for a
        # reason right after it opens it.
        if self._open:
            threading.Thread(
                target=self._raise_when_possible, name="functualize-stop", daemon=True
            ).start()
        return True

    # ── The job's thread ─────────────────────────────────────────────────

    def call(self, function: Callable[..., Any], kwargs: Mapping[str, Any]) -> Any:
        """Call the job's body; a stop can interrupt it only in here.

        The exception can still arrive just after the body ended. The body's own
        result or error counts then.
        """
        result: Any = None
        error: BaseException | None = None
        ended = False
        try:
            self._thread = threading.get_ident()
            self._open = True
            self.raise_if_stopped()
            try:
                result = function(**kwargs)
                ended = True
            except BaseException as exc:  # noqa: BLE001 - raised again below
                error = exc
            self._close()
        except RunStopped:
            self._close()
            if not ended and error is None:
                raise
        if error is not None:
            raise error
        return result

    def raise_if_stopped(self) -> None:
        """Raise the stop here if the job has not seen it yet."""
        if self._claim():
            raise RunStopped(self._reason or "cancelled")

    def checkpoint(self) -> None:
        """Called by a capability at a moment when it can be interrupted.

        A job that is nearly always inside Functualize leaves no moment for the
        other thread. Does nothing when Functualize itself made the call.
        """
        if self._reason is None or self._raised:
            return
        frame: FrameType | None = sys._getframe(1)
        # ``rc.log`` reaches ``Log`` through a module beside it.
        package = _module(frame).rpartition(".")[0]
        while frame is not None and _module(frame).rpartition(".")[0] == package:
            frame = frame.f_back
        if self._in_job(frame):
            self.raise_if_stopped()

    # ── Internals ────────────────────────────────────────────────────────

    def _claim(self) -> bool:
        """Whether the caller is the one that raises. True once for a run."""
        with self._lock:
            if self._reason is None or self._raised:
                return False
            self._raised = True
            return True

    def _close(self) -> None:
        """End the window and take back a request that has not arrived."""
        self._open = False
        with self._lock:
            _set_async(self._thread, None)

    def _in_job(self, frame: FrameType | None) -> bool:
        """Whether ``frame`` is the job's own code, or a library it called."""
        window = RunControl.call.__code__
        while frame is not None:
            if frame.f_code is window:
                return self._open
            if _is_functualize(frame):
                return False
            frame = frame.f_back
        return False

    def _job_is_at_home(self) -> bool:
        return self._in_job(sys._current_frames().get(self._thread))

    def _raise_when_possible(self) -> None:
        """Watch the job's thread until it is in its own code, then raise there."""
        while self._open and not self._raised:
            if self._try_to_raise():
                return
            time.sleep(_LOOK_EVERY)

    def _try_to_raise(self) -> bool:
        if not self._lock.acquire(timeout=1):
            return True  # the job's thread keeps it: the body has ended
        try:
            if self._raised:
                return True
            if not self._job_is_at_home():
                return False
            _set_async(
                self._thread,
                RunStopped if self._reason == "cancelled" else _NotAnswered,
            )
            # Python may have let the job go on between the look and the request.
            if not self._job_is_at_home():
                _set_async(self._thread, None)
                return False
            self._raised = True
            return True
        finally:
            self._lock.release()


def _module(frame: FrameType | None) -> str:
    return str(frame.f_globals.get("__name__", "")) if frame else ""


def _is_functualize(frame: FrameType) -> bool:
    return _module(frame).partition(".")[0].startswith("functualize")


def _set_async(thread: int, exception: type[BaseException] | None) -> None:
    """Ask for ``exception`` in ``thread``, or take the request back.

    A CPython function. Elsewhere the stop arrives at a checkpoint or a question.
    """
    with suppress(AttributeError):
        ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(thread),
            ctypes.py_object(exception) if exception is not None else None,
        )
