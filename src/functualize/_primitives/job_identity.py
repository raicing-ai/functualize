"""Definition-site identity shared by discovery and execution."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from types import CodeType
from typing import TYPE_CHECKING, Any

from functualize._types.errors import AmbiguousJobError
from functualize._types.naming import normalize_name

if TYPE_CHECKING:
    from functualize._types.descriptors import JobDescriptor

# TRANSITIONAL(1.2): discovery still has this marker set until it imports this one.
PROVENANCE_MARKERS = frozenset({"<entry_point>", "<dynamic>"})


# TRANSITIONAL(1.2): discovery has not yet imported the shared site projection.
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
