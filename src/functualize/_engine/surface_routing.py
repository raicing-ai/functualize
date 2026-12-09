"""Surface-stack routing: who receives events, and who answers prompts.

Two registries make up the routing state:

- ``app._surfaces`` — surfaces *registered* at boot (the TUI panel, flow-viz, a
  log writer). The base of the conceptual stack. App-level capabilities.
- ``app._surface_stack`` — surfaces *pushed* for the duration of one run's
  window (the run's ``StdoutSurface``, a job-owned ``TextualApp`` during an
  EXCLUSIVE window, the TUI panel's live zone). Each entry is bound to the
  lineage of the run that pushed it (``_app.impl.pushed_surfaces``).

Events fan out to every surface, **except** while an exclusive (terminal-owning)
window is active: then only the top exclusive surface and headless surfaces
(``needs_terminal`` False — log files, MCP progress, test recorders) receive, so
a job that owns the screen is not fighting the TUI panel or flow-viz for the
cursor. Fan-out is app-wide: events carry no run identity.

Prompts route to exactly one *eligible* collector for the asking run (contracts
C7): pushed surfaces of the run's own lineage, top first; then registered
collectors; then the kernel fallback built on the run's terminal pair. A
terminal-dependent collector is eligible only when the run's interaction grant is
terminal-eligible, both streams of the run's pair are TTYs (stdin + stdout, or
stdin + **stderr** under ``json``/``ndjson``), and — under a machine format — it
shows that it presents on stderr (``prompt_output``). Every terminal-dependent
selection comes back wrapped so its collection runs inside the app's terminal
owner: validate → claim or busy → collect → release.
"""

from __future__ import annotations

import sys
from typing import IO, TYPE_CHECKING, Any

from functualize._primitives import prompt_answers
from functualize._types.interactivity import (
    PromptCollector,
    Surface,
    needs_terminal,
)
from functualize._types.run_request import is_machine_format

if TYPE_CHECKING:
    from functualize._types.interactivity import PromptRequest, PromptResponse
    from functualize._types.run_request import RunRequest

__all__ = ["active_collector", "active_live_zone", "iter_fanout_surfaces"]


def _is_live_zone(surface: object) -> bool:
    """A surface that can host live constructs (has ``add`` and ``panel``)."""
    return callable(getattr(surface, "add", None)) and callable(
        getattr(surface, "panel", None)
    )


def _pushed(app: Any, request: RunRequest | None) -> list[Any]:
    """Pushed surfaces visible to ``request``, top of the stack first.

    With a request, only entries bound to its lineage (by identity). Without one
    the selection is lineage-blind (``# TRANSITIONAL(T9.1)``).
    """
    stack = list(getattr(app, "_surface_stack", []))
    if request is None:
        return list(reversed(stack))
    lineage = request.interaction.lineage if request.interaction is not None else None
    lineages = [None] * len(stack) + list(getattr(app, "_surface_lineages", []))
    lineages = lineages[len(lineages) - len(stack) :]
    return [
        surface
        for surface, bound in reversed(list(zip(stack, lineages, strict=False)))
        if lineage is not None and bound is lineage
    ]


def active_live_zone(app: Any, request: RunRequest | None = None) -> Any | None:
    """Return the surface that should host ``request``'s ``Live`` constructs.

    Top-of-stack among surfaces pushed for the run's lineage wins (a job-owned
    app's own live zone, the run's ``StdoutSurface``), then the first registered
    live-capable surface. None in the kernel — ``Live`` then no-ops. A run never
    presents in another lineage's live zone.
    """
    for surface in _pushed(app, request):
        if _is_live_zone(surface):
            return surface
    for surface in getattr(app, "_surfaces", []):
        if _is_live_zone(surface):
            return surface
    return None


def iter_fanout_surfaces(app: Any) -> list[Surface]:
    """Return the surfaces that should receive an event, in delivery order.

    Registered surfaces first, then the pushed stack. While an exclusive
    terminal window is active, terminal-drawing surfaces other than the active
    one are skipped (they would corrupt the terminal the exclusive surface
    owns); headless surfaces always receive.
    """
    registered = [s for s in getattr(app, "_surfaces", []) if isinstance(s, Surface)]
    stacked = [s for s in getattr(app, "_surface_stack", []) if isinstance(s, Surface)]

    exclusive = [s for s in stacked if needs_terminal(s)]
    if not exclusive:
        return registered + stacked

    active_terminal = exclusive[-1]
    result: list[Surface] = []
    for surface in registered + stacked:
        if needs_terminal(surface) and surface is not active_terminal:
            continue
        result.append(surface)
    return result


def _isatty(stream: Any) -> bool:
    try:
        return bool(stream.isatty())
    except Exception:  # noqa: BLE001 — custom stream probes may raise anything
        return False


def _same_stream(stream: Any, target: Any) -> bool:
    """Whether ``stream`` writes to ``target`` (identity, or the same descriptor)."""
    if stream is None:
        return False
    if stream is target:
        return True
    try:
        return bool(stream.fileno() == target.fileno())
    except Exception:  # noqa: BLE001 — a stream without a descriptor is not stderr
        return False


class _Arbitrated:
    """A terminal-dependent collector answering inside the app's terminal owner.

    The busy rule for every terminal route in one place — the run's stdout
    surface, a registered terminal collector, a fresh fallback: a second
    terminal prompt while the owner is held resolves through the shared
    no-owner contract and never reads input the first one owns.
    """

    needs_terminal = True

    def __init__(self, inner: PromptCollector, owner: Any, stdin: IO[str]) -> None:
        self.inner = inner
        self._owner = owner
        self._stdin = stdin

    @property
    def prompt_output(self) -> Any:
        return getattr(self.inner, "prompt_output", None)

    def collect(self, request: PromptRequest) -> PromptResponse:
        prompt_answers.validate_request(request)
        with self._owner.claim(self._stdin) as state:
            reason = self._owner.refusal_reason(state)
            if reason is not None:
                return prompt_answers.no_owner(request, reason)
            return self.inner.collect(request)


def active_collector(
    app: Any, request: RunRequest | None = None
) -> PromptCollector | None:
    """Return the one collector that should answer ``request``'s prompts.

    Resolution (contracts C7, ADR-001 order): the topmost eligible surface
    pushed for the run's lineage, else the first eligible registered collector,
    else the kernel fallback on the run's terminal pair. None when nothing is
    eligible — the caller resolves the prompt through the no-owner contract.

    ``request=None`` keeps the lineage-blind, stdin+stdout selection
    (``# TRANSITIONAL(T9.1)``: then it means headless only).
    """
    from functualize._engine.capabilities.stdin_collector import StdinCollector

    if request is None:
        return _legacy_collector(app)

    grant = request.interaction
    machine = is_machine_format(request.output_format)
    pair_out = sys.stderr if machine else sys.stdout
    stdin = sys.stdin
    terminal = (
        grant is not None and grant.terminal and _isatty(stdin) and _isatty(pair_out)
    )
    owner = getattr(app, "_terminal_owner", None)

    def eligible(surface: object) -> bool:
        if not isinstance(surface, PromptCollector):
            return False
        if not needs_terminal(surface):
            return True
        if not terminal or owner is None:
            return False
        # Machine formats: stdout isolation is unconditional, so a terminal
        # collector must show that it presents on stderr.
        return not machine or _same_stream(
            getattr(surface, "prompt_output", None), sys.stderr
        )

    def selected(surface: PromptCollector) -> PromptCollector:
        if not needs_terminal(surface):
            return surface
        return _Arbitrated(surface, owner, stdin)

    for surface in _pushed(app, request):
        if eligible(surface):
            return selected(surface)
    for surface in getattr(app, "_surfaces", []):
        if eligible(surface):
            return selected(surface)
    if terminal and owner is not None:
        return _Arbitrated(StdinCollector(stdin, pair_out), owner, stdin)
    return None


def _legacy_collector(app: Any) -> PromptCollector | None:
    """The selection callers without a request still get, until T9.1.

    # TRANSITIONAL(T9.1): lineage-blind, stdin+stdout TTY probe, unarbitrated.
    """
    from functualize._engine.capabilities.stdin_collector import StdinCollector

    try:
        terminal_available = StdinCollector.is_available()
    except Exception:  # noqa: BLE001 — custom stream probes may raise anything
        terminal_available = False
    for surface in reversed(getattr(app, "_surface_stack", [])):
        if isinstance(surface, PromptCollector) and (
            terminal_available or not needs_terminal(surface)
        ):
            return surface
    for surface in getattr(app, "_surfaces", []):
        if isinstance(surface, PromptCollector) and (
            terminal_available or not needs_terminal(surface)
        ):
            return surface
    if terminal_available and StdinCollector.is_available():
        return StdinCollector()
    return None
