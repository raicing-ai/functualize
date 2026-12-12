"""Definition-site identity shared by discovery and execution."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from types import CodeType
from typing import TYPE_CHECKING, Any

from functualize._types.errors import AmbiguousJobError
from functualize._types.naming import normalize_name, resolve_name

if TYPE_CHECKING:
    from functualize._types.descriptors import JobDescriptor

PROVENANCE_MARKERS = frozenset({"<entry_point>", "<dynamic>"})


@dataclass(frozen=True, slots=True)
class DefinitionSite:
    """The file and Python definition, independent of its import spelling."""

    source_file: Path
    python_name: str
    owner_class: str | None


def real_source_path(source_file: str | Path | None) -> Path | None:
    """Resolve a filesystem source; provenance markers have no definition site."""
    if source_file is None:
        return None
    source = str(source_file)
    if not source or source in PROVENANCE_MARKERS:
        return None
    return Path(source).resolve()


def callable_site(function: Callable[..., Any]) -> DefinitionSite | None:
    """Read the unwrapped code site, not the module's import name."""
    unwrapped = inspect.unwrap(function)
    code = getattr(unwrapped, "__code__", None)
    python_name = getattr(unwrapped, "__name__", None)
    qualname = getattr(unwrapped, "__qualname__", None)
    if not isinstance(code, CodeType) or not isinstance(python_name, str):
        return None
    source = real_source_path(code.co_filename)
    if source is None:
        return None
    parts = qualname.split(".") if isinstance(qualname, str) else []
    owner_class = parts[-2] if len(parts) > 1 and parts[-2] != "<locals>" else None
    return DefinitionSite(source, python_name, owner_class)


def descriptor_site(descriptor: JobDescriptor) -> DefinitionSite | None:
    """Read a cached or lazy descriptor without touching its callable."""
    source = real_source_path(descriptor.source_file)
    if source is None or not descriptor.python_name:
        return None
    return DefinitionSite(source, descriptor.python_name, descriptor.owner_class)


# TRANSITIONAL(2.1): this decision is test-only until the app facade exposes it.
def identity_for(
    function: Callable[..., Any],
    canonical_name: str,
    file_path: str | Path,
    registered: Iterable[JobDescriptor],
) -> str:
    """Reuse a registered site, else use the free or file-qualified name."""
    canonical = normalize_name(canonical_name)
    if canonical is None:
        raise ValueError("A job must have a canonical name")
    descriptors = tuple(registered)
    site = callable_site(function)
    matches = (
        [
            descriptor
            for descriptor in descriptors
            if descriptor_site(descriptor) == site
        ]
        if site is not None
        else []
    )
    if len(matches) > 1:
        raise AmbiguousJobError(
            canonical, sorted(descriptor.name for descriptor in matches)
        )
    if matches:
        return matches[0].name
    if all(descriptor.name != canonical for descriptor in descriptors):
        return canonical
    qualified = normalize_name(f"{Path(file_path).stem}.{canonical}")
    assert qualified is not None
    return qualified


# ─── Script-door spelling facade ─────────────────────────────────────────
#
# Narrow, deliberately non-``__all__`` entry point for the script door
# (``_cli`` -> ``app.utils.import_job``): it answers "which of *this file's
# own* public jobs does a typed spelling denote?" and returns that job's Python
# attribute, so the door accepts every spelling the naming policy accepts while
# a private name or an imported function never resolves. Not a documented
# job-author API; 2.2 folds it behind the app facade.


def _own_public_jobs(module: Any) -> dict[str, str]:
    """Map each of the file's own public jobs' canonical name to its Python name.

    "Own" excludes imported functions (``__module__`` is a different module) and
    private names, so neither is ever a candidate. The canonical name is the
    declared group (``@job(group=)`` else the module's ``JOB_GROUP``) joined to
    the Python name and normalized — the same ``normalize_name`` policy that
    ``_discovery``'s ``qualified_name`` composes (kept here as ``normalize_name``
    because ``_primitives`` may not import ``_discovery``).
    """
    module_name = getattr(module, "__name__", None)
    module_group = getattr(module, "JOB_GROUP", None)
    if not isinstance(module_group, str):
        module_group = None
    jobs: dict[str, str] = {}
    for python_name, obj in inspect.getmembers(module, inspect.isfunction):
        if python_name.startswith("_"):
            continue
        if getattr(obj, "__module__", None) != module_name:
            continue
        declaration = getattr(obj, "__functualize_job__", None)
        declared = (
            getattr(declaration, "group", None) if declaration is not None else None
        )
        group = declared if declared is not None else module_group
        raw = f"{group}.{python_name}" if group else python_name
        canonical = normalize_name(raw)
        jobs[canonical if canonical is not None else raw] = python_name
    return jobs


def _resolve_job_spelling(module: Any, spelling: str) -> str:
    """Resolve a typed spelling to a file's own job's Python attribute name.

    Candidates are the file's own public jobs only. The established naming
    policy (``resolve_name``) picks the one canonical descriptor the spelling
    denotes — Python name, canonical name or camel case — and its Python
    attribute is returned. A private name or an imported function is not one of
    the file's own jobs and never resolves; ``LookupError`` here means "no such
    job in this file", which callers translate to their own message.

    Raises:
        LookupError: unknown or ambiguous spelling within this file.
    """
    candidates = _own_public_jobs(module)
    canonical = resolve_name(spelling, candidates)
    return candidates[canonical]
