"""One builder for the ``RunRequest`` both click constructors emit.

``click_params.build_job_engine_callback`` (eager, from a live signature) and
``lazy_command.make_lazy_command`` (lazy, from a cached descriptor) are two
dispatch paths that produce the same kind of thing — a click command whose
callback runs a job. ``pitfalls.md`` §23 is the scar from the last time they
disagreed: the eager path inspected its ``JobResult`` and the lazy path did
not, so cold boot and warm boot exited differently for the same failure.

This module is the same discipline applied one layer earlier: the request both
callbacks build is built here, once, so the eager and lazy paths cannot drift
on *what they ask for* any more than they can on *what they do with the answer*.
A test that runs one argv through both paths and compares the requests is the
second run ``pitfalls.md`` §23 demands ("run every end-to-end assertion twice —
the second run is a different code path").
"""

from __future__ import annotations

import contextlib
import getpass
import sys
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from functualize._types.enums import RunStatus
from functualize._types.exit_codes import exit_code_for_status
from functualize._types.interactivity import (
    PromptCollector,
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize._types.run_request import (
    CONSOLE_SURFACES,
    InputCollectorPort,
    RunRequest,
    RunSurface,
    current_interaction,
    resolve_interaction,
)

if TYPE_CHECKING:
    from functualize._types.tags import RunTags

# The default surface: the app's own CLI door (contracts.md §5). The eager
# path builds from a live signature and the lazy path from a cached
# descriptor, but the user typed the same command in both cases — one surface,
# not two.
#
# `func`'s own handlers build click commands too, and they are *not* this
# door: `func <job>`, `func <group> <job>` and `func <file.py>::<fn>` boot
# their own app first and each answer differently when something goes wrong.
# They pass their surface at build time (run-request/T11). It is a parameter
# rather than an attribute on the app because the door that knows the answer
# is the one constructing the command, and an attribute would be the eleventh
# deposit — which is what this feature exists to remove.
_DEFAULT_SURFACE: RunSurface = "app.cli"


def _click_obj(app_ref: object) -> Mapping[str, Any]:
    """The delivery inputs **this app's own callback** left on the click stack.

    The one legitimate ambient channel for a delivery input, and only because
    of the shape of the app's own CLI: its **root callback** parses ``--force``
    (and, after T13, ``--prompt-gates`` and ``--emit-format``) *after* the
    subcommands were already built, so it cannot hand them to the builder the
    way ``func``'s handlers do.

    This is not the deposit protocol coming back. A deposit lived on the
    **app** — a process-lifetime object — so two concurrent runs shared one
    answer and the kernel read an attribute the app was not obliged to have.
    A click context is created per invocation, torn down with it, and already
    carries this dict (``adapters/cli.py`` fills it in). Ambient in scope but
    not in lifetime.

    **``app_ref`` is required, and the identity check is the point.** This used
    to walk up the context stack and return the nearest dict, on the argument
    that a click context's *lifetime* is per-invocation. Lifetime was never the
    property that mattered — **ownership** is. ``CliAdapter.__call__`` does not
    register its own callback when the caller brings their own group
    (``register_callback`` defaults to ``not caller_owns_group``), so in an
    embedded app the walk-up finds **the host's** dict. A host storing its own
    globals there — the click idiom — silently drove functualize's run::

        host callback: ctx.obj = {"force": True, "output_format": "none", ...}
        REQ job=ping surface=app.cli force=True output_format=none prompt_gates=True

    The host never asked for any of that. ``force`` is a control input, and
    *"a door's identity and inputs are not the caller's to choose"* is the rule
    T15 invoked when it made ``request_for``'s parameters positional-only; it
    applies here verbatim. So a dict is trusted only when it carries the very
    app this run is for, which is what ``adapters/cli.py`` puts there under
    ``"app"``. Found by adversarial review (rre F10).

    Silent and defensive: outside click there is no context, and a caller that
    put something other than a dict in ``obj`` is not an error here.
    """
    try:
        import click

        ctx = click.get_current_context(silent=True)
    except Exception:  # pragma: no cover - click absent or no active context
        return {}
    while ctx is not None:
        if isinstance(ctx.obj, dict) and ctx.obj.get("app") is app_ref:
            return ctx.obj
        ctx = ctx.parent
    return {}


def _terminal_ok() -> bool:
    from functualize.app.adapters.surface_gate import has_interactive_tty

    return has_interactive_tty()


class _ConsoleHostCollector:
    """Run-scoped console host collector honoring TTY and machine stderr policy."""

    def __init__(self, *, output_format: str = "auto") -> None:
        self._output_format = output_format
        self._closed = False
        self._surface: PromptCollector | None = None

    def close(self) -> None:
        self._closed = True
        self._surface = None

    def collect(self, request: PromptRequest) -> PromptResponse:
        if self._closed or not _terminal_ok():
            return PromptResponse(value=None, source="cancelled")
        if self._surface is not None:
            return self._surface.collect(request)

        stream = sys.stderr if self._output_format != "auto" else sys.stdout
        prompt_text = request.question
        if request.choices:
            labels = ", ".join(getattr(c, "value", str(c)) for c in request.choices)
            prompt_text = f"{prompt_text} [{labels}]"
        prompt_line = f"{prompt_text}: "

        try:
            if request.intent == PromptIntent.SECRET_INPUT:
                raw = getpass.getpass(prompt_line, stream=stream)
            else:
                stream.write(prompt_line)
                stream.flush()
                raw = input()
        except (EOFError, KeyboardInterrupt):
            return PromptResponse(value=None, source="cancelled")

        if raw == "" and request.default is not None:
            return PromptResponse(value=request.default, source="default")
        if request.intent in (
            PromptIntent.CONFIRM_DESTRUCTIVE,
            PromptIntent.CONFIRM_NEUTRAL,
            PromptIntent.CONFIRM_PROCEED,
            PromptIntent.ACKNOWLEDGE,
        ):
            lowered = raw.strip().lower()
            if lowered in {"y", "yes", "true", "1"}:
                return PromptResponse(value=True, source="user")
            if lowered in {"n", "no", "false", "0"}:
                return PromptResponse(value=False, source="user")
            if not lowered:
                return PromptResponse(value=bool(request.default), source="default")
        return PromptResponse(value=raw, source="user")


_HOST_COLLECTOR_SCOPE: ContextVar[
    tuple[object, str, list[_ConsoleHostCollector]] | None
] = ContextVar("functualize_host_collector_scope", default=None)


@contextlib.contextmanager
def host_collector_scope(app: object, *, output_format: str = "auto") -> Iterator[None]:
    """Bind a run-scoped host collector window and close any minted collector."""
    minted: list[_ConsoleHostCollector] = []
    token = _HOST_COLLECTOR_SCOPE.set((app, output_format, minted))
    try:
        yield
    finally:
        _HOST_COLLECTOR_SCOPE.reset(token)
        for collector in minted:
            collector.close()


def resolve_host_collector(
    app: object,
    *,
    surface: RunSurface,
    output_format: str = "auto",
    input_collector: InputCollectorPort | None = None,
    lineage: object = None,
) -> InputCollectorPort | None:
    """Return the owning host's run-scoped collector, or None off-TTY/non-console."""
    if input_collector is not None:
        return input_collector
    if surface not in CONSOLE_SURFACES and surface != "tui.shell":
        return None
    if not _terminal_ok():
        return None

    if app is not None and lineage is not None and output_format == "auto":
        from functualize._app.impl import pushed_surfaces

        for pushed, owner in reversed(pushed_surfaces(app)):
            if owner is lineage and _is_terminal_collector(pushed):
                return cast("InputCollectorPort", pushed)

    collector = _ConsoleHostCollector(output_format=output_format)
    scope = _HOST_COLLECTOR_SCOPE.get()
    if scope is not None:
        scope_app, _scope_fmt, minted = scope
        if app is None or scope_app is app:
            minted.append(collector)
    return collector


def _is_terminal_collector(surface: Any) -> bool:
    return (
        callable(getattr(surface, "collect", None))
        and getattr(getattr(surface, "_console", None), "is_terminal", False) is True
    )


@contextlib.contextmanager
def request_stdout_session(
    app: Any,
    descriptor: Any,
    request: RunRequest,
    *,
    enabled: bool,
    presentation: PromptCollector | None = None,
) -> Iterator[Any]:
    """Open the run's surface and bind its console collector for that lifetime.

    Yields the opened ``StdoutSurface``, or ``presentation`` when no surface is
    opened. A terminal surface — or the ``presentation`` a host attached for the
    run, such as the inline prompt — answers the run's console host collector
    for the window; the collector is closed when it ends.
    """
    collector = request.input_collector
    live_ctx: Any = contextlib.nullcontext(presentation)
    if enabled:
        with contextlib.suppress(ImportError):
            from functualize.ui import stdout_live_session

            live_ctx = stdout_live_session(app, descriptor, request=request)
    try:
        with live_ctx as surface:
            if isinstance(collector, _ConsoleHostCollector) and (
                (presentation is not None and surface is presentation)
                or _is_terminal_collector(surface)
            ):
                collector._surface = surface
            yield surface
    finally:
        if isinstance(collector, _ConsoleHostCollector):
            collector.close()


def build_request(
    job_name: str,
    *,
    kwargs: Mapping[str, Any],
    group_option_values: Mapping[str, Any] | None = None,
    workflow_scope_id: str | None = None,
    prompt_gates: bool | None = None,
    output_format: str | None = None,
    force: bool | None = None,
    run_tags: RunTags | None = None,
    surface: RunSurface,
    app: object = None,
    input_collector: InputCollectorPort | None = None,
) -> RunRequest:
    """Build the :class:`RunRequest` a click callback hands to the engine.

    Both the eager and lazy callbacks call this with the values they resolved
    (scope id, group flags, kwargs) so that the request — not the loose
    arguments — is what travels. ``surface`` defaults to ``app.cli`` and is
    overridden by whichever ``func`` handler built the command.

    The four **delivery inputs** — ``prompt_gates``, ``output_format``,
    ``force`` and ``run_tags`` — accept ``None`` meaning *not stated here*, in which case they
    come from :func:`_click_obj`. ``func``'s handlers state them, because they
    parsed the flags before building the command; the app's own root callback
    cannot, and puts them in ``ctx.obj`` instead. Until T12 both routes were
    one thing: an attribute written onto the app.

    Args:
        app: The app this run belongs to, so :func:`_click_obj` can refuse a
            ``ctx.obj`` that is not this app's. An embedded app runs under the
            **host's** click context, and a host's own globals were controlling
            ``force`` (rre F10). ``None`` trusts no ambient dict at all, which
            is the right answer for a caller with no app in hand.
    """
    ambient = (
        _click_obj(app)
        if prompt_gates is None
        or output_format is None
        or force is None
        or run_tags is None
        else {}
    )
    resolved_output_format = (
        str(ambient.get("output_format", "auto") or "auto")
        if output_format is None
        else output_format
    )
    request = RunRequest(
        job_name=job_name,
        surface=surface,
        kwargs=kwargs,
        group_option_values=group_option_values,
        workflow_scope_id=workflow_scope_id,
        prompt_gates=(
            bool(ambient.get("prompt_gates", False))
            if prompt_gates is None
            else prompt_gates
        ),
        output_format=resolved_output_format,
        force=bool(ambient.get("force", False)) if force is None else force,
        run_tags=MappingProxyType(
            dict((ambient.get("run_tags") if run_tags is None else run_tags) or {})
        ),
        input_collector=input_collector,
    )
    request = resolve_interaction(request, ambient=current_interaction())
    grant = request.interaction
    if input_collector is None and grant is not None and grant.terminal:
        collector = resolve_host_collector(
            app,
            surface=surface,
            output_format=resolved_output_format,
            lineage=grant.lineage,
        )
        if collector is not None:
            request = request.replace(input_collector=collector)
    return request


def execute_reduced_invocation(
    app: Any,
    name: str,
    reduced: Any,
    *,
    workflow_kwargs: Mapping[str, Any] | None = None,
    surface: RunSurface = "func.job",
    output_format: str | None = None,
    prompt_gates: bool | None = None,
    force: bool | None = None,
    run_tags: RunTags | None = None,
    on_start: Callable[[], None] | None = None,
    on_end: Callable[[], None] | None = None,
) -> int:
    """Execute a reduced command-grammar invocation through ``build_request``."""
    from functualize.app.adapters.click_params import (
        _refused_parameter,
        deliver_job_result,
        prelude_refusal,
    )
    from functualize.app.adapters.surface_gate import terminal_host
    from functualize.app.adapters.workflow_flags import apply_workflow_flags

    refused = _refused_parameter(app, name)
    if refused is not None:
        reason = (refused.reject_reason or "").rstrip(".")
        print(
            f"Error: job {name!r} cannot run: parameter {refused.name!r} was refused "
            f"at discovery. {reason}.",
            file=sys.stderr,
        )
        return int(exit_code_for_status(RunStatus.INVALID))

    descriptor = (
        app.get_job(name)
        if app is not None and callable(getattr(app, "get_job", None))
        else None
    )
    if on_start is not None:
        on_start()
    try:
        try:
            with prelude_refusal():
                scope_id: str | None = None
                if workflow_kwargs is not None:
                    scope_id = apply_workflow_flags(app, name, dict(workflow_kwargs))
                if scope_id is None:
                    scope_id = getattr(app, "_workflow_scope_id", None)

                resolved_fmt = output_format or "none"
                with host_collector_scope(app, output_format=resolved_fmt):
                    request = build_request(
                        job_name=name,
                        kwargs=dict(reduced.kwargs),
                        group_option_values=dict(reduced.group_option_values) or None,
                        workflow_scope_id=scope_id,
                        prompt_gates=prompt_gates,
                        output_format=output_format,
                        force=force,
                        run_tags=run_tags,
                        surface=surface,
                        app=app,
                    )
                    # The same door decision as the click paths and the TUI
                    # handoff (`surface_gate.terminal_host`): a StdoutSurface
                    # zone, the inline prompt, or nobody, for this run only.
                    with terminal_host(
                        app,
                        descriptor,
                        request,
                        uses_live=bool(getattr(descriptor, "uses_live", False)),
                    ):
                        result = app.execution_engine.run(request)
                deliver_job_result(result, name, app)
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else 0
    finally:
        if on_end is not None:
            on_end()
    return 0
