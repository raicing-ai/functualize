"""Lazy command construction from cached job metadata.

Builds click commands from cached JobDescriptor metadata without importing job
modules — module import is deferred until the user actually invokes the command.
This enables sub-50ms warm boot for ``func --help`` and ``func tui``.

Lives in the adapter layer (not ``_discovery``) alongside ``click_params.py``,
which owns the descriptor → ``click.Parameter`` construction. This module imports
``click`` only (no engine at module scope), preserving warm-boot's
import-light property. The CLI-free lazy machinery (LazyJobFunction,
_detect_config_class) stays in ``functualize._discovery.lazy_wrapper``.
"""

from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any

from functualize.app.adapters.click_params import (
    GrammarCommand,
    _GrammarContext,
    _GrammarTarget,
    _refused_job_command,
    _refused_parameter,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    import click

    from functualize._types.descriptors import JobDescriptor
    from functualize._types.run_request import RunSurface


def make_lazy_command(
    descriptor: JobDescriptor,
    app: Any,
    *,
    command_name: str | None = None,
    group_option_values: dict[str, Any] | None = None,
    surface: RunSurface,
    prompt_gates: bool | None = None,
    output_format: str | None = None,
    force: bool | None = None,
    _grammar_context: _GrammarContext | None = None,
    _grammar_start: tuple[str, ...] | None = None,
) -> click.Command:
    """Build a ``click.Command`` from cached schema — no module import needed.

    Construction does NOT trigger importlib.import_module(). The module is only
    imported when the returned command's callback is actually invoked.

    Args:
        descriptor: The cached job metadata describing the command signature.
        app: The FunctualizeApp instance (provides execution_engine).
        command_name: CLI command name if it differs from ``descriptor.name``
            (e.g. the bare function name for a grouped job).
        group_option_values: The mid-path group flags for this invocation
            (S6a). The adapter passes one **mutable** dict shared with the
            group nodes above this command: click parses a group's params
            before it resolves the sub-command, so the dict is filled by the
            time this callback runs. Baking the values in at construction
            time would freeze them empty.

    Returns:
        A ``click.Command`` whose callback materializes and runs the job on
        first invocation.
    """

    if (refused := _refused_parameter(app, descriptor.name)) is not None:
        return _refused_job_command(
            command_name or descriptor.name,
            descriptor.name,
            refused,
            descriptor.docstring or None,
        )

    def _run_with_group(
        kwargs: Mapping[str, Any],
        resolved_group_values: Mapping[str, Any] | None,
    ) -> Any:
        kw = dict(kwargs)
        from functualize._types.errors import JobMaterializationError

        if getattr(descriptor, "requires_tty", False):
            from functualize.app.adapters.surface_gate import (
                refuse_without_terminal,
            )

            refuse_without_terminal(descriptor.name)
        from functualize.app.adapters.click_params import (
            deliver_job_result,
            prelude_refusal,
        )
        from functualize.app.adapters.surface_gate import terminal_host

        engine = app.execution_engine
        try:
            engine.materialize_job(descriptor.name)
        except KeyError:
            from functualize._discovery.lazy_wrapper import _detect_config_class
            from functualize._types.descriptors import RegisteredJob

            try:
                module = importlib.import_module(descriptor.module_path)
            except Exception as exc:
                print(
                    f"Error: Failed to import module '{descriptor.module_path}': {exc}",
                    file=sys.stderr,
                )
                sys.exit(1)
            func = getattr(module, descriptor.func_name)
            engine.register_job(
                RegisteredJob(
                    name=descriptor.name,
                    function=func,
                    config_class=_detect_config_class(func),
                    group=getattr(descriptor, "group", None),
                    module_path=descriptor.module_path,
                    job_directory=getattr(descriptor, "job_directory", None),
                )
            )
        except JobMaterializationError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

        from functualize.app.adapters._request_builder import build_request

        with prelude_refusal():
            # The `--wf-*` family resolves here, inside the refusal mapping: it
            # can end the invocation (`--wf-status`/`--wf-show`) and it reads the
            # selected store, so a scope whose route cannot be read must map to
            # the usage exit both doors agree on.
            scope_id = None
            if getattr(descriptor, "workflow", None) is not None:
                from functualize.app.adapters.workflow_flags import (
                    apply_workflow_flags,
                )

                scope_id = apply_workflow_flags(app, descriptor.name, kw)
            if scope_id is None:
                scope_id = getattr(app, "_workflow_scope_id", None)

            request = build_request(
                job_name=descriptor.name,
                kwargs=kw,
                group_option_values=(
                    dict(resolved_group_values) if resolved_group_values else None
                ),
                workflow_scope_id=scope_id,
                surface=surface,
                prompt_gates=prompt_gates,
                output_format=output_format,
                force=force,
                app=app,
            )
            # Who owns the terminal for this run: a StdoutSurface zone (a `live:
            # Live` job, an eligible ambient construct, or an explicit STDOUT
            # preference), the inline prompt at an interactive terminal, or
            # nobody. Shared with the eager path and the TUI handoff through
            # `surface_gate.terminal_host`, so the doors cannot drift. The host
            # opens from the built request — its stream from the run's resolved
            # format, its push bound to the run's lineage — and the same request
            # goes to the engine (F3).
            with terminal_host(
                app,
                descriptor,
                request,
                uses_live=getattr(descriptor, "uses_live", False),
            ):
                result = engine.run(request)

        return deliver_job_result(result, descriptor.name, app)

    def lazy_wrapper(**kwargs: Any) -> Any:
        """Lazy command: materializes via the engine on first invocation."""
        return _run_with_group(kwargs, group_option_values)

    lazy_wrapper._run_grammar = _run_with_group  # type: ignore[attr-defined]

    from functualize._types.naming import CommandPath
    from functualize.app.utils import build_group_trie

    gctx = _grammar_context
    if gctx is None:
        trie = build_group_trie(
            [(getattr(descriptor, "group", None), descriptor.name, "job")],
            builtin=False,
        )
        gctx = _GrammarContext(
            app=app, trie=trie, jobs_by_path={descriptor.name: descriptor}
        )
    else:
        gctx.jobs_by_path.setdefault(descriptor.name, descriptor)
    gctx.runners[descriptor.name] = _run_with_group
    start = (
        _grammar_start
        or CommandPath.of(getattr(descriptor, "group", None), descriptor.name).segments
    )
    target = _GrammarTarget(
        context=gctx,
        start=start,
        job_name=descriptor.name,
        group_option_values=group_option_values,
        surface=surface,
        prompt_gates=prompt_gates,
        output_format=output_format,
        force=force,
    )
    return GrammarCommand(
        name=command_name or descriptor.name,
        target=target,
        callback=lazy_wrapper,
        help=descriptor.docstring or None,
    )
