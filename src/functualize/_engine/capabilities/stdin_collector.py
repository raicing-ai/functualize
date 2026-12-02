"""StdinCollector — the kernel's minimal, zone-less prompt collector.

The bottom of the resolution chain: with nothing else registered,
``rc.prompt_*()`` still works at an interactive terminal, backed by nothing
but :func:`input` and :func:`getpass.getpass`. This is the collector an
*embedder* gets — someone using ``FunctualizeApp`` with no CLI at all.

It is deliberately dumb. It has **no live zone**, so it is the one collector
that can never fight another writer for the cursor. The rich terminal
experience — a scrollback section plus an updateable bottom zone that also
hosts prompts — is the CLI's ``StdoutSurface`` (``functualize.ui``), which
registers itself and supersedes this fallback via normal registration order.
See ``contributor/adr/001-surface-architecture-collapse.md`` §2b.

Deliberately TTY-gated. When stdin/stdout is not a terminal — piped input,
CI, background jobs, MCP — :meth:`StdinCollector.is_available` returns False
and :func:`get_stdin_collector` returns None, so the caller keeps its
``default`` / ``InputNotAvailable`` behavior instead of blocking forever on a
read that will never come.

It is a :class:`PromptCollector` only, not a :class:`Surface`: it asks
questions and renders nothing. The presentation — wording, layout, the bounded
read that honours ``request.timeout`` — is
:class:`~functualize._primitives.plain_prompt.PlainPrompter`; the values are
``prompt_answers``'s, the table every presentation shares.

**Stateless, so not cached.** :func:`get_stdin_collector` returns a new
instance per call: a module-level cache would be global mutable state for an
object that holds none, and would outlive any window that asked for it.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from functualize._primitives.plain_prompt import PlainPrompter

if TYPE_CHECKING:
    from functualize._types.interactivity import PromptRequest, PromptResponse

__all__ = ["StdinCollector", "get_stdin_collector"]


class StdinCollector:
    """Minimal kernel PromptCollector over the plain prompt presentation.

    Only usable at an interactive terminal (see :meth:`is_available`). Callers
    must check :meth:`is_available` before dispatching to :meth:`collect`;
    ``collect`` itself does not re-check the TTY, keeping the guard testable in
    isolation.
    """

    @staticmethod
    def is_available() -> bool:
        """Return ``True`` only when both stdin and stdout are TTYs.

        The prompt half of the shared rule with ``_engine/stdin_reader``: a run
        blocks on a human or on data only when the human or the data is
        actually there. A non-interactive stdin never blocks a run — the reader
        resolves nothing instead of waiting on data that may never come, and
        this collector declines to prompt. Any failure probing the streams is
        treated as "not available".
        """
        try:
            return bool(sys.stdin.isatty() and sys.stdout.isatty())
        except (AttributeError, OSError, ValueError):
            return False

    # ─── PromptCollector protocol ────────────────────────────────────
    # This class has no handle_event: it is a collector, not a Surface.

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` on ``sys.stdin`` / ``sys.stdout``.

        Returns:
            A :class:`PromptResponse`. Ctrl-C, Ctrl-D or a stream that closes
            mid-read is ``cancelled``; an elapsed ``request.timeout`` is the
            default labelled ``timeout``. Never raises for either.
        """
        return PlainPrompter().ask(request)


def get_stdin_collector() -> StdinCollector | None:
    """Return a new :class:`StdinCollector` at an interactive terminal, else None.

    ``None`` when :meth:`StdinCollector.is_available` reports no terminal, so
    callers keep their non-TTY behaviour (the default, or
    ``InputNotAvailable``). A fresh instance per call: the collector is
    stateless, and a cached one would be module-level state (spec B7).
    """
    if not StdinCollector.is_available():
        return None
    return StdinCollector()
