"""Shared discovery-cache format: single source of truth for the cache file.

The discovery cache is a single JSON file managed by
CachedDirectoryScanProvider. Its location is mode-dependent:
- Declared-project mode: `.functualize/cache.json`
- Standalone mode: `$XDG_CACHE_HOME/functualize/<project_id>/cache.json`

This module holds the format version, filename, location resolution, and
the global-invalidation helpers so that the writer (the provider) and the
readers (CLI routing fast path, `func cache` commands) never drift.

Lives in `_primitives/` (stdlib-only) because the CLI routing fast path
reads it inside a ~3ms budget — it must not pull `_discovery/`'s package
imports or any heavy dependency (no pydantic, no `_types`).
"""

from __future__ import annotations

import hashlib
import importlib.metadata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from functualize._primitives.locator import (
    _xdg_cache_dir,
    compute_project_id,
)
from functualize._primitives.project_root import (
    find_functualize_dir,
    find_project_boundary,
)

# Current cache file format version. Bump on any incompatible format change.
# v4: FieldDescriptor gained is_stdin/stdin_flag (Stdin() marker fidelity in the
# warm --help tree). Backward-compatible on read, but the bump forces a one-time
# rebuild so existing warm caches pick up the new fields immediately.
# v5: JobDescriptor gained requires_tty/optional_tty/uses_live (TTY/Live capability
# markers harvested from the signature). Warm/lazy boot routes on these without
# importing the job, so they must be cached. Backward-compatible on read (missing
# keys default False); the bump forces a one-time rebuild.
# v6: JobDescriptor gained suppress_live (@job(suppress_live=[...])), read at
# surface-setup time to decide which ambient live constructs to pre-mount —
# so it must be available without importing the job. Backward-compatible on
# read (missing key means "suppress nothing"); the bump forces a one-time
# rebuild.
# v7 (2026-07-19): new top-level "displays" section ({source_file:
# DisplayCacheEntry}) so display discovery piggybacks on the job scan and the
# TUI imports only flagged modules; JobDescriptor gained surface_hint
# (@surface_hint("stdout"|"panel")), read by the surface-resolution ladder
# without importing the job. Backward-compatible on read (missing section =
# no cached displays, missing key = no hint); the bump forces a one-time
# rebuild.
# v8 (2026-07-19): JobDescriptor gained decorators (root names of the decorators
# applied to the function, read from the source AST). Job-level filtering on
# require_job_decorators is applied on the cache-read path, so the names must
# survive in the cache. Backward-compatible on read (missing key = no decorators
# recorded); the bump forces a one-time rebuild so pre-v8 entries don't read as
# "undecorated" under an active decorator filter.
# v9 (2026-07-20): JobDescriptor gained declaration (the frozen JobDeclaration
# from @job(...): deps/cache/guards/exec/matrix + identity overrides). Warm/lazy
# boot resolves deps, guards, and execution policy without importing the job, so
# the declaration must be cached. Backward-compatible on read (missing key =
# convention job, None); the bump forces a one-time rebuild so pre-v9 entries
# don't read as "no declaration" under the task-runner engine.
# v10 (2026-07-20): JobDescriptor gained workflow (the @workflow graph shape:
# node names, node kinds, edges, and branch targets). Listing and describing a
# workflow — including over MCP — must not import the declaring module, so the
# topology is cached. Gate model classes and branch conditions are NOT cached
# (they are live objects); only the gate's model *name* survives, and the real
# schema materializes on demand. Backward-compatible on read (missing key =
# not a workflow); the bump forces a one-time rebuild.
# v11 (2026-07-21): JobDescriptor gained from_job_deps — the dependency edges
# derived from `FromJob` parameters. They live in the signature, so a warm boot
# (function not imported) cannot re-derive them and would silently drop them.
# v12 (2026-07-21): JobDeclaration lost `name` and `aliases`. Both were second
# spellings of one job, and `from_dict` reads those keys positionally-by-name,
# so a v11 entry would raise KeyError rather than degrade. The bump forces a
# one-time rebuild instead.
# v13 (2026-07-23): new top-level "group_options" section ({group_path:
# GroupOptionsSpec}) from `class X(GroupOptions, group="...")` declarations.
# Mid-path group flags must be parsed by surfaces that never boot — completion
# and the shell — so the declared flags are cached as pure data and the
# declaring class is imported only to validate a value. Backward-compatible on
# read (missing section = no group options); the bump forces a one-time rebuild
# so pre-v13 caches don't read as "this group declares no flags" and reject a
# legal invocation.
# v14 (2026-07-23): JobDeclaration lost `pipe`. It was declared, validated and
# cached but read by nothing, and the Part C redesign dissolved its meaning:
# "force the piped surface" mattered only while the return value was
# auto-emitted, and emission is now explicit (`out.emit()`, never
# surface-suppressed). What remained — "render as if piped" — is already the
# surface-hint ladder's job. `from_dict` reads keys by name, so a v13 entry
# would raise KeyError rather than degrade; the bump forces a one-time rebuild.
# v15 (2026-08-27): FieldDescriptor gained `secret`. The TUI panels mask from the
# cached descriptor — a warm boot never imports the config model — so a v14 entry
# would render every credential in cleartext until the next rescan. `_field_from_dict`
# defaults the key to False, which is exactly the wrong direction to fail in, so the
# version bump (not the default) is what protects the value.
# v16 (2026-08-29): new header field `discovery_hash`, fingerprinting the effective
# discovery filter configuration. Without it the cache was replayed under whatever
# filters happened to be active: adding `[discovery] exclude_patterns` after a warm
# run did nothing, and a single `--exclude` run removed the excluded jobs *permanently*
# — the next flagless invocation replayed the filtered `pre_filter_decisions` and
# `func <job>` answered "Unknown command". The bump is not cosmetic: anyone who ran
# `--exclude` on 0.1.0 has a poisoned cache on disk right now, and only the version
# check reaches it, because a 0.1.0 cache carries no `discovery_hash` to compare.
# v17 (2026-08-29): no format change — `exclude_patterns` now matches relative to
# whichever scan root contains the file rather than to `jobs_directories[0]`
# (ADR-011). That changes which entries a *correct* cache holds for any project
# with more than one scan root, and `discovery_hash` cannot see the change: the
# nine fingerprinted `DiscoveryConfig` fields did not move, only the root the
# filter judges against. A v16 cache therefore looks valid and is wrong, and only
# the version check reaches it.
# v18 (2026-08-30): JobDeclaration lost `matrix`. It was accepted, validated and
# cached, and read by nothing — matrix expansion was dropped by decision
# (`.spec/STATUS.md`), leaving only the declaration surface behind, so a job
# declaring it ran once with its axis parameter unbound and no error. `to_dict`
# no longer writes the key and `from_dict` reads keys by name, so a v17 entry
# would raise KeyError rather than degrade; the bump forces a one-time rebuild.
# v19 (2026-08-30): `FieldDescriptor` gained `from_config_model`. A job
# descriptor carries one `config_fields` list holding either a config model's
# fields or the plain signature's parameters, and `parameters` is not
# serialized — so a warm boot could not tell the two apart and rendered both by
# the signature rule. A config field then arrived at click carrying its
# pydantic default, which `_resolve_config_model` reads as a CLI value and
# ranks above the config file; a *required* config field became a positional
# argument and the app answered `Missing argument 'TOKEN'` from its second run
# onward. A v18 entry has no such key, so it would resolve `False` for every
# field and reproduce exactly that; the bump forces a one-time rebuild.
# v20 (2026-09-07): the entry key changed from `source_file::job_name` to
# `source_file::python_name`. Two functions in one file can normalize onto one
# job name (`build_wheel` and `buildWheel` both become `build-wheel`), and the
# old key made the second overwrite the first at *write* time — so one job
# vanished with no diagnostic, and the loser was never persisted, which put the
# collision beyond re-derivation on a warm boot. Keying by function retains
# both, and the name index reports the collision on every boot from cached
# evidence. `from_dict` reads fields by name and the keys are only a retention
# index, so a v19 cache would not raise: it would silently key old entries the
# old way and under-report. The bump forces a one-time rebuild instead.
# v21 (2026-09-10): no format change — a *negative* pre-filter decision written
# before the collecting-failures fix is poisoned, and nothing else reaches it.
# A module that failed to import for one reason (a SyntaxError) was recorded as
# `eligible: false` even when the filter had reached no decision, so the warm
# path replayed the wrong reason forever: the real failure vanished and a
# downstream `ModuleNotFoundError` was reported in its place, on every run,
# surviving `cache clear`. The entry's *shape* is unchanged, so `from_dict`
# reads it happily and `discovery_hash` matches — the decision's **meaning**
# moved, which is precisely the case the rule above names. The bump forces a
# one-time rebuild instead.
#
# The same bump also covers a second meaning change in the same release: a
# plain-signature enum parameter's `FieldDescriptor.choices` now holds member
# **values**, as the field is documented to hold and as every other producer
# and consumer already treated it. `_discovery/providers.py` alone emitted
# member *names*, so a v20 entry spells the choices the way the CLI will now
# refuse them — a valid-looking cache that rejects every correct value.
# v22 (2026-10-16): job and group names supplied as strings are now NFKC'd
# before the existing spelling rule. A v21 descriptor may retain an older
# identity such as `ǆ-ops.run-it`, so rebuilding the discovery cache ensures
# warm boot agrees with cold discovery. Persisted job state is not migrated.
# v23 (2026-10-26): class method descriptors carry their declaring class.
# A v22 entry cannot retain that provenance, so rebuild it before class-aware
# cache keys and collision claims are used.
# v24 (2026-10-27): a class method descriptor's `parameters` (the method's own
# arguments) are persisted next to `config_fields` (the class's fields). A v23
# entry only kept `config_fields`, so a warm boot listed a method job with no
# arguments while the cold one listed `--force`. Rebuild rather than read a
# catalog that disagrees with itself.
# v25 (2026-10-27): a module's own findings (`AbstractJobClass`,
# `MethodGroupConflict`) are persisted beside its entries and replayed on a warm
# scan. They are recorded only while the module is *imported*, so a module that
# both states a finding and yields descriptors reported it on the cold boot and
# nowhere after it — the finding vanished while the jobs beside it stayed listed.
# A v24 cache has no such section and its absence is indistinguishable from "this
# module states nothing", so the bump forces the one rebuild that records it.
# v26: parameter contracts are persisted with field descriptors. Rebuild older
# entries so the warm path sees the same declaration record as the cold path.
# v27: a job descriptor persists `omitted_contracts`, the contracts of the
# signature parameters `parameters` omits (capabilities, FromJob, GroupOptions).
# v28: a choice set's `enum_values` keep their declared type (all str or all
# int), so an int choice set reads `[1, 2]`, not `["1", "2"]`.
# v29: a parameter contract persists its default kind (required, literal,
# none, factory) and its `PromptIfMissing` marker, and an engine-filled
# injection point persists its declaration's `module.qualname`. A v28 entry
# decodes every default as required and drops the marker, so a warm boot
# would disagree with the cold one.
# v30: `Secret[str] | None` is recorded as secret. A v29 entry says it is plain,
# so the terminal UI would neither mask it nor fill it from the vault.
# v31: a group declaration's path is canonical (`cloud-dev`, never `cloud_dev`).
# A v30 entry keeps the written spelling, which no lookup asks for.
# v32: a descriptor's tags include the file's `JOB_TAGS`. A v31 entry was built by
# a scan that ignored the name, so an unchanged file would keep hiding its tags.
CACHE_VERSION = 32

# Cache file name within the resolved cache directory.
CACHE_FILENAME = "cache.json"


@dataclass(frozen=True)
class PreFilterDecision:
    """Persisted negative pre-filter decision.

    Only negative decisions (eligible=False) are persisted. Positive decisions
    don't need caching — the module gets imported and cached as a descriptor.

    Attributes:
        source_file: Absolute path to the source .py file.
        eligible: Always False when persisted.
        source_mtime: os.path.getmtime() value at decision time (float timestamp).
    """

    source_file: str
    eligible: bool  # Always False when persisted
    source_mtime: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "source_file": self.source_file,
            "eligible": self.eligible,
            "source_mtime": self.source_mtime,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PreFilterDecision:
        """Deserialize from a JSON dict.

        Raises:
            ValueError: If required keys are missing or values have wrong types.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"Expected a dict for PreFilterDecision, got {type(data).__name__}"
            )
        required_keys = {"source_file", "eligible", "source_mtime"}
        missing = required_keys - set(data.keys())
        if missing:
            raise ValueError(
                f"Missing required keys in PreFilterDecision dict: {sorted(missing)}"
            )
        if not isinstance(data["source_file"], str):
            raise ValueError(
                f"Expected 'source_file' to be str, got {type(data['source_file']).__name__}"
            )
        if not isinstance(data["eligible"], bool):
            raise ValueError(
                f"Expected 'eligible' to be bool, got {type(data['eligible']).__name__}"
            )
        if not isinstance(data["source_mtime"], int | float):
            raise ValueError(
                f"Expected 'source_mtime' to be a number, got {type(data['source_mtime']).__name__}"
            )
        return cls(
            source_file=data["source_file"],
            eligible=data["eligible"],
            source_mtime=float(data["source_mtime"]),
        )


@dataclass(frozen=True)
class DisplayCacheEntry:
    """Persisted record of DisplayProvider classes found in a module.

    Written by the job scan's display-detection pass so the TUI can import
    only the modules known to contain displays. Validated the same way as
    job entries: mtime first, content hash on mismatch.

    Attributes:
        source_file: Absolute path to the source .py file.
        class_names: Names of the DisplayProvider classes in the module.
        source_mtime: os.path.getmtime() value at scan time.
        content_hash: sha256 hex digest of the file content at scan time.
    """

    source_file: str
    class_names: tuple[str, ...]
    source_mtime: float
    content_hash: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "source_file": self.source_file,
            "class_names": list(self.class_names),
            "source_mtime": self.source_mtime,
            "content_hash": self.content_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DisplayCacheEntry:
        """Deserialize from a JSON dict.

        Raises:
            ValueError: If required keys are missing or values have wrong types.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"Expected a dict for DisplayCacheEntry, got {type(data).__name__}"
            )
        required_keys = {"source_file", "class_names", "source_mtime", "content_hash"}
        missing = required_keys - set(data.keys())
        if missing:
            raise ValueError(
                f"Missing required keys in DisplayCacheEntry dict: {sorted(missing)}"
            )
        if not isinstance(data["source_file"], str):
            raise ValueError(
                f"Expected 'source_file' to be str, got {type(data['source_file']).__name__}"
            )
        if not isinstance(data["class_names"], list) or not all(
            isinstance(name, str) for name in data["class_names"]
        ):
            raise ValueError("Expected 'class_names' to be a list of str")
        if not isinstance(data["source_mtime"], int | float):
            raise ValueError(
                f"Expected 'source_mtime' to be a number, got {type(data['source_mtime']).__name__}"
            )
        if not isinstance(data["content_hash"], str):
            raise ValueError(
                f"Expected 'content_hash' to be str, got {type(data['content_hash']).__name__}"
            )
        return cls(
            source_file=data["source_file"],
            class_names=tuple(data["class_names"]),
            source_mtime=float(data["source_mtime"]),
            content_hash=data["content_hash"],
        )


def resolve_cache_path(start: Path) -> Path:
    """Resolve the discovery cache file path for a project.

    Mirrors the ResourceLocator wiring in build_cached_provider so that
    readers that must not boot the app (CLI routing fast path, `func cache`
    commands) agree with the writer on the file location:
    - Declared-project mode (.functualize/ found upward): that directory.
    - Standalone mode: XDG platform cache keyed by project_id of the project
      boundary (the directory declaring `root = true`), else of `start` — so
      a root and its subfolders share one cache.

    Args:
        start: Project root (or cwd) to resolve from.

    Returns:
        Absolute path where the cache file lives (may not exist yet).
    """
    start = Path(start).resolve()
    functualize_dir = find_functualize_dir(start)
    if functualize_dir is not None:
        return functualize_dir / CACHE_FILENAME
    project_id = compute_project_id(str(find_project_boundary(start) or start))
    return _xdg_cache_dir() / "functualize" / project_id / CACHE_FILENAME


def get_functualize_version() -> str:
    """Get the currently installed functualize version."""
    try:
        return importlib.metadata.version("functualize")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def compute_deps_hash(project_root: Path) -> str:
    """Compute sha256 hash of pyproject.toml's [project.dependencies] section.

    Returns a "sha256:<hex>" string. If pyproject.toml doesn't exist or the
    section is unreadable, returns a sentinel that won't match any cached value,
    which triggers global invalidation.
    """
    pyproject_path = project_root / "pyproject.toml"

    try:
        content = pyproject_path.read_text(encoding="utf-8")
    except OSError:
        return "sha256:__UNREADABLE__"

    deps_text = _extract_dependencies_section(content)
    if deps_text is None:
        return "sha256:__UNREADABLE__"

    digest = hashlib.sha256(deps_text.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def compute_discovery_hash(fields: Sequence[tuple[str, object]]) -> str:
    """Compute a sha256 fingerprint of the effective discovery filter config.

    Returns a "sha256:<hex>" string. Callers pass ``(name, value)`` pairs for the
    discovery settings that shape which modules and jobs are admitted; the pairs
    are sorted by name, so declaration order does not affect the digest.

    ``None`` and an empty container hash **differently** on purpose. To the filter
    factory ``None`` means "not configured" (no constraint) while ``()`` / ``""``
    means "configured empty", and those are not the same filter set — collapsing
    them here would reintroduce the class of bug this field exists to close.

    Lives here rather than in ``_discovery`` because the fast-path cache readers
    must compare it without importing ``_discovery``; and it takes primitive pairs
    rather than a ``DiscoveryConfig`` because ``_primitives`` may not import the
    public ``app`` package (see ``.spec/CONSTITUTION.md`` layer rules).
    """
    parts: list[str] = []
    for name, value in sorted(fields, key=lambda pair: pair[0]):
        parts.append(f"{name}={_normalize_discovery_value(value)}")
    payload = "\n".join(parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _normalize_discovery_value(value: object) -> str:
    """Render one discovery setting as a stable, unambiguous string.

    The ``\x00`` separator and the type tags keep ``("a", "b")`` distinct from
    ``("a,b",)`` and ``None`` distinct from ``()``.
    """
    if value is None:
        return "\x00none"
    if isinstance(value, (list, tuple)):
        return "\x00seq(" + "\x00".join(str(item) for item in value) + ")"
    return f"\x00str({value})"


def _extract_dependencies_section(toml_content: str) -> str | None:
    """Extract the [project.dependencies] section text from pyproject.toml.

    Uses simple line-based parsing to find the dependencies array.
    Returns the raw text of the dependencies section, or None if not found.
    """
    lines = toml_content.splitlines()
    in_project = False
    in_deps = False
    bracket_depth = 0
    deps_lines: list[str] = []

    for line in lines:
        stripped = line.strip()

        # Track when we're in [project] section
        if stripped == "[project]":
            in_project = True
            continue
        elif stripped.startswith("[") and stripped != "[project]" and not in_deps:
            if in_project and not stripped.startswith("[project."):
                in_project = False
            continue

        if not in_project:
            continue

        # Look for dependencies key
        if not in_deps:
            if stripped.startswith("dependencies"):
                in_deps = True
                deps_lines.append(line)
                # Check if it's a single-line definition
                if "[" in stripped and "]" in stripped:
                    return "\n".join(deps_lines)
                bracket_depth = stripped.count("[") - stripped.count("]")
                continue
        else:
            deps_lines.append(line)
            bracket_depth += stripped.count("[") - stripped.count("]")
            if bracket_depth <= 0:
                return "\n".join(deps_lines)

    if deps_lines:
        return "\n".join(deps_lines)

    return None
