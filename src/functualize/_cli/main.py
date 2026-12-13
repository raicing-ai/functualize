"""CLI entry point and unified routing.

Deterministic direct-dispatch architecture: classifies every CLI invocation
into one of five modes (SINGLE_FILE, BUILTIN, JOB, BARE, UNKNOWN) before
any application boot occurs, then routes to the appropriate handler.

No FallbackGroup, no exception-based routing, no CliAdapter in the critical path.

This module imports ONLY from public API packages.
"""

from __future__ import annotations

# Record earliest possible timestamp before any heavy imports
import time as _time

_module_import_start_ns = _time.perf_counter_ns()

import contextlib
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

try:
    import click
except ModuleNotFoundError as exc:  # pragma: no cover - no-extra install only
    # The `func`/`functualize` console scripts are declared unconditionally,
    # but click lives in the `cli` extra. Without this guard a bare
    # `pip install functualize` gives first-time users a raw traceback.
    if exc.name != "click":
        raise
    sys.stderr.write(
        "functualize: the `func` command requires the CLI extra, "
        "which is not installed.\n\n"
        "    pip install 'functualize[cli]'\n\n"
    )
    raise SystemExit(1) from None

# Public API only, like everything else in `_cli`: the declaration is what says
# which settings a command line may override, and the generator that turns it
# into click options is shared with the app adapter.
from functualize.app.adapters.settings_flags import (  # noqa: E402
    generated_setting_options,
    passed_setting_flags,
)
from functualize.plugin import (  # noqa: E402
    DOTENV_PATH,
    EXCLUDE_PATTERNS,
    EXTRA_DIRECTORIES,
    FUNCTUALIZE_SETTINGS,
    IMPORT_LIBS,
    JOBS_DIRECTORIES,
    REQUIRE_JOB_DECORATORS,
    REQUIRE_JOB_POSTFIX,
    REQUIRE_JOB_PREFIX,
    SCAN_DEPTH,
)

logger = logging.getLogger(__name__)

# ─── click group for BUILTIN mode (plain Group, no FallbackGroup) ────────


class _LeftMarginEpilogGroup(click.Group):
    """The root ``func`` group, carrying the agent block at the left margin.

    The rendering rule and the text both live in
    ``_primitives/agent_epilog.py``; this is only the click seam. The
    adapter's ``AgentEpilogGroup`` is the same three lines over the same
    helper — sharing the *class* instead would mean importing
    ``app/adapters/cli.py`` (and rich) at ``main.py`` import time, which is
    what the lazy-boot work exists to avoid.

    Imported inside the method, not at module scope, for the same reason: a
    warm boot must not pay for help text nobody asked to render.
    """

    def format_options(self, ctx: click.Context, formatter: Any) -> None:
        """Options, then the run-scoped globals this group does not declare.

        `--emit-format`, `--force` and `--prompt-gates` configure *a run*, so
        they are parsed pre-boot and never reach this group — which also serves
        `func builtin …`, where they are rejected on purpose (ADR-020). Declaring
        them here would change what `builtin` accepts; leaving them out of help
        left the one flag that decides what reaches stdout invisible at the
        keyboard. So they are rendered, not declared.
        """
        # `click.Group.format_options` is `Command.format_options` followed by
        # `format_commands`; split it so the section sits beside the options it
        # belongs with rather than under `Commands:`.
        click.Command.format_options(self, ctx, formatter)

        from functualize.app.utils import OPTIONAL_VALUE_VALID_SET

        values, default = OPTIONAL_VALUE_VALID_SET["--emit-format"]
        accepted = ", ".join(sorted(values))
        rows = [
            (
                "--emit-format TEXT",
                f"Serialization for out.emit(): {accepted} (default {default}). "
                "A job's return value is never printed: write stdout with "
                "out.emit() (the Stdout capability) or print().",
            ),
            (
                "--force",
                "Run even when up to date. Does not override a failed "
                "precondition or a gate.",
            ),
            (
                "--prompt-gates",
                "Prompt for a gate's fields during a workflow walk instead of "
                "blocking on it.",
            ),
        ]
        with formatter.section("Run options (before the job name)"):
            formatter.write_dl(rows)

        self.format_commands(ctx, formatter)

    #: The project's top-level jobs and groups, as ``(name, help)`` rows. Set
    #: only by the ``--help`` route, and read only when this group renders its
    #: own Commands block, so ``func builtin … --help`` never boots a project.
    discovered_rows: Callable[[], list[tuple[str, str]]] | None = None

    def format_commands(self, ctx: click.Context, formatter: Any) -> None:
        """List ``builtin`` beside the project's discovered top-level paths.

        A row is a help-only placeholder, never registered: this group does not
        dispatch jobs, so nothing could invoke it.
        """
        if self.discovered_rows is None:
            super().format_commands(ctx, formatter)
            return
        rows: dict[str, click.Command] = {
            name: click.Command(name, help=help_text)
            for name, help_text in self.discovered_rows()
        }
        rows.update(self.commands)
        # A throwaway group renders the merged block, so this group's own
        # registry -- module-level and reused in-process -- never gains a row.
        click.Group(commands=rows).format_commands(ctx, formatter)

    def format_epilog(self, ctx: click.Context, formatter: Any) -> None:
        from functualize.app.utils import write_agent_epilog

        write_agent_epilog(ctx.find_root().info_name or "func", formatter)


@click.group(
    name="func",
    cls=_LeftMarginEpilogGroup,
    invoke_without_command=True,
)
@click.option(
    "--log-level",
    default="INFO",
    help="Logging level: DEBUG, INFO, WARNING, ERROR, CRITICAL.",
)
@click.option(
    "--no-dotenv",
    is_flag=True,
    default=False,
    help="Suppress .env file loading entirely.",
)
@click.option(
    "--config-directory",
    default=None,
    type=click.Path(path_type=Path),
    help=(
        "Path to the config directory. When not specified, searches upward from "
        "CWD for config files, then falls back to the OS-specific user config "
        "directory."
    ),
)
@click.option(
    "--perf-report",
    default=None,
    help="Print performance report after command. Format: text or json.",
)
@click.option(
    "--perf-filter",
    default=None,
    help="Filter pattern for --perf-report.",
)
@click.pass_context
def cli_app(
    ctx: click.Context,
    /,
    log_level: str,
    no_dotenv: bool,
    config_directory: Path | None,
    perf_report: str | None,
    perf_filter: str | None,
    **generated: Any,
) -> None:
    """Functualize CLI — run jobs from anywhere."""
    import contextlib
    import time as _time

    # Every settings-backed root flag arrives here by destination name. The
    # declaration is the only place that knows flag → dotted name, so the
    # flags are handed over in one call rather than named one by one — a new
    # declared flag becomes usable on this surface without an edit here.
    cli_flags = passed_setting_flags(FUNCTUALIZE_SETTINGS, generated)
    dotenv_file = cli_flags.get(DOTENV_PATH.name)
    exclude = cli_flags.get(EXCLUDE_PATTERNS.name, ())

    # ── Validation ───────────────────────────────────────────────────────

    if len(exclude) > 20:
        click.echo(
            f"Error: --exclude accepts at most 20 patterns, got {len(exclude)}.",
            err=True,
        )
        raise SystemExit(1)

    if dotenv_file is not None and not Path(dotenv_file).is_file():
        click.echo(
            f"Error: --dotenv-file '{dotenv_file}' does not exist.",
            err=True,
        )
        raise SystemExit(1)

    if config_directory is not None and (
        not config_directory.exists() or not config_directory.is_dir()
    ):
        click.echo(
            f"Error: --config-directory '{config_directory}' does not exist.",
            err=True,
        )
        raise SystemExit(1)

    # ── Perf report setup ────────────────────────────────────────────────

    if perf_report is not None:
        fmt = perf_report if perf_report else "text"
        if fmt not in ("text", "json"):
            click.echo(
                f"Error: --perf-report accepts 'text' or 'json', got '{fmt}'",
                err=True,
            )
            raise SystemExit(1)

        _perf_filter = perf_filter

        def _print_perf_report() -> None:
            app_obj = ctx.obj
            if app_obj is None:
                return
            from functualize.app import FunctualizeApp

            _app: FunctualizeApp | None = app_obj.get("app")
            if _app is None:
                return
            report = _app.perf_timeline.report()
            if not report.marks:
                click.echo("No performance data available.")
                return
            if fmt == "json":
                click.echo(report.to_json(include=_perf_filter))
            else:
                click.echo(report.summary(include=_perf_filter))

        ctx.call_on_close(_print_perf_report)

    # ── Logging initialization ───────────────────────────────────────────

    _cli_parse_start = _time.perf_counter()
    level = log_level.upper()
    logging.basicConfig(level=level, force=True, format="%(message)s")

    # ── Boot app context for builtins that need it (show-info, tui) ──────

    from functualize._cli.config import resolve_cli_config
    from functualize.app import FunctualizeApp
    from functualize.app.utils import auto_discover

    cli_config = resolve_cli_config(cli_flags=cli_flags)

    # ── .env loading ─────────────────────────────────────────────────────
    # Resolved config drives dotenv behavior, so this must come after
    # resolve_cli_config. Consequence: .env values cannot influence the
    # CLI config resolution itself (documented limitation).

    _load_dotenv(
        dotenv_enabled=cli_config.dotenv,
        dotenv_path=cli_config.dotenv_path,
        dotenv_file_flag=str(dotenv_file) if dotenv_file is not None else None,
        no_dotenv_flag=no_dotenv,
    )

    # Apply import_libs to sys.path before app construction
    _apply_import_libs(cli_config.import_libs)

    # `--discovery-depth` entered `cli_flags` like every other declared flag,
    # so the resolver already put it at the top of the ladder: what the config
    # says and what the flag says are one value here, not two.
    effective_scan_depth = cli_config.scan_depth

    cwd = Path.cwd()
    discovery_result = auto_discover(
        cwd, overrides={SCAN_DEPTH.key: effective_scan_depth}
    )

    # `[plugins] disabled`, the same rule `_handle_bare`, `_handle_group` and
    # `_handle_job` apply. It was missing here, and the omission was invisible
    # until `plugin-taxonomy`/T5 made a plugin that changes a *default* actually
    # load: with `disabled = ["sqlite"]` in config, `func <job>` honoured it and
    # wrote to files while `func builtin why` and `func builtin data show` --
    # which boot through this path -- did not, and read a database the run had
    # never written to. Three of the four doors agreeing is worse than none,
    # because the disagreement only shows up in the answers.
    from functualize.app.config import PluginSources

    _builtin_plugins_section = (discovery_result.merged_config or {}).get("plugins")
    _builtin_disabled = (
        list(_builtin_plugins_section.get("disabled", []))
        if isinstance(_builtin_plugins_section, dict)
        else []
    )

    # Construct FunctualizeApp
    app = FunctualizeApp(
        name="functualize",
        job_sources=discovery_result.job_sources,
        discovery_config=cli_config.discovery,
        config_sources=_config_sources_for_flags(cli_config, cli_flags),
        plugin_sources=PluginSources(disabled=_builtin_disabled)
        if _builtin_disabled
        else None,
    )

    # Wire config_directory on the app if provided
    if config_directory is not None:
        app._config_path = str(config_directory)
        app.refresh()
    else:
        app.job_registry.update_config_paths()

    # ── Wire ctx.obj for builtin commands that need app context ───────────

    ctx.obj = {
        "app": app,
        "cli_config": cli_config,
        "anchor": cli_config.anchor,
    }
    # ── Emit parse event ─────────────────────────────────────────────────

    _cli_parse_duration_ms = (_time.perf_counter() - _cli_parse_start) * 1000
    _command = ctx.invoked_subcommand or ""
    with contextlib.suppress(Exception):
        app.event_bus.emit(
            "cli.parse.end",
            resource="",
            command=_command,
            duration_ms=_cli_parse_duration_ms,
        )

    # ── Bare invocation (shouldn't reach here in new architecture) ───────
    # In the new flow, BARE mode is handled by _handle_bare() directly.
    # This only triggers if Click is invoked for BUILTIN mode but no
    # subcommand was provided (e.g. `func --log-level DEBUG` with no command).
    if ctx.invoked_subcommand is None:
        is_tty = sys.stdin.isatty() and sys.stdout.isatty()
        if is_tty:
            from functualize._cli.inline_tui import launch_inline_tui

            exit_code = launch_inline_tui(app)
            raise SystemExit(exit_code)
        else:
            # Non-TTY: print discovered jobs as parseable list
            jobs = app.get_jobs()
            if jobs:
                for job in sorted(jobs, key=lambda j: j.name):
                    desc = ""
                    if job.docstring:
                        desc = job.docstring.strip().split("\n")[0]
                    if desc:
                        click.echo(f"{job.command_path} — {desc}")
                    else:
                        click.echo(str(job.command_path))
            else:
                click.echo("No jobs discovered.")
            raise SystemExit(0)


# The settings-backed root flags are generated from the declaration — the same
# function that gives an embedded app its root flags — so `func` and an app
# cannot disagree about which settings a command line may override, or about
# what each one means. Non-settings flags (a log level, a dotenv toggle, a
# config directory, perf reporting) have no declaration entry and stay above.
cli_app.params = [*cli_app.params, *generated_setting_options(FUNCTUALIZE_SETTINGS)]


# ─── Dotenv loading ──────────────────────────────────────────────────────


def _load_dotenv(
    *,
    dotenv_enabled: bool,
    dotenv_path: str | None,
    dotenv_file_flag: str | None,
    no_dotenv_flag: bool,
) -> str | None:
    """Load a .env file based on resolved configuration and CLI flags.

    Resolution logic:
    1. ``--no-dotenv`` flag suppresses all loading → returns None.
    2. ``--dotenv-file`` flag takes precedence: load that path.
    3. If ``dotenv_path`` is set in config: load that path (opportunistic).
    4. If ``dotenv_enabled`` is True: auto-discover .env from CWD.

    Returns the path of the loaded .env file, or None if nothing was loaded.
    """
    if no_dotenv_flag:
        return None

    from dotenv import load_dotenv

    if dotenv_file_flag is not None:
        explicit_path = Path(dotenv_file_flag)
        if not explicit_path.is_file():
            print(
                f"Error: --dotenv-file '{dotenv_file_flag}' does not exist.",
                file=sys.stderr,
            )
            sys.exit(1)
        load_dotenv(str(explicit_path), override=False)
        return str(explicit_path)

    if dotenv_path is not None:
        config_path = Path(dotenv_path)
        if config_path.is_file():
            load_dotenv(str(config_path), override=False)
            return str(config_path)
        print(
            f"Warning: dotenv_path '{dotenv_path}' not found, skipping.",
            file=sys.stderr,
        )
        return None

    if dotenv_enabled:
        cwd_env = Path.cwd() / ".env"
        if cwd_env.is_file():
            load_dotenv(str(cwd_env), override=False)
            return str(cwd_env)
        return None

    return None


# ─── Import libs sys.path insertion ──────────────────────────────────────


def _apply_import_libs(import_libs: tuple[str, ...] | list[str]) -> None:
    """Insert import_libs paths into sys.path.

    Inserts each path at the front of sys.path (in order), skipping
    paths that are already present. All paths should be absolute.

    Args:
        import_libs: Tuple/list of absolute path strings to insert.
    """
    for path_str in reversed(import_libs):
        if path_str not in sys.path:
            sys.path.insert(0, path_str)


def _print_perf_report(app: Any, fmt: str, filter_pattern: str | None) -> None:
    """Print performance report to stderr.

    Mirrors the perf report logic in ``_builtin_callback()`` but writes
    to stderr so piped stdout is never contaminated.

    Args:
        app: A FunctualizeApp instance (or any object with perf_timeline).
        fmt: Report format — "text" or "json".
        filter_pattern: Optional prefix filter for phases.
    """
    from functualize.app import FunctualizeApp

    if not isinstance(app, FunctualizeApp):
        return
    report = app.perf_timeline.report()
    if not report.marks:
        return
    if fmt == "json":
        print(report.to_json(include=filter_pattern), file=sys.stderr)
    else:
        print(report.summary(include=filter_pattern), file=sys.stderr)


def _discovered_help_rows(
    anchor: Path,
    merged_config: dict[str, Any],
    effective: dict[str, list[str]],
    cli_flags: dict[str, Any],
) -> list[tuple[str, str]]:
    """Root-help rows: the top-level nodes of the shell's command tree.

    The tree is the trie the shell, the TUI and an app's own CLI navigate, so
    a row is exactly the first word of a path that runs. A project that fails
    to boot loses its rows, never the page: the help is what explains it.
    """
    from functualize.app.commands import JobCommandProvider

    try:
        app = _boot_project_app(anchor, merged_config, effective, cli_flags)
        return [(node.name, node.help_text) for node in JobCommandProvider(app).nodes()]
    except Exception as exc:  # noqa: BLE001 - help must survive a broken project
        logger.debug("root help: no discovered rows (%s)", exc)
        return []


def _handle_bare(
    anchor: Path,
    merged_config: dict[str, Any],
    effective: dict[str, list[str]],
    cli_flags: dict[str, Any],
    *,
    _app_ref: list[Any] | None = None,
    run_tags: Mapping[str, str] | None = None,
) -> None:
    """Handle bare ``func`` invocation (no positional arguments).

    TTY: launch interactive TUI.
    Non-TTY: print parseable job list (one per line).

    Args:
        anchor: Project anchor directory.
        merged_config: Merged project config dict.
        effective: Resolved effective directories.
        cli_flags: Parsed global CLI flags for resolve_cli_config.
        _app_ref: Optional mutable container; if provided, the constructed
            FunctualizeApp is appended so callers can access it for perf reporting.
        run_tags: The merged run tags, ``None`` meaning none were stated.
            Accepted like every other door's, and deliberately unused: runs
            started from the TUI carry no tags in v1.
    """
    from functualize._cli.config import resolve_cli_config
    from functualize.app import FunctualizeApp
    from functualize.app.config import JobSources, PluginSources

    # Apply import_libs to sys.path before importing job modules
    _apply_import_libs(effective.get(IMPORT_LIBS.key, []))

    # Boot FunctualizeApp using already-resolved effective directories
    cli_config = resolve_cli_config(cli_flags=cli_flags)

    _base_dirs = list(
        effective.get("all_directories") or effective[JOBS_DIRECTORIES.key]
    )
    job_sources = JobSources(
        directories=_base_dirs
        + (
            [str(Path.cwd().resolve())]
            if str(Path.cwd().resolve()) not in _base_dirs
            else []
        ),
        lazy=True,
    )

    # Extract disabled plugins from config
    _plugins_section = merged_config.get("plugins")
    _disabled_plugins = (
        list(_plugins_section.get("disabled", []))
        if isinstance(_plugins_section, dict)
        else []
    )

    # Detect TTY early — if interactive, suppress log output to stderr
    # during the entire app boot + TUI session. Log lines printed to the
    # terminal corrupt Textual's inline line-position tracking.
    is_tty = sys.stdin.isatty() and sys.stdout.isatty()

    if is_tty:
        root_logger = logging.getLogger()
        original_handlers = root_logger.handlers[:]
        root_logger.handlers = [
            h
            for h in root_logger.handlers
            if not isinstance(h, logging.StreamHandler)
            or getattr(h, "stream", None) not in (sys.stderr, sys.stdout)
        ]

    app = FunctualizeApp(
        name="functualize",
        job_sources=job_sources,
        discovery_config=cli_config.discovery,
        config_sources=_config_sources_for_flags(cli_config, cli_flags),
        plugin_sources=PluginSources(disabled=_disabled_plugins)
        if _disabled_plugins
        else None,
    )

    # Deposit app reference for perf reporting by caller
    if _app_ref is not None:
        _app_ref.append(app)

    if is_tty:
        from functualize._cli.inline_tui import launch_inline_tui

        try:
            exit_code = launch_inline_tui(app)
        finally:
            root_logger.handlers = original_handlers
        raise SystemExit(exit_code)

    # Non-TTY: print parseable job list
    jobs = app.get_jobs()
    plugin_commands = list(app.extensions.get_plugin_commands())
    if not jobs and not plugin_commands:
        click.echo("No jobs discovered.")
        return

    for job in sorted(jobs, key=lambda j: j.name):
        desc = ""
        if job.docstring:
            desc = job.docstring.strip().split("\n")[0]
        if desc:
            click.echo(f"{job.command_path} — {desc}")
        else:
            click.echo(str(job.command_path))

    # Plugin-registered command namespaces + un-namespaced commands (post-boot).
    namespace_counts: dict[str, int] = {}
    for cmd in plugin_commands:
        namespace = getattr(cmd, "namespace", None)
        if namespace is None:
            desc = (cmd.help_text or "").strip()
            click.echo(f"{cmd.name} — {desc}" if desc else cmd.name)
        else:
            top = namespace.split(".")[0]
            namespace_counts[top] = namespace_counts.get(top, 0) + 1
    for namespace in sorted(namespace_counts):
        n = namespace_counts[namespace]
        plural = "s" if n != 1 else ""
        click.echo(
            f"{namespace} — {n} command{plural} (run 'func {namespace}' to list)"
        )


#: Job-level discovery settings. Their presence anywhere — env, project config,
#: or CLI flag — is what makes the pre-boot routing read pay for a full config
#: resolution; when none is in play the fast path stays untouched.
_JOB_LEVEL_SETTINGS = (
    REQUIRE_JOB_PREFIX.key,
    REQUIRE_JOB_POSTFIX.key,
    REQUIRE_JOB_DECORATORS.key,
)


def _build_routing_job_filter(
    cli_flags: dict[str, Any], merged_config: dict[str, Any]
) -> Any:
    """Build the job-level filter for pre-boot routing, or None if unused.

    Routing reads job names straight from the discovery cache, which is written
    as a superset (job-level filters apply on read). Without applying the same
    filter here, ``func <name>`` would route to a job the booted app refuses to
    resolve, and completions would offer jobs that cannot run.

    Resolving the full config costs more than the ~3ms routing read allows, so
    it is only done when a job-level setting is actually configured somewhere.
    """
    discovery_section = merged_config.get("discovery")
    if not isinstance(discovery_section, dict):
        discovery_section = {}

    import os

    in_play = any(
        key in cli_flags
        or key in discovery_section
        or f"FUNCTUALIZE_DISCOVERY_{key.upper()}" in os.environ
        for key in _JOB_LEVEL_SETTINGS
    )
    if not in_play:
        return None

    from functualize._cli.config import resolve_cli_config
    from functualize.app.utils import build_job_filter

    cli_config = resolve_cli_config(cli_flags=cli_flags)
    return build_job_filter(cli_config.discovery)


def _config_sources_for_flags(cli_config: Any, flags: dict[str, Any]) -> Any:
    """Carry this invocation's settings snapshot into the app being booted."""
    from functualize.app.config import resolve_app_settings

    return replace(
        cli_config.config_sources(),
        resolved=resolve_app_settings(Path.cwd(), flags=flags),
    )


def _merge_run_tags(flag_items: list[str] | None) -> Mapping[str, str]:
    """Resolve raw selected file, environment, and flag tags before discovery."""
    from functualize.app.config import (
        RunTagError,
        resolve_app_settings,
        resolve_run_tags,
    )
    from functualize.app.utils import ExitCode, resolve_user_config_dir

    layers = resolve_app_settings(
        Path.cwd(), global_dir=resolve_user_config_dir()
    ).layers
    try:
        return resolve_run_tags(layers, flag_items=flag_items)
    except RunTagError as exc:
        click.echo(f"Error: {exc}", err=True)
        raise SystemExit(ExitCode.USAGE) from exc


def _extract_aliases(merged_config: dict[str, Any]) -> dict[str, str]:
    """Extract user-configured aliases: global config, then project config.

    Precedence (lowest -> highest): ``~/.config/functualize/config.toml``
    ``[aliases]``, then project-file ``[aliases]`` — mirroring the precedence
    ``resolve_cli_config`` applies for ``config show``. Direct job names still
    win over any alias (``detect_mode`` checks job names first).

    Aliases are a *user* concern only. ``@job(aliases=)`` used to supply a
    base layer beneath these; it was removed, because an author-declared
    alternate spelling is a second name for one job, and one job having two
    names is the divergence this codebase keeps paying for. A user who wants a
    short name says so in their own config, where it cannot surprise anyone
    reading the job.

    Args:
        merged_config: The merged project configuration dictionary
            (from ``auto_discover``).

    Returns:
        Mapping of alias name -> target job name.
    """
    from functualize.app.config import resolve_app_settings

    result: dict[str, str] = {}
    # The existing layer reader has already decided which files participate.
    # Apply them from global to nearest project so the closest alias wins.
    for layer in reversed(resolve_app_settings(Path.cwd()).layers):
        layer_aliases = layer.values.get("aliases")
        if isinstance(layer_aliases, dict):
            result.update(layer_aliases)

    aliases = merged_config.get("aliases")
    if isinstance(aliases, dict):
        result.update(aliases)
    return result


def _diagnostic_scope(effective_args: list[str]) -> AbstractContextManager[None]:
    """`diagnostic_boot()` when these args name a diagnostic builtin, else nothing.

    The family name is the token after ``builtin`` — `func builtin why hello`
    names `why`. Read positionally rather than through click, because the
    decision has to be made *before* `cli_app()` runs: the app boots inside
    `FunctualizeApp.__init__`, so by the time any callback could ask, the boot
    that would have exited has already happened.

    Global flags are already gone by here — `detect_mode` returns
    `effective_args` with the pre-boot globals stripped — so the token after
    `builtin` is the family and not an option's value.
    """
    import contextlib

    from functualize._cli.builtins import BUILTIN_ROOT, DIAGNOSTIC_BUILTINS
    from functualize.app.utils import diagnostic_boot

    family = ""
    if BUILTIN_ROOT in effective_args:
        after = effective_args[effective_args.index(BUILTIN_ROOT) + 1 :]
        family = next((token for token in after if not token.startswith("-")), "")
    if family in DIAGNOSTIC_BUILTINS:
        return diagnostic_boot()
    return contextlib.nullcontext()


# ─── Group handler ───────────────────────────────────────────────────────


def _plugin_namespace_names(plugin_commands: list[Any]) -> set[str]:
    """Return namespaces (plus dotted ancestor prefixes) of plugin commands.

    Plugin commands registered at APP_READY (e.g. the ``mcp`` namespace) are
    invisible to pre-boot mode detection, which only AST-scans jobs for
    ``JOB_GROUP``. This mirrors the ancestor-expansion done for job groups
    (see ``utils.read_routing_names_from_cache``) so a dotted plugin namespace
    like ``a.b.c`` also registers ``a`` and ``a.b`` as navigable prefixes.

    Args:
        plugin_commands: Result of ``app.extensions.get_plugin_commands()`` (duck-typed;
            each item exposes a ``namespace`` attribute).

    Returns:
        Set of namespace names including every ancestor prefix.
    """
    names: set[str] = set()
    for cmd in plugin_commands:
        namespace = getattr(cmd, "namespace", None)
        if not namespace:
            continue
        parts = namespace.split(".")
        for i in range(1, len(parts) + 1):
            names.add(".".join(parts[:i]))
    return names


def _run_adhoc_command(
    name: str,
    fn: Any,
    remaining_args: list[str],
    output_format: str,
    *,
    help_text: str | None = None,
    prog_name: str | None = None,
) -> int:
    """Execute a raw plugin callback through an ad-hoc one-off click.Command.

    Mirrors ``register_plugin_commands`` (``adapters/click_params.py``): builds
    a click command directly from the callback's signature and captures its
    return value for ``--emit-format`` parity. Jobs go through
    ``create_job_click_command`` at their call sites instead.

    Args:
        name: The command name to register the callback under.
        fn: The raw plugin callback (its signature drives option parsing).
        remaining_args: CLI args passed after the command name.
        output_format: The ``--emit-format`` flag value (json, text, or none).
        help_text: Optional help string.
        prog_name: How the command names itself in usage and error output.
            Defaults to ``name``, which is only right for a top-level command:
            for a namespaced one the usage line must be the whole path the user
            typed, or `--help` advertises a command that does not exist.

    Returns:
        Exit code (0 = success).
    """
    from functualize.app.adapters.click_params import (
        create_callback_click_command,
        invoke_command_capturing,
    )

    command = create_callback_click_command(name, fn, help_text)
    return invoke_command_capturing(
        command,
        remaining_args,
        output_format,
        prog_name=prog_name or name,
        emit_return=True,
    )


def _materialize_for_dispatch(
    app: Any, job_descriptor: Any
) -> tuple[Any, Any, str | None]:
    """Resolve a live function + config_class for a descriptor via the engine.

    Under lazy boot (warm cache) descriptors carry ``function=None``; the
    engine materializes the registered entry, importing ONLY the target
    job's module. Falls back to the descriptor's own live function when
    the engine doesn't know the job (exotic provider paths).

    Returns:
        (function, config_class, None) on success;
        (None, None, error_message) on failure.
    """
    from functualize.app.utils import DIValidationError, JobMaterializationError

    try:
        registered = app.execution_engine.materialize_job(job_descriptor.name)
        return registered.function, registered.config_class, None
    except KeyError:
        if job_descriptor.function is not None:
            return job_descriptor.function, None, None
        return None, None, "job is not registered with the execution engine"
    except (JobMaterializationError, DIValidationError) as exc:
        return None, None, str(exc)


def _render_group_option_rows(specs: list[Any]) -> list[tuple[str, str]]:
    """``(flag spelling, help)`` rows for a group listing's Options section."""
    from functualize.app.utils import (
        JobDescriptor,
        build_effective_contract,
        grammar_help_rows,
    )

    rows: list[tuple[str, str]] = []
    for spec in specs:
        pseudo = JobDescriptor(name=f"{spec.group}.__g__", group=spec.group)
        contract = build_effective_contract(pseudo, {spec.group: spec})
        rows.extend(grammar_help_rows(contract, include_group_options=True))
    return rows


def _contract_for_descriptor(descriptor: Any, group_specs: Mapping[str, Any]) -> Any:
    from functualize.app.utils import JobDescriptor, build_effective_contract

    if not isinstance(getattr(descriptor, "parameters", None), (tuple, list)):
        descriptor = JobDescriptor(
            name=str(getattr(descriptor, "name", "")),
            group=getattr(descriptor, "group", None),
        )
    return build_effective_contract(descriptor, group_specs)


def _group_specs_map(
    app: Any, cached_specs: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    specs: dict[str, Any] = dict(cached_specs or {})
    pipeline = getattr(app, "_resolution_pipeline", None)
    if pipeline is not None and callable(
        getattr(pipeline, "get_group_options_spec", None)
    ):
        for group_name in list(specs):
            loaded = pipeline.get_group_options_spec(group_name)
            if loaded is not None:
                specs[group_name] = loaded
    return specs


def _walk_trie_node(trie: Any, path: tuple[str, ...]) -> Any:
    node = trie.root
    for seg in path:
        nxt = node.children.get(seg) or trie.step(node, seg)
        if nxt is None:
            break
        node = nxt
    return node


def _split_workflow_flags(
    tokens: Sequence[str],
) -> tuple[list[str], dict[str, Any], str | None]:
    """Strip ``--wf-*`` flags from post-command tokens of a ``@workflow`` job."""
    from functualize.app.adapters.workflow_flags import _OMITTED

    bool_flags = {
        "--wf-status": "wf_status",
        "--wf-retry-epilogue": "wf_retry_epilogue",
    }
    value_flags = {
        "--wf-input": "wf_input",
        "--wf-gate": "wf_gate",
        "--wf-run-id": "wf_run_id",
    }
    optional_flags = {
        "--wf-resume": "wf_resume",
        "--wf-show": "wf_show",
    }
    wf_kwargs: dict[str, Any] = {}
    cleaned: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            cleaned.extend(tokens[i:])
            break
        name, sep, inline = tok.partition("=")
        if name in bool_flags:
            if sep == "=":
                return [], {}, f"'{name}' is a flag and takes no value."
            wf_kwargs[bool_flags[name]] = True
            i += 1
        elif name in value_flags:
            if sep == "=":
                wf_kwargs[value_flags[name]] = inline
                i += 1
            elif i + 1 >= len(tokens):
                return [], {}, f"Option '{name}' requires an argument."
            else:
                wf_kwargs[value_flags[name]] = tokens[i + 1]
                i += 2
        elif name in optional_flags:
            if sep == "=":
                wf_kwargs[optional_flags[name]] = inline
                i += 1
            elif i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                wf_kwargs[optional_flags[name]] = tokens[i + 1]
                i += 2
            else:
                wf_kwargs[optional_flags[name]] = _OMITTED
                i += 1
        else:
            cleaned.append(tok)
            i += 1
    return cleaned, wf_kwargs, None


def _format_grammar_finding(
    finding: Any,
    descriptor: Any | None,
    *,
    consumed: Sequence[str] = (),
    raw_tokens: Sequence[str] = (),
) -> tuple[str, int]:
    from functualize._cli.dispatch import is_known_global_flag

    code = finding.code
    name = finding.name
    if code == "input_underscore_flag":
        canon = finding.claims[0].field if finding.claims else ""
        return (
            f"Error: unknown option '{name}'. Use canonical spelling '{canon}'.",
            2,
        )
    if code == "input_inline_bool":
        neg = finding.claims[0].field if finding.claims else ""
        return (
            f"Error: '{name}' is a flag and takes no value. Use '{neg}' to turn it off.",
            2,
        )
    if code == "missing_option_value":
        return f"Error: Option '{name}' requires an argument.", 2
    if code == "unexpected_argument":
        return f"Error: Got unexpected extra argument ({name})", 2
    if code == "unexpected_literal":
        return "Error: unexpected '--' before a command.", 2
    if code == "input_repeat_conflict":
        return (
            f"Error: Option '{name}' was supplied multiple times with conflicting values.",
            2,
        )
    if code == "unused_group_option":
        job_lbl = descriptor.name if descriptor is not None else finding.job
        return (
            f"Error: Group option '--{name.replace('_', '-')}' was supplied "
            f"but is not accepted by '{job_lbl}'.",
            2,
        )
    if code == "unknown_option":
        if descriptor is None and is_known_global_flag(name):
            group_name = (
                consumed[0] if consumed else (raw_tokens[0] if raw_tokens else "")
            )
            return (
                f"Error: global option '{name}' must come before the group name '{group_name}'.\n"
                "Global options go before the group; job options follow the job name.",
                2,
            )
        return f"Error: No such option: {name}", 2
    reasons = "; ".join(
        f"{c.owner.name or c.field}" for c in getattr(finding, "claims", ())
    )
    detail = f" ({reasons})" if reasons else ""
    return f"Error: Input contract conflict on '{name}'{detail}.", 2


def _render_job_help(
    prog_label: str,
    descriptor: Any,
    contract: Any,
    *,
    node: Any | None = None,
    jobs_by_path: Mapping[str, Any] | None = None,
    plugins_by_path: Mapping[str, Any] | None = None,
    entries_by_path: Mapping[tuple[str, ...], Any] | None = None,
) -> int:
    from functualize.app.utils import grammar_argument_rows, grammar_help_rows

    arguments = grammar_argument_rows(contract)
    arg_str = " ".join(label.split()[0] for label, _ in arguments)
    suffix = f" [OPTIONS]{' ' + arg_str if arg_str else ''}"
    print(f"Usage: {prog_label}{suffix}")
    doc = (getattr(descriptor, "docstring", None) or "").strip()
    if doc:
        print(f"\n{doc}")
    if arguments:
        print("\nArguments:")
        width = max(len(label) for label, _ in arguments)
        for label, description in arguments:
            print(f"  {label.ljust(width)}  {description}".rstrip())
    rows = grammar_help_rows(
        contract,
        include_workflow_flags=getattr(descriptor, "workflow", None) is not None,
    )
    rows.append(("-h, --help", "Show this message and exit."))
    print("\nOptions:")
    width = max(len(flag) for flag, _ in rows)
    for flag, desc in rows:
        print(f"  {flag.ljust(width)}  {desc}".rstrip())
    if node is not None and node.children:
        children = sorted(node.children.values(), key=lambda c: c.segment)
        sub_groups = sorted(c.segment for c in children if c.children)
        if sub_groups:
            print("\nSub-groups:")
            for sg in sub_groups:
                print(f"  {sg}")
        cmds: list[tuple[str, str]] = []
        for child in children:
            if not child.has_payload:
                continue
            d = (entries_by_path or {}).get(child.path) or (jobs_by_path or {}).get(
                child.payload or ""
            )
            if d is not None:
                cmds.append((child.segment, (d.docstring or "").strip().split("\n")[0]))
            elif (pc := (plugins_by_path or {}).get(child.payload or "")) is not None:
                cmds.append((child.segment, (pc.help_text or "").strip()))
        if cmds:
            print("\nCommands:")
            cw = max(len(n) for n, _ in cmds)
            for n, d in sorted(cmds, key=lambda e: e[0]):
                print(f"  {n.ljust(cw)}  {d}".rstrip())
    return 0


def _execute_scanned_job(
    app: Any,
    descriptor: Any,
    contract: Any,
    parsed: Any,
    *,
    wf_kwargs: dict[str, Any] | None = None,
    prog_label: str,
    surface: str,
    output_format: str,
    prompt_gates: bool,
    force: bool,
    run_tags: Mapping[str, str] | None,
    node: Any | None = None,
    jobs_by_path: Mapping[str, Any] | None = None,
    plugins_by_path: Mapping[str, Any] | None = None,
    entries_by_path: Mapping[tuple[str, ...], Any] | None = None,
    on_start: Callable[[], None] | None = None,
    on_end: Callable[[], None] | None = None,
) -> int:
    from functualize.app.adapters._request_builder import execute_reduced_invocation
    from functualize.app.adapters.click_params import discovery_refusal_message
    from functualize.app.utils import reduce

    if parsed.help_requested:
        return _render_job_help(
            prog_label,
            descriptor,
            contract,
            node=node,
            jobs_by_path=jobs_by_path,
            plugins_by_path=plugins_by_path,
            entries_by_path=entries_by_path,
        )
    reduced = reduce(parsed, contract)
    if (refusal := discovery_refusal_message(app, descriptor.name)) is not None:
        details = " ".join(
            _format_grammar_finding(finding, descriptor, consumed=parsed.consumed)[0]
            .removeprefix("Error: ")
            .replace("\n", " ")
            for finding in reduced.findings
        )
        print(f"Error: {refusal} {details}".rstrip(), file=sys.stderr)
        return 2
    if reduced.findings:
        msg, code = _format_grammar_finding(
            reduced.findings[0], descriptor, consumed=parsed.consumed
        )
        print(msg, file=sys.stderr)
        return code

    if reduced.group_option_values:
        logger.debug(
            "Group options consumed mid-path: %s",
            dict(reduced.group_option_values),
        )
    function, _config_class, error = _materialize_for_dispatch(app, descriptor)
    if function is None:
        print(
            f"Error: Job '{descriptor.name}' could not be loaded: {error}",
            file=sys.stderr,
        )
        return 1
    _warn_collisions(app, descriptor)
    return execute_reduced_invocation(
        app,
        name=descriptor.name,
        reduced=reduced,
        workflow_kwargs=wf_kwargs,
        surface=surface,  # type: ignore[arg-type]
        output_format=output_format,
        prompt_gates=prompt_gates,
        force=force,
        run_tags=run_tags,
        on_start=on_start,
        on_end=on_end,
    )


def _scan_with_wf(
    trie: Any,
    tokens: Sequence[str],
    contracts_for: Callable[[str], Any],
    lookup_desc: Callable[[str | None], Any],
    *,
    start: tuple[str, ...] = (),
) -> tuple[Any, dict[str, Any] | None, str | None]:
    from functualize.app.utils import scan

    parsed = scan(trie, contracts_for, tokens, start=start)
    desc = lookup_desc(parsed.payload)
    if (
        desc is None
        or getattr(desc, "workflow", None) is None
        or parsed.help_requested
        or parsed.bad_path is not None
    ):
        return parsed, None, None
    route_end = 0
    for occ in parsed.occurrences:
        if occ.kind.value == "route":
            route_end = occ.index + 1
    post = list(tokens[route_end:])
    cleaned_post, wf_kwargs, wf_err = _split_workflow_flags(post)
    if wf_err is not None:
        return parsed, None, wf_err
    if wf_kwargs:
        rescan_tokens = [*tokens[:route_end], *cleaned_post]
        parsed = scan(trie, contracts_for, rescan_tokens, start=start)
    return parsed, wf_kwargs or None, None


def _warn_collisions(app: Any, descriptor: Any) -> None:
    """Print the job's collision findings to stderr, one line each, before it runs.

    The collision stays a warning -- the surviving claimant runs -- but a user
    who typed the command learns here, not later, that another job wanted it.
    """
    from functualize._cli.info import collision_notices

    for line in collision_notices(app).get(descriptor.name, ()):
        print(line, file=sys.stderr)


def _show_dotted_group_error(token: str, path: tuple[str, ...]) -> int:
    """Explain the shell spelling for a token that crossed group edges."""
    print(
        f"Error: '{token}' crosses a group; navigate groups with spaces: "
        f"func {' '.join(path)}",
        file=sys.stderr,
    )
    return 2


def _dispatch_group(
    app: Any,
    args: list[str],
    group_names: set[str],
    *,
    output_format: str = "none",
    prompt_gates: bool = False,
    force: bool = False,
    run_tags: Mapping[str, str] | None = None,
) -> int:
    """Resolve and execute a group sub-command against an already-booted app.

    Post-boot half of GROUP handling, also reused by the UNKNOWN fallback in
    ``_handle_job``. Because the app is already booted, this sees both job
    groups (from ``JOB_GROUP``) and plugin-registered command groups (from
    ``app.extensions.get_plugin_commands()``), so ``func mcp serve`` resolves here.

    Navigation is a single walk of the group trie (A4), which replaced a greedy
    dotted-prefix loop over a merged name set. The trie carries job groups,
    plugin namespaces and the caller's pre-boot group names in one shape, so
    ``func infra aws launch`` is one descent instead of a prefix match followed
    by a separate qualified-name lookup.

    A node is a **command** when it carries a payload and has no children;
    everything else — including a duality node that is both runnable and
    navigable — is a group. That is what the pre-trie code did (a duality name
    appears in ``group_names``, so its segment was consumed as a group and the
    listing printed), and A4.1 is a zero-behavioral-diff task. Letting a
    payload win over its own subtree is the change
    :attr:`TrieResolution.is_group_listing` encodes, and it is deliberately not
    taken here.

    Precedence within a group (D3): a job wins over a plugin command on an
    exact path conflict — applied when the trie is built, so a shadowed plugin
    command is absent rather than skipped at each lookup.

    Args:
        app: The already-booted FunctualizeApp (duck-typed).
        args: ``[group_segment_1, ..., sub_command?, ...remaining_args]``.
        group_names: Known job group names (including ancestor prefixes).
        output_format: The ``--emit-format`` flag value (auto, json, ndjson, raw, none).

    Returns:
        Exit code (0 = success).
    """
    from functualize.app.commands import (
        job_trie_path,
        plugin_command_path,
        unshadowed_plugin_commands,
    )
    from functualize.app.utils import (
        build_group_trie,
        discovery_hash_for,
        read_group_options_from_cache,
        resolve_cache_path,
    )

    all_jobs = app.get_jobs()
    jobs_by_path = {job_trie_path(j): j for j in all_jobs}
    plugin_commands = unshadowed_plugin_commands(app)
    plugins_by_path: dict[str, Any] = {
        plugin_command_path(cmd): cmd for cmd in plugin_commands
    }
    plugin_rows: list[tuple[str | None, str]] = [
        (getattr(cmd, "namespace", None), cmd.name) for cmd in plugin_commands
    ]
    group_option_specs = read_group_options_from_cache(
        resolve_cache_path(Path.cwd()),
        discovery_hash=discovery_hash_for(app),
    )
    group_specs = _group_specs_map(app, group_option_specs)

    trie = build_group_trie(
        [(job.group, job.name, "job") for job in all_jobs],
        plugin_rows,
        groups=[g for g in group_names if g and all(g.split("."))],
        builtin=False,
        group_options=group_specs,
    )

    contract_cache: dict[str, Any] = {}

    def _contracts_for(name: str) -> Any:
        if name not in contract_cache:
            d = jobs_by_path.get(name) or app.get_job(name)
            if d is None:
                from functualize.app.utils import (
                    JobDescriptor,
                    build_effective_contract,
                )

                contract_cache[name] = build_effective_contract(
                    JobDescriptor(name=name, group=None), group_specs
                )
            else:
                contract_cache[name] = _contract_for_descriptor(d, group_specs)
        return contract_cache[name]

    parsed, wf_kwargs, wf_err = _scan_with_wf(
        trie,
        args,
        _contracts_for,
        lambda p: jobs_by_path.get(p) if p else None,
    )
    if wf_err is not None:
        print(f"Error: {wf_err}", file=sys.stderr)
        return 2
    if parsed.bad_path is not None:
        return _show_dotted_group_error(parsed.remaining[0], parsed.bad_path)

    node = _walk_trie_node(trie, parsed.path)
    remaining = list(parsed.remaining)
    consumed = list(parsed.consumed)
    cli_path = " ".join(node.path) if node.path else args[0]

    job_descriptor = jobs_by_path.get(parsed.payload or "")
    if job_descriptor is not None and not (
        not node.is_leaf and parsed.help_requested and not parsed.findings
    ):
        return _execute_scanned_job(
            app,
            job_descriptor,
            _contracts_for(job_descriptor.name),
            parsed,
            wf_kwargs=wf_kwargs,
            prog_label=f"func {job_descriptor.command_path}",
            surface="func.group",
            output_format=output_format,
            prompt_gates=prompt_gates,
            force=force,
            run_tags=run_tags,
            node=node,
            jobs_by_path=jobs_by_path,
            plugins_by_path=plugins_by_path,
        )
    if job_descriptor is not None and parsed.help_requested:
        return _render_job_help(
            f"func {job_descriptor.command_path}",
            job_descriptor,
            _contracts_for(job_descriptor.name),
            node=node,
            jobs_by_path=jobs_by_path,
            plugins_by_path=plugins_by_path,
        )

    plugin_cmd = plugins_by_path.get(parsed.payload or "")
    if plugin_cmd is not None and node.has_payload and node.is_leaf:
        leaf_idx = next(
            (o.index for o in reversed(parsed.occurrences) if o.kind.value == "route"),
            len(args) - 1,
        )
        return _run_adhoc_command(
            plugin_cmd.name,
            plugin_cmd.callback,
            list(args[leaf_idx + 1 :]),
            output_format,
            help_text=plugin_cmd.help_text,
            prog_name=f"func {' '.join(node.path)}",
        )

    if parsed.findings:
        msg, code = _format_grammar_finding(
            parsed.findings[0], None, consumed=consumed, raw_tokens=args
        )
        print(msg, file=sys.stderr)
        return code

    # ── A group node ──────────────────────────────────────────────────────
    children = sorted(node.children.values(), key=lambda child: child.segment)
    sub_groups = sorted(child.segment for child in children if child.children)
    entries: list[tuple[str, str]] = []
    from functualize._cli.info import collision_notices

    notices = collision_notices(app)
    entry_notices: dict[str, list[str]] = {}
    for child in children:
        if not child.has_payload:
            continue
        job = jobs_by_path.get(child.payload or "")
        if job is not None:
            entries.append(
                (child.segment, (job.docstring or "").strip().split("\n")[0])
            )
            entry_notices[child.segment] = notices.get(job.name, [])
            continue
        cmd = plugins_by_path.get(child.payload or "")
        if cmd is not None:
            entries.append((child.segment, (cmd.help_text or "").strip()))

    # No sub-command (or only flags left) → list what is here.
    if not remaining or remaining[0].startswith("-"):
        print(f"Usage: func {cli_path} <command> [options]")
        # The group's own flags, plus every ancestor's — inherited options are
        # legal here (`func deploy --env prod web run`), so a listing that
        # showed only this node's own declarations would under-report what the
        # user may type. Outermost-first, matching the order they appear in.
        option_specs = trie.group_options_on_path(node.path)
        option_rows = _render_group_option_rows(option_specs)
        if option_rows:
            print("\nOptions:")
            width = max(len(flag) for flag, _ in option_rows)
            for flag, description in option_rows:
                print(f"  {flag.ljust(width)}  {description}".rstrip())
        if sub_groups:
            print("\nSub-groups:")
            for sub_group in sub_groups:
                print(f"  {sub_group}")
        if entries:
            print("\nCommands:")
            rows = sorted(entries, key=lambda e: e[0])
            # Padded, like the Options block above and every click listing.
            # Unaligned descriptions were the one place in the CLI where a
            # command list did not line up, and a plugin namespace was the
            # most likely place to meet it.
            width = max(len(cmd_name) for cmd_name, _ in rows)
            for cmd_name, desc in rows:
                print(f"  {cmd_name.ljust(width)}  {desc}".rstrip())
                for notice in entry_notices.get(cmd_name, ()):
                    print(f"    {notice}")
        if not sub_groups and not entries:
            print("No commands available.")
        return 0

    # A name a class job and a plain function both claim: nothing is
    # registered under it, so it is not in `entries` and would read as a typo
    # in a real sub-command. It is not a typo — the user declared it, and the
    # reason it cannot run is a contradiction between two files, so the
    # finding's own message (both definitions, both files) is printed and the
    # exit code is USAGE.
    strict_name = ".".join([*node.path, remaining[0]]) if node.path else remaining[0]
    from functualize._cli.info import strict_collision_messages

    if message := strict_collision_messages(app).get(strict_name):
        print(message, file=sys.stderr)
        from functualize.app.utils import ExitCode

        return int(ExitCode.USAGE)

    print(
        f"Error: Unknown command '{remaining[0]}' in group '{cli_path}'.",
        file=sys.stderr,
    )
    available = [name for name, _ in entries] + sub_groups
    if available:
        print(f"Available: {', '.join(sorted(available))}", file=sys.stderr)
    return 1


def _boot_project_app(
    anchor: Path,
    merged_config: dict[str, Any],
    effective: dict[str, list[str]],
    cli_flags: dict[str, Any],
) -> Any:
    """Boot the project's FunctualizeApp over the resolved scan roots.

    Shared by group dispatch and root help, so the commands a group lists and
    the rows ``func --help`` shows come from one boot of one project shape.
    """
    from functualize._cli.config import resolve_cli_config
    from functualize.app import FunctualizeApp
    from functualize.app.config import JobSources, PluginSources

    # ── Boot app (same pattern as _handle_job) ───────────────────────────
    _apply_import_libs(effective.get(IMPORT_LIBS.key, []))
    cli_import_libs = cli_flags.get(IMPORT_LIBS.key, [])
    if cli_import_libs:
        resolved_cli_libs = []
        for lib_path in cli_import_libs:
            p = Path(lib_path)
            if not p.is_absolute():
                p = anchor / p
            resolved_cli_libs.append(str(p.resolve()))
        _apply_import_libs(resolved_cli_libs)

    cli_config = resolve_cli_config(cli_flags=cli_flags)

    cwd_str = str(Path.cwd().resolve())
    all_dirs = list(effective.get("all_directories") or effective[JOBS_DIRECTORIES.key])
    if cwd_str not in all_dirs:
        all_dirs.append(cwd_str)

    job_sources = JobSources(
        directories=all_dirs,
        lazy=True,
    )

    # Extract disabled plugins from config
    _plugins_section = merged_config.get("plugins")
    _disabled_plugins = (
        list(_plugins_section.get("disabled", []))
        if isinstance(_plugins_section, dict)
        else []
    )

    app = FunctualizeApp(
        name="functualize",
        job_sources=job_sources,
        discovery_config=cli_config.discovery,
        config_sources=_config_sources_for_flags(cli_config, cli_flags),
        plugin_sources=PluginSources(disabled=_disabled_plugins)
        if _disabled_plugins
        else None,
    )
    return app


def _handle_group(
    args: list[str],
    anchor: Path,
    merged_config: dict[str, Any],
    effective: dict[str, list[str]],
    cli_flags: dict[str, Any],
    group_names: set[str],
    *,
    output_format: str = "none",
    _app_ref: list[Any] | None = None,
    prompt_gates: bool = False,
    force: bool = False,
    run_tags: Mapping[str, str] | None = None,
) -> int:
    """Handle Mode.GROUP: boot app, then delegate to _dispatch_group.

    Boots the full app (plugins included) and hands off to _dispatch_group,
    which greedily consumes the group path and lists or executes the target
    job or plugin command. Group-path consumption happens post-boot so it can
    see plugin-registered command groups (e.g. ``mcp``) alongside job groups.

    Args:
        args: [group_segment_1, ..., sub_command?, ...remaining_args]
        anchor: Project anchor directory.
        merged_config: Merged project config dict.
        effective: Resolved effective directories.
        cli_flags: Parsed global CLI flags for resolve_cli_config.
        group_names: Set of known group names (including ancestor prefixes).
        output_format: The --emit-format flag value (json, text, or none).
        _app_ref: Optional mutable container; if provided, the constructed
            FunctualizeApp is appended so callers can access it for perf reporting.

    Returns:
        Exit code (0 = success).
    """
    app = _boot_project_app(anchor, merged_config, effective, cli_flags)

    # Deposit app reference for perf reporting by caller
    if _app_ref is not None:
        _app_ref.append(app)

    # Post-boot resolution (job groups + plugin command groups) lives in
    # _dispatch_group, shared with the UNKNOWN fallback in _handle_job.
    return _dispatch_group(
        app,
        args,
        group_names,
        output_format=output_format,
        prompt_gates=prompt_gates,
        force=force,
        run_tags=run_tags,
    )


# ─── Direct job handler ──────────────────────────────────────────────────


def _handle_job(
    args: list[str],
    anchor: Path,
    merged_config: dict[str, Any],
    effective: dict[str, list[str]],
    cli_flags: dict[str, Any],
    *,
    output_format: str = "none",
    _app_ref: list[Any] | None = None,
    prompt_gates: bool = False,
    force: bool = False,
    run_tags: Mapping[str, str] | None = None,
) -> int:
    """Handle Mode.JOB: boot app, find job, parse args, execute.

    Separation of concerns:
    - ROUTING: already done by detect_mode() before this is called
    - PARSING: local Click instance (for --help, type coercion, validation)
    - EXECUTION: FunctualizeApp.execution_engine (DI, hooks, middleware)

    Args:
        args: [job_name, ...remaining_args]
        anchor: Project anchor directory.
        merged_config: Merged project config dict.
        effective: Resolved effective directories.
        cli_flags: Parsed global CLI flags for resolve_cli_config.
        output_format: The --emit-format flag value (json, text, or none).
        _app_ref: Optional mutable container; if provided, the constructed
            FunctualizeApp is appended so callers can access it for perf reporting.

    Returns:
        Exit code (0 = success).
    """
    from functualize._cli.config import resolve_cli_config
    from functualize.app import FunctualizeApp
    from functualize.app.config import PluginSources

    # Extract user-configured aliases and determine the target job name.
    aliases = _extract_aliases(merged_config)
    raw_name = args[0]
    # Alias expansion happens here; shadowing (direct job name wins) is
    # already handled by detect_mode which checks job_names before aliases.
    job_name = aliases.get(raw_name, raw_name)
    # Jobs register under the normalized name, so canonicalize before anything
    # downstream looks the job up. `detect_mode` already accepted the Python
    # spelling; without this it would route `func build_wheel` to a Click app
    # that only knows `build-wheel`, turning a recognized job into "no such
    # command" — recognized in one breath and denied in the next.
    from functualize.app.utils import normalize_name

    job_name = normalize_name(job_name) or job_name
    remaining_args = args[1:]

    # Apply import_libs to sys.path before importing any job modules
    # Merge CLI-provided import_libs (highest priority) with effective import_libs
    _apply_import_libs(effective.get(IMPORT_LIBS.key, []))
    cli_import_libs = cli_flags.get(IMPORT_LIBS.key, [])
    if cli_import_libs:
        # CLI import_libs are relative to CWD, resolve them against anchor
        resolved_cli_libs = []
        for lib_path in cli_import_libs:
            p = Path(lib_path)
            if not p.is_absolute():
                p = anchor / p
            resolved_cli_libs.append(str(p.resolve()))
        _apply_import_libs(resolved_cli_libs)

    # Resolve full CLI config (uses cli_flags for precedence)
    cli_config = resolve_cli_config(cli_flags=cli_flags)

    # Build job sources from the already-resolved effective directories
    # plus CWD (auto_discover always scans CWD at depth 0 for .py files)
    from functualize.app.config import JobSources as _JobSources

    cwd_str = str(Path.cwd().resolve())
    all_dirs = list(effective.get("all_directories") or effective[JOBS_DIRECTORIES.key])
    if cwd_str not in all_dirs:
        all_dirs.append(cwd_str)

    job_sources = _JobSources(
        directories=all_dirs,
        lazy=True,
    )

    # Extract disabled plugins from config
    _plugins_section = merged_config.get("plugins")
    _disabled_plugins = (
        list(_plugins_section.get("disabled", []))
        if isinstance(_plugins_section, dict)
        else []
    )

    # Boot FunctualizeApp with full DI, hooks, and plugin support
    app = FunctualizeApp(
        name="functualize",
        job_sources=job_sources,
        discovery_config=cli_config.discovery,
        config_sources=_config_sources_for_flags(cli_config, cli_flags),
        plugin_sources=PluginSources(disabled=_disabled_plugins)
        if _disabled_plugins
        else None,
    )

    # Deposit app reference for perf reporting by caller
    if _app_ref is not None:
        _app_ref.append(app)

    # Look up job by name from the booted app
    jobs = app.get_jobs()
    job_descriptor = None
    for j in jobs:
        if j.name == job_name:
            job_descriptor = j
            break

    if job_descriptor is None:
        # ── A strict collision is a declared name, not an unknown one ─────
        # Neither claimant registered, so the lookup above found nothing. The
        # finding names both definitions and both files; printing it beats
        # both the plugin fallback below and "Unknown command", because the
        # user typed a name they wrote and the answer is a contradiction
        # between files rather than a typo.
        #
        # The name may span tokens: when every method of a group is refused —
        # the same job class from two sources — the group itself has no
        # registered member, so `func pg start` routes here with `pg` alone
        # rather than through group dispatch. The leading words are read as
        # the path they spell, the way group dispatch reads them.
        from functualize._cli.info import strict_collision_messages

        strict = strict_collision_messages(app)
        spelled = [job_name]
        candidates = [job_name]
        for token in remaining_args:
            if token.startswith("-"):
                break
            spelled.append(normalize_name(token) or token)
            candidates.append(".".join(spelled))
        if message := next((strict[n] for n in candidates if n in strict), None):
            print(message, file=sys.stderr)
            from functualize.app.utils import ExitCode

            return int(ExitCode.USAGE)

        # ── Gap A: plugin-registered command dispatch (post-boot) ─────────
        # Plugin command groups (e.g. `mcp`) and ungrouped plugin commands
        # are invisible to pre-boot mode detection, so they land here in
        # UNKNOWN mode with the app already booted. Resolve them now, before
        # emitting the error. Precedence: pre-boot resolution already gave
        # `.py` files / builtins / job groups / job names / aliases priority,
        # so reaching here means nothing else matched (D3).
        # Shadowed commands are dropped here too, so a namespace whose every
        # command is occupied by a job does not stay navigable and then list
        # nothing.
        from functualize.app.commands import unshadowed_plugin_commands

        plugin_commands = unshadowed_plugin_commands(app)
        plugin_namespaces = _plugin_namespace_names(plugin_commands)
        # Recompute job group names (+ ancestors) so mixed job/plugin groups
        # behave identically to GROUP mode.
        job_group_names: set[str] = set()
        for j in jobs:
            if j.group:
                parts = j.group.split(".")
                for i in range(1, len(parts) + 1):
                    job_group_names.add(".".join(parts[:i]))
        merged_group_names = job_group_names | plugin_namespaces
        group_first_segments = {g.split(".")[0] for g in merged_group_names}

        # First segment of any (job or plugin) group → group dispatch.
        if job_name in group_first_segments:
            return _dispatch_group(
                app,
                [job_name, *remaining_args],
                merged_group_names,
                output_format=output_format,
                prompt_gates=prompt_gates,
                force=force,
                run_tags=run_tags,
            )

        # Ungrouped plugin command matching the name → execute directly.
        ungrouped_cmd = next(
            (
                c
                for c in plugin_commands
                if getattr(c, "namespace", None) is None and c.name == job_name
            ),
            None,
        )
        if ungrouped_cmd is not None:
            return _run_adhoc_command(
                ungrouped_cmd.name,
                ungrouped_cmd.callback,
                remaining_args,
                output_format,
                help_text=ungrouped_cmd.help_text,
            )

        if raw_name in aliases:
            # Alias target not found
            print(
                f"Error: Alias '{raw_name}' maps to job '{job_name}', "
                f"which was not found.",
                file=sys.stderr,
            )
        else:
            print(
                f"Error: Unknown command '{job_name}'.",
                file=sys.stderr,
            )
            from functualize._cli.info import explain_missing_job

            explanation = explain_missing_job(job_name, app)
            if explanation:
                print(explanation, file=sys.stderr)
        # Show fuzzy suggestions from the fully-discovered job set, enriched
        # with ungrouped plugin command names + plugin/job group first segments.
        discovered_names = {j.name for j in jobs}
        discovered_names |= {
            c.name for c in plugin_commands if getattr(c, "namespace", None) is None
        }
        discovered_names |= group_first_segments
        from functualize.app.utils import suggest_similar_commands

        suggestions = suggest_similar_commands(job_name, discovered_names)
        if suggestions:
            descriptors_by_name = {descriptor.name: descriptor for descriptor in jobs}
            print("\nDid you mean:", file=sys.stderr)
            for suggestion in suggestions:
                descriptor = descriptors_by_name.get(suggestion)
                path = str(descriptor.command_path) if descriptor else suggestion
                print(f"  func {path}", file=sys.stderr)
            print(file=sys.stderr)
        print("Run 'func' to see all available commands.", file=sys.stderr)
        return 1

    # A dotted identity is still valid for aliases and programmatic calls.
    # Only a token typed at the shell that names a grouped job is a traversal.
    if raw_name not in aliases and job_descriptor.group and "." in raw_name:
        return _show_dotted_group_error(raw_name, job_descriptor.command_path.segments)

    from functualize.app.utils import (
        build_group_trie,
        discovery_hash_for,
        read_group_options_from_cache,
        resolve_cache_path,
    )

    cached_specs = read_group_options_from_cache(
        resolve_cache_path(Path.cwd()),
        discovery_hash=discovery_hash_for(app),
    )
    group_specs = _group_specs_map(app, cached_specs)
    job_contract = _contract_for_descriptor(job_descriptor, group_specs)
    cmd_segs = (
        tuple(job_descriptor.command_path.segments)
        if hasattr(getattr(job_descriptor, "command_path", None), "segments")
        and not isinstance(getattr(job_descriptor, "command_path", None), type(sys))
        and isinstance(
            getattr(getattr(job_descriptor, "command_path", None), "segments", None),
            tuple,
        )
        else (job_descriptor.name,)
    )
    job_trie = build_group_trie(
        [(job_descriptor.group, job_descriptor.name, "job")],
        [],
        builtin=False,
    )
    parsed, wf_kwargs, wf_err = _scan_with_wf(
        job_trie,
        remaining_args,
        lambda _n: job_contract,
        lambda _p: job_descriptor,
        start=cmd_segs,
    )
    if wf_err is not None:
        print(f"Error: {wf_err}", file=sys.stderr)
        return 2
    return _execute_scanned_job(
        app,
        job_descriptor,
        job_contract,
        parsed,
        wf_kwargs=wf_kwargs,
        prog_label=f"func {job_descriptor.command_path}",
        surface="func.job",
        output_format=output_format,
        prompt_gates=prompt_gates,
        force=force,
        run_tags=run_tags,
        on_start=lambda: app.perf_timeline.mark("job.execute.start"),
        on_end=lambda: app.perf_timeline.mark("job.execute.end"),
    )


# ─── Main entry point ────────────────────────────────────────────────────


def _detect_config_class(
    function: Callable[..., Any],
) -> type[Any] | None:
    """The single-file peer path's entry point to the one config-class rule.

    Delegates to the shared detector, reached through the `app.utils`
    re-export because `_cli` may import public folders only.

    Behavior change: this copy lacked the `GroupOptions` guard the other two
    had, so a `GroupOptions` parameter was taken as the job's own config class
    here — leaking the group's flags into the job's `--help` on this path
    alone. Delegating fixes that.
    """
    from functualize.app.utils import detect_config_class

    return detect_config_class(function)


def _render_file_tree_listing(
    raw_file: str,
    trie: Any,
    node: Any,
    entries_by_path: Mapping[tuple[str, ...], Any],
) -> int:
    """Print canonical sub-groups, commands, and options for a file node."""
    prefix = f"func {raw_file}" + (f" {' '.join(node.path)}" if node.path else "")
    print(f"Usage: {prefix} <command> [options]")
    option_specs = trie.group_options_on_path(node.path) if node.path else []
    option_rows = _render_group_option_rows(option_specs)
    if option_rows:
        print("\nOptions:")
        width = max(len(flag) for flag, _ in option_rows)
        for flag, description in option_rows:
            print(f"  {flag.ljust(width)}  {description}".rstrip())
    children = sorted(node.children.values(), key=lambda child: child.segment)
    sub_groups = sorted(child.segment for child in children if child.children)
    if sub_groups:
        print("\nSub-groups:")
        for sub_group in sub_groups:
            print(f"  {sub_group}")
    commands: list[tuple[str, str]] = []
    for child in children:
        if child.has_payload:
            desc = entries_by_path.get(child.path)
            doc = ((desc.docstring or "").strip().split("\n")[0]) if desc else ""
            commands.append((child.segment, doc))
    if commands:
        print("\nCommands:")
        width = max(len(name) for name, _ in commands)
        for name, doc in sorted(commands, key=lambda item: item[0]):
            print(f"  {name.ljust(width)}  {doc}".rstrip())
    return 0


def _match_pep723_entry(
    file_entries: list[tuple[tuple[str, ...], Any]],
    entry_point: str,
) -> tuple[tuple[str, ...], Any] | None:
    """Resolve PEP 723 ``[tool.functualize] job`` against file-owned descriptors."""
    from functualize.app.utils import normalize_name

    norm = normalize_name(entry_point)
    tiers = (
        [
            (segs, d)
            for segs, d in file_entries
            if d.name == entry_point or ".".join(segs) == entry_point
        ],
        [
            (segs, d)
            for segs, d in file_entries
            if norm is not None and (d.name == norm or ".".join(segs) == norm)
        ],
        [(segs, d) for segs, d in file_entries if d.python_name == entry_point],
        [
            (segs, d)
            for segs, d in file_entries
            if norm is not None and segs[-1] == norm
        ],
    )
    for hits in tiers:
        if hits:
            return hits[0]
    return None


def _handle_single_file(
    file_args: list[str],
    *,
    output_format: str = "none",
    _app_ref: list[Any] | None = None,
    prompt_gates: bool = False,
    force: bool = False,
    run_tags: Mapping[str, str] | None = None,
) -> int:
    """Handle single-file execution mode directly over file-owned descriptors."""
    from functualize._cli.pep723 import maybe_delegate_to_uv, parse_script_metadata
    from functualize.app.utils import (
        auto_discover,
        build_group_trie,
        load_single_file_jobs,
        retired_file_selector_targets,
    )

    raw_file = file_args[0]
    file_path = Path(raw_file).resolve()
    if not file_path.exists():
        print(
            f"Error: Cannot import job from '{raw_file}': file not found",
            file=sys.stderr,
        )
        return 1
    if not file_path.is_file():
        print(
            f"Error: Cannot import job from '{raw_file}': not a file", file=sys.stderr
        )
        return 1

    metadata = parse_script_metadata(file_path)
    entry_point = metadata.job if metadata is not None else None
    maybe_delegate_to_uv(file_path, file_args, metadata=metadata)

    from functualize._cli.config import resolve_cli_config
    from functualize.app import FunctualizeApp
    from functualize.app.config import JobSources, PluginSources

    cli_config = resolve_cli_config()
    _apply_import_libs(cli_config.import_libs)

    cwd = Path.cwd()
    discovery_result = auto_discover(cwd)
    single_file_sources = discovery_result.job_sources
    cwd_str = str(cwd.resolve())
    declared = {
        str((cwd / d).resolve())
        for d in (discovery_result.merged_config or {}).get(JOBS_DIRECTORIES.key, [])
        or []
    }
    if single_file_sources.directories:
        kept = [
            d for d in single_file_sources.directories if d != cwd_str or d in declared
        ]
        single_file_sources = JobSources(
            directories=kept or None,
            functions=single_file_sources.functions,
            job_providers=single_file_sources.job_providers,
            children=single_file_sources.children,
            children_glob=single_file_sources.children_glob,
            lazy=single_file_sources.lazy,
        )

    app = FunctualizeApp(
        name="functualize",
        job_sources=single_file_sources,
        discovery_config=cli_config.discovery,
        config_sources=_config_sources_for_flags(cli_config, {}),
        plugin_sources=PluginSources(ambient_directory=False),
    )
    if _app_ref is not None:
        _app_ref.append(app)

    try:
        file_entries, group_option_specs = load_single_file_jobs(app, file_path)
    except ImportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not file_entries:
        print(f"No qualifying functions found in '{file_path}'.")
        return 1

    if entry_point is not None:
        matched = _match_pep723_entry(file_entries, entry_point)
        if matched is None:
            print(
                f"Error: Function '{entry_point}' not found in module '{raw_file}'",
                file=sys.stderr,
            )
            return 1
        target_segments, target_desc = matched
        target_contract = _contract_for_descriptor(target_desc, group_option_specs)
        pep_trie = build_group_trie(
            [(None, ".".join(target_segments), "job")], [], builtin=False
        )
        parsed, wf_kwargs, wf_err = _scan_with_wf(
            pep_trie,
            file_args[1:],
            lambda _n: target_contract,
            lambda _p: target_desc,
            start=target_segments,
        )
        if wf_err is not None:
            print(f"Error: {wf_err}", file=sys.stderr)
            return 2
        return _execute_scanned_job(
            app,
            target_desc,
            target_contract,
            parsed,
            wf_kwargs=wf_kwargs,
            prog_label=entry_point,
            surface="func.single-file",
            output_format=output_format,
            prompt_gates=prompt_gates,
            force=force,
            run_tags=run_tags,
        )

    entries_by_path = {segments: desc for segments, desc in file_entries}
    entries_by_key = {".".join(segments): desc for segments, desc in file_entries}
    group_prefixes = sorted(
        {
            ".".join(segments[:idx])
            for segments, _desc in file_entries
            for idx in range(1, len(segments))
        }
    )
    file_trie = build_group_trie(
        [
            (".".join(segments[:-1]) or None, ".".join(segments), "job")
            for segments, _desc in file_entries
        ],
        [],
        groups=group_prefixes,
        builtin=False,
        group_options=group_option_specs,
    )

    tokens = list(file_args[1:])
    if not tokens or tokens[0] in ("--help", "-h"):
        return _render_file_tree_listing(
            raw_file, file_trie, file_trie.root, entries_by_path
        )

    file_contracts: dict[str, Any] = {}

    def _file_contract_for(key: str) -> Any:
        if key not in file_contracts:
            d = entries_by_key.get(key)
            if d is None:
                from functualize.app.utils import (
                    JobDescriptor,
                    build_effective_contract,
                )

                file_contracts[key] = build_effective_contract(
                    JobDescriptor(name=key, group=None), group_option_specs
                )
            else:
                orig_segs = tuple(key.split("."))
                c = _contract_for_descriptor(d, group_option_specs)
                if c.command_path != orig_segs:
                    from functualize.app.utils import InputReach

                    new_inputs = tuple(
                        replace(
                            it,
                            earliest=orig_segs
                            if it.reach is not InputReach.PATH
                            else it.earliest[: len(orig_segs)],
                        )
                        for it in c.inputs
                    )
                    c = replace(c, command_path=orig_segs, inputs=new_inputs)
                file_contracts[key] = c
        return file_contracts[key]

    parsed, wf_kwargs, wf_err = _scan_with_wf(
        file_trie,
        tokens,
        _file_contract_for,
        lambda p: entries_by_key.get(p) if p else None,
    )
    if wf_err is not None:
        print(f"Error: {wf_err}", file=sys.stderr)
        return 2
    if parsed.bad_path is not None:
        print(
            f"Error: '{parsed.remaining[0]}' crosses a group; navigate groups with "
            f"spaces: func {raw_file} {' '.join(parsed.bad_path)}",
            file=sys.stderr,
        )
        return 2

    node = _walk_trie_node(file_trie, parsed.path)
    remaining = list(parsed.remaining)

    for typed, canon in zip(parsed.consumed, node.path, strict=False):
        if typed != canon:
            print(
                f"Error: Legacy job selector '{typed}' is retired; use canonical "
                f"path: func {raw_file} {' '.join(node.path)}",
                file=sys.stderr,
            )
            return 2

    target_desc = entries_by_path.get(node.path) if node.has_payload else None
    if target_desc is not None and not (
        not node.is_leaf and parsed.help_requested and not parsed.findings
    ):
        command_label = " ".join(node.path)
        return _execute_scanned_job(
            app,
            target_desc,
            _file_contract_for(command_label.replace(" ", ".")),
            parsed,
            wf_kwargs=wf_kwargs,
            prog_label=f"func {raw_file} {command_label}",
            surface="func.single-file",
            output_format=output_format,
            prompt_gates=prompt_gates,
            force=force,
            run_tags=run_tags,
            node=node,
            entries_by_path=entries_by_path,
        )
    if target_desc is not None and parsed.help_requested:
        command_label = " ".join(node.path)
        return _render_job_help(
            f"func {raw_file} {command_label}",
            target_desc,
            _file_contract_for(command_label.replace(" ", ".")),
            node=node,
            entries_by_path=entries_by_path,
        )

    if parsed.findings:
        msg, code = _format_grammar_finding(
            parsed.findings[0],
            None,
            consumed=parsed.consumed,
            raw_tokens=tokens,
        )
        if parsed.findings[0].code == "unknown_option":
            from functualize._cli.dispatch import is_known_global_flag

            if is_known_global_flag(parsed.findings[0].name):
                group_name = parsed.consumed[0] if parsed.consumed else tokens[0]
                msg = (
                    f"Error: global option '{parsed.findings[0].name}' must come before the command.\n"
                    f"Global options go before '{raw_file}' or '{group_name}'; "
                    "job options follow the job name."
                )
        print(msg, file=sys.stderr)
        return code

    if parsed.help_requested or not remaining:
        return _render_file_tree_listing(raw_file, file_trie, node, entries_by_path)

    bad_tok = remaining[0]
    retired_targets = retired_file_selector_targets(file_entries, node.path, bad_tok)
    if retired_targets:
        if len(retired_targets) == 1:
            print(
                f"Error: Legacy job selector '{bad_tok}' is retired; use canonical "
                f"path: func {raw_file} {' '.join(retired_targets[0])}",
                file=sys.stderr,
            )
        else:
            lines = "\n".join(
                f"  func {raw_file} {' '.join(segs)}" for segs in retired_targets
            )
            print(
                f"Error: Legacy job selector '{bad_tok}' is retired; use canonical "
                f"path:\n{lines}",
                file=sys.stderr,
            )
        return 2

    if node.path:
        print(
            f"Error: Unknown command '{bad_tok}' in group '{' '.join(node.path)}'.",
            file=sys.stderr,
        )
    else:
        print(
            f"Error: Unknown command '{bad_tok}' in '{raw_file}'.",
            file=sys.stderr,
        )
    available = sorted(
        f"func {raw_file} {' '.join(segs)}"
        for segs in entries_by_path
        if not node.path or segs[: len(node.path)] == node.path
    )
    if available:
        print("Available:\n  " + "\n  ".join(available), file=sys.stderr)
    return 1


@contextlib.contextmanager
def _quiet_broken_pipe() -> Any:
    """Swallow a ``BrokenPipeError`` escaping the CLI, exiting 0.

    The **job** path is not what this catches — the engine turns every job
    exception into a ``JobResult``, so a broken pipe inside a job is handled at
    the callback (``click_params._exit_quietly_on_broken_pipe``) and that is the
    path `tests/pipeline/test_exit_codes.py` pins. This is the net for output
    produced *outside* a job: group listings, `--help`, schema dumps.

    Deliberately not `signal.SIG_DFL`: restoring the default disposition kills
    the process with 141, and the contract is a quiet **0**. Redirecting the fd
    to ``/dev/null`` before the interpreter's shutdown flush is what stops it
    printing "Exception ignored in: …" to stderr.
    """
    try:
        yield
    except BrokenPipeError:
        import os

        with contextlib.suppress(OSError, ValueError):
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        raise SystemExit(0) from None


def main() -> None:
    """Console entry point — the pipe guard wraps every routing path.

    Thin on purpose: `_run_cli` has many `raise SystemExit` exits, and a
    downstream reader can close the pipe during any of them, so the guard has
    to sit outside all of them rather than at one chosen write site.
    """
    with _quiet_broken_pipe():
        try:
            _run_cli()
        except KeyboardInterrupt:
            raise SystemExit(130) from None


#: The one-time nudge after an installation first registers.
FIRST_RUN_HINT = (
    "Note: first run — 'func builtin self doctor' gives you a health check."
)


def _emit_first_run_hint(stream: Any) -> bool:
    """Print the hint, but only to a terminal. Returns whether it printed.

    **stderr is not a free channel.** `--perf-report json` writes its document
    there, and an unconditional hint corrupted it — two integration tests
    failed on a `JSONDecodeError` at char 0. stdout is worse still, since
    piping job output is the documented way to consume it.

    So the hint is gated on stderr being a terminal, which is the only case
    where a human is reading it. Everywhere else it is silently skipped: a
    convenience must never damage output somebody is parsing.
    """
    try:
        if not stream.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    print(FIRST_RUN_HINT, file=stream)
    return True


def _register_this_installation() -> None:
    """Record this installation in the user-global registry, once.

    **The warm path is one `stat()` and imports nothing.** `_cli.manifest`
    defines dataclasses, and creating a frozen dataclass costs ~0.9ms of
    codegen at import — far more than reading the registry it manages (~39us
    for ten installations). So the fast path computes the marker path with
    stdlib and stats it; the module is imported only on the miss.

    The marker key covers `(binary_path, version)`, so an in-place upgrade
    misses it and refreshes its record instead of being masked forever.

    **Every failure here is silent.** A read-only config directory, a
    container, a sandbox — registration becomes impossible and the command the
    user typed must not care. Bookkeeping never interferes.
    """
    if os.environ.get("FUNCTUALIZE_NO_REGISTER"):
        # Set by doctor's child probes. Without it, reporting *on* the registry
        # adds an entry to it: the probe runs the real entry point, so it
        # registers a phantom installation under the probe's own argv0, and the
        # count grows every time somebody runs doctor.
        return
    try:
        from pathlib import Path

        import functualize
        from functualize.app.utils import resolve_user_config_dir

        version = functualize.__version__
        config_dir = resolve_user_config_dir()

        # Mirrors `_cli.manifest.resolve_binary_path`, recomputed here rather
        # than imported so the warm path stays free of that module's dataclass
        # codegen. `tests/_cli/test_manifest.py` asserts the two agree.
        argv0 = sys.argv[0] if sys.argv else ""
        pyapp = os.environ.get("PYAPP", "")
        if pyapp and pyapp != "1":
            # A standalone binary: `argv0` is `-c` and useless. See
            # `resolve_binary_path`.
            binary_path = str(Path(pyapp).resolve())
        elif not argv0:
            binary_path = ""
        elif "/" in argv0 or "\\" in argv0:
            binary_path = str(Path(argv0).resolve())
        else:
            binary_path = str(Path(sys.executable).parent / argv0)

        import hashlib

        digest = hashlib.sha256(f"{binary_path}\0{version}".encode()).hexdigest()[:16]
        if (config_dir / "installs" / digest).exists():
            return  # already recorded — nothing imported, nothing parsed

        from functualize._cli import manifest as _manifest
        from functualize.app.packaging import detect_from_process

        # Nothing recorded yet at all means this is the very first run of any
        # functualize on this machine — the one moment the hint is useful.
        first_ever = not _manifest.manifest_path(config_dir).exists()

        detection = detect_from_process()
        _manifest.register(
            config_dir,
            binary_path=binary_path,
            runtime_mode=detection.mode.value,
            owning_distribution=detection.owning_distribution,
            python_version=(
                f"{sys.version_info.major}.{sys.version_info.minor}"
                f".{sys.version_info.micro}"
            ),
            functualize_version=version,
        )
        if first_ever:
            _emit_first_run_hint(sys.stderr)
    except Exception:  # noqa: BLE001 - see the docstring: never interfere
        return


def _run_cli() -> None:
    """Entry point — deterministic routing, no exception-based dispatch.

    Architecture:
    1. _extract_global_options(sys.argv) → parse global flags
    2. auto_discover(cwd, overrides=typed_config) → unified discovery
    3. enumerate_job_names(jobs_directories) → candidate names
    4. _extract_aliases(merged_config) → load aliases
    5. detect_mode(sys.argv, job_names=job_names, aliases=aliases) → mode
    6. Route based on mode: direct handlers, no FallbackGroup

    Non-zero exit on unresolvable input.
    """
    # `--version` answers before anything is constructed: no app boot, no
    # discovery, no DI. Read straight from the installed distribution metadata
    # rather than `from functualize import __version__`, which would import the
    # package and defeat the point — this stays inside the pre-boot budget the
    # warm-boot-zero-imports test guards.
    #
    # Position-aware: only recognize --version when it appears BEFORE the first
    # positional argument (the command name). `func --version` prints the
    # version; `func deploy --version v1` passes --version to the job. This is
    # the same convention as other global flags (--log-level, --emit-format, etc.)
    # and unlike --help which Click handles per-command. The prefix walk is
    # `version_requested` in `_cli/dispatch.py`, which applies the same arity
    # rule as the other pre-boot scans — a value-position `--version` is a
    # missing value for the preceding flag, not the version command.
    from functualize._cli.dispatch import version_requested

    _argv_tail = sys.argv[1:]
    if version_requested(_argv_tail):
        import importlib.metadata

        try:
            version = importlib.metadata.version("functualize")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
        print(f"functualize {version}")
        return

    # `self doctor` answers here for the same reason `--version` does, plus a
    # sharper one: `cli_app` boots a full `FunctualizeApp` before any builtin
    # subcommand runs, so a doctor mounted only under the click group would be
    # unreachable in exactly the case it exists for — an installation too
    # broken to boot. Intercepting pre-boot is what lets it report that instead
    # of dying with it.
    #
    # Matched positionally rather than with `in`, so a job named `doctor` or an
    # argument spelled `self` cannot trigger it. The command stays mounted on
    # the group as well (see `builtins.register_builtin_commands`); this is the
    # earlier of two doors to the same code, not a second implementation.
    if _argv_tail[:3] == ["builtin", "self", "doctor"]:
        from functualize._cli.self_cmd import doctor

        doctor.main(_argv_tail[3:], prog_name="func builtin self doctor")
        return

    _register_this_installation()

    # Settings declaring `phase="early"` are read here, beside `--version`,
    # because "early" means *before the app exists* — a flag that changes
    # discovery or config resolution cannot wait for the click callback, which
    # runs after boot. No shipped setting declares one, so this is a single
    # catalog read that does not walk argv (C3.2).
    from functualize._cli.dispatch import scan_early_setting_flags

    early_flags = scan_early_setting_flags(sys.argv[1:])

    from functualize.app import get_perf_timeline

    perf_timeline = get_perf_timeline()

    # Inject the module-level start mark (captured before click import)
    perf_timeline._marks.insert(0, ("cli.module_import.start", _module_import_start_ns))
    perf_timeline.mark("cli.module_import.end")

    perf_timeline.mark("cli.dispatch_imports.start")
    from functualize._cli.builtins import register_builtin_commands
    from functualize._cli.dispatch import Mode, _extract_global_options, detect_mode
    from functualize.app.utils import (
        DiscoveryOverrides,
        auto_discover,
        diagnostic_boot,
        enumerate_group_names,
        enumerate_job_names,
        read_routing_names_from_cache,
    )

    perf_timeline.mark("cli.dispatch_imports.end")

    # Phase 0: Extract global options from argv (needed for overrides)
    global_opts, cli_flags = _extract_global_options(sys.argv)
    cli_flags = {**early_flags, **cli_flags}

    # Phase 0b: Run tags, merged before discovery so no tag is parsed after
    # boot. Lowest to highest: the global config's `[run] tags`, then
    # FUNCTUALIZE_RUN_TAGS, then `--run-tag`. A refusal is a usage error —
    # exit 2, unlike the `cli_app` validation block's 1 — and it blocks every
    # mode, BUILTIN included, because the environment is read for all of them.
    run_tags = _merge_run_tags(global_opts.run_tags)

    # Phase 1: Unified discovery with CLI overrides
    perf_timeline.mark("cli.discovery.start")
    cwd = Path.cwd()
    typed_config = DiscoveryOverrides(
        scan_depth=cli_flags.get(SCAN_DEPTH.key),
        import_libs=cli_flags.get(IMPORT_LIBS.key),
        jobs_directories=cli_flags.get(JOBS_DIRECTORIES.key),
        extra_directories=cli_flags.get(EXTRA_DIRECTORIES.key),
        exclude_patterns=cli_flags.get(EXCLUDE_PATTERNS.key),
    )
    discovery_result = auto_discover(cwd, overrides=typed_config)
    anchor = discovery_result.anchor
    merged_config = discovery_result.merged_config
    # Build effective dict for downstream handlers (_handle_job, _handle_bare)
    effective: dict[str, list[str]] = {
        JOBS_DIRECTORIES.key: discovery_result.jobs_directories,
        IMPORT_LIBS.key: discovery_result.import_libs,
        # Every scan root auto_discover resolved — jobs_directories plus
        # extra_directories and the CWD pre-filter results. Handlers must boot
        # the app over these, or extra_directories jobs silently vanish.
        "all_directories": list(discovery_result.job_sources.directories or []),
    }
    # Phase 1b: Pre-boot name resolution (cache-first)
    # Resolve from cwd — the same starting point build_cached_provider uses —
    # so the reader and the cache writer agree on the file location.
    from functualize.app.utils import resolve_cache_path

    cache_path = resolve_cache_path(cwd)
    _routing_job_filter = _build_routing_job_filter(cli_flags, merged_config)
    cached = read_routing_names_from_cache(cache_path, job_filter=_routing_job_filter)

    if cached is not None:
        job_names, group_names = cached
    else:
        # Cold boot: AST scan fallback
        _scan_roots = effective["all_directories"] or effective[JOBS_DIRECTORIES.key]
        job_names = enumerate_job_names(_scan_roots)
        group_names = enumerate_group_names(_scan_roots)

    # Apply log level from global_opts before any app boot
    # Default to INFO (matches old behavior) so rc.log() output is visible
    log_level = global_opts.log_level if global_opts.log_level is not None else "INFO"
    # When --emit-format is json or text, explicitly route logging to stderr
    # to ensure log output does not contaminate stdout pipe data.
    # Python's logging.basicConfig() defaults to stderr, but we make it
    # explicit here for clarity and safety.
    logging.basicConfig(
        level=log_level,
        force=True,
        stream=sys.stderr,
        # Message only. The default format puts `WARNING:functualize.
        # _discovery.cached_provider:` in front of the user on every command
        # that hits a broken job module — a logger name and an internal module
        # path, for what is a plain "this file did not load" message. Job
        # output through `rc.log()` reads the same way: it is the program
        # talking, not a library's debug channel.
        format="%(message)s",
    )

    # Load aliases (declaration cache + config) for dispatch
    aliases = _extract_aliases(merged_config)

    # Phase 2: Mode detection with full awareness
    mode, effective_args = detect_mode(
        sys.argv, job_names=job_names, group_names=group_names, aliases=aliases
    )
    perf_timeline.mark("cli.discovery.end")

    # Special case: --help flag should always go through Click for help display
    # If there's a positional that's a JOB or potential job (UNKNOWN may be a
    # function-level job), let _handle_job deal with --help.
    # Otherwise route to BUILTIN for top-level help.
    if (
        ("--help" in sys.argv[1:] or "-h" in sys.argv[1:])
        and mode is not Mode.JOB
        and mode is not Mode.SINGLE_FILE
        and mode is not Mode.UNKNOWN
        and mode is not Mode.GROUP
    ):
        register_builtin_commands(cli_app)
        cli_app.discovered_rows = lambda: _discovered_help_rows(
            anchor, merged_config, effective, cli_flags
        )
        # `--help` prints and stops. It never runs a job, so a project-wide
        # contradiction — two files contesting one group's flags — has nothing
        # to make ambiguous here, and killing a help request over it left a
        # user with a broken project unable to read the manual for the command
        # that would explain it (`func builtin why --help` exited 2 with an
        # empty stdout). Unconditional, not `_diagnostic_scope`: the rule is
        # about *running*, and this path runs nothing (decision D-4).
        try:
            with diagnostic_boot():
                cli_app()
        finally:
            cli_app.discovered_rows = None
        return

    # Resolve output format from global options. Unset → "auto": the emitter
    # resolves it by surface at emit time (piped → §C.2 serialize, TTY →
    # nothing), so a raw stdout dump never lands on an interactive terminal.
    output_format = global_opts.output if global_opts.output is not None else "auto"

    # ── Perf report setup for direct-dispatch modes ──────────────────────
    perf_format = global_opts.perf_report  # None, "text", or "json"
    perf_filter = global_opts.perf_filter
    app_ref: list[Any] = []  # handlers deposit FunctualizeApp here

    # ── Workflow gate flags ────────────────────────────────────────────────
    prompt_gates = global_opts.prompt_gates
    force = global_opts.force

    # Phase 3: Direct routing — no FallbackGroup
    if mode is Mode.SINGLE_FILE:
        try:
            exit_code = _handle_single_file(
                effective_args,
                output_format=output_format,
                _app_ref=app_ref,
                prompt_gates=prompt_gates,
                force=force,
                run_tags=run_tags,
            )
        finally:
            if perf_format is not None and app_ref:
                _print_perf_report(app_ref[0], perf_format, perf_filter)
        raise SystemExit(exit_code)

    if mode is Mode.JOB:
        try:
            exit_code = _handle_job(
                effective_args,
                anchor,
                merged_config,
                effective,
                cli_flags,
                output_format=output_format,
                _app_ref=app_ref,
                prompt_gates=prompt_gates,
                force=force,
                run_tags=run_tags,
            )
        finally:
            if perf_format is not None and app_ref:
                _print_perf_report(app_ref[0], perf_format, perf_filter)
        raise SystemExit(exit_code)

    if mode is Mode.GROUP:
        try:
            exit_code = _handle_group(
                effective_args,
                anchor=anchor,
                merged_config=merged_config,
                effective=effective,
                cli_flags=cli_flags,
                group_names=group_names,
                output_format=output_format,
                _app_ref=app_ref,
                prompt_gates=prompt_gates,
                force=force,
                run_tags=run_tags,
            )
        finally:
            if perf_format is not None and app_ref:
                _print_perf_report(app_ref[0], perf_format, perf_filter)
        sys.exit(exit_code)

    if mode is Mode.BARE:
        try:
            _handle_bare(anchor, merged_config, effective, cli_flags, _app_ref=app_ref)
        finally:
            if perf_format is not None and app_ref:
                _print_perf_report(app_ref[0], perf_format, perf_filter)
        return

    if mode is Mode.UNKNOWN:
        # The lightweight enumeration only finds file-stem jobs. CWD scanning
        # may discover function-level jobs (e.g., `run` inside `dummy.py`).
        # Try to execute as a job first; if the full app boot can't find it
        # either, _handle_job returns 1 with its own error message.
        #
        # `prompt_gates`/`force` must be forwarded here exactly as Mode.JOB
        # forwards them. UNKNOWN is the same job about to run — the only
        # difference is that the cheap enumeration had not yet learned the
        # name. Omitting a flag here made it silently ignored on a cold
        # discovery cache and honoured on every warm run afterwards.
        #
        # The flag that taught this lesson was `--scope-id`, a pre-command
        # global addressing persisted state, and it is gone: a workflow's scope
        # is now addressed by the post-command `--wf-resume`, which cannot
        # reach this scan at all. The rule outlives it — anything added to
        # Mode.JOB's call belongs in this one too.
        try:
            exit_code = _handle_job(
                effective_args,
                anchor,
                merged_config,
                effective,
                cli_flags,
                output_format=output_format,
                _app_ref=app_ref,
                prompt_gates=prompt_gates,
                force=force,
                run_tags=run_tags,
            )
        finally:
            if perf_format is not None and app_ref:
                _print_perf_report(app_ref[0], perf_format, perf_filter)
        raise SystemExit(exit_code)

    # BUILTIN mode: plain Click group (no FallbackGroup).
    #
    # **The pre-command globals split here, and the split is exact.** BUILTIN
    # mode takes the ones that configure *discovery and the process* and
    # rejects the three that configure *a run*:
    #
    #     func --log-level ERROR      builtin version  -> functualize 0.4.0
    #     func --config-directory /tmp builtin version -> functualize 0.4.0
    #     func --exclude nothing.py   builtin version  -> functualize 0.4.0
    #     func --emit-format json          builtin version  -> No such option
    #     func --force                builtin version  -> No such option
    #     func --prompt-gates         builtin version  -> No such option
    #
    # All six are in the same pre-boot grammar (`_types/flag_grammar.py`), so
    # "early-parse flag" and "delivery input" are not two vocabularies — the
    # three delivery inputs are a *subset* of the globals, and they are exactly
    # the subset this door drops, because they belong on a `RunRequest` and
    # BUILTIN mode builds none.
    #
    # Two comments used to describe a module-level dict carrying them into the
    # `cli_app` callback. Both bridges they named were deleted by T11 and T12,
    # whose gate reads 0 — but the gate matches *identifiers*, so the prose
    # naming them survived and went on telling a reader the mechanism existed.
    #
    # (Deliberately worded without those two names: T11's gate counts them in
    # this directory, and a comment quoting one would hold the count above zero
    # for ever. That has happened seven times on this branch.)
    #
    # Two builtins would genuinely use one — `builtin parallel` (`--force`) and
    # `builtin why` (`--force` changes the verdict it reports). Neither is wired
    # and neither is being wired here; the delivery-input boundary is recorded
    # in ADR-020.
    #
    #     $ func --emit-format json builtin info jobs
    #     Error: No such option '--emit-format'.
    #
    # Recorded rather than fixed: making `func builtin` accept the delivery
    # flags is a behaviour change nobody has asked for, and inventing one while
    # correcting a comment is how scope grows silently (rre F11).
    register_builtin_commands(cli_app)

    # A **diagnostic** builtin runs inside `diagnostic_boot()`, which turns a
    # project-wide contradiction — two files declaring `GroupOptions` for one
    # group — from an exit into a record on `discovery_failures`. `func builtin
    # why` exists to answer "why is my job missing?", and that rule stopped it
    # before it could answer: exit 2, nothing on stdout. `builtin cache
    # rebuild`, the documented way to clear a bad cache, died before reaching
    # its own scan (adj M4, decision D-4).
    #
    # Everything else stays fatal, **`builtin parallel` included**: it runs
    # jobs, and the rule is about not running under an ambiguity rather than
    # about which door was used.
    #
    # Decided here rather than inside `cli_app`, because `cli_app`'s only child
    # is `builtin` — `ctx.invoked_subcommand` is always `"builtin"` and the
    # family name is one level deeper, which a group callback cannot see. Here
    # the effective args are in hand, and the block wraps the whole invocation,
    # so it is still in force when `FunctualizeApp.__init__` boots inside it.
    # Builtins boot that app too. Give their plugins the same resolved import
    # directories as job modes, including the convention .functualize/lib/.
    # `cli_app`'s own resolver sees configured libraries but not this
    # convention directory; without it, provider imports fail only here.
    _apply_import_libs(effective[IMPORT_LIBS.key])
    with _diagnostic_scope(effective_args):
        cli_app()
