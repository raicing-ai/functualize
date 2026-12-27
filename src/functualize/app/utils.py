"""Public utility functions for the app package.

These utilities support the ``_cli/`` layer and external tools by providing
everything needed to build CLI commands, import jobs, and auto-discover
job directories without reaching into internal packages.
"""

from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import os
import platform
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from functualize._app.job_search import JobSearch, search_jobs
from functualize._config.job_config import _unwrap_optional as unwrap_optional_type
from functualize._config.merge import merge_config_layers
from functualize._config.project_dirs import (
    PROJECT_CONFIG_CANDIDATES,
    collect_convention_directories,
    project_config_layers,
    read_toml_file,
    resolve_effective_directories,
    resolve_effective_directories_from_layers,
    resolve_project_config,
)

# `workflow-graph-semantics`/T6. Core ships a notifier and registers none; this
# is how somebody reaches it to register it. Without the re-export the claim in
# `_engine/notify.LogNotifier`'s docstring — that "no notifier registered" is a
# state a user can leave without installing a package — would be false, because
# the only way to import it would be through `_engine`.
from functualize._engine.notify import LogNotifier
from functualize._primitives.agent_epilog import (
    agent_epilog,
    write_agent_epilog,
)
from functualize._primitives.cache_format import resolve_cache_path
from functualize._primitives.capability_names import INJECTED_PARAM_TYPE_NAMES
from functualize._primitives.command_scan import scan as scan
from functualize._primitives.config_class_detection import detect_config_class
from functualize._primitives.di import DIValidationError
from functualize._primitives.display_detection import (
    find_display_providers,
    is_display_provider,
)
from functualize._primitives.effective_inputs import (
    build_effective_contract as build_effective_contract,
)
from functualize._primitives.fresh_format import (
    resolve_fresh_location,
    resolve_fresh_path,
)
from functualize._primitives.fresh_store import FreshStore
from functualize._primitives.job_identity import (
    _own_public_jobs,
    _resolve_job_spelling,
)
from functualize._primitives.job_identity import (
    identity_for as identity_for,
)
from functualize._primitives.job_schema import (
    field_property,
    input_schema,
    job_input_schema,
)
from functualize._primitives.locator import ResourceLocator, xdg_config_dir
from functualize._primitives.occurrence_reduction import reduce as reduce
from functualize._primitives.parameter_types import (
    CLI_MARKER_TYPE_NAMES,
    CLI_VALUE_TYPE_NAMES,
    is_cli_value_type,
)
from functualize._primitives.plugin_kinds import PluginKind, classify_group
from functualize._primitives.project_root import project_config_file_table
from functualize._primitives.run_store import RunStore, new_run_id, runner_identity
from functualize._primitives.scope_format import (
    SCOPES_LIMIT,
    SCOPES_VERSION,
)
from functualize._primitives.scope_state_store import scope_state_key
from functualize._primitives.scope_store import ScopeStore
from functualize._primitives.shell_history import ShellHistoryStore
from functualize._types.annotations import resolved_hints
from functualize._types.descriptors import (
    FieldDescriptor as FieldDescriptor,
)
from functualize._types.descriptors import (
    GroupOptionsSpec as GroupOptionsSpec,
)
from functualize._types.descriptors import (
    JobDescriptor as JobDescriptor,
)
from functualize._types.effective_inputs import (
    InputOwner as InputOwner,
)
from functualize._types.effective_inputs import (
    InputReach as InputReach,
)
from functualize._types.effective_inputs import (
    OwnerKind as OwnerKind,
)
from functualize._types.enums import RunStatus
from functualize._types.errors import (
    GateNotFoundError,
    JobMaterializationError,
    ScopeCancelledError,
    ScopeStoreUnreadableError,
)
from functualize._types.exit_codes import ExitCode, exit_code_for_status
from functualize._types.flag_grammar import (
    GLOBAL_BOOL_FLAGS,
    GLOBAL_OPTIONS_ALWAYS_VALUE,
    GLOBAL_OPTIONS_WITH_VALUE,
    OPTIONAL_VALUE_VALID_SET,
    negative_flag_for,
)

# Every config key this module reads or writes comes from here rather than from
# a literal: `discovery` + `scan_depth`, `jobs_directories`, `extra_directories`
# and the rest are one statement in the declaration, and discovery is a reader
# of that statement, not a second copy of it.
from functualize._types.functualize_settings import (
    EXCLUDE_PATTERNS,
    EXTRA_DIRECTORIES,
    IMPORT_LIBS,
    JOBS_DIRECTORIES,
    SCAN_DEPTH,
)
from functualize._types.naming import (
    BUILTIN_SEGMENT,
    GroupTrie,
    NodeKind,
    TrieNode,
    TrieResolution,
    group_ancestors,
    normalize_name,
    normalize_segment,
    resolve_name,
)
from functualize._types.outcome import (
    Family,
    is_failure,
    report_line,
    status_from_wire,
    wire_value,
)
from functualize._types.redaction import (
    MASK,
    display_value,
    is_secret_field,
    reveal,
)
from functualize._types.run_request import (
    RunRequest,
    current_interaction,
    resolve_interaction,
)
from functualize.app._decision_record import decision_record
from functualize.app._run_view import (
    RUN_STATES,
    describe_run,
    job_history,
    list_runs,
    provided_run_tags,
    run_events,
    run_tree,
)
from functualize.app._workflow_answer import answer_gate, gate_draft, resolve_gate
from functualize.app._workflow_control import (
    GateToolPolicy,
    advanceable_scopes,
    call_gate_tool,
    cancel_scope,
    purge_scopes,
    reclaim_scope,
    resolve_advanceable,
    resume_scope,
)
from functualize.app._workflow_resume import deposit_gate_input, pending_gates
from functualize.app._workflow_view import (
    LIVE_STATUSES,
    WORKFLOW_STATES,
    derived_state,
    describe_scope,
    list_scopes,
    walk_is_live,
    watch_scope,
)
from functualize.app.config import JobSources


def selected_workflow_store(app: Any) -> Any:
    """Use the selected runtime port for relational workflows.

    Document projects retain their established scope helper while their
    operator commands are migrated; a relational project must never consult
    the document substrate for a workflow scope.
    """
    runtime_store = app.workflow_runtime_store()
    if runtime_store.profile.name == "documents":
        return ScopeStore(app.substrate)
    return runtime_store


def job_config_fields(app: Any, job_name: str) -> list[Any]:
    """A job's config as ``ResolvedField`` rows — the one resolution seam.

    Re-exported here because ``_cli/`` may import only public API, and the
    surfaces that report configuration (``builtin env``, the TUI panels) all
    live there. They previously each re-derived values, knew different subsets
    of the environment conventions, and disagreed with the executor.

    Returns ``[]`` when the job declares no config model. Never raises for an
    unresolved field: a caller asking "what is missing?" is answered, not
    handed a ``ValidationError``.

    The section and scope come from the engine, the same pair a run uses: a
    class job's fields live at its group (``[pg]``, ``PG__HOST``, the group's
    vault entry), not at the method job's own name.
    """
    from functualize._config.job_config import JobConfigView
    from functualize._config.resolved_field import resolve_job_fields

    try:
        entry = app.execution_engine.materialize_job(job_name)
    except Exception:
        return []
    config_class = getattr(entry, "config_class", None)
    if config_class is None:
        return []
    section, scope = app.execution_engine.config_section_for(job_name)

    return resolve_job_fields(
        config_class,
        section,
        JobConfigView(
            resolution_chain=app._resolution_chain,
            default_section_prefix=section,
            scope=scope,
        ),
        scope=scope,
    )


__all__ = [
    "Family",
    "is_failure",
    "report_line",
    "status_from_wire",
    "wire_value",
    "RunRequest",
    "auto_discover",
    "classify_group",
    "PluginKind",
    "job_config_fields",
    "is_secret_field",
    "MASK",
    "reveal",
    "exit_code_for_status",
    "ExitCode",
    "RunStatus",
    "build_discovery_cache_provider",
    "build_group_trie",
    "build_job_filter",
    "BUILTIN_SEGMENT",
    "deposit_gate_input",
    "WORKFLOW_STATES",
    "GateToolPolicy",
    "advanceable_scopes",
    "answer_gate",
    "call_gate_tool",
    "cancel_scope",
    "purge_scopes",
    "reclaim_scope",
    "resolve_advanceable",
    "resume_scope",
    "gate_draft",
    "decision_record",
    "resolve_gate",
    "describe_run",
    "job_history",
    "run_events",
    "run_tree",
    "LogNotifier",
    "derived_state",
    "describe_scope",
    "walk_is_live",
    "watch_scope",
    "list_runs",
    "provided_run_tags",
    "JobSearch",
    "search_jobs",
    "list_scopes",
    "LIVE_STATUSES",
    "DiscoveryOverrides",
    "display_value",
    "DiscoveryResult",
    "DIValidationError",
    "enumerate_group_names",
    "enumerate_job_names",
    "FieldDescriptor",
    "find_display_providers",
    "GroupOptionsSpec",
    "GroupTrie",
    "import_job",
    "is_display_provider",
    "JobMaterializationError",
    "list_project_config_files",
    "project_config_file_table",
    "NodeKind",
    "pending_gates",
    "read_display_modules_from_cache",
    "read_group_options_from_cache",
    "read_command_projections_from_cache",
    "project_command_metadata",
    "ProjectedCommand",
    "ProjectedOption",
    "suggest_similar_commands",
    "discovery_hash_for",
    "diagnostic_boot",
    "has_eligible_ambient",
    "is_execution_engine",
    "terminal_available",
    "with_interaction",
    "read_routing_names_from_cache",
    "read_routing_rows_from_cache",
    "resolve_cache_path",
    "TrieNode",
    "TrieResolution",
    "resolve_fresh_location",
    "resolve_fresh_path",
    "FreshStore",
    "ScopeStore",
    # The scope store's location and version, for `builtin state show` and
    # `builtin info`: a file whose path nothing reports is a file nobody finds.
    "RUN_STATES",
    "RunStore",
    "ShellHistoryStore",
    "new_run_id",
    "runner_identity",
    "scope_state_key",
    "SCOPES_LIMIT",
    "SCOPES_VERSION",
    # Raised when the scope store cannot be honoured. Public because `_cli`,
    # `app/adapters` and the MCP plugin all have to turn it into a refusal, and
    # `_cli` may import public folders only.
    "ScopeCancelledError",
    "ScopeStoreUnreadableError",
    "GateNotFoundError",
    "resolved_hints",
    "detect_config_class",
    "CLI_MARKER_TYPE_NAMES",
    "CLI_VALUE_TYPE_NAMES",
    "INJECTED_PARAM_TYPE_NAMES",
    "is_cli_value_type",
    "unwrap_optional_type",
    "agent_epilog",
    "resolve_effective_directories",
    "resolve_project_config",
    "resolve_user_config_dir",
    "field_property",
    "input_schema",
    "job_input_schema",
    "write_agent_epilog",
    "resolve_user_data_dir",
    "ResourceLocator",
    "merge_config_layers",
    "group_ancestors",
    "negative_flag_for",
    "GLOBAL_OPTIONS_ALWAYS_VALUE",
    "OPTIONAL_VALUE_VALID_SET",
    "GLOBAL_OPTIONS_WITH_VALUE",
    "GLOBAL_BOOL_FLAGS",
    "normalize_name",
    "normalize_segment",
    "resolve_name",
    "generate_vault_key",
    "vault_clear",
    "vault_duration",
    "vault_entries",
    "vault_location",
    "vault_status",
    "vault_sync",
    "VaultKeyMismatchError",
    "VaultKeyUnavailableError",
    "VaultStatusReport",
    "VaultSyncReport",
]

_SKIP_DIRECTORIES: frozenset[str] = frozenset(
    {
        ".venv",
        "__pycache__",
        ".git",
        "node_modules",
        "dist",
        "build",
    }
)
"""Directory names to unconditionally skip during CWD pre-filter scanning."""


@dataclass(frozen=True)
class DiscoveryOverrides:
    """Typed overrides for auto_discover parameters.

    Replaces untyped ``dict[str, Any]`` with validated fields.
    All fields default to ``None``, meaning "use file-based config value".
    """

    scan_depth: int | None = None
    import_libs: list[str] | None = None
    jobs_directories: list[str] | None = None
    extra_directories: list[str] | None = None
    exclude_patterns: list[str] | None = None


@dataclass
class DiscoveryResult:
    """Result of auto_discover: unified discovery output.

    Contains everything callers need: the resolved anchor directory,
    job sources for the engine, import_libs for sys.path manipulation,
    the merged config dict, and the effective jobs_directories list.
    """

    anchor: Path
    job_sources: JobSources
    import_libs: list[str]
    merged_config: dict[str, Any]
    jobs_directories: list[str]

    @property
    def directories(self) -> list[str] | None:
        """Convenience property delegating to job_sources.directories."""
        return self.job_sources.directories


# =============================================================================
# Resolution helpers (absorbed from _cli/resolution.py)
# =============================================================================


def enumerate_job_names(jobs_directories: list[str]) -> set[str]:
    """Enumerate likely job names from jobs_directories WITHOUT importing.

    Uses filename-based heuristics:
    - Each .py file that doesn't start with _ yields its stem as job name
    - Intentionally imprecise (may include non-job files) but NEVER
      misses a valid job. False positives resolved at execution time.

    Args:
        jobs_directories: List of absolute directory path strings.

    Returns:
        Set of candidate job names (stems of .py files).
    """
    names: set[str] = set()
    for dir_str in jobs_directories:
        dir_path = Path(dir_str)
        if not dir_path.is_dir():
            continue
        for entry in dir_path.iterdir():
            if (
                entry.is_file()
                and entry.suffix == ".py"
                and not entry.name.startswith("_")
            ):
                names.add(entry.stem)
    return names


def enumerate_group_names(jobs_directories: list[str]) -> set[str]:
    """Cold-boot fallback: AST-scan for JOB_GROUP assignments.

    Uses lightweight AST inspection (no full import) to find
    ``JOB_GROUP = "..."`` assignments in module files.

    For nested groups like ``"infra.aws"``, also emits all ancestor prefixes
    (``"infra"``) so that ``func infra`` can list nested sub-groups.

    Args:
        jobs_directories: List of absolute directory path strings.

    Returns:
        Set of group name strings found across all directories,
        including ancestor prefixes for nested groups.
    """
    import ast

    group_names: set[str] = set()

    for dir_str in jobs_directories:
        dir_path = Path(dir_str)
        if not dir_path.is_dir():
            continue
        for entry in dir_path.iterdir():
            if not (
                entry.is_file()
                and entry.suffix == ".py"
                and not entry.name.startswith("_")
            ):
                continue
            try:
                tree = ast.parse(entry.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue

            for node in ast.iter_child_nodes(tree):
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == "JOB_GROUP"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    full_group = node.value.value
                    group_names.add(full_group)
                    # Emit ancestor prefixes for nested groups
                    group_names.update(group_ancestors(full_group))

    return group_names


def _first_existing_candidate_file(
    directory: Path, candidates: list[str | tuple[str, Any]]
) -> Path | None:
    """Return the file the project walk reads in ``directory``, or None.

    The walk's own per-directory first-match rule, not "the first name that
    exists": a ``pyproject.toml`` without a ``[tool.functualize]`` table is
    somebody else's file, so a ``.functualize.toml`` beside it is the layer.
    """
    locator = ResourceLocator().search_explicit(directory)
    for candidate in candidates:
        if locator.resolve_first_candidate([candidate]) is not None:
            filename = candidate if isinstance(candidate, str) else candidate[0]
            return directory / filename
    return None


def list_project_config_files(cwd: Path) -> list[tuple[Path, Path]]:
    """List individual project config file candidates, without merging.

    Reads the same layers as ``resolve_project_config`` (walk A, ending at the
    project root), but returns the resolved file path found in each directory
    instead of a merged config dict. This is the single source of truth for
    "which files could a project-level config write go to" — callers building
    a file picker/target selector should use this instead of re-implementing
    the directory walk. A file above a ``root = true`` layer is another
    project's, and is not listed.

    Args:
        cwd: The current working directory to start searching from.

    Returns:
        List of (directory, file_path) tuples in priority order (nearest
        first), one per directory that has a matching candidate file.
    """
    results = project_config_layers(cwd)

    files: list[tuple[Path, Path]] = []
    for directory, _config in results:
        file_path = _first_existing_candidate_file(directory, PROJECT_CONFIG_CANDIDATES)
        if file_path is not None:
            files.append((directory, file_path))

    return files


# =============================================================================
# Type coercion and import utilities
# =============================================================================


def import_job(
    path: str | Path,
    function_name: str | None = None,
) -> Callable[..., Any] | list[Callable[..., Any]]:
    """Import job function(s) from a file path.

    When ``function_name`` is provided, it is a *spelling* of one of the file's
    own public jobs — the Python name, the canonical name, or camel case — and
    the single callable for that job is returned. The spelling is resolved
    against the file's own public jobs only: a private name or an imported
    function is never a job here and raises ``LookupError``. When None, returns
    a list of all public (non-underscore-prefixed) functions defined in the
    module.

    Args:
        path: Path to the Python file containing job function(s).
        function_name: Spelling of a specific job (None = all public functions).

    Returns:
        Single callable if function_name is provided, otherwise list of callables.

    Raises:
        ImportError: If the path does not exist or cannot be imported.
        LookupError: If function_name does not spell a job of this file.
    """
    file_path = Path(path).resolve()

    if not file_path.exists():
        raise ImportError(f"Cannot import job from '{path}': file not found")

    if not file_path.is_file():
        raise ImportError(f"Cannot import job from '{path}': not a file")

    # Load the module from file path
    module_name = file_path.stem
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot import job from '{path}': invalid module spec")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        del sys.modules[module_name]
        raise ImportError(f"Cannot import job from '{path}': {exc}") from exc

    if function_name is not None:
        try:
            python_name = _resolve_job_spelling(module, function_name)
        except LookupError:
            raise LookupError(
                f"Function '{function_name}' not found in module '{path}'"
            ) from None
        func: Callable[..., Any] | None = getattr(module, python_name, None)
        if func is None or not callable(func):
            raise LookupError(
                f"Function '{function_name}' not found in module '{path}'"
            )
        return func

    # Return all public functions defined in the module
    functions: list[Callable[..., Any]] = []
    for name, obj in inspect.getmembers(module, inspect.isfunction):
        if not name.startswith("_") and obj.__module__ == module_name:
            functions.append(obj)

    return functions


def own_job_canonicals(module: Any) -> dict[str, str]:
    """Map each of a module's own public jobs' Python name to its canonical name.

    The inverse of the file's own public-job map: for every function the file
    owns (not imported, not private), the canonical name discovery would give
    it here — declared group (``@job(group=)`` else the module's ``JOB_GROUP``)
    joined to the Python name and normalized. The single-file door uses this so
    every peer's identity is decided from the same canonical the target's is.

    Keys are Python attribute names; values are canonical names.
    """
    return {
        python_name: canonical
        for canonical, python_name in _own_public_jobs(module).items()
    }


def resolve_user_config_dir() -> Path:
    """Resolve the XDG config directory for functualize.

    Uses $XDG_CONFIG_HOME/functualize if set to a non-empty string,
    otherwise falls back to ~/.config/functualize.

    This is the single source of truth for the user-level config
    directory; callers should not re-derive this path independently.

    The implementation lives at ``_primitives.locator.xdg_config_dir``: this is
    a **public** module, and an internal layer may not import one, so
    ``_config/project_dirs.py`` could not otherwise reach it. This wrapper keeps
    the name, the signature and the ``__all__`` entry exactly as they were.
    """
    return xdg_config_dir()


def resolve_user_data_dir() -> Path:
    """Resolve the XDG *data* directory for functualize.

    Uses $XDG_DATA_HOME/functualize if set to a non-empty string, otherwise
    falls back to ~/.local/share/functualize.

    Distinct from :func:`resolve_user_config_dir` on purpose: config is what
    the user writes and expects to survive, data is what functualize writes
    and may regenerate. Materialized agent skills are the latter — a copy of
    what the installed wheel already carries, safe to delete.
    """
    xdg = os.environ.get("XDG_DATA_HOME", "")
    if xdg:
        return Path(xdg) / "functualize"
    return Path.home() / ".local" / "share" / "functualize"


def _should_skip_directory(name: str) -> bool:
    """Return True if a directory name should be skipped during CWD scan.

    Skips directories in the ``_SKIP_DIRECTORIES`` frozenset as well as
    any directory whose name starts with a dot (dot-prefixed).

    Args:
        name: The basename of the directory to check.

    Returns:
        True if the directory should be skipped, False otherwise.
    """
    if name.startswith("."):
        return True
    return name in _SKIP_DIRECTORIES


def _read_config_scan_depth(*configs: dict[str, Any]) -> int | None:
    """Read ``[discovery].scan_depth`` from the first config layer that sets it.

    Args:
        configs: Config dicts in priority order (e.g. merged project config,
            then global config).

    Returns:
        The configured scan depth, or None if no layer sets a usable value.
    """
    for config in configs:
        section = config.get(SCAN_DEPTH.section)
        if isinstance(section, dict) and SCAN_DEPTH.key in section:
            try:
                return int(section[SCAN_DEPTH.key])
            except (ValueError, TypeError):
                return None
    return None


def _scan_cwd_directories(cwd: Path, scan_depth: int) -> list[str]:
    """Scan CWD for directories containing qualifying Python files.

    Traverses directories from ``cwd`` up to ``scan_depth`` levels deep,
    applying the default pre-filter stack — ``DefaultModulePreFilter``, then
    ``ASTModulePreFilter`` or ``ClassJobPreFilter`` — to each ``.py`` file
    found.

    A directory "qualifies" if it contains at least one ``.py`` file that
    passes that stack: a public function, or a public class with a public
    method (a class-only job module has no top-level function at all).

    Args:
        cwd: The root directory to scan from.
        scan_depth: Max levels below cwd to traverse. Already clamped by caller.

    Returns:
        List of resolved directory path strings that qualify.
    """
    from functualize._primitives import (
        AllOf,
        AnyOf,
        ASTModulePreFilter,
        ClassJobPreFilter,
        DefaultModulePreFilter,
    )

    pre_filter = AllOf(
        DefaultModulePreFilter(), AnyOf(ASTModulePreFilter(), ClassJobPreFilter())
    )
    qualifying: list[str] = []

    def _check_directory(directory: Path) -> bool:
        """Return True if directory contains at least one qualifying .py file."""
        try:
            entries = list(directory.iterdir())
        except (PermissionError, OSError):
            return False

        for entry in entries:
            if (
                entry.is_file()
                and entry.suffix == ".py"
                and pre_filter.should_import(entry)
            ):
                return True
        return False

    # BFS traversal: visit directories level by level up to scan_depth
    # Level 0 = cwd itself, level 1 = direct children, etc.
    current_level: list[Path] = [cwd]

    for depth in range(scan_depth + 1):
        next_level: list[Path] = []

        for directory in current_level:
            # Check if this directory qualifies
            if _check_directory(directory):
                qualifying.append(str(directory.resolve()))

            # Gather subdirectories for next level (if not at max depth)
            if depth < scan_depth:
                try:
                    entries = list(directory.iterdir())
                except (PermissionError, OSError):
                    continue

                for entry in entries:
                    if entry.is_dir() and not _should_skip_directory(entry.name):
                        next_level.append(entry)

        current_level = next_level

    return qualifying


def _normalize_overrides(
    overrides: dict[str, Any] | DiscoveryOverrides | None,
) -> DiscoveryOverrides | None:
    """Normalize overrides to DiscoveryOverrides or None.

    If a plain dict is passed, construct a DiscoveryOverrides from its fields.
    If already a DiscoveryOverrides instance, return as-is. If None, return None.
    """
    if overrides is None:
        return None
    if isinstance(overrides, DiscoveryOverrides):
        return overrides
    # Plain dict: extract known fields and construct DiscoveryOverrides
    return DiscoveryOverrides(
        scan_depth=overrides.get(SCAN_DEPTH.key),
        import_libs=overrides.get(IMPORT_LIBS.key),
        jobs_directories=overrides.get(JOBS_DIRECTORIES.key),
        extra_directories=overrides.get(EXTRA_DIRECTORIES.key),
        exclude_patterns=overrides.get(EXCLUDE_PATTERNS.key),
    )


def _overrides_to_cli_dict(
    typed: DiscoveryOverrides | None,
) -> dict[str, Any]:
    """Convert DiscoveryOverrides to the flat dict expected by _resolve_effective_directories."""
    if typed is None:
        return {}
    result: dict[str, Any] = {}
    if typed.scan_depth is not None:
        result[SCAN_DEPTH.key] = typed.scan_depth
    if typed.import_libs is not None:
        result[IMPORT_LIBS.key] = typed.import_libs
    if typed.jobs_directories is not None:
        result[JOBS_DIRECTORIES.key] = typed.jobs_directories
    if typed.extra_directories is not None:
        result[EXTRA_DIRECTORIES.key] = typed.extra_directories
    if typed.exclude_patterns is not None:
        result[EXCLUDE_PATTERNS.key] = typed.exclude_patterns
    return result


def auto_discover(
    cwd: Path | None = None,
    *,
    overrides: dict[str, Any] | DiscoveryOverrides | None = None,
    scan_depth: int = 0,
    search_ancestors: bool = True,
) -> DiscoveryResult:
    """Discover all job directories: config-based + CWD pre-filter scan.

    Single source of truth. All callers (CLI main, cache rebuild,
    cache check, MCP server) get identical results for the same
    CWD and config state.

    Args:
        cwd: Directory to scan from. Defaults to Path.cwd().
        overrides: Optional overrides that take precedence over file config.
                   Accepts either a ``DiscoveryOverrides`` instance or a plain dict
                   with supported keys: ``"scan_depth"`` (int),
                   ``"jobs_directories"`` (list[str]), ``"import_libs"`` (list[str]),
                   ``"extra_directories"`` (list[str]), ``"exclude_patterns"`` (list[str]).
                   If a plain dict is passed, a ``DiscoveryOverrides`` is constructed
                   from it.
        scan_depth: Max directory levels below CWD to traverse.
                    Clamped to [0, 5]. Negative values → 0.
                    Deprecated in favor of ``overrides.scan_depth``;
                    kept for backward compatibility.
        search_ancestors: When True (default), walk upward for config
                    (``project_config_layers``), ending at the project root.
                    When False, only check the given CWD directory for config
                    (local-only mode).

    Returns:
        DiscoveryResult with anchor, job_sources, import_libs, merged_config,
        and jobs_directories.
    """
    if cwd is None:
        cwd = Path.cwd()

    cwd = cwd.resolve()

    # Normalize overrides to typed form
    typed_overrides = _normalize_overrides(overrides)

    # Resolve scan_depth: overrides > explicit param > config > default (0).
    # Config layers aren't loaded yet, so a None here means "fall back to
    # [discovery].scan_depth from merged/global config" once they are.
    resolved_scan_depth: int | None = scan_depth if scan_depth else None
    if typed_overrides and typed_overrides.scan_depth is not None:
        try:
            resolved_scan_depth = int(typed_overrides.scan_depth)
        except (ValueError, TypeError):
            resolved_scan_depth = scan_depth if scan_depth else None

    # --- Config resolution ---
    if search_ancestors:
        # Walk A, ending at the project root: nothing above a `root = true`
        # layer contributes jobs, libraries or convention directories.
        results = project_config_layers(cwd)

        if results:
            # Extract layers in priority order (nearest first)
            layers = [config for (_directory, config) in results]
            # The anchor is the nearest config's directory
            anchor = results[0][0]
            # Merge with root-stop semantics
            merged_config = merge_config_layers(layers)
        else:
            anchor = cwd
            merged_config = {}

        # Collect convention directories at each level of the walk
        walk_directories = [directory for (directory, _config) in results]
        # Also check cwd itself if it's not already in the results
        if cwd not in [d.resolve() for d in walk_directories]:
            walk_directories.insert(0, cwd)

        convention_dirs = collect_convention_directories(walk_directories)

        # Read XDG global config as lowest-priority layer
        xdg_config_path = resolve_user_config_dir() / "config.toml"
        global_config = read_toml_file(xdg_config_path) or {}

        # Resolve effective directories using full precedence chain
        cli_overrides = _overrides_to_cli_dict(typed_overrides)
        effective = resolve_effective_directories_from_layers(
            anchor,
            merged_config,
            config_layers=results,
            convention_dirs=convention_dirs,
            cli_overrides=cli_overrides,
            global_config=global_config,
        )

        # Collect config directories: jobs + extra, filtering to existing
        config_directories: list[str] = []
        seen_config: set[str] = set()

        for dir_str in effective.get(JOBS_DIRECTORIES.key, []):
            if dir_str not in seen_config and Path(dir_str).is_dir():
                seen_config.add(dir_str)
                config_directories.append(dir_str)

        for dir_str in effective.get(EXTRA_DIRECTORIES.key, []):
            if dir_str not in seen_config and Path(dir_str).is_dir():
                seen_config.add(dir_str)
                config_directories.append(dir_str)

    else:
        # Local-only mode: CWD-only (no upward walk)
        results = project_config_layers(cwd, search_ancestors=False)

        if results:
            layers = [config for (_directory, config) in results]
            anchor = results[0][0]
            merged_config = merge_config_layers(layers)
        else:
            anchor = cwd
            merged_config = {}

        # Convention directories: only check CWD itself
        convention_dirs = collect_convention_directories([cwd])

        # XDG global config as lowest-priority layer
        xdg_config_path = resolve_user_config_dir() / "config.toml"
        global_config = read_toml_file(xdg_config_path) or {}

        # Resolve effective directories
        cli_overrides = _overrides_to_cli_dict(typed_overrides)
        effective = resolve_effective_directories_from_layers(
            anchor,
            merged_config,
            config_layers=results,
            convention_dirs=convention_dirs,
            cli_overrides=cli_overrides,
            global_config=global_config,
        )

        # Collect config directories: jobs + extra, filtering to existing
        config_directories = []
        seen_config = set()

        for dir_str in effective.get(JOBS_DIRECTORIES.key, []):
            if dir_str not in seen_config and Path(dir_str).is_dir():
                seen_config.add(dir_str)
                config_directories.append(dir_str)

        for dir_str in effective.get(EXTRA_DIRECTORIES.key, []):
            if dir_str not in seen_config and Path(dir_str).is_dir():
                seen_config.add(dir_str)
                config_directories.append(dir_str)

    # Effective import_libs and jobs_directories lists
    effective_import_libs = effective.get(IMPORT_LIBS.key, [])
    effective_jobs_directories = effective.get(JOBS_DIRECTORIES.key, [])

    # Config fallback for scan_depth ([discovery].scan_depth), then clamp to [0, 5]
    if resolved_scan_depth is None:
        resolved_scan_depth = _read_config_scan_depth(merged_config, global_config)
    effective_depth = max(0, min(resolved_scan_depth or 0, 5))

    # CWD pre-filter scan: find directories with qualifying .py files
    scan_directories = _scan_cwd_directories(cwd, effective_depth)

    # Merge: combine config-based directories with CWD scan results
    all_directories = config_directories + scan_directories

    # Deduplicate by resolved path (not raw strings)
    seen: set[str] = set()
    deduplicated: list[str] = []
    for d in all_directories:
        resolved = str(Path(d).resolve())
        if resolved not in seen:
            seen.add(resolved)
            deduplicated.append(resolved)

    job_sources = JobSources(directories=deduplicated if deduplicated else None)

    return DiscoveryResult(
        anchor=anchor,
        job_sources=job_sources,
        import_libs=effective_import_libs,
        merged_config=merged_config,
        jobs_directories=effective_jobs_directories,
    )


# =============================================================================
# Pre-boot name resolution (cache-first)
# =============================================================================


def build_job_filter(discovery_config: Any) -> Any:
    """Build the job-level (``require_job_*``) filter for a DiscoveryConfig.

    Public re-export of the ``_discovery`` factory so ``_cli`` can apply the
    same job-level filter to its pre-boot routing read that the booted app
    applies to discovery, without importing an internal package.

    Returns:
        A JobFilter, or None when no job-level setting is configured.
    """
    from functualize._discovery.filter_factory import build_job_filter_from_config

    return build_job_filter_from_config(discovery_config)


def build_discovery_cache_provider(
    cwd: Path | None = None,
    discovery_config: Any = None,
) -> Any:
    """Build the discovery cache provider over auto-discovered job directories.

    Public entry point for CLI tooling (`func cache` commands) that needs
    direct access to the persisted discovery cache without booting an app.

    Args:
        cwd: Directory to discover from. Defaults to the current directory.
        discovery_config: Resolved discovery configuration. When given, the
            provider is built with the same pre-filter, job filter and
            ``discovery_hash`` a booting app would build from it, so a command
            that *writes* the cache writes it under the caller's filters and
            under the fingerprint the next boot expects.

            When ``None`` the provider is bare and skips the fingerprint check.
            That is right for a pure reader; it is wrong for a writer, because a
            bare provider persists ``discovery_hash: null`` and the next boot
            reads that as a mismatch and rescans. See ADR-011.

    Returns:
        A CachedDirectoryScanProvider bound to the resolved cache location.
    """
    from functualize._app.impl import build_cached_provider
    from functualize._discovery.filter_factory import (
        build_job_filter_from_config,
        build_pre_filter_from_config,
        discovery_hash_from_config,
    )

    if cwd is None:
        cwd = Path.cwd()

    discovery_result = auto_discover(cwd)
    directories = list(
        (
            discovery_result.job_sources.directories
            if discovery_result.job_sources
            else []
        )
        or []
    )

    pre_filter = None
    job_filter = None
    discovery_hash = None
    if discovery_config is not None:
        discovery_hash = discovery_hash_from_config(discovery_config)
        job_filter = build_job_filter_from_config(discovery_config)
        if directories:
            scan_roots = [Path(d) for d in directories]
            pre_filter = build_pre_filter_from_config(
                discovery_config, scan_roots[0], scan_roots
            )

    return build_cached_provider(
        directories,
        project_root=cwd,
        pre_filter=pre_filter,
        job_filter=job_filter,
        discovery_hash=discovery_hash,
    )


_SHA256_HEX_LENGTH = 64
_HEX_CHARS = frozenset("0123456789abcdef")


def _is_sha256_hex(value: str) -> bool:
    return len(value) == _SHA256_HEX_LENGTH and all(ch in _HEX_CHARS for ch in value)


def _cache_entry_sources_fresh(data: Mapping[str, Any]) -> bool:
    """Verify recorded source files still exist (for real hashes) and match content_hash."""
    file_hashes: dict[str, str | None] = {}
    for section_name in ("entries", "group_options", "displays"):
        section = data.get(section_name)
        if not isinstance(section, Mapping):
            continue
        for record in section.values():
            if not isinstance(record, Mapping):
                continue
            source_file = record.get("source_file")
            expected_hash = record.get("content_hash") or record.get("source_hash")
            if not isinstance(source_file, str) or not source_file:
                continue
            if not isinstance(expected_hash, str) or not _is_sha256_hex(expected_hash):
                continue
            if source_file not in file_hashes:
                try:
                    content = Path(source_file).read_bytes()
                except OSError:
                    file_hashes[source_file] = None
                else:
                    file_hashes[source_file] = hashlib.sha256(content).hexdigest()
            actual_hash = file_hashes[source_file]
            if actual_hash is None or actual_hash != expected_hash:
                return False
    return True


def _read_validated_cache_payload(
    cache_path: Path,
    *,
    discovery_hash: str | None = None,
) -> dict[str, Any] | None:
    """Read cache JSON and enforce generation, runtime, filter, and source-file validity."""
    from functualize._primitives.cache_format import (
        CACHE_VERSION,
        get_functualize_version,
    )

    if not cache_path.exists():
        return None

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None

    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return None

    if (
        "functualize_version" in data
        and data["functualize_version"] != get_functualize_version()
    ):
        return None

    if "python_version" in data and data["python_version"] != platform.python_version():
        return None

    if discovery_hash is not None and data.get("discovery_hash") != discovery_hash:
        return None

    if not _cache_entry_sources_fresh(data):
        return None

    return data


def _group_options_from_payload(
    data: Mapping[str, Any],
) -> dict[str, GroupOptionsSpec] | None:
    """Extract validated ``GroupOptionsSpec`` entries from an already-checked cache dict."""
    section = data.get("group_options")
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        return None

    specs: dict[str, GroupOptionsSpec] = {}
    for group, spec_data in section.items():
        if not isinstance(group, str) or not group:
            continue
        try:
            specs[group] = GroupOptionsSpec.from_dict(dict(spec_data))
        except (ValueError, TypeError, KeyError):
            continue
    return specs


def _descriptor_passes_filter(entry: Mapping[str, Any], job_filter: Any) -> bool:
    if job_filter is None:
        return True
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        return True
    from functualize._primitives.job_filter import RawJobCandidate

    raw_decorators = entry.get("decorators") or ()
    candidate = RawJobCandidate(
        name=name,
        decorators=tuple(str(d) for d in raw_decorators),
        python_name=str(entry.get("python_name") or ""),
    )
    return bool(job_filter.should_register(candidate))


@dataclass(frozen=True)
class ProjectedOption:
    """Click-free command option/flag metadata projected from an admitted contract."""

    key: str
    owner: InputOwner
    reach: InputReach
    earliest: tuple[str, ...]
    consumed: bool
    spellings: tuple[str, ...]
    choices: tuple[str, ...] = ()
    required: bool = False
    secret: bool = False


@dataclass(frozen=True)
class ProjectedCommand:
    """Click-free per-job command metadata projected from ``build_effective_contract``."""

    name: str
    group: str | None
    command_path: tuple[str, ...]
    admitted: bool
    options: tuple[ProjectedOption, ...] = ()
    flag_choices: dict[str, tuple[str, ...]] = field(default_factory=dict)


def _field_choices_index(
    descriptor: JobDescriptor,
    specs: Mapping[str, GroupOptionsSpec],
) -> dict[tuple[InputOwner, str], tuple[str, ...]]:
    by_owner_key: dict[tuple[InputOwner, str], tuple[str, ...]] = {}
    for fd in (*descriptor.parameters, *descriptor.config_fields):
        if not fd.choices:
            continue
        if descriptor.owner_class is not None and fd.from_config_model:
            owner = InputOwner(
                OwnerKind.CLASS, descriptor.group or "", descriptor.owner_class or ""
            )
        else:
            owner = InputOwner(
                OwnerKind.JOB, descriptor.name, descriptor.owner_class or ""
            )
        by_owner_key.setdefault(
            (owner, fd.name), tuple(str(choice) for choice in fd.choices)
        )
    for spec in specs.values():
        owner = InputOwner(OwnerKind.GROUP, spec.group, spec.class_name)
        for fd in spec.fields:
            if not fd.choices:
                continue
            by_owner_key.setdefault(
                (owner, fd.name), tuple(str(choice) for choice in fd.choices)
            )
    return by_owner_key


def project_command_metadata(
    descriptors: Iterable[JobDescriptor],
    group_options: Mapping[str, GroupOptionsSpec] | None = None,
) -> dict[str, ProjectedCommand]:
    """Project Click-free command, owner, and accepted-spelling metadata from descriptors."""
    specs = dict(group_options or {})
    projected: dict[str, ProjectedCommand] = {}
    for descriptor in descriptors:
        contract = build_effective_contract(descriptor, specs)
        if not contract.admitted:
            projected[descriptor.name] = ProjectedCommand(
                name=descriptor.name,
                group=descriptor.group,
                command_path=contract.command_path,
                admitted=False,
            )
            continue

        choice_fallback = _field_choices_index(descriptor, specs)
        options: list[ProjectedOption] = []
        flag_choices: dict[str, tuple[str, ...]] = {}
        for item in contract.inputs:
            if not item.consumed or not item.spellings:
                continue
            item_contract = item.contract
            if (
                item_contract is not None
                and item_contract.cli is not None
                and item_contract.cli.hidden
            ):
                continue
            if (
                item_contract is not None
                and item_contract.shape is not None
                and item_contract.shape.enum_values
            ):
                choices = tuple(str(v) for v in item_contract.shape.enum_values)
            else:
                choices = choice_fallback.get((item.owner, item.key), ())
            options.append(
                ProjectedOption(
                    key=item.key,
                    owner=item.owner,
                    reach=item.reach,
                    earliest=item.earliest,
                    consumed=item.consumed,
                    spellings=item.spellings,
                    choices=choices,
                    required=item.required,
                    secret=item.secret,
                )
            )
            if choices:
                long_opt = next(
                    (s for s in item.spellings if s.startswith("--")),
                    item.spellings[0],
                )
                flag_choices[long_opt] = choices
        projected[descriptor.name] = ProjectedCommand(
            name=descriptor.name,
            group=descriptor.group,
            command_path=contract.command_path,
            admitted=True,
            options=tuple(options),
            flag_choices=flag_choices,
        )
    return projected


def read_command_projections_from_cache(
    cache_path: Path,
    job_filter: Any = None,
    *,
    discovery_hash: str | None = None,
) -> dict[str, ProjectedCommand] | None:
    """Read Click-free command projections from a validated cache file."""
    data = _read_validated_cache_payload(cache_path, discovery_hash=discovery_hash)
    if data is None:
        return None
    entries = data.get("entries")
    if not isinstance(entries, Mapping):
        return None
    specs = _group_options_from_payload(data)
    if specs is None:
        return None

    descriptors: list[JobDescriptor] = []
    for entry in entries.values():
        if not isinstance(entry, Mapping):
            continue
        if not _descriptor_passes_filter(entry, job_filter):
            continue
        try:
            descriptors.append(JobDescriptor.from_dict(dict(entry)))
        except (ValueError, TypeError, KeyError):
            continue
    return project_command_metadata(descriptors, specs)


def read_routing_names_from_cache(
    cache_path: Path,
    job_filter: Any = None,
    *,
    discovery_hash: str | None = None,
) -> tuple[set[str], set[str]] | None:
    """Read job names and group names from an existing cache file.

    Fast path (~3ms): parses the cache JSON and extracts name/group fields
    from all cached descriptors without importing any modules.

    Args:
        cache_path: Path to the discovery cache file.
        job_filter: Optional JobFilter (the ``require_job_*`` settings). The
            cache is written as a superset — job-level filters are applied on
            read — so routing must apply the same filter, or ``func <name>``
            would route to a job the booted app then refuses to resolve.
        discovery_hash: Optional discovery filter digest. When supplied, a
            mismatched cache header is rejected as stale.

    Returns:
        Tuple of (job_names, group_names) if cache exists and is valid.
        group_names includes ancestor prefixes for nested groups.
        Returns None if cache is missing, unreadable, malformed, or stale.
    """
    data = _read_validated_cache_payload(cache_path, discovery_hash=discovery_hash)
    if data is None:
        return None

    entries = data.get("entries")
    if not isinstance(entries, dict):
        return None

    job_names: set[str] = set()
    group_names: set[str] = set()

    for entry in entries.values():
        if not isinstance(entry, dict):
            continue
        if not _descriptor_passes_filter(entry, job_filter):
            continue

        name = entry.get("name")
        group = entry.get("group")

        if isinstance(name, str) and name:
            job_names.add(name)

        if isinstance(group, str) and group:
            group_names.add(group)
            # Emit ancestor prefixes for nested groups
            group_names.update(group_ancestors(group))

    return (job_names, group_names)


def read_routing_rows_from_cache(
    cache_path: Path,
    job_filter: Any = None,
    *,
    discovery_hash: str | None = None,
) -> list[tuple[str | None, str, str]] | None:
    """Read ``(group, name, kind)`` rows from an existing cache file.

    The row form of :func:`read_routing_names_from_cache`. That function returns
    two flattened *sets*, which is all today's prefix-matching dispatch needs
    but loses the group↔name pairing the group trie is built from — a trie
    cannot place ``provision-it`` under ``infra/aws`` from two unrelated sets.

    Same fast path and the same ``job_filter`` semantics: the cache is written
    as a superset and job-level filters apply on read, so routing must apply
    the same filter or ``func <name>`` would route to a job the booted app then
    refuses to resolve.

    Args:
        cache_path: Path to the discovery cache file.
        job_filter: Optional JobFilter (the ``require_job_*`` settings).
        discovery_hash: Optional discovery filter digest. When supplied, a
            mismatched cache header is rejected as stale.

    Returns:
        One row per cached job — ``(dotted_group_or_None, canonical_name,
        kind)``, where ``canonical_name`` is the descriptor's full dotted name.
        ``None`` if the cache is missing, unreadable, malformed, or stale —
        callers fall back to a scan.

    Note:
        Plugin commands are **not** here and cannot be: they are registered at
        APP_READY, in memory, and never reach the cache. A trie built from
        these rows describes job space only; plugin namespaces are added
        post-boot from ``app.extensions.get_plugin_commands()``.
    """
    data = _read_validated_cache_payload(cache_path, discovery_hash=discovery_hash)
    if data is None:
        return None

    entries = data.get("entries")
    if not isinstance(entries, dict):
        return None

    rows: list[tuple[str | None, str, str]] = []
    for entry in entries.values():
        if not isinstance(entry, dict):
            continue

        name = entry.get("name")
        if not isinstance(name, str) or not name:
            continue

        if not _descriptor_passes_filter(entry, job_filter):
            continue

        group = entry.get("group")
        rows.append(
            (
                group if isinstance(group, str) and group else None,
                name,
                NodeKind.JOB.value,
            )
        )

    return rows


def build_group_trie(
    job_groups: Iterable[tuple[str | None, str, str]],
    plugin_namespaces: Iterable[tuple[str | None, str]] = (),
    *,
    groups: Iterable[str] = (),
    builtin: bool = True,
    group_options: Mapping[str, GroupOptionsSpec] | None = None,
) -> GroupTrie:
    """Build the namespace trie — the public, pre-boot access path.

    Wraps the single implementation in ``_types/naming.py``. ``_cli`` dogfoods
    the public API only, so this (and ``FunctualizeApp.group_trie`` for the
    post-boot path) are the sole ways to reach it.

    Import-free and boot-free: feed it
    :func:`read_routing_rows_from_cache` output and it answers dispatch and
    completion questions without constructing an app or importing a job module.

    Args:
        job_groups: ``(dotted_group_or_None, canonical_name, kind)`` rows.
        plugin_namespaces: ``(namespace_or_None, command_name)`` rows. Empty
            pre-boot — plugin commands are not cached.
        groups: Dotted group names to materialize as payload-less nodes, for
            callers that know the group shape without knowing what is under it
            (the cold-boot AST sweep).
        builtin: Seed the reserved ``builtin`` subtree.
        group_options: ``{dotted_group: GroupOptionsSpec}`` from
            :func:`read_group_options_from_cache`, carried as the trie's side
            map so a walk can tell which mid-path flags a group owns.

    Raises:
        ValueError: reserved-name or path collisions (see
            :meth:`GroupTrie.from_cache`).
    """
    return GroupTrie.from_cache(
        job_groups,
        plugin_namespaces,
        groups=groups,
        builtin=builtin,
        group_options=group_options,
    )


def is_execution_engine(candidate: Any) -> bool:
    """Is ``candidate`` a real execution engine?

    A **type** question, kept as one. `app/adapters/click_params.py` guards
    against being handed something that is not an engine, and the honest form of
    that guard is `isinstance` — surface-request-parity/T4 forbids the adapter
    importing `_engine` to phrase it, not the guard itself.

    Duck-typing was tried and is wrong here: `callable(getattr(engine, "run"))`
    is satisfied by any `MagicMock`, which is precisely the case the guard
    exists to catch ("invoking a job without an attached app"). A check that
    every stand-in passes is not a check.

    This corridor may import `_engine`; the adapters may not. That is the whole
    point of a corridor.
    """
    from functualize._engine.executor import JobExecutionEngine

    return isinstance(candidate, JobExecutionEngine)


def terminal_available() -> bool:
    """Is there a real terminal for a job that declares ``tty: TTY``?

    Published here because the **adapters may not import `_engine`**
    (surface-request-parity/T4) and both dispatch paths have to answer this
    before running anything. One route, so the cold and warm paths cannot
    disagree about what a terminal is.
    """
    from functualize._engine.capabilities.tty import terminal_available as _probe

    return _probe()


def with_interaction(request: RunRequest) -> RunRequest:
    """Return ``request`` with its interaction grant resolved.

    The public reach for doors in ``_cli`` (the TUI handoff and the TUI panel),
    which may not import ``_types`` internals but must open a surface bound to
    the run's lineage *before* the run starts. The grant is exactly what the
    engine resolves at ``engine.run`` (it re-applies the same rule), including
    the ambient grant of a run active in this context, which can only lower it.
    """
    return resolve_interaction(request, ambient=current_interaction())


def has_eligible_ambient(app: Any, descriptor: Any) -> bool:
    """Would a plugin's ambient construct render for this job?

    Same corridor, same reason: `adapters/surface_gate.py` asks it and may not
    reach `_engine` to do so.
    """
    from functualize._engine.ambient import has_eligible_ambient as _probe

    return _probe(app, descriptor)


@contextmanager
def diagnostic_boot() -> Iterator[None]:
    """Boot inside this block reports a project-wide contradiction, not exits.

    The corridor for `_cli`, which may import public folders only. See
    ``functualize._app.boot.diagnostic_boot`` for what it does and, more
    importantly, what stays fatal.
    """
    from functualize._app.boot import diagnostic_boot as _diagnostic_boot

    with _diagnostic_boot():
        yield


def discovery_hash_for(app: Any = None) -> str | None:
    """The caller's own discovery fingerprint, for the cache reader to check.

    A cache file's ``group_options`` section describes the tree that a
    *particular* discovery configuration scanned. A caller running with
    different filters — a different ``--exclude``, a narrower
    ``--discovery-depth`` — is looking at a different tree, and serving it that
    section is serving it someone else's answer (adjacent-defects/T10).

    Pass the result to :func:`read_group_options_from_cache` as
    ``discovery_hash``. ``None`` means *cannot know* and skips the check, which
    is the pre-existing behaviour and stays available for callers that have no
    app in hand.

    The corridor exists because ``_cli`` may import public folders only, and
    ``discovery_hash_from_config`` lives in ``_discovery``.

    **``None`` means one thing, and a missing attribute is not it.** This used
    to read ``_discovery_config``, then fall back to ``discovery_config``, then
    swallow every exception — three ways to return ``None``, of which only one
    was the documented "cannot know". The second spelling had **no writer
    anywhere in ``src/``**, and the combination meant a renamed attribute, a
    refactored app or a stand-in object degraded the cache reader to its
    pre-fix behaviour with nothing said: not an error, just the check quietly
    no longer happening — the exact shape `pitfalls.md` §5 is about, and the
    one adj §4 found here.

    So: no ``app`` is ``None`` (the documented path, for callers that have none
    in hand); an ``app`` whose ``_discovery_config`` is ``None`` is ``None``
    (that app declared no discovery configuration); and an object with no such
    attribute at all is an :class:`AttributeError`, because
    :class:`~functualize.app.core.FunctualizeApp` sets it in ``__init__`` and
    anything else is a caller mistake worth hearing about.

    Raises:
        AttributeError: ``app`` is not ``None`` and has no
            ``_discovery_config`` — it is not an app.
    """
    from functualize._discovery.filter_factory import discovery_hash_from_config

    if app is None:
        return None
    missing: Any = object()
    config: Any = getattr(app, "_discovery_config", missing)
    if config is missing:
        raise AttributeError(
            f"discovery_hash_for() was handed a "
            f"{type(app).__name__} with no `_discovery_config`. Pass a "
            f"FunctualizeApp, or pass None to skip the check deliberately — "
            f"returning None here would disable a cache correctness check "
            f"without saying so."
        )
    if config is None:
        return None
    return discovery_hash_from_config(config)


def _levenshtein(s: str, t: str) -> int:
    """Edit distance between two strings — insertions, deletions,
    substitutions. Standard dynamic programming, O(min(m, n)) space."""
    if len(s) < len(t):
        return _levenshtein(t, s)
    if not t:
        return len(s)

    previous_row = list(range(len(t) + 1))
    for i, sc in enumerate(s):
        current_row = [i + 1]
        for j, tc in enumerate(t):
            cost = 0 if sc == tc else 1
            current_row.append(
                min(
                    current_row[j] + 1,  # insertion
                    previous_row[j + 1] + 1,  # deletion
                    previous_row[j] + cost,  # substitution
                )
            )
        previous_row = current_row
    return previous_row[-1]


def suggest_similar_commands(
    target: str,
    candidates: Iterable[str],
    max_results: int = 5,
) -> list[str]:
    """What the user probably meant by ``target``, best first.

    **One implementation, because "did you mean?" is one question.** There were
    two: ``func`` scored prefix / substring / Levenshtein ≤ 2, and the app entry
    point scored prefix / substring only — not fuzzy at all, so the commonest
    case (a real typo) produced *no* suggestion on an app while producing one on
    ``func``. `adjacent-defects/AC-12` promises the app "produces the same
    explanation ``func`` produces"; T12 made the app *reach* the weaker one for
    the first time, and the test it added asserted only the explanation text,
    which the two really did share.

    The union of both, so neither door lost a behaviour:

    1. **Prefix, either direction** (score 3) — ``dep`` → ``deploy``, and
       ``deployy`` → ``deploy``.
    2. **Substring, either direction** (score 2) — ``ploy`` → ``deploy``.
    3. **Levenshtein ≤ 2** (score 1) — ``deply`` → ``deploy``. This is the rule
       the app entry point did not have.

    Matching is case-insensitive (the app entry point's behaviour; ``func`` was
    case-sensitive). Ties break alphabetically so the list is stable — a
    suggestion order that moves between runs reads as a different answer.

    An empty ``target`` suggests nothing: every candidate has it as a prefix,
    so the "helpful" answer is the entire command list.

    Args:
        target: What the user typed and no command matched.
        candidates: The valid names to search. Any iterable; order does not
            matter, since the result is scored and then sorted.
        max_results: Cap on the returned list.

    Returns:
        Up to ``max_results`` names, best score first, then alphabetical.
    """
    if not target:
        return []

    lowered = target.lower()
    scored: list[tuple[int, str]] = []
    for name in candidates:
        low = name.lower()
        if low.startswith(lowered) or lowered.startswith(low):
            scored.append((3, name))
        elif lowered in low or low in lowered:
            scored.append((2, name))
        elif _levenshtein(lowered, low) <= 2:
            scored.append((1, name))

    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [name for _, name in scored[:max_results]]


def read_group_options_from_cache(
    cache_path: Path,
    *,
    discovery_hash: str | None,
) -> dict[str, GroupOptionsSpec] | None:
    """Read the declared per-group flags from an existing cache file.

    Fast path for the surfaces that never boot — completion, the shell, and
    the mid-path flag parse — so "does ``deploy`` accept ``--env``?" is
    answered without importing the declaring module. The declaring class is
    imported only when a value must be validated.

    Args:
        cache_path: Path to the discovery cache file.
        discovery_hash: Fingerprint of the discovery config the caller is
            running under, from :func:`discovery_hash_for`. A cache whose
            header records a different one was written by a scan the caller is
            not repeating, so its ``group_options`` section describes a
            filtered tree the caller does not have — it is refused, exactly as
            a format-version mismatch is. ``None`` means "cannot know" and
            skips the check.

            **Required, keyword-only, and deliberately without a default.**
            It had one, and a fifth caller — the MCP plugin, the surface whose
            entire job is publishing a job's schema to an agent — took it and
            served the stale section for a release. ``adjacent-defects/T10``
            named a sabotage for that ("drop the fingerprint argument at the
            call site; this test must fail"), and nothing could observe it: a
            test can assert what this function returns, never what a caller
            passed. Removing the default moves the check from a test that does
            not exist to the type checker and the interpreter, which cannot
            forget to run. A caller that truly cannot know says ``None`` and
            says it out loud.

    Returns:
        A ``{group_path: GroupOptionsSpec}`` mapping if the cache exists and
        is valid (possibly empty when no group declares options). Returns
        None if the cache is missing, unreadable, malformed, a different
        format version, or written under a different discovery filter set —
        callers should fall back to scanning.
    """
    data = _read_validated_cache_payload(cache_path, discovery_hash=discovery_hash)
    if data is None:
        return None

    return _group_options_from_payload(data)


def read_display_modules_from_cache(
    cache_path: Path,
) -> list[tuple[str, list[str]]] | None:
    """Read the display-flagged modules from an existing cache file.

    Fast path for TUI startup: parses the cache JSON's ``displays`` section
    without importing any modules, so the TUI knows exactly which files to
    import for their DisplayProvider classes.

    Returns:
        A list of ``(source_file, class_names)`` pairs if the cache exists
        and is valid (possibly empty when no module defines displays).
        Returns None if the cache is missing, unreadable, malformed, or a
        different format version — callers should fall back to scanning.
    """
    data = _read_validated_cache_payload(cache_path)
    if data is None:
        return None

    displays = data.get("displays")
    if not isinstance(displays, dict):
        return None

    results: list[tuple[str, list[str]]] = []
    for entry in displays.values():
        if not isinstance(entry, dict):
            continue
        source_file = entry.get("source_file")
        class_names = entry.get("class_names")
        if not isinstance(source_file, str) or not source_file:
            continue
        if not isinstance(class_names, list):
            continue
        names = [name for name in class_names if isinstance(name, str) and name]
        if names:
            results.append((source_file, names))

    return results


# ---------------------------------------------------------------------------
# The vault seam (ADR-016)
#
# `_cli` may import only the public API, so every `func builtin vault` command
# reaches the encrypted store through these functions rather than through
# `_config`. That is not ceremony: it is what keeps the CLI from acquiring its
# own opinion about how a vault is opened, which key wins, or what counts as an
# annotation -- each of which already has exactly one answer one layer down.
#
# Nothing here returns a decrypted value. `vault_sync` writes them and never
# hands one back; `vault_entries` and `vault_status` do not need the key at
# all, which is what lets `vault list` work on a machine that cannot open the
# store. ADR-008 is therefore satisfied structurally rather than by care: the
# surfaces cannot render a secret they were never given.
# ---------------------------------------------------------------------------


class VaultKeyMismatchError(RuntimeError):
    """The resolved key does not open this store, so syncing would orphan rows.

    Distinct from :class:`VaultKeyUnavailableError`, which is "no key at all".
    Here a key is present and simply is not the one this vault was written
    with — a state nothing could report before the store carried a key check
    value.
    """

    def __init__(self, message: str, *, orphans: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.orphans = orphans
        """Stored keys the sync would not have rewritten, so a caller can list
        exactly what would have been lost rather than saying "some entries"."""


class VaultKeyUnavailableError(RuntimeError):
    """No key provider could supply a key, so the vault cannot be written.

    ``reason`` says which of the three ways that happened — ``key_locked``,
    ``no_keyring`` or ``key_not_stored`` — so a delivery surface classifies
    without parsing the message.
    """

    def __init__(self, message: str, *, reason: str = "no_keyring") -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class VaultStatusReport:
    """Everything ``func builtin vault status`` prints. Carries no value.

    Attributes:
        path: Where this project's vault lives, whether or not it exists.
        exists: Whether the file is there — a project that has never synced.
        entry_count: Stored secrets. Readable without the key.
        key_provider: Which :class:`~functualize.plugin.VaultKeyProvider`
            supplied the key, or None when none did — including when the
            keyring is locked, because status never opens it.
        oldest_sync: When the least-recently-synced entry was written.
        age: How old that is, or None for an empty vault.
        max_age: The staleness threshold in force.
        stale: Whether ``age`` exceeds ``max_age``.
        providers: Identifiers of the registered remote providers, so
            ``status`` can say what a sync would even be able to fetch.
        direct_entries: Values typed in through ``vault put``. These have no
            upstream copy, which is why they are counted separately from the
            ones a sync can refill.
        provider_entries: Values a sync fetched. Recoverable from upstream.
        key_matches_store: Whether the resolved key opens this store, from its
            key check value. ``None`` when the store does not exist or was
            written before check values did, in which case the question has no
            answer rather than a negative one.
        key_state: ``"available"`` (a run would get the key),
            ``"locked"`` (the keyring said so; it was not opened),
            ``"unknown"`` (the keyring cannot say, or none is reachable), or
            None when the project has no vault file.
    """

    path: Path
    exists: bool
    entry_count: int
    key_provider: str | None
    oldest_sync: Any | None
    age: Any | None
    max_age: Any
    stale: bool
    providers: tuple[str, ...]
    direct_entries: int = 0
    provider_entries: int = 0
    key_matches_store: bool | None = None
    key_state: str | None = None


@dataclass(frozen=True)
class VaultSyncReport:
    """What one ``func builtin vault sync`` did.

    Attributes:
        synced: ``(encoded scoped identity, provider)`` per stored value.
        failed: ``(encoded scoped identity, reason)`` per failed declaration.
        unresolved: Declarations naming a provider that is not installed.
        scanned: How many ``[[vault_secret]]`` blocks were examined.
        path: The vault written to.
    """

    synced: tuple[tuple[str, str], ...]
    failed: tuple[tuple[str, str], ...]
    unresolved: tuple[Any, ...]
    scanned: int
    path: Path

    @property
    def ok(self) -> bool:
        """Whether every declaration reached the vault."""
        return not self.failed and not self.unresolved


def generate_vault_key() -> str:
    """A fresh hex-encoded 32-byte vault key, for ``$FUNCTUALIZE_VAULT_KEY``."""
    from functualize._config.vault_keys import generate_key

    return generate_key()


def vault_duration(delta: Any) -> str:
    """Render a duration the way the staleness warning says it aloud.

    Re-exported so ``vault status`` prints ages in the same words the run-path
    warning uses. Two surfaces disagreeing about whether a vault is "1d 2h" or
    "26 hours" old is a small thing that makes them look like two systems.
    """
    from functualize._config.vault import format_duration

    return format_duration(delta)


def vault_location(cwd: str | Path | None = None) -> Path:
    """Where this project's vault lives. The file need not exist."""
    from functualize._config.vault import vault_path_for_project

    return vault_path_for_project(cwd)


def vault_entries(cwd: str | Path | None = None) -> list[Any]:
    """Metadata for every stored secret, ordered by key. **No key required.**

    Each row is a ``VaultEntry`` carrying ``key``, ``annotation``, ``provider``
    and ``synced_at`` — the columns the store deliberately leaves in clear so
    that a surface can say what is held without being able to read it.
    """
    from functualize._config.vault import SecretsVault

    path = vault_location(cwd)
    if not path.exists():
        return []
    return SecretsVault(path).list_entries()


def vault_status(app: Any = None, cwd: str | Path | None = None) -> VaultStatusReport:
    """Describe the vault without opening it.

    Args:
        app: The booted app, when one is available, so the report can name the
            registered remote providers and honour the app's own ``max_age``.
            Optional: ``vault status`` must answer in a project whose app
            cannot boot, which is exactly when someone runs it.
        cwd: Project directory. Defaults to the current one.

    Note:
        ``key_state`` is :func:`~functualize.app.vault.vault_key_state` — one
        implementation for every surface. It never prompts and never waits on
        a dialog; a locked keyring is reported as locked, not opened. Only
        when it says the keyring is unlocked is the key read (silently), to
        name the provider and check it against the store.
    """
    from functualize._config.vault import SecretsVault, resolve_max_age
    from functualize._config.vault_key_resolver import (
        KeyAccess,
        KeyStatus,
        resolve_vault_key,
    )
    from functualize._config.vault_paths import project_root_for
    from functualize._primitives.locator import compute_project_id
    from functualize.app.vault import VaultKeyStatus, vault_key_state

    path = vault_location(cwd)
    exists = path.exists()
    entries = vault_entries(cwd) if exists else []
    vault = SecretsVault(path)

    state = vault_key_state(app, cwd)
    key_state = (
        None
        if state.status is VaultKeyStatus.NOT_APPLICABLE
        else {
            VaultKeyStatus.UNLOCKED: "available",
            VaultKeyStatus.LOCKED: "locked",
        }.get(state.status, "unknown")
    )
    found_key = None
    lookup = None
    if state.status is VaultKeyStatus.UNLOCKED:
        # Unlocked, so a silent read answers at once; the short bound only
        # guards a hung backend.
        lookup = resolve_vault_key(
            compute_project_id(project_root_for(cwd)),
            access=KeyAccess.BOUNDED,
            timeout=2.0,
        )
        found_key = lookup.key if lookup.status is KeyStatus.FOUND else None
    age = vault.age() if exists else None
    max_age = resolve_max_age(
        getattr(getattr(app, "_config_sources", None), "vault_max_age", None)
    )

    providers: tuple[str, ...] = ()
    registry = getattr(app, "config_registry", None)
    if registry is not None:
        providers = tuple(sorted(registry.list_remote_providers()))

    from functualize._config.vault import VaultOrigin

    # Counted separately because they recover differently: a provider entry
    # comes back from upstream on the next sync, a direct one is the only copy
    # that exists. `clear` needs the distinction to warn honestly.
    direct = sum(1 for e in entries if e.origin is VaultOrigin.DIRECT)

    # Silent throughout: `status` must answer on a machine whose keychain is
    # locked without raising a prompt, because "why can I not read my vault?"
    # is exactly when it gets run.
    key_matches = (
        vault.opens_with(found_key) if exists and found_key is not None else None
    )

    return VaultStatusReport(
        path=path,
        exists=exists,
        entry_count=len(entries),
        key_provider=lookup.provider_id
        if lookup is not None and found_key is not None
        else None,
        oldest_sync=vault.oldest_sync() if exists else None,
        age=age,
        max_age=max_age,
        stale=age is not None and age > max_age,
        providers=providers,
        direct_entries=direct,
        provider_entries=len(entries) - direct,
        key_matches_store=key_matches,
        key_state=key_state,
    )


def vault_clear(cwd: str | Path | None = None) -> bool:
    """Delete this project's vault. Returns whether a file was there.

    Safe by construction rather than by warning: the values live
    authoritatively in the remote store, and a cleared vault is refilled by
    ``vault sync``. What is *not* recoverable is anything whose remote entry
    has since been deleted, which is why the CLI still confirms.
    """
    from functualize._config.vault import SecretsVault

    path = vault_location(cwd)
    existed = path.exists()
    SecretsVault(path).clear()
    return existed


def vault_sync(app: Any, cwd: str | Path | None = None) -> VaultSyncReport:
    """Fetch each explicit scoped declaration and store it.

    The only thing in this codebase that touches a remote configuration
    provider. A job run reads the vault and never the network (ADR-016), so
    this is where the network cost and the credential requirements live.

    Args:
        app: A booted app, for its registered providers and its config files.
        cwd: Project directory. Defaults to the current one.

    Returns:
        A :class:`VaultSyncReport`. Individual failures are *collected*, not
        raised: one unreachable provider must not abandon the twelve secrets
        that would have synced fine, and the report names each one.

    Raises:
        VaultKeyUnavailableError: No key provider could supply a key within
            the configured keyring wait. This one *is* fatal — with no key
            there is nothing to write into, and pretending otherwise would
            leave an operator believing a sync happened.
    """
    from functualize._config.annotations import scan_annotations
    from functualize._config.vault import SecretsVault, VaultOrigin, app_keyring_timeout
    from functualize._config.vault_declarations import parse_vault_declarations
    from functualize._config.vault_key_resolver import (
        KeyAccess,
        KeyStatus,
        describe_key_failure,
        resolve_vault_key,
    )
    from functualize._config.vault_paths import project_root_for
    from functualize._primitives.locator import compute_project_id
    from functualize._types.enums import ConfigFileRole
    from functualize.app.vault import VaultIdentity, resolve_vault_identity

    registry = app.config_registry
    registered = registry.list_remote_providers()
    files: list[tuple[str, Mapping[str, Any]]] = []
    for source in getattr(app._resolution_chain, "sources", ()):
        if getattr(source, "source_type", None) != "file":
            continue
        infos = getattr(source, "file_infos", None)
        selected = (
            {info.path for info in infos if info.role is not ConfigFileRole.INERT}
            if infos is not None
            else None
        )
        files.extend(
            item
            for item in source.per_file_values
            if selected is None or item[0] in selected
        )
    _reject_legacy_inline(app, files, registered)
    declarations = parse_vault_declarations(files)
    # Resolve every target and spot every duplicate before fetching anything.
    # Canonical spelling can make two syntactically different targets collide.
    canonical: dict[str, Any] = {}
    for declaration in declarations:
        identity = declaration.identity
        try:
            if identity.scope == "job" and "." in identity.target:
                group, job = identity.target.rsplit(".", 1)
                target = {"group": group, "job": job}
            else:
                target = {identity.scope: identity.target}
            validated = resolve_vault_identity(
                app,
                **target,
                field=identity.field,
                undeclared=declaration.undeclared,
            )
        except ValueError as exc:
            from functualize._config.vault_declarations import VaultDeclarationError

            hint = (
                " If a job reads this address with `Vault.read`, add "
                "`undeclared = true` to the block."
                if identity.scope == "group"
                and not declaration.undeclared
                and getattr(exc, "reason", None) in ("unknown_group", "unknown_field")
                else ""
            )
            raise VaultDeclarationError(f"{declaration.location}: {exc}{hint}") from exc
        encoded = VaultIdentity(
            validated.scope,
            validated.target,
            validated.field,
            identity.environment,
        ).encode()
        if encoded in canonical:
            from functualize._config.vault_declarations import VaultDeclarationError

            raise VaultDeclarationError(
                f"{declaration.location}: duplicate secret identity"
            )
        canonical[encoded] = declaration
    scan = scan_annotations(
        {key: declaration.source for key, declaration in canonical.items()}, registered
    )

    path = vault_location(cwd)
    if not scan.annotations:
        return VaultSyncReport(
            synced=(),
            failed=(),
            unresolved=tuple(scan.unresolved),
            scanned=len(declarations),
            path=path,
        )

    project_id = compute_project_id(project_root_for(cwd))
    # Bounded like a job run: sync also runs from scripts, where an unbounded
    # wait on a locked keyring is the hang this exists to remove.
    timeout = app_keyring_timeout(app)
    resolution = resolve_vault_key(
        project_id, access=KeyAccess.BOUNDED, timeout=timeout
    )
    if resolution.status is not KeyStatus.FOUND or resolution.key is None:
        reasons = {
            KeyStatus.LOCKED: "key_locked",
            KeyStatus.NOT_STORED: "key_not_stored",
        }
        raise VaultKeyUnavailableError(
            describe_key_failure(
                resolution, timeout=timeout if resolution.timed_out else None
            ),
            reason=reasons.get(resolution.status, "no_keyring"),
        )

    vault = SecretsVault(path, key_provider_id=resolution.provider_id or "unknown")

    # Before writing anything. `sync` only ever writes, and only the keys that
    # are *currently declared* as scoped blocks -- so under a changed key it would
    # cheerfully add fresh rows beside ones it can no longer read, and report
    # ok: true. Every undeclared row and every direct entry would be stranded
    # under the old key, permanently, and under ADR-023 §1 each one becomes a
    # hard refusal at run time. Naming them is the whole point of refusing.
    if vault.opens_with(resolution.key) is False:
        orphans = sorted(
            entry.key
            for entry in vault.list_entries()
            if entry.key not in scan.annotations
        )
        listed = "\n".join(f"  {key}" for key in orphans)
        msg = (
            "This vault was written with a different key, and syncing now "
            "would write new values beside ones that can no longer be read.\n\n"
            + (f"These would be stranded permanently:\n{listed}\n\n" if orphans else "")
            + "Supply the original key, or drop the store with "
            "`func builtin vault clear` — it needs no key."
        )
        raise VaultKeyMismatchError(msg, orphans=tuple(orphans))

    synced: list[tuple[str, str]] = []
    direct_keys = {
        entry.key
        for entry in vault.list_entries()
        if entry.origin is VaultOrigin.DIRECT
    }
    failed: list[tuple[str, str]] = [
        (key, "direct entry already exists; remove it before syncing")
        for key in scan.annotations
        if key in direct_keys
    ]

    for key, chain in scan.annotations.items():
        if key in direct_keys:
            continue
        outcome = _fetch_first(chain, registered)
        if isinstance(outcome, str):
            failed.append((key, outcome))
            continue
        provider_id, value = outcome
        vault.put(
            key,
            value,
            encryption_key=resolution.key,
            annotation=canonical[key].source,
            provider=provider_id,
            # Refreshing is what sync is *for*, so it says so rather than
            # leaning on a permissive default. A *direct* entry at this key is
            # still refused: that is an origin conflict, which `replace` does
            # not override.
            replace=True,
        )
        synced.append((key, provider_id))

    return VaultSyncReport(
        synced=tuple(synced),
        failed=tuple(failed),
        unresolved=tuple(scan.unresolved),
        scanned=len(declarations),
        path=path,
    )


def _reject_legacy_inline(
    app: Any,
    files: list[tuple[str, Mapping[str, Any]]],
    registered: Mapping[str, Any],
) -> None:
    """Reject an inline provider on a secret field even below an env winner."""
    from functualize._config.annotations import scan_annotations
    from functualize._config.vault_declarations import VaultDeclarationError
    from functualize.app.vault import VaultPathError, resolve_vault_identity

    def walk(path: str, section: str, values: Mapping[str, Any]) -> None:
        for key, value in values.items():
            if key == "vault_secret":
                continue
            if isinstance(value, dict):
                child = f"{section}.{key}" if section else key
                walk(path, child, value)
            elif (
                section
                and isinstance(value, str)
                and scan_annotations({key: value}, registered)
            ):
                for target in ({"group": section}, {"job": section}):
                    try:
                        resolve_vault_identity(
                            app,
                            group=target.get("group"),
                            job=target.get("job"),
                            field=key,
                        )
                    except VaultPathError:
                        continue
                    raise VaultDeclarationError(
                        f"{path}: secret field {section}.{key} uses legacy inline "
                        "provider syntax; move it to [[vault_secret]] with group "
                        "or job, field, and source"
                    )

    for path, config in files:
        walk(path, "", config)


def _fetch_first(
    chain: Iterable[Any], registered: Mapping[str, Any]
) -> tuple[str, str] | str:
    """Walk a fallback chain, returning ``(provider, value)`` or a reason.

    A reason rather than an exception because a fallback chain's *point* is
    that earlier entries may fail; only the exhausted chain is news. Every
    entry's failure is kept, so "it did not work" comes with all of the whys
    rather than the last one.
    """
    reasons: list[str] = []
    for annotation in chain:
        provider = registered.get(annotation.provider)
        if provider is None:
            reasons.append(f"{annotation.provider}: not installed")
            continue
        if not provider.is_ready():
            reasons.append(
                f"{annotation.provider}: not ready — its credentials are "
                f"not present in the environment"
            )
            continue
        try:
            value = provider.fetch(annotation.reference)
        except Exception as exc:  # noqa: BLE001 - a provider may raise anything
            # Provider exceptions can include credentials or response bodies.
            # The class and provider identify the failed entry without echoing
            # arbitrary provider-controlled text to a report or a log.
            reasons.append(f"{annotation.provider}: {type(exc).__name__} during fetch")
            continue
        if value is None:
            reasons.append(f"{annotation.provider}: returned nothing")
            continue
        return annotation.provider, str(value)
    return "; ".join(reasons) or "no provider in the chain could be consulted"


def load_single_file_jobs(
    app: Any,
    file_path: Path,
) -> tuple[list[tuple[tuple[str, ...], JobDescriptor]], dict[str, GroupOptionsSpec]]:
    """Return canonical CLI routes and descriptors owned by ``file_path``.

    Discovered and warm-cached descriptors already registered on ``app`` are
    reused without re-importing ``file_path``. Only when ``app`` has no
    descriptors from ``file_path`` (an external script or file outside the scan
    roots) is that single file imported and extracted via ``extract_module``,
    applying ``identity_for`` against existing registrations.
    """
    from dataclasses import replace

    from functualize._app import register_descriptors
    from functualize._app.boot import admit_job_descriptor
    from functualize._app.job_tags import with_transform_tags
    from functualize._discovery.sync import extract_module
    from functualize._primitives.job_identity import real_source_path

    resolved = file_path.resolve()
    discovered = tuple(app.get_jobs())
    owned = [
        desc for desc in discovered if real_source_path(desc.source_file) == resolved
    ]

    group_option_specs: dict[str, GroupOptionsSpec] = dict(
        read_group_options_from_cache(
            resolve_cache_path(Path.cwd()),
            discovery_hash=discovery_hash_for(app),
        )
        or {}
    )

    if owned:
        pipeline = getattr(app, "_resolution_pipeline", None)
        if pipeline is not None:
            for desc in owned:
                for ancestor in (
                    [desc.group, *group_ancestors(desc.group)] if desc.group else []
                ):
                    if ancestor and ancestor not in group_option_specs:
                        spec = pipeline.get_group_options_spec(ancestor)
                        if spec is not None:
                            group_option_specs[ancestor] = spec
        return [
            (desc.command_path.segments, desc) for desc in owned
        ], group_option_specs

    try:
        extraction = extract_module(str(resolved), project_root=Path.cwd())
    except Exception as exc:
        raise ImportError(f"Cannot import job from '{file_path}': {exc}") from exc

    to_register: list[JobDescriptor] = []
    entries: list[tuple[tuple[str, ...], JobDescriptor]] = []
    for desc in extraction.jobs:
        orig_segments = desc.command_path.segments
        run_name = (
            identity_for(desc.function, desc.name, resolved, discovered)
            if desc.function is not None
            else desc.name
        )
        reg_desc = replace(desc, name=run_name) if run_name != desc.name else desc
        (reg_desc,) = with_transform_tags(app, [reg_desc])
        if app.get_job(reg_desc.name) is None:
            to_register.append(reg_desc)
        entries.append((orig_segments, reg_desc))

    if to_register:
        register_descriptors(app, to_register)
        for reg_desc in to_register:
            admit_job_descriptor(app, reg_desc)

    for spec in extraction.group_options:
        group_option_specs.setdefault(spec.group, spec)

    return entries, group_option_specs


def retired_file_selector_targets(
    file_entries: Iterable[tuple[tuple[str, ...], JobDescriptor]],
    node_path: tuple[str, ...],
    token: str,
) -> list[tuple[str, ...]]:
    """Return canonical path segments for a retired raw/dotted/camel token."""
    norm = normalize_name(token)
    matches: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()
    for segments, desc in file_entries:
        if node_path and segments[: len(node_path)] != node_path:
            continue
        dotted = ".".join(segments)
        leaf = segments[-1]
        is_match = False
        if not node_path:
            is_match = (
                dotted == token
                or (norm is not None and norm == dotted)
                or desc.python_name == token
                or (norm is not None and norm == leaf)
            )
        else:
            sub_dotted = ".".join(segments[len(node_path) :])
            is_match = (
                sub_dotted == token
                or (norm is not None and norm == sub_dotted)
                or desc.python_name == token
                or (norm is not None and norm == leaf)
            )
        if is_match and segments not in seen:
            seen.add(segments)
            matches.append(segments)
    return matches


def _contract_metavar(contract: Any) -> str:
    shape = getattr(contract, "shape", None)
    if shape is None:
        return "TEXT"
    if shape.enum_values:
        return f"[{'|'.join(str(v) for v in shape.enum_values)}]"
    cli = getattr(contract, "cli", None)
    multiple = bool(cli and cli.repeatable) or shape.container.value in {
        "list",
        "tuple",
        "set",
    }
    if shape.scalar.value == "bool" and not multiple:
        return ""
    if shape.scalar.value in {"int", "float", "uuid"}:
        return str(shape.scalar.value).upper()
    return "TEXT"


def grammar_argument_rows(contract: Any) -> list[tuple[str, str]]:
    """Render visible positional parameters from the admitted input contract."""
    from functualize._types.parameter_contract import DefaultKind

    rows = []
    for item in contract.inputs:
        if not item.positional or item.reach is not InputReach.OWN:
            continue
        declaration = item.contract
        if declaration is None or declaration.cli is None or declaration.cli.hidden:
            continue
        label = item.key.upper()
        if declaration.cli.variadic:
            label += "..."
        shape = declaration.shape
        if shape is not None:
            kind = (
                _contract_metavar(declaration)
                if shape.enum_values
                else shape.scalar.value.upper()
            )
            label = f"{label} {kind}"
        description = declaration.description
        if item.required:
            description = f"{description} [required]"
        elif not item.secret:
            if declaration.default_kind in (DefaultKind.LITERAL, DefaultKind.NONE):
                description = f"{description} [default: {declaration.default_json!r}]"
            elif declaration.default_kind is DefaultKind.FACTORY:
                description = f"{description} [default factory]"
        rows.append((label, description.strip()))
    return rows


def grammar_help_rows(
    contract: Any,
    *,
    include_workflow_flags: bool = False,
    include_group_options: bool = False,
) -> list[tuple[str, str]]:
    """Render Click-free ``(flag, help)`` rows from an effective contract."""
    from functualize._types.parameter_contract import Verdict

    rows: list[tuple[str, str]] = []
    for item in contract.inputs:
        c = item.contract
        if item.positional:
            continue
        if not include_group_options and item.reach is not InputReach.OWN:
            continue
        if c is not None:
            cli = c.cli
            if cli is None or cli.hidden:
                continue
            if c.verdict in {
                Verdict.INJECTED,
                Verdict.REJECTED_DISCOVERY,
                Verdict.INVOCATION_ONLY,
            }:
                continue
            flags = item.spellings
        else:
            flags = item.spellings or (
                (f"--{item.key.replace('_', '-')}",)
                if item.owner.kind is OwnerKind.GROUP
                else ()
            )
        if not flags:
            continue
        mv = _contract_metavar(c)
        if not mv and len(flags) >= 2 and flags[1].startswith("--no-"):
            label = f"{flags[0]} / {flags[1]}"
            if len(flags) > 2:
                label = f"{label}, {', '.join(flags[2:])}"
        else:
            label = ", ".join(flags)
        if mv:
            label = f"{label} {mv}"
        desc = (c.description if c is not None else "") or ""
        if c is not None and c.verdict is Verdict.CONFIG_FIELD:
            if c.required:
                suffix = "(config field; required)"
            else:
                suffix = f"(config field; default: {c.default_json!r})"
            desc = f"{desc} {suffix}".strip()
        elif item.required and mv:
            desc = f"{desc} [required]".strip()
        rows.append((label, desc))
    if include_workflow_flags:
        rows.extend(
            [
                (
                    "--wf-resume [ID]",
                    "Advance a scope of this workflow (the only advanceable one if ID is omitted). Walks in this process.",
                ),
                (
                    "--wf-input JSON",
                    "Gate input for --wf-resume: recorded, then the walk advances.",
                ),
                (
                    "--wf-gate NAME",
                    "Which pending gate --wf-input answers, when there are several.",
                ),
                ("--wf-status", "List this workflow's scopes, then exit 0."),
                ("--wf-show [ID]", "Full projection of one scope, then exit 0."),
                (
                    "--wf-retry-epilogue",
                    "With --wf-resume: clear a stalled epilogue and re-fire it.",
                ),
                (
                    "--wf-run-id ID",
                    "Start under a caller-chosen scope id (idempotent start).",
                ),
            ]
        )
    return rows
