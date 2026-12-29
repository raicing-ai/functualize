"""Direct-run StdoutSurface gate, shared by both CLI command paths.

A direct ``func <job>`` run registers a ``StdoutSurface`` (rich scrollback +
live zone) only when something will actually render into it:

- the job declares ``live: Live`` (its own constructs need a zone),
- a plugin registered an ambient construct eligible for the job, or
- an *explicit* STDOUT preference — the job's ``@surface_hint("stdout")`` or
  the ``tui.default_surface`` setting (incl. its
  ``FUNCTUALIZE_TUI_DEFAULT_SURFACE`` env override) — asks for the rich
  stdout branch.

With none of those, the gate is closed and plain ``func <job>`` output is
byte-identical to the pre-surface behavior. A PANEL preference is ignored
here: there is no TUI on a direct run, and we do not auto-launch one. The
``requires_tty`` capability floor is enforced by the callers *before* this
gate — an EXCLUSIVE job owns the terminal and gets no StdoutSurface.

Lives in the adapter layer so ``create_job_command`` (materialized path) and
``make_lazy_command`` (warm/lazy path) cannot drift apart.

:func:`terminal_host` is the **one door decision** every direct run makes —
cold dispatch, warm dispatch, and the inline TUI's STDOUT handoff — about who
owns the terminal for the run and therefore who answers its prompts (spec B2):

- the gate above is open → a ``StdoutSurface`` zone (H2);
- otherwise, at an interactive terminal → the inline Textual prompt (H1);
- otherwise → nothing, and a prompt takes the headless rung (H3).

Before it existed the TUI handoff carried a third copy with a narrower
predicate, so one job got two different collectors depending on the door.
"""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterator
from typing import Any

from functualize._types.functualize_settings import DEFAULT_SURFACE
from functualize.types import RenderSurface

__all__ = [
    "explicit_surface",
    "has_interactive_tty",
    "resolve_surface",
    "terminal_host",
    "wants_ambient",
    "wants_stdout_surface",
]


def has_interactive_tty() -> bool:
    """Return whether standard streams attach to an interactive terminal."""
    from functualize.app.utils import terminal_available

    return terminal_available()


def resolve_surface(
    *,
    requires_tty: bool,
    hint: str | None = None,
    setting: str | None = None,
    framework_default: RenderSurface = RenderSurface.PANEL,
) -> RenderSurface:
    """Resolve terminal ownership: hard TTY, hint, setting, then default.

    The caller enforces the terminal capability floor for EXCLUSIVE jobs.
    """
    if requires_tty:
        return RenderSurface.EXCLUSIVE
    return _parse_surface(hint) or _parse_surface(setting) or framework_default


def explicit_surface(
    hint: str | None, setting: str | None = None
) -> RenderSurface | None:
    """Resolve only explicit job and setting preferences, without a default."""
    return _parse_surface(hint) or _parse_surface(setting)


def _parse_surface(value: str | None) -> RenderSurface | None:
    """Parse a preference into a non-exclusive surface, or None."""
    try:
        surface = RenderSurface(value)
    except ValueError:
        return None
    return surface if surface is not RenderSurface.EXCLUSIVE else None


def wants_ambient(app: Any, descriptor: Any) -> bool:
    """Whether a plugin's ambient construct would render for this job.

    Kept tolerant: ambient rendering is an enhancement, so a failure to decide
    falls back to "no" rather than breaking the run.
    """
    try:
        from functualize.app.utils import has_eligible_ambient

        return has_eligible_ambient(app, descriptor)
    except Exception:
        return False


def wants_stdout_surface(app: Any, descriptor: Any, *, uses_live: bool) -> bool:
    """Decide whether a direct run should register a ``StdoutSurface``.

    Args:
        app: The FunctualizeApp (consulted for ambient-construct registry).
        descriptor: The JobDescriptor, or None when unavailable (legacy
            standalone-adapter paths) — hint/ambient checks then skip.
        uses_live: The job's ``live: Live`` marker (callers already have it
            from the signature or the cached descriptor).

    Returns:
        True when a surface should wrap the execution.
    """
    # The ladder's HARD rung comes first: a `tty: TTY` job resolves EXCLUSIVE, so
    # neither `live: Live`, an ambient construct nor a stdout preference may wrap
    # it in a surface that would fight the job for the terminal.
    if getattr(descriptor, "requires_tty", False):
        return False
    if uses_live or wants_ambient(app, descriptor):
        return True
    return _explicit_stdout_preference(app, descriptor)


def _explicit_stdout_preference(app: Any, descriptor: Any) -> bool:
    """True when hint or setting explicitly resolves to STDOUT.

    Best-effort: a settings-read failure must never break a run, so any
    exception collapses to "no preference".
    """
    try:
        hint = getattr(descriptor, "surface_hint", None)
        setting: str | None = None
        try:
            setting = app.settings.get(DEFAULT_SURFACE.name)
        except Exception:
            setting = None
        return explicit_surface(hint, setting) is RenderSurface.STDOUT
    except Exception:
        return False


def refuse_without_terminal(job_name: str) -> None:
    """Refuse a `tty: TTY` job when there is no terminal — one route, one code.

    Capability floor (`surface-architecture.md` §5): a job that owns the
    terminal cannot run where there is none, and refusing pre-flight with an
    actionable message beats corrupt output or a signal-handler traceback
    mid-run.

    **This existed twice**, once in each dispatch path, with the *same message*
    and **different exit codes** — `click_params.py` raised
    `SystemExit(ExitCode.REFUSED)` and `lazy_command.py` called `sys.exit(1)`.
    So the identical refusal of the identical job reported differently depending
    on whether the discovery cache happened to be warm. That is
    `contributor/reference/pitfalls.md` §23 exactly ("Cold boot exited 1, warm
    boot exited 0, for the same job and the same failure"), and it is why
    surface-request-parity/T4 asks for one route rather than merely one import.

    `REFUSED` is the correct code: nothing ran, and this is a pre-flight
    decision, not a job failure (T39 exit table).
    """
    import sys

    from functualize.types import ExitCode

    if has_interactive_tty():
        return
    print(
        f"Error: '{job_name}' needs an interactive terminal "
        f"(it declares `tty: TTY`). Run it from `func` at a real "
        f"TTY — it cannot run over a pipe, in CI, or under MCP.",
        file=sys.stderr,
    )
    raise SystemExit(ExitCode.REFUSED)


def _is_tty(stream: Any) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def _owns_terminal(request: Any) -> bool:
    """Whether ``request``'s run may prompt at an interactive terminal.

    The run's interaction grant must allow a terminal, and both streams of the
    run's pair must be TTYs: stdin with stdout — or, under ``--emit-format
    json`` / ``ndjson``, stdin with **stderr**: stdout is then the document and
    may be redirected to a file while the operator still answers at the
    terminal (spec B5, ADR-048). The router applies the same rule when the
    prompt is asked; this only decides whether a host is worth attaching.
    """
    from functualize._types.run_request import is_machine_format

    grant = getattr(request, "interaction", None)
    if grant is None or not grant.terminal:
        return False
    machine = is_machine_format(getattr(request, "output_format", None) or "auto")
    screen = sys.stderr if machine else sys.stdout
    return _is_tty(sys.stdin) and _is_tty(screen)


@contextlib.contextmanager
def terminal_host(
    app: Any, descriptor: Any, request: Any, *, uses_live: bool
) -> Iterator[Any]:
    """Attach who owns the terminal for one direct run; yield it, or ``None``.

    Args:
        app: The application whose surface stack the host is pushed onto.
        descriptor: The job about to run (None when unavailable).
        request: The run's request, interaction grant resolved. Its
            ``output_format`` picks the stream (stderr under ``json``/
            ``ndjson``) and its lineage binds the push, so the host answers
            only this run's prompts (ADR-048). The same object goes to the
            engine.
        uses_live: The job's ``live: Live`` marker.

    Decision, in order (spec B2 H1–H3):

    1. :func:`wants_stdout_surface` → a ``StdoutSurface`` zone, on stderr for a
       machine format. It is pushed off a terminal too, so a live job still
       prints its final state; its prompts then take the headless rung.
    2. :func:`_owns_terminal` → the inline Textual prompt
       (``functualize.ui.inline_prompt_session``). A ``tty: TTY`` job lands here:
       its prompts before ``tty.run`` are inline, and ``tty.run`` pushes the job
       app on top for its window.
    3. Otherwise nothing is pushed.

    Either way the run's console host collector (missing-input collection,
    ADR-049) presents through the attached host for the window and is closed
    when it ends. Without the ``[cli]`` extra nothing is pushed; prompts then
    fall to the kernel's stdin fallback or the headless rung.
    """
    from functualize.app.adapters._request_builder import request_stdout_session

    if wants_stdout_surface(app, descriptor, uses_live=uses_live):
        with request_stdout_session(app, descriptor, request, enabled=True) as zone:
            yield zone
        return
    if _owns_terminal(request):
        try:
            from functualize.ui import inline_prompt_session
        except ImportError:
            pass
        else:
            with (
                inline_prompt_session(app, request=request) as collector,
                request_stdout_session(
                    app, descriptor, request, enabled=False, presentation=collector
                ),
            ):
                yield collector
            return
    with request_stdout_session(app, descriptor, request, enabled=False):
        yield None
