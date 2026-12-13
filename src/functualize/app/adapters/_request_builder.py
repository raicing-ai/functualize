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

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from functualize._types.run_request import (
    RunRequest,
    RunSurface,
    current_interaction,
    resolve_interaction,
)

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


def build_request(
    job_name: str,
    *,
    kwargs: Mapping[str, Any],
    group_option_values: Mapping[str, Any] | None = None,
    workflow_scope_id: str | None = None,
    prompt_gates: bool | None = None,
    output_format: str | None = None,
    force: bool | None = None,
    run_tags: Mapping[str, str] | None = None,
    surface: RunSurface,
    app: object = None,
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
    # The interaction grant is resolved here, with the format, so the door
    # opens the run's surface from this very request (stream and lineage) and
    # hands the same request to the engine, which re-applies the same rule.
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
        output_format=(
            str(ambient.get("output_format", "auto") or "auto")
            if output_format is None
            else output_format
        ),
        force=bool(ambient.get("force", False)) if force is None else force,
        run_tags=MappingProxyType(
            dict((ambient.get("run_tags") if run_tags is None else run_tags) or {})
        ),
    )
    return resolve_interaction(request, ambient=current_interaction())
