"""Click-native command construction from cached parameter contracts.

Discovery decides each parameter's kind and shape. This module renders those
contracts as ``click.Parameter`` objects and composes them with the engine
callback into a ``click.Command``.

The module imports ``click`` only — never the execution engine at module
scope — so it preserves the warm/lazy-boot property that
``lazy_command.py`` also depends on (see tests/test_typer_isolation.py, now an
absence test). Engine imports are deferred into the callback body.

Public API:
- ``build_click_params()`` — signature + config model → ``list[click.Parameter]``
- ``build_job_engine_callback()`` — the DI/lifecycle wrapper (shared)
- ``create_job_click_command()`` — compose params + callback into a Command
- ``invoke_command_capturing()`` — run a command, capture + emit its return value
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import inspect
import logging
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

import click
from click.types import convert_type

from functualize._primitives.config_class_detection import detect_config_class
from functualize._types.enums import RunStatus
from functualize._types.exit_codes import ExitCode, exit_code_for_status
from functualize._types.flag_grammar import (
    accepted_spellings as _accepted_spellings,
)
from functualize._types.invocation import OccurrenceKind
from functualize._types.outcome import Family, is_failure, raised_by_job, report_line
from functualize._types.parameter_contract import (
    Container,
    ParameterContract,
    Scalar,
    ValueShape,
    Verdict,
)

if TYPE_CHECKING:
    from pydantic import BaseModel

    from functualize._types.descriptors import JobDescriptor
    from functualize._types.run_request import RunSurface
    from functualize.app.core import FunctualizeApp

logger = logging.getLogger(__name__)


#: The programmatic seam for an embedded host, deliberately kept.
#:
#: `app/commands.py` never threaded the CLI flag, so a `@workflow` with a
#: `Gate` on a `FunctualizeApp` blocked at exit 5 forever and the recorded input
#: was never read. `--scope-id` was written to close that; the flag is gone and
#: the seam is not, because removing it would re-open the hole for hosts that
#: set the attribute directly. **API-only, with no CLI spelling** — the CLI
#: addresses a scope with the post-command `--wf-resume`.
_APP_SCOPE_ATTR = "_workflow_scope_id"


def _declares_workflow(function: Any) -> bool:
    """True when a live function carries a ``@workflow`` declaration."""
    return getattr(function, "__functualize_workflow__", None) is not None


# ─── Small pure helpers ──


def _validate_short_flag(flag: str) -> bool:
    """A short flag is a single dash + exactly one ASCII letter (-v, -A)."""
    if len(flag) != 2 or flag[0] != "-":
        return False
    return flag[1].isascii() and flag[1].isalpha()


class _IsoParamType(click.ParamType):  # type: ignore[type-arg]
    """Parse an ISO-8601 string into ``date``/``datetime``/``time``.

    Click's ``convert_type`` falls back to calling the annotation itself, and
    ``date("2026-09-07")`` is ``TypeError: 'str' object cannot be interpreted
    as an integer`` — an internal-looking traceback for what is a plain usage
    mistake. ``click.DateTime`` is not a substitute: it returns a ``datetime``
    whatever was asked for, so a job annotated ``date`` would receive the wrong
    class.
    """

    def __init__(self, target: type) -> None:
        self._target = target
        self.name = target.__name__

    def convert(self, value: Any, param: Any, ctx: Any) -> Any:
        if isinstance(value, self._target):
            return value
        try:
            return self._target.fromisoformat(str(value))  # type: ignore[attr-defined]
        except ValueError:
            self.fail(
                f"{value!r} is not a valid ISO-8601 {self._target.__name__}", param, ctx
            )


_ISO_PARAM_TYPES: dict[Any, Any] = {
    _dt.date: _IsoParamType(_dt.date),
    _dt.datetime: _IsoParamType(_dt.datetime),
    _dt.time: _IsoParamType(_dt.time),
}


# ─── Contracts → click params: the one renderer ──────────────────────────────


def _shape_click_type(shape: ValueShape) -> Any:
    """Choose Click's parser from the discovery contract's value shape."""
    import decimal
    import uuid
    from pathlib import Path

    scalar = shape.scalar
    if scalar is Scalar.ENUM:
        return click.Choice([str(value) for value in shape.enum_values])
    if scalar is Scalar.TIMEDELTA:
        return _DurationParamType()
    if scalar in {Scalar.DATE, Scalar.DATETIME, Scalar.TIME}:
        return _ISO_PARAM_TYPES[
            {
                Scalar.DATE: _dt.date,
                Scalar.DATETIME: _dt.datetime,
                Scalar.TIME: _dt.time,
            }[scalar]
        ]
    py_type = {
        Scalar.STR: str,
        Scalar.INT: int,
        Scalar.FLOAT: float,
        Scalar.BOOL: bool,
        Scalar.PATH: Path,
        Scalar.UUID: uuid.UUID,
        Scalar.DECIMAL: decimal.Decimal,
        Scalar.SECRET_STR: str,
    }.get(scalar, str)
    return convert_type(py_type)


class _DurationParamType(click.ParamType):  # type: ignore[type-arg]
    name = "timedelta"

    def convert(self, value: Any, param: Any, ctx: Any) -> _dt.timedelta:
        if isinstance(value, _dt.timedelta):
            return value
        from pydantic import TypeAdapter, ValidationError

        if not isinstance(value, str) or not value.startswith("P"):
            self.fail(f"{value!r} is not a valid ISO-8601 duration", param, ctx)
        try:
            return TypeAdapter(_dt.timedelta).validate_python(value)
        except ValidationError:
            self.fail(f"{value!r} is not a valid ISO-8601 duration", param, ctx)


def render_click_params(
    contracts: Sequence[ParameterContract],
    *,
    config_names: frozenset[str] = frozenset(),
) -> list[click.Parameter]:
    """Render every Click command from the cached parameter decisions."""
    arguments: list[click.Parameter] = []
    options: list[click.Parameter] = []
    value_siblings = {
        contract.name
        for contract in contracts
        if contract.json_schema is not None and contract.verdict is not Verdict.INJECTED
    }
    for contract in contracts:
        cli = contract.cli
        shape = contract.shape
        if cli is None or shape is None:
            continue
        if contract.verdict not in {
            Verdict.ACCEPTED_FLAG,
            Verdict.ACCEPTED_POSITIONAL,
            Verdict.CONFIG_FIELD,
        }:
            continue
        click_type = _shape_click_type(shape)
        is_config = (
            contract.verdict is Verdict.CONFIG_FIELD or contract.name in config_names
        )
        multiple = cli.repeatable or shape.container in {
            Container.LIST,
            Container.TUPLE,
        }
        is_flag = shape.scalar is Scalar.BOOL and not multiple
        if cli.positional and not is_config:
            arguments.append(
                _make_argument(
                    contract.name,
                    click_type,
                    required=contract.required or cli.variadic,
                    default=None if contract.required else contract.default_json,
                    nargs=-1 if cli.variadic else 1,
                )
            )
            continue
        spellings = _accepted_spellings(
            contract, value_siblings, from_config=contract.name in config_names
        )
        if not spellings:
            continue
        long = spellings[0]
        negative = cli.negative if cli.negative and cli.negative in spellings else None
        if cli.short and not _validate_short_flag(cli.short):
            raise ValueError(f"Invalid short flag {cli.short!r} for {contract.name!r}")
        decls = [f"{long}/{negative}" if negative else long]
        if cli.short and cli.short in spellings:
            decls.append(cli.short)
        decls.append(contract.name)
        required = contract.required and not (is_flag or is_config or cli.stdin)
        default = None if is_config or cli.stdin else contract.default_json
        if is_flag and contract.required:
            default = False
        kwargs: dict[str, Any] = {
            "type": click_type,
            "required": required,
            "is_flag": is_flag,
            "multiple": multiple,
            "hidden": cli.hidden,
            "envvar": cli.envvar,
            "help": (
                _config_field_help(
                    contract.description,
                    required=contract.required,
                    default=contract.default_json,
                )
                if is_config
                else contract.description or None
            ),
        }
        if not required:
            kwargs["default"] = default
        if multiple:
            kwargs["expose_value"] = False
            kwargs["callback"] = lambda c, p, v: (
                c.params.__setitem__(p.name, v)
                if p.name
                and c.get_parameter_source(p.name)
                is not click.core.ParameterSource.DEFAULT
                else v
            )
        options.append(click.Option(decls, **kwargs))
    return arguments + options


def build_click_params_from_fields(fields: Sequence[Any]) -> list[click.Parameter]:
    """The click parameters for field records, rendered from their contracts.

    Every caller holds ``FieldDescriptor`` records — a job's fields, a group's
    declared options, a TUI row copied from either — and each carries the
    contract discovery decided. A field without one has no rendering: there is
    no second rule to fall back on (D4), so it is refused by name.

    Raises:
        TypeError: A field carries no parameter contract.
    """
    if missing := [f.name for f in fields if getattr(f, "contract", None) is None]:
        raise TypeError(f"No parameter contract for field(s) {missing}")
    contracts = [field.contract for field in fields]
    config_names = frozenset(
        field.name for field in fields if getattr(field, "from_config_model", False)
    )
    return render_click_params(contracts, config_names=config_names)


def _config_field_help(description: str, *, required: bool, default: Any) -> str:
    """Annotate a config field's help with ``[required]`` / ``[default: X]``.

    Click's own ``show_default`` cannot do this: the option carries
    ``default=None`` on purpose, so the real default has to be rendered as
    text or the user never sees it.
    """
    if required:
        return f"{description} \\[required]" if description else "\\[required]"
    if default is None or default is False:
        return description
    rendered = default.value if isinstance(default, Enum) else default
    return (
        f"{description} \\[default: {rendered}]"
        if description
        else f"\\[default: {rendered}]"
    )


# ─── Signature → click params ───────────────────────────────────────────────


def _make_argument(
    name: str,
    click_type: Any,
    *,
    required: bool,
    default: Any = None,
    nargs: int = 1,
    metavar: str | None = None,
) -> click.Argument:
    """Build a ``click.Argument``, omitting ``default`` when required.

    click has a sharp edge: a required argument constructed with an
    explicit ``default=None`` is silently *not* enforced (the callback runs with
    ``None``). Required arguments must therefore be built with no ``default`` at
    all so click's missing-argument check fires.
    """
    kwargs: dict[str, Any] = {"type": click_type, "nargs": nargs}
    if metavar is not None:
        kwargs["metavar"] = metavar
    if required:
        kwargs["required"] = True
    else:
        kwargs["required"] = False
        kwargs["default"] = default
    return click.Argument([name], **kwargs)


def build_click_params(
    function: Callable[..., Any],
    job_config_class: type[BaseModel] | None,
    *,
    apply_job_filter: bool = True,
) -> tuple[list[click.Parameter], type[BaseModel] | None, dict[str, Any]]:
    """A live function's click parameters, rendered from its contracts.

    Returns ``(params, resolved_config_class, stdin_markers)``. The contracts
    are the ones discovery would cache for the function, its config model's
    fields included, so the cold command and the warm one render one shape.
    ``apply_job_filter`` decides only whether a config model is detected.
    """
    from functualize._discovery.schema_extractor import extract_field_descriptors
    from functualize._primitives.parameter_contract import build_contracts

    if job_config_class is None and apply_job_filter:
        job_config_class = detect_config_class(function)
    contracts = list(build_contracts(function))
    if job_config_class is not None:
        # Discovery owns the schema's secret decision and clears secret defaults
        # from cached contracts. The live command must render those same
        # contracts, or its help leaks a schema-marked secret default.
        contracts.extend(
            descriptor.contract
            for descriptor in extract_field_descriptors(job_config_class)
            if descriptor.contract is not None
        )
    return (
        render_click_params(contracts),
        job_config_class,
        {},
    )


def _exit_quietly_on_broken_pipe() -> None:
    """Redirect stdout to ``/dev/null`` and exit 0 after a broken pipe.

    The redirect matters as much as the code: without it the interpreter's
    shutdown flush of ``sys.stdout`` prints "Exception ignored in: …" to
    stderr, which is exactly the noise the quiet exit exists to avoid.
    """
    import os

    with contextlib.suppress(OSError, ValueError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    raise SystemExit(0)


def _report_blocked(result: Any, command_path: str | None = None) -> None:
    """Explain a gate pause on stderr, tiered by log level (S5 T39).

    A blocked run is the one outcome a *script* most needs to act on, so the
    scope id and gate name stay at INFO: an agent greps them and drives ``func
    builtin workflow resume``. That is the machine-capture contract, and moving
    the token to DEBUG would defeat the reason it is on stderr at all.

    A human, though, does not want the full resume incantation every time a
    pipeline pauses — so the copy-paste command and the gate's input schema are
    DEBUG-only, and INFO points at them.
    """
    metadata = dict(getattr(result, "metadata", None) or {})
    gate = str(metadata.get("blocked_on") or metadata.get("blocked_reason") or "")
    scope = str(metadata.get("workflow_scope") or "")
    job_name = str(metadata.get("job_name") or getattr(result, "job_name", "") or "")

    where = f"gate {gate!r}" if gate else "a gate"
    in_scope = f" in scope {scope!r}" if scope else ""
    print(f"Blocked: {where}{in_scope} awaits input.", file=sys.stderr)

    # The resume commands are printed at **default** level, not behind
    # `--log-level DEBUG`. A blocked run is the one outcome a script most needs
    # to act on, and "re-run with a different flag to find out what to do" is
    # one indirection too many for the line a CI log carries.
    #
    # `argv[0]` rather than a literal `func`: on a `FunctualizeApp` entry point
    # the command is `./main.py`, and printing `func` sent readers to a CLI that
    # does not know about their project. The flag is spelled post-command for
    # the same reason — that is where a reader looks, and the pre-command form
    # is what the audit that found this got wrong twice.
    program = _program_name()
    answer = f"{program} builtin workflow answer"
    if scope and gate:
        print(f"  {answer} {scope} {gate} --input '{{…}}'", file=sys.stderr)
    else:
        print(
            f"  {answer} <scope> <gate> --input '{{…}}'  "
            f"(run `{program} builtin workflow list` to find the scope)",
            file=sys.stderr,
        )
    if scope and job_name and command_path:
        # One line that finishes the run, rather than one that starts another
        # attempt at it. `--scope-id` re-invoked the job and blocked again
        # unless the gate had been answered separately; `--wf-resume
        # --wf-input` answers and advances in the same command.
        #
        # This output is load-bearing now in a way it was not before: with no
        # pre-command flag to fall back on, "re-run the command you remember"
        # is gone, so exit 5 has to print the exact command that continues.
        print(
            f"  {program} {command_path} --wf-resume {scope} --wf-input '{{…}}'",
            file=sys.stderr,
        )

    if not logger.isEnabledFor(logging.DEBUG):
        return
    schema = metadata.get("gate_input_schema")
    if schema:
        print(f"  input schema: {schema}", file=sys.stderr)


def _program_name() -> str:
    """How the user actually invoked this process.

    A `FunctualizeApp` entry point is `./main.py`, not `func`, and telling its
    operator to run `func …` sends them to a CLI that does not know about their
    project at all.
    """
    import os

    argv0 = sys.argv[0] if sys.argv else ""
    if not argv0:
        return "func"
    base = os.path.basename(argv0)
    return base or "func"


# ─── Engine callback (shared with adapters/cli.py's create_job_command) ─────


def build_job_engine_callback(
    name: str,
    function: Callable[..., Any],
    job_config_class: type[BaseModel] | None,
    app: FunctualizeApp | None,
    *,
    uses_live: bool,
    requires_tty: bool,
    group_option_values: dict[str, Any] | None = None,
    workflow_scope_id: str | None = None,
    surface: RunSurface,
    prompt_gates: bool | None = None,
    output_format: str | None = None,
    force: bool | None = None,
    run_tags: Mapping[str, str] | None = None,
) -> Callable[..., Any]:
    """Build the DI/config/lifecycle callback a click command invokes.

    This is the ``wrapper``/``_engine_path`` closure lifted out of
    ``create_job_command`` so the lazy and eager construction paths share one
    execution body. click invokes it with every parameter as a keyword.

    ``group_option_values`` carries the group flags the dispatcher consumed
    *before* the job name (S6a). They are not click params of this command —
    position is what scopes them (D-d) — so they ride the closure rather than
    ``kwargs``, and the engine resolves them against the group, not the job.

    ``surface`` is the door that built this command. It stopped taking
    ``stdin_markers`` at run-request/T11: the callback no longer resolves
    stdin, ``engine.run()`` does, and it re-derives the markers from the job's
    own signature.

    ``prompt_gates``, ``output_format`` and ``force`` are the delivery inputs.
    ``None`` means "this door did not parse them" — the app's own root callback
    puts them in ``ctx.obj`` instead, because it runs after its subcommands were
    built. Until run-request/T12 both routes were the same thing: an attribute
    written onto the app object, which the kernel then read.
    """
    app_ref = app

    def _run_with_group(
        kwargs: Mapping[str, Any], resolved_group_values: Mapping[str, Any] | None
    ) -> Any:
        kw = dict(kwargs)
        if requires_tty:
            from functualize.app.adapters.surface_gate import refuse_without_terminal

            refuse_without_terminal(name)

        from functualize.app.utils import is_execution_engine

        engine = getattr(app_ref, "_execution_engine", None)
        if not is_execution_engine(engine):
            raise RuntimeError(
                f"Cannot execute job '{name}': no execution engine available. "
                "Ensure the app has been booted with an execution engine."
            )

        with prelude_refusal():
            scope_id = workflow_scope_id
            if _declares_workflow(function):
                from functualize.app.adapters.workflow_flags import (
                    apply_workflow_flags,
                )

                scope_id = apply_workflow_flags(app_ref, name, kw) or scope_id
            if scope_id is None:
                scope_id = getattr(app_ref, "_workflow_scope_id", None)

            from functualize.app.adapters.surface_gate import wants_stdout_surface

            _descriptor = (
                app_ref.get_job(name)
                if app_ref is not None and getattr(app_ref, "get_job", None)
                else None
            )
            live_ctx: Any = contextlib.nullcontext()
            if wants_stdout_surface(app_ref, _descriptor, uses_live=uses_live):
                with contextlib.suppress(ImportError):
                    from functualize.ui import stdout_live_session

                    live_ctx = stdout_live_session(app_ref, _descriptor)

            with live_ctx:
                from functualize.app.adapters._request_builder import build_request

                request = build_request(
                    job_name=name,
                    kwargs=kw,
                    group_option_values=(
                        dict(resolved_group_values) if resolved_group_values else None
                    ),
                    workflow_scope_id=scope_id,
                    surface=surface,
                    prompt_gates=prompt_gates,
                    output_format=output_format,
                    force=force,
                    run_tags=run_tags,
                    app=app_ref,
                )
                result = app_ref.execution_engine.run(request)  # type: ignore[union-attr]
        return deliver_job_result(result, name, app_ref)

    def wrapper(**kwargs: Any) -> Any:
        return _run_with_group(kwargs, group_option_values)

    wrapper._run_grammar = _run_with_group  # type: ignore[attr-defined]
    return wrapper


@contextlib.contextmanager
def prelude_refusal() -> Iterator[None]:
    """Turn a walk refused before it started into a clean line, not a traceback.

    Everything caught here is the same kind of answer — *this run cannot start,
    and no job ran* — raised from `WorkflowRunner.prelude`, which runs **before
    DI resolution and before any hook**. That is early enough that the refusal
    cannot travel on the event bus and never becomes a ``JobResult``: it
    arrives as an exception out of ``engine.run``.

    Two exit codes, because the *reasons* are two kinds:

    - **Usage (2)** — the operator's environment or arguments are wrong: an
      unreadable scope store, a scope that was cancelled.
    - **Refused (3)** — a *declared precondition for running the job* was not
      met: an agent step naming an executor nobody registered, or one whose
      executor cannot honour a capability the step requires. That is the
      distinction `_types/exit_codes.py` draws in its own words, and the reason
      `REFUSED` exists rather than falling back to `JOB_RAISED`, where it would
      be "indistinguishable from a job that ran and threw".

    The agent-step pair was missing until an adversarial review ran the CLI
    path: both errors derive from `Exception` and escaped to the process
    boundary as a full traceback with exit 1 — the exact code the table says a
    refusal must not use. `contracts.md` §5 had promised they "map to an exit
    code through F2's outcome module"; nothing mapped them.

    **Both execute call sites wrap themselves in this, or neither.** They are
    the cold and warm dispatch paths, and `deliver_job_result`'s own docstring
    records what happened the last time only one of them handled a case: "Cold
    boot exited 1, warm boot exited 0, for the same job and the same failure."
    That is `contributor/reference/pitfalls.md` §23 — two dispatch paths, one
    result-handling contract.
    """
    from functualize._types.errors import (
        AgentCapabilityRefusedError,
        AgentExecutorUnavailableError,
        NotifierUnavailableError,
    )
    from functualize.app.utils import ScopeCancelledError, ScopeStoreUnreadableError
    from functualize.app.vault import VaultEntryUnreadableError

    try:
        yield
    except (ScopeStoreUnreadableError, ScopeCancelledError) as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(ExitCode.USAGE) from exc
    except (
        AgentExecutorUnavailableError,
        AgentCapabilityRefusedError,
        # `workflow-graph-semantics`/T6, joining this arm rather than getting
        # its own: it is the same kind of answer — the declaration asked for
        # something no registration can supply, so nothing ran and nothing
        # failed. A refusal (3), not an error (1).
        NotifierUnavailableError,
        # `local-vault-access`, and found the same way the agent-step pair
        # above was: by running the CLI path rather than reading it. The vault
        # holds a value for this field and cannot open it, so the refusal is
        # raised during config resolution, which is outside the try that builds
        # a `JobResult` — it escaped to the process boundary as a ~20-frame
        # traceback with exit 1. The message it carries already names the three
        # commands that fix it, two of which need no key; burying that under
        # stack frames is the opposite of what it is for.
        VaultEntryUnreadableError,
    ) as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(ExitCode.REFUSED) from exc


def deliver_job_result(result: Any, name: str, app_ref: Any = None) -> Any:
    """Turn a ``JobResult`` into stdout, an exit code, or a return value.

    **The single place a run reaches the process boundary.** Both command
    constructors route here — the eager one built from a live signature and
    the lazy one built from a cached descriptor.

    That is not tidiness. The lazy (warm-boot) wrapper used to return its
    ``JobResult`` and inspect nothing, so on any second invocation of any job:

    - a job that raised exited **0**, silently, with the traceback swallowed;
    - a workflow blocked at a gate exited 0 instead of 5;
    - a refusal exited 0 instead of 3.

    Cold boot exited 1, warm boot exited 0, for the same job and the same
    failure. Every guarantee in the exit-code table — which exists to be
    scripted against — was true only on a project's first run.

    Args:
        result: The JobResult the engine returned.
        name: Job name, for the validation-error panel.
        app_ref: The app, for the same panel's config-source hints.

    Returns:
        ``result.return_value`` when the run finished normally.
    """
    if result.status is RunStatus.INVALID:
        # The call could not be bound to the job's declaration, and nothing ran
        # (B-26). It is a usage refusal like click's own: one line, exit 2,
        # never frames (pitfalls §25).
        _report_invalid(result.exception)
        raise SystemExit(exit_code_for_status(result.status)) from result.exception

    if result.exception is not None:
        # A downstream reader closing the pipe is not a job failure: the
        # engine catches *every* exception into JobResult, so a
        # BrokenPipeError raised inside the job would otherwise surface as
        # exit 1 rather than the quiet 0 a `| head -5` deserves (T39).
        if isinstance(result.exception, BrokenPipeError):
            _exit_quietly_on_broken_pipe()

        from pydantic import ValidationError as PydanticValidationError

        from functualize.types import MissingValueError

        if isinstance(result.exception, PydanticValidationError):
            from functualize.app.adapters.cli import _print_validation_error

            _print_validation_error(name, result.exception, app_ref)
            # A config/usage error, not the job raising (T39 exit table).
            raise SystemExit(ExitCode.USAGE) from result.exception

        # A value was missing and nothing could be asked (T45 / T-S6b-4).
        # Same class of failure as the ValidationError above — config, not
        # the job raising — so it takes the same code. Its message already
        # names the field and the environment variable that sets it, which
        # is the whole point of the typed error; printing it plainly beats a
        # traceback for the CI reader who has to act on it.
        if isinstance(result.exception, MissingValueError):
            click.echo(f"Error: {result.exception}", err=True)
            raise SystemExit(ExitCode.USAGE) from result.exception

        # The job's own exception is the job's answer, not a crash: one line,
        # the "job raised" code. Which exception *is* the job's own is decided
        # by the engine, by identity, at the one call that runs the body --
        # never guessed here from the exception's type or text. Anything else
        # keeps its traceback, because that is what a framework bug owes the
        # person reporting it.
        if _renders_as_job_error(result):
            click.echo(f"Error: {_job_error_line(result.exception)}", err=True)
            raise SystemExit(exit_code_for_status(result.status)) from result.exception

        raise result.exception

    # Every terminal status takes its code from the one table (D-6). Two of
    # them also have something to say first:
    #
    #  - a gate pause ran *successfully* and is resumable, so it gets its own
    #    code rather than sharing one with a refusal (D-a); without the message
    #    the run would look like a plain success to any caller;
    #  - a refusal must reach the boundary or the whole point is lost — a stage
    #    that declined to run because its declared inputs are not there would
    #    exit 0, and the pipeline after it would read that as "verified,
    #    nothing wrong". Silence plus exit 0 is precisely the false clean.
    #
    # The codes used to be hand-written next to those two messages, and every
    # other status fell through to `return result.return_value` — exit 0.
    # Nothing reaches that fall-through today (TIMEOUT and CANCELLED come only
    # from `Invoke.parallel`, never from a top-level run), so this changes no
    # observable exit code. What it removes is the trap: `_types/exit_codes.py`
    # describes itself as "the single RunStatus -> process exit-code mapping"
    # and warns that scattering SystemExit "is how that contract silently
    # drifts", and this was the scattering. It is the same shape as D7 — a rule
    # stated in two places, one of which quietly answered 0.
    # This surface is PROCESS: it ends a process with a code a shell reads.
    # The family answers; this site does not. What used to be here -- a
    # hand-written pair of branches deciding which statuses owe a message, next
    # to a table deciding the code -- was the scattering `_types/exit_codes.py`
    # warns about in its own docstring.
    # The module decides *which* statuses owe the caller a line. This surface
    # decides how to say it, because only this surface holds the result: which
    # gate, which scope, the resume incantation. A status the module later adds
    # to the owing set gets its generic sentence here for free rather than
    # silently saying nothing.
    if (line := report_line(result.status)) is not None:
        if result.status is RunStatus.BLOCKED:
            # The resume line names the *command path*, never the dotted
            # identity: `audit.audit-run` answers `No such command`, and a
            # literal-dot leaf (`tools.lint`) must not be split into two words.
            # The descriptor owns that spelling, so ask it rather than the name.
            descriptor = (
                app_ref.get_job(name)
                if app_ref is not None and callable(getattr(app_ref, "get_job", None))
                else None
            )
            _report_blocked(
                result,
                str(descriptor.command_path) if descriptor is not None else None,
            )
        elif result.status is RunStatus.REFUSED:
            _report_refused(result)
        else:
            print(line, file=sys.stderr)

    if not is_failure(result.status, family=Family.PROCESS):
        return result.return_value
    raise SystemExit(exit_code_for_status(result.status))


def _report_invalid(refusal: Any) -> None:
    """One ``Error:`` line for a refused call: the binder's reason, as click words it."""
    reason = getattr(refusal, "reason", None) or str(refusal or "") or "invalid call"
    click.echo(f"Error: {reason.rstrip('.')}.", err=True)


def _refused_parameter(app: Any, name: str) -> Any:
    """The first parameter discovery refused for this job, or None (DC-1 = B)."""
    lookup = getattr(app, "admitted_contracts", None)
    admitted = lookup(name) if callable(lookup) else None
    if not admitted:
        return None
    return next(
        (c for c in admitted.values() if c.verdict is Verdict.REJECTED_DISCOVERY),
        None,
    )


def _refused_job_command(
    command_name: str, name: str, refused: Any, help_text: str | None
) -> click.Command:
    """A command for a job discovery refused: it refuses, whatever its arguments.

    The job stays listed (DC-1 = B), and a call to it answers with its reason
    regardless of its argument set (``contracts.md`` §8). Unknown options and
    extra arguments are admitted by this command so its callback can render
    the discovery reason. Click still handles ``--help`` as documentation.
    """

    def refuse(**_: Any) -> None:
        reason = (refused.reject_reason or "").rstrip(".")
        click.echo(
            f"Error: job {name!r} cannot run: parameter {refused.name!r} was refused "
            f"at discovery. {reason}.",
            err=True,
        )
        raise SystemExit(exit_code_for_status(RunStatus.INVALID))

    return click.Command(
        name=command_name,
        params=[],
        callback=refuse,
        help=help_text,
        context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
    )


def _renders_as_job_error(result: Any) -> bool:
    """Whether the boundary prints ``result``'s exception as one line.

    Three conditions, each for its own reason:

    - **the engine marked it the job's own** — the only evidence of origin
      there is (``functualize._types.outcome.raised_by_job``);
    - **an ordinary ``Exception`` that is not a click signal** — a job raising
      ``click.ClickException``, ``Abort`` or ``Exit`` chose click's own
      rendering, and ``SystemExit`` / ``KeyboardInterrupt`` are not errors to
      describe;
    - **not at DEBUG** — ``--log-level DEBUG`` is the opt-in back to the full
      traceback, the same threshold :func:`_report_blocked` uses for the
      detail a script does not need.
    """
    exc = result.exception
    return (
        raised_by_job(result)
        and isinstance(exc, Exception)
        and not isinstance(
            exc, (click.ClickException, click.exceptions.Abort, click.exceptions.Exit)
        )
        and not logger.isEnabledFor(logging.DEBUG)
    )


def _job_error_line(exc: BaseException) -> str:
    """``<Class>: <message>``, or ``<Class>`` when the message is empty.

    The class's bare name, never its module: a job module loaded through the
    deferred provider lives under a synthetic ``_functualize_sync_.*`` name,
    which means nothing to the person who wrote the job.
    """
    message = str(exc)
    name = type(exc).__qualname__
    return f"{name}: {message}" if message else name


def _report_refused(result: Any) -> None:
    """Explain a pre-flight refusal on stderr.

    Split from its exit code so the message and the number are separable, the
    way :func:`_report_blocked` already is — the code now comes from the table.
    """
    reason = str((getattr(result, "metadata", None) or {}).get("skip_reason") or "")
    # With no reason to add, the module's sentence is the message -- it used to
    # be spelled out again here, one copy per surface, which is the shape this
    # feature exists to remove.
    message = f"Refused: {reason}" if reason else report_line(RunStatus.REFUSED)
    print(message, file=sys.stderr)


_GRAMMAR_CONTEXT_SETTINGS: dict[str, Any] = {
    "ignore_unknown_options": True,
    "allow_extra_args": True,
    "allow_interspersed_args": False,
    "help_option_names": [],
}
_WF_FLAG_SPECS: dict[str, tuple[str, str]] = {
    "--wf-status": ("wf_status", "bool"),
    "--wf-retry-epilogue": ("wf_retry_epilogue", "bool"),
    "--wf-input": ("wf_input", "req"),
    "--wf-gate": ("wf_gate", "req"),
    "--wf-run-id": ("wf_run_id", "req"),
    "--wf-resume": ("wf_resume", "opt"),
    "--wf-show": ("wf_show", "opt"),
}
_ERR_TEMPLATES: dict[str, str] = {
    "input_underscore_flag": "unknown option '{n}'. Use canonical spelling '{c0}'.",
    "input_inline_bool": "'{n}' is a flag and takes no value. Use '{c0}' to turn it off.",
    "missing_option_value": "Option '{n}' requires an argument.",
    "unexpected_argument": "Got unexpected extra argument ({n})",
    "unexpected_literal": "unexpected '--' before a command.",
    "input_repeat_conflict": "Option '{n}' was supplied multiple times with conflicting values.",
    "dotted_group_route": "'{n}' crosses a group; navigate groups with spaces.",
    "unknown_option": "No such option: {n}",
}


@dataclass(frozen=True, slots=True)
class _GrammarContext:
    """Shared trie, descriptor index, group specs, and runners for a tree."""

    app: Any
    trie: Any
    jobs_by_path: dict[str, Any] = field(default_factory=dict)
    group_specs: Mapping[str, Any] = field(default_factory=dict)
    runners: dict[str, Callable[[Mapping[str, Any], Mapping[str, Any] | None], Any]] = (
        field(default_factory=dict)
    )

    def descriptor_for(self, name: str | None) -> JobDescriptor | None:
        from functualize._types.descriptors import JobDescriptor

        if not name:
            return None
        if (desc := self.jobs_by_path.get(name)) is not None:
            return desc  # type: ignore[no-any-return]
        getter = getattr(self.app, "get_job", None)
        cand = getter(name) if callable(getter) else None
        return cand if isinstance(cand, JobDescriptor) else None

    def contract_for(self, name: str) -> Any:
        from functualize._types.descriptors import JobDescriptor
        from functualize.app.utils import build_effective_contract

        desc = self.descriptor_for(name)
        if desc is None or not isinstance(
            getattr(desc, "parameters", None), (tuple, list)
        ):
            desc = JobDescriptor(name=name, group=getattr(desc, "group", None))
        return build_effective_contract(desc, self.group_specs)


@dataclass(frozen=True, slots=True)
class _GrammarTarget:
    """Route identity and delivery options bound to a shell command or group."""

    context: _GrammarContext
    start: tuple[str, ...]
    job_name: str | None = None
    group_option_values: Mapping[str, Any] | None = None
    surface: RunSurface = "app.cli"
    prompt_gates: bool | None = None
    output_format: str | None = None
    force: bool | None = None
    run_tags: Mapping[str, str] | None = None


def _split_wf_flags(
    tokens: Sequence[str],
) -> tuple[list[str], dict[str, Any], str | None]:
    from functualize.app.adapters.workflow_flags import _OMITTED

    wf_kw: dict[str, Any] = {}
    cleaned: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            cleaned.extend(tokens[i:])
            break
        flag, sep, inline = tok.partition("=")
        if (spec := _WF_FLAG_SPECS.get(flag)) is None:
            cleaned.append(tok)
            i += 1
            continue
        dest, kind = spec
        if kind == "bool" and sep == "=":
            return [], {}, f"'{flag}' is a flag and takes no value."
        if kind == "bool":
            wf_kw[dest], i = True, i + 1
        elif sep == "=":
            wf_kw[dest], i = inline, i + 1
        elif kind == "req" and i + 1 >= len(tokens):
            return [], {}, f"Option '{flag}' requires an argument."
        elif kind == "req" or (
            i + 1 < len(tokens) and not tokens[i + 1].startswith("-")
        ):
            wf_kw[dest], i = tokens[i + 1], i + 2
        else:
            wf_kw[dest], i = _OMITTED, i + 1
    return cleaned, wf_kw, None


def _format_grammar_error(finding: Any, desc: Any | None) -> str:
    code, name = finding.code, finding.name
    c0 = finding.claims[0].field if getattr(finding, "claims", ()) else ""
    if (tmpl := _ERR_TEMPLATES.get(code)) is not None:
        return tmpl.format(n=name, c0=c0)
    if code == "unused_group_option":
        lbl = desc.name if desc is not None else finding.job
        return f"Group option '--{name.replace('_', '-')}' was supplied but is not accepted by '{lbl}'."
    reasons = "; ".join(
        f"{c.owner.path or c.owner.declaration or c.field}" for c in finding.claims
    )
    return f"Input contract conflict on '{name}'{f' ({reasons})' if reasons else ''}."


def _help_parts(
    target: _GrammarTarget, desc: Any | None, group: click.Group | None
) -> tuple[list[str], list[tuple[str, str]]]:
    from functualize._types.descriptors import JobDescriptor
    from functualize.app.utils import (
        InputReach,
        build_effective_contract,
        grammar_help_rows,
    )

    if target.job_name:
        contract = target.context.contract_for(target.job_name)
        pos = [
            f"{it.key.upper()}{'...' if (it.contract and it.contract.cli and it.contract.cli.variadic) else ''}"
            for it in contract.inputs
            if it.positional and it.reach is InputReach.OWN
        ]
        rows = grammar_help_rows(
            contract, include_workflow_flags=getattr(desc, "workflow", None) is not None
        )
        return pos, rows
    if (
        group is not None
        and (gkey := ".".join(target.start)) in target.context.group_specs
    ):
        gc = build_effective_contract(
            JobDescriptor(name=f"{gkey}.__g__", group=gkey), target.context.group_specs
        )
        return [], grammar_help_rows(gc, include_group_options=True)
    return [], []


def _format_grammar_help(
    target: _GrammarTarget,
    ctx: click.Context,
    formatter: click.HelpFormatter,
    group: click.Group | None,
) -> None:
    desc = target.context.descriptor_for(target.job_name)
    pos_parts, rows = _help_parts(target, desc, group)
    if group is not None:
        pos_parts.append("COMMAND [ARGS]...")
    formatter.write_usage(ctx.command_path, " ".join(["[OPTIONS]", *pos_parts]))
    if help_text := (
        getattr(desc, "docstring", None) or ctx.command.help or ""
    ).strip():
        formatter.write_paragraph()
        formatter.write_text(help_text)
    with formatter.section("Options"):
        formatter.write_dl([*rows, ("-h, --help", "Show this message and exit.")])
    if group is not None:
        group.format_commands(ctx, formatter)


def _complete_inputs(contract: Any, used: set[str], incomplete: str) -> list[Any]:
    from click.shell_completion import CompletionItem

    cols = {Container.LIST, Container.TUPLE, Container.SET}
    skip = {Verdict.INJECTED, Verdict.REJECTED_DISCOVERY, Verdict.INVOCATION_ONLY}
    items: list[CompletionItem] = []
    for it in contract.inputs:
        c = it.contract
        is_col = bool(
            c
            and (
                (c.cli and (c.cli.repeatable or c.cli.variadic))
                or (c.shape and c.shape.container in cols)
            )
        )
        blocked = c and ((c.cli and c.cli.hidden) or c.verdict in skip)
        if not it.positional and (it.key not in used or is_col) and not blocked:
            msg = (c.description if c else "") or None
            items.extend(
                CompletionItem(sp, help=msg)
                for sp in it.spellings
                if sp.startswith(incomplete)
            )
    return items


def _shell_complete_grammar(
    target: _GrammarTarget, ctx: click.Context, incomplete: str
) -> list[Any]:
    from click.shell_completion import CompletionItem

    from functualize.app.utils import scan

    gctx = target.context
    parsed = scan(
        gctx.trie, gctx.contract_for, list(ctx.args), start=target.start, partial=True
    )
    nd = gctx.trie.root
    for seg in parsed.path:
        nd = nd.children.get(seg) or gctx.trie.step(nd, seg) or nd
    items: list[CompletionItem] = (
        [CompletionItem(s) for s in sorted(nd.children) if s.startswith(incomplete)]
        if nd.children and not incomplete.startswith("-")
        else []
    )
    if not parsed.payload:
        return items
    used = {
        o.key for o in parsed.occurrences if o.kind is OccurrenceKind.OPTION and o.key
    }
    return items + _complete_inputs(gctx.contract_for(parsed.payload), used, incomplete)


def _scan_with_workflow(
    gctx: _GrammarContext, tokens: list[str], start: tuple[str, ...]
) -> tuple[Any, Any | None, dict[str, Any] | None]:
    from functualize.app.utils import scan

    parsed = scan(gctx.trie, gctx.contract_for, tokens, start=start)
    desc = gctx.descriptor_for(parsed.payload)
    if (
        desc is None
        or getattr(desc, "workflow", None) is None
        or parsed.help_requested
        or parsed.bad_path is not None
    ):
        return parsed, desc, None
    route_end = max(
        (o.index + 1 for o in parsed.occurrences if o.kind is OccurrenceKind.ROUTE),
        default=0,
    )
    cleaned, wf_kw, wf_err = _split_wf_flags(tokens[route_end:])
    if wf_err is not None:
        raise click.UsageError(wf_err)
    if wf_kw:
        parsed = scan(
            gctx.trie, gctx.contract_for, [*tokens[:route_end], *cleaned], start=start
        )
    return parsed, desc, wf_kw or None


def _echo_resolved_help(
    ctx: click.Context, target: _GrammarTarget, parsed: Any, group: click.Group | None
) -> None:
    sub: click.Command | None = group
    for seg in parsed.path[len(target.start) :]:
        sub = sub.commands.get(seg) if isinstance(sub, click.Group) else None
    if sub is not None and parsed.path != target.start:
        info = " ".join([ctx.find_root().info_name or "", *parsed.path]).strip()
        with click.Context(sub, info_name=info, parent=ctx.parent) as hctx:
            click.echo(sub.get_help(hctx), color=ctx.color)
    else:
        click.echo(ctx.get_help(), color=ctx.color)
    ctx.exit(0)


def _invoke_grammar(
    ctx: click.Context,
    target: _GrammarTarget,
    tokens: list[str],
    *,
    group: click.Group | None = None,
) -> Any:
    from types import SimpleNamespace

    from functualize.app.adapters._request_builder import execute_reduced_invocation
    from functualize.app.utils import reduce

    gctx = target.context
    try:
        parsed, desc, wf_kwargs = _scan_with_workflow(gctx, tokens, target.start)
    except click.UsageError as exc:
        exc.ctx = ctx
        raise
    if parsed.help_requested:
        _echo_resolved_help(ctx, target, parsed, group)
    if parsed.payload is None:
        if parsed.findings:
            raise click.UsageError(
                _format_grammar_error(parsed.findings[0], None), ctx=ctx
            )
        if parsed.remaining:
            raise click.UsageError(f"No such command '{parsed.remaining[0]}'.", ctx=ctx)
        _echo_resolved_help(ctx, target, parsed, group)
    if (refused := _refused_parameter(gctx.app, parsed.payload)) is not None:
        reason = (refused.reject_reason or "").rstrip(".")
        click.echo(
            f"Error: job {parsed.payload!r} cannot run: parameter {refused.name!r} was refused at discovery. {reason}.",
            err=True,
        )
        raise SystemExit(exit_code_for_status(RunStatus.INVALID))
    reduced = reduce(parsed, gctx.contract_for(parsed.payload))
    if reduced.findings:
        raise click.UsageError(
            _format_grammar_error(reduced.findings[0], desc), ctx=ctx
        )
    kw = {**reduced.kwargs, **(wf_kwargs or {})}
    grp = dict(reduced.group_option_values) or target.group_option_values
    if (runner := gctx.runners.get(parsed.payload)) is not None:
        return runner(kw, grp)
    return execute_reduced_invocation(
        gctx.app,
        name=parsed.payload,
        reduced=SimpleNamespace(kwargs=kw, group_option_values=grp or {}),
        workflow_kwargs=wf_kwargs,
        surface=target.surface,
        output_format=target.output_format,
        prompt_gates=target.prompt_gates,
        force=target.force,
        run_tags=target.run_tags,
    )


class GrammarCommand(click.Command):
    """Thin ``click.Command`` shell delegating parsing, help, and completion to grammar."""

    def __init__(
        self,
        name: str | None,
        *,
        target: _GrammarTarget,
        callback: Callable[..., Any] | None = None,
        help: str | None = None,
    ) -> None:
        super().__init__(
            name=name,
            params=[],
            callback=callback,
            help=help,
            context_settings=dict(_GRAMMAR_CONTEXT_SETTINGS),
        )
        self._grammar_target = target

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        ctx.args = list(args)
        return ctx.args

    def invoke(self, ctx: click.Context) -> Any:
        return _invoke_grammar(ctx, self._grammar_target, list(ctx.args))

    def format_help(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        _format_grammar_help(self._grammar_target, ctx, formatter, group=None)

    def shell_complete(self, ctx: click.Context, incomplete: str) -> list[Any]:
        return _shell_complete_grammar(self._grammar_target, ctx, incomplete)


class GrammarGroup(click.Group):
    """Thin ``click.Group`` shell composing grammar subtrees beside Click children."""

    def __init__(
        self, name: str | None, *, target: _GrammarTarget, help: str | None = None
    ) -> None:
        super().__init__(
            name=name,
            params=[],
            invoke_without_command=True,
            help=help,
            context_settings=dict(_GRAMMAR_CONTEXT_SETTINGS),
        )
        self._grammar_target = target

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        ctx.args = list(args)
        return ctx.args

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if (cmd := super().get_command(ctx, cmd_name)) is not None:
            return cmd
        from functualize.app.utils import normalize_segment

        canonical = normalize_segment(cmd_name)
        return None if canonical == cmd_name else super().get_command(ctx, canonical)

    def invoke(self, ctx: click.Context) -> Any:
        args = list(ctx.args)
        if (
            args
            and not args[0].startswith("-")
            and (cmd := self.get_command(ctx, args[0])) is not None
            and not isinstance(cmd, (GrammarCommand, GrammarGroup))
        ):
            cmd_name, resolved, rest = self.resolve_command(ctx, args)
            assert resolved is not None
            extra: dict[str, Any] = (
                {}
                if "help_option_names" in resolved.context_settings
                else {"help_option_names": ["-h", "--help"]}
            )
            with resolved.make_context(cmd_name, rest, parent=ctx, **extra) as sub_ctx:
                return resolved.invoke(sub_ctx)
        return _invoke_grammar(ctx, self._grammar_target, args, group=self)

    def format_help(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        _format_grammar_help(self._grammar_target, ctx, formatter, group=self)

    def format_commands(
        self, ctx: click.Context, formatter: click.HelpFormatter
    ) -> None:
        panels: dict[str, list[tuple[str, click.Command]]] = {}
        for subcommand, cmd in self.commands.items():
            if not cmd.hidden:
                panels.setdefault(
                    getattr(cmd, "_functualize_panel", None) or "Commands", []
                ).append((subcommand, cmd))
        for panel_name, entries in panels.items():
            limit = formatter.width - 6 - max(len(n) for n, _ in entries)
            if rows := [(n, cmd.get_short_help_str(limit)) for n, cmd in entries]:
                with formatter.section(panel_name):
                    formatter.write_dl(rows)

    def shell_complete(self, ctx: click.Context, incomplete: str) -> list[Any]:
        return _shell_complete_grammar(self._grammar_target, ctx, incomplete)


def _live_eager_descriptor(
    name: str,
    function: Callable[..., Any],
    resolved_config: type[BaseModel] | None,
    app: Any,
) -> JobDescriptor:
    from functualize._discovery.schema_extractor import extract_field_descriptors
    from functualize._primitives.parameter_contract import build_contracts
    from functualize._types.descriptors import FieldDescriptor, JobDescriptor

    getter = getattr(app, "get_job", None)
    existing = getter(name) if callable(getter) else None
    fn_contracts = list(build_contracts(function))
    cfg = (
        list(extract_field_descriptors(resolved_config))
        if resolved_config is not None
        else []
    )
    for c in [*fn_contracts, *(f.contract for f in cfg if f.contract is not None)]:
        if c.cli and c.cli.short and not _validate_short_flag(c.cli.short):
            raise ValueError(f"Invalid short flag {c.cli.short!r} for {c.name!r}")
    if isinstance(existing, JobDescriptor) and (
        existing.parameters or existing.config_fields or existing.omitted_contracts
    ):
        return existing
    omitted = tuple(
        c
        for c in fn_contracts
        if c.verdict in {Verdict.INJECTED, Verdict.REJECTED_DISCOVERY}
    )
    keep = {Verdict.ACCEPTED_FLAG, Verdict.ACCEPTED_POSITIONAL, Verdict.INVOCATION_ONLY}
    params = [
        FieldDescriptor(
            name=c.name,
            default=c.default_json,
            required=c.required,
            description=c.description,
            contract=c,
        )
        for c in fn_contracts
        if c.verdict in keep
    ]
    group = existing.group if isinstance(existing, JobDescriptor) else None
    return JobDescriptor(
        name=name,
        group=group,
        docstring=inspect.getdoc(function) or None,
        parameters=params,
        config_fields=cfg,
        omitted_contracts=omitted,
        workflow=getattr(function, "__functualize_workflow__", None),
    )


def create_job_click_command(
    name: str,
    function: Callable[..., Any],
    job_config_class: type[BaseModel] | None = None,
    app: FunctualizeApp | None = None,
    *,
    command_name: str | None = None,
    group_option_values: dict[str, Any] | None = None,
    workflow_scope_id: str | None = None,
    surface: RunSurface,
    prompt_gates: bool | None = None,
    output_format: str | None = None,
    force: bool | None = None,
    run_tags: Mapping[str, str] | None = None,
    _grammar_context: _GrammarContext | None = None,
    _grammar_start: tuple[str, ...] | None = None,
) -> click.Command:
    """Build a grammar-driven ``GrammarCommand`` for a live job."""
    from functualize._discovery.providers import extract_capability_markers
    from functualize._types.naming import CommandPath
    from functualize.app.utils import build_group_trie

    if (refused := _refused_parameter(app, name)) is not None:
        return _refused_job_command(
            command_name or name, name, refused, inspect.getdoc(function) or None
        )

    resolved_config = job_config_class or detect_config_class(function)
    descriptor = _live_eager_descriptor(name, function, resolved_config, app)
    markers = extract_capability_markers(function)
    callback = build_job_engine_callback(
        name,
        function,
        resolved_config,
        app,
        uses_live=markers["uses_live"],
        requires_tty=markers["requires_tty"],
        group_option_values=group_option_values,
        workflow_scope_id=workflow_scope_id,
        surface=surface,
        prompt_gates=prompt_gates,
        output_format=output_format,
        force=force,
        run_tags=run_tags,
    )
    gctx = _grammar_context
    if gctx is None:
        trie = build_group_trie([(descriptor.group, name, "job")], builtin=False)
        gctx = _GrammarContext(app=app, trie=trie, jobs_by_path={name: descriptor})
    else:
        gctx.jobs_by_path.setdefault(name, descriptor)
    gctx.runners[name] = callback._run_grammar  # type: ignore[attr-defined]
    start = _grammar_start or CommandPath.of(descriptor.group, name).segments
    target = _GrammarTarget(
        context=gctx,
        start=start,
        job_name=name,
        group_option_values=group_option_values,
        surface=surface,
        prompt_gates=prompt_gates,
        output_format=output_format,
        force=force,
        run_tags=run_tags,
    )
    return GrammarCommand(
        name=command_name or name,
        target=target,
        callback=callback,
        help=inspect.getdoc(function) or None,
    )


def create_job_command(
    name: str,
    function: Callable[..., Any],
    job_config_class: type[BaseModel] | None = None,
    app: FunctualizeApp | None = None,
    *,
    surface: RunSurface = "app.execute",
) -> Callable[..., Any]:
    """Wrap a job function for direct invocation, DI/config-aware.

    Returns the engine callback (invoked with keyword arguments, or none to
    resolve everything from config sources) carrying a synthesized
    ``__signature__`` that exposes exactly the CLI-facing parameters — the DI
    capability params are excluded. This is the callable form of
    :func:`create_job_click_command` for embedders and the ``_discovery``
    CLI-wiring seam, which must not import ``click`` machinery directly.

    Args:
        surface: The door this callable represents. It defaults to
            ``app.execute`` — programmatic entry — because that is what an
            embedder holding a callable actually is, and because the previous
            default was ``app.cli``: a run through here was labelled as having
            come through the app's command tree, a door it never passed. That
            was not cosmetic. ``app.cli`` owns the process's stdin
            (:data:`~functualize._types.run_request.SURFACE_POLICY`), so the
            mislabel also handed these runs stdin resolution and the ambient
            click-context read (rre F8). A caller that really is wiring a CLI
            passes its own door.
    """
    from functualize._discovery.providers import extract_capability_markers

    # The synthesized signature below lists the rendered parameters' names.
    params, resolved_config, _stdin_markers = build_click_params(
        function, job_config_class
    )
    if app is not None:
        from functualize._app.boot import admit_contracts
        from functualize._discovery.schema_extractor import extract_field_descriptors
        from functualize._primitives.parameter_contract import build_contracts

        contracts = list(build_contracts(function))
        if resolved_config is not None:
            contracts.extend(
                field.contract
                for field in extract_field_descriptors(resolved_config)
                if field.contract is not None
            )
        admit_contracts(app, name, contracts, function.__module__)
    markers = extract_capability_markers(function)
    callback = build_job_engine_callback(
        name,
        function,
        resolved_config,
        app,
        uses_live=markers["uses_live"],
        requires_tty=markers["requires_tty"],
        surface=surface,
    )

    # Synthesize a signature exposing the CLI param names (DI already stripped),
    # so callers that introspect the wrapper see the user-facing parameters, in
    # declaration order (click lists arguments before options; config-model
    # fields follow the signature's own parameters).
    declared = list(inspect.signature(function).parameters)
    sig_params = [
        inspect.Parameter(
            p.name or "",
            inspect.Parameter.KEYWORD_ONLY,
            default=None if p.required else getattr(p, "default", None),
        )
        for p in sorted(
            params,
            key=lambda p: (
                declared.index(p.name) if p.name in declared else len(declared)
            ),
        )
    ]
    callback.__signature__ = inspect.Signature(sig_params)  # type: ignore[attr-defined]
    callback.__name__ = getattr(function, "__name__", name)
    callback.__doc__ = function.__doc__
    return callback


def create_callback_click_command(
    name: str,
    callback: Callable[..., Any],
    help_text: str | None = None,
) -> click.Command:
    """Build a ``click.Command`` from a raw plugin callback's signature.

    Plugin callbacks are authored as plain functions (no config
    model, no DI/CLI-compat filtering). The command's callback is the raw
    function itself.
    """
    params, _, _ = build_click_params(callback, None, apply_job_filter=False)
    return click.Command(
        name=name,
        params=params,
        callback=callback,
        help=help_text or inspect.getdoc(callback) or None,
    )


# ─── Fast-path invocation with return-value capture ─────────────────────────


def invoke_command_capturing(
    command: click.Command,
    args: list[str],
    output_format: str,
    *,
    prog_name: str | None = None,
    on_start: Callable[[], None] | None = None,
    on_end: Callable[[], None] | None = None,
    obj: Any | None = None,
    emit_return: bool = False,
) -> int:
    """Run ``command`` over ``args`` and return its exit code.

    For **jobs** (the default) the callback's return value is *not* written to
    stdout: a job's return value is programmatic only — it feeds ``rc.invoke()``
    and ``FromJob``/``FromStep``. Job data reaches stdout solely through the
    explicit ``Stdout`` capability (``out.emit()`` / ``out.write()``), which the
    engine injects and which honors ``--emit-format``. See
    ``functualize._types.stdout`` for the ratified design.

    ``emit_return=True`` restores return-value emission for **plugin/ad-hoc
    commands**, which are plain click callbacks rather than engine-executed
    jobs: they get no ``Stdout`` injection and carry no ``FromJob`` semantics,
    so serializing their return under ``--emit-format`` remains the right behavior.
    Emission still requires an *explicit* format — ``auto`` and ``none`` stay
    silent, preserving "no ``--emit-format``, no stdout dump".

    ``obj`` seeds ``ctx.obj`` for callers invoking a command out of its group,
    where no root callback runs to populate it.
    """
    captured: list[Any] = []
    original = command.callback
    if emit_return and original is not None:

        def _capturing(*a: Any, **kw: Any) -> Any:
            result = original(*a, **kw)
            captured.append(result)
            return result

        command.callback = _capturing

    if on_start is not None:
        on_start()
    try:
        command.main(
            args=list(args),
            standalone_mode=True,
            prog_name=prog_name or command.name,
            **({"obj": obj} if obj is not None else {}),
        )
    except SystemExit as exc:
        exit_code = exc.code if isinstance(exc.code, int) else 0
    else:
        exit_code = 0
    finally:
        if emit_return:
            command.callback = original
        if on_end is not None:
            on_end()

    if emit_return and exit_code == 0 and captured:
        from functualize._primitives.stdout_emitter import StdoutEmitter

        if output_format not in ("auto", "none"):
            StdoutEmitter(format=output_format).emit(captured[0])
    return exit_code
