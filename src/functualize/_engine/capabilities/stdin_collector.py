"""StdinCollector — the kernel's minimal, zone-less prompt collector.

The bottom of the resolution chain: with nothing else registered,
``rc.prompts`` still works at an interactive terminal. This is the collector
an *embedder* gets — someone using ``FunctualizeApp`` with no CLI at all — and
the one a direct ``func <job>`` run without a live zone gets.

It is deliberately dumb. It has **no live zone**, so it is the one collector
that can never fight another writer for the cursor. The rich terminal
experience — a scrollback section plus an updateable bottom zone that also
hosts prompts — is the CLI's ``StdoutSurface`` (``functualize.ui``), which
supersedes this fallback for the run that opened it.
See ``contributor/adr/001-surface-architecture-collapse.md`` §2b.

It owns no meanings of its own. Presentation and answers are the shared plain
presenter (:class:`~functualize._primitives.plain_prompt.PlainPrompter`) and
its answer table, so this fallback, the stdout surface and the no-owner path
cannot disagree about what ``n``, Enter or Ctrl-D means. The streams are the
run's terminal pair, chosen per run by the router: stdin and stdout, or stdin
and **stderr** under a machine output format. ``prompt_output`` names the
stream questions are written to, which is how the router verifies the stream
compatibility of a terminal collector rather than trusting its type.

It is a :class:`PromptCollector` only, not a :class:`Surface`: it asks
questions and renders nothing.
"""

from __future__ import annotations

import sys
from typing import IO, TYPE_CHECKING

from functualize._primitives.plain_prompt import PlainPrompter

if TYPE_CHECKING:
    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["StdinCollector", "get_stdin_collector"]


class StdinCollector:
    """The kernel's fallback ``PromptCollector`` on one run's terminal pair.

    Args:
        stdin: Stream answers are read from; ``sys.stdin`` at call time when
            None.
        out: Stream questions are written to; ``sys.stdout`` at call time when
            None. The router passes ``sys.stderr`` under ``json``/``ndjson``.

    Callers must check eligibility before dispatching to :meth:`collect`;
    ``collect`` itself does not re-check the TTY, keeping the guard testable in
    isolation.
    """

    __slots__ = ("_out", "_stdin")

    def __init__(self, stdin: IO[str] | None = None, out: IO[str] | None = None):
        self._stdin = stdin
        self._out = out

    @property
    def prompt_output(self) -> IO[str]:
        """The stream this collector writes its questions to, for this run."""
        return self._out if self._out is not None else sys.stdout

    @staticmethod
    def is_available() -> bool:
        """Return ``True`` only when both stdin and stdout are TTYs.

        The prompt half of the shared rule with ``_engine/stdin_reader``: a run
        blocks on a human or on data only when the human or the data is
        actually there. Any failure probing the streams is treated as "not
        available".
        """
        try:
            return bool(sys.stdin.isatty() and sys.stdout.isatty())
        except Exception:  # noqa: BLE001 — custom streams may raise any ordinary error
            return False

    # ─── PromptCollector protocol ────────────────────────────────────
    # This class has no handle_event: it is a collector, not a Surface.

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` on this collector's streams through the shared presenter.

        Returns:
            The shared table's :class:`PromptResponse`. Ctrl-C, Ctrl-D or a
            stream that closes mid-read is ``cancelled``; an elapsed
            ``request.timeout`` is the default labelled ``timeout``.

        Raises:
            ValueError: the request is invalid (an unselectable choice default).
            InputNotAvailable: a required secret at a terminal that cannot hide
                it.
        """
        return PlainPrompter(self._stdin, self.prompt_output).ask(request)


def get_stdin_collector() -> StdinCollector | None:
    """Return a fresh :class:`StdinCollector` on stdin/stdout, or ``None``.

    # TRANSITIONAL(T5.1): the router builds the fallback itself on the run's
    # terminal pair and this helper is deleted. Until then it keeps today's
    # stdin+stdout gate. A fresh instance per call: there is no process-wide
    # collector to inherit a stream from.
    """
    if not StdinCollector.is_available():
        return None
    return StdinCollector()
