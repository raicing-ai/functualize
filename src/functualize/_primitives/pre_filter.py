"""Module pre-filter protocol and composable combinators.

Provides a fast pre-import check mechanism to determine whether a source
file should be imported for job extraction, without actually importing it.

Only imports from _types/ and stdlib — zero third-party runtime dependencies.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
from collections.abc import Sequence
from pathlib import Path

from functualize._types.discovery_report import record_discovery_failure
from functualize._types.protocols import ModulePreFilter

# `ModulePreFilter` is imported, not defined here. It moved to
# `_types/protocols.py` -- where every other extension Protocol lives, and
# where `functualize.plugin` re-exports it from -- so a host can implement it
# without reaching into an underscore package. `_primitives` -> `_types` is the
# permitted direction; nothing imports upward. The name stays importable from
# here because callers predating the public seam use that path.
__all__ = ["ModulePreFilter"]


def _fingerprint(*parts: object) -> str:
    """Stable identity for a built-in filter: its class plus its configuration.

    Short digest rather than the raw parts, because this string joins the
    discovery-cache fingerprint and a filter configured with a long list of
    glob patterns would otherwise dominate it. Deterministic across processes
    -- which is the whole point, and what `str(callable)` fails at.
    """
    joined = "|".join(repr(part) for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Composable combinators
# ---------------------------------------------------------------------------


class AllOf:
    """Composite pre-filter: passes only if ALL inner filters pass.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.

    Args:
        filters: One or more ``ModulePreFilter``-compatible objects.
    """

    def __init__(self, *filters: ModulePreFilter) -> None:
        self._filters = filters

    def should_import(self, source_file: Path) -> bool:
        """Return True only if all inner filters return True."""
        return all(f.should_import(source_file) for f in self._filters)

    def fingerprint(self) -> str:
        """Fold the inner filters' identities, in order.

        Order matters: `AllOf` short-circuits, so two compositions of the same
        filters can read different files and must not share a cache entry.
        """
        return _fingerprint(
            type(self).__name__, *(f.fingerprint() for f in self._filters)
        )


class AnyOf:
    """Composite pre-filter: passes if ANY inner filter passes.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.

    Args:
        filters: One or more ``ModulePreFilter``-compatible objects.
    """

    def __init__(self, *filters: ModulePreFilter) -> None:
        self._filters = filters

    def should_import(self, source_file: Path) -> bool:
        """Return True if at least one inner filter returns True."""
        return any(f.should_import(source_file) for f in self._filters)

    def fingerprint(self) -> str:
        """Fold the inner filters' identities, in order."""
        return _fingerprint(
            type(self).__name__, *(f.fingerprint() for f in self._filters)
        )


class NoneOf:
    """Composite pre-filter: passes only if NO inner filter passes.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.

    Args:
        filters: One or more ``ModulePreFilter``-compatible objects.
    """

    def __init__(self, *filters: ModulePreFilter) -> None:
        self._filters = filters

    def should_import(self, source_file: Path) -> bool:
        """Return True only if no inner filter returns True."""
        return not any(f.should_import(source_file) for f in self._filters)

    def fingerprint(self) -> str:
        """Fold the inner filters' identities, in order."""
        return _fingerprint(
            type(self).__name__, *(f.fingerprint() for f in self._filters)
        )


# ---------------------------------------------------------------------------
# Built-in implementations
# ---------------------------------------------------------------------------


class DefaultModulePreFilter:
    """Skip files whose names start with an underscore.

    This is the simplest built-in filter — it excludes private/internal
    modules (e.g. ``_helpers.py``, ``__main__.py``) from job extraction.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return False for underscore-prefixed filenames."""
        return not source_file.name.startswith("_")

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__)


class ASTModulePreFilter:
    """Check for public function definitions via AST parsing.

    Parses the source file's AST and returns True only if the module
    contains at least one public (non-underscore-prefixed) function
    definition at the top level.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return True if the file contains at least one public function def."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        # ValueError at every read site in this module: a file that is not
        # UTF-8 raises `UnicodeDecodeError`, and a null byte can raise a plain
        # `ValueError`. Uncaught, the caller skipped the file without a record,
        # so a module nobody could read went unreported.
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef
            ) and not node.name.startswith("_"):
                return True
        return False

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__)


class DisplayClassPreFilter:
    """Check for display-provider class definitions via AST parsing.

    Parses the source file's AST and returns True if any top-level class
    body assigns ``display_id`` — the cheap textual signal that the module
    defines a DisplayProvider. Without this, a module containing only
    displays (no public functions) would be pre-filtered out and never
    reach the scan's display-detection pass.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return True if any top-level class assigns ``display_id``."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id == "display_id":
                            return True
                elif (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "display_id"
                ):
                    return True
        return False

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__)


class ClassJobPreFilter:
    """Check for job-class definitions via AST parsing.

    Parses the source file's AST and returns True if any top-level public
    class either defines at least one public method in its own body, or
    carries a decorator named ``job``. A private class is a helper exactly as a
    ``_``-prefixed function is, and is never a candidate.

    Without this, a module whose only job is a class — ``jobs/pg.py`` holding
    ``@job class Postgres`` and nothing else — never qualifies and is never
    imported, so the class job does not exist as far as discovery is
    concerned.

    **Two signals, because the body alone misses inherited methods.** A job
    class's public methods are read along its MRO, so a concrete class can
    declare none of its own — ``@job(group="postgres-tuned") class
    PooledPostgres(LocalPostgres): pool_size: int = 20`` takes ``start`` and
    ``stop`` from a base in another module. Its body has no method, so a
    body-only test rejected the file and its jobs never existed, with no
    finding to say so. The opt-in is what such a class does carry, so a
    ``@job`` decorator qualifies it too.

    The decorator is matched by its last name — ``@job``, ``@job(...)``,
    ``@functualize.job.job(...)`` — and not resolved: an alias
    (``from functualize.job import job as opt_in``) is invisible to syntax. A
    method in the class body still qualifies an undecorated class, the way
    discovery admits an undecorated public function. Deciding *which* classes
    are job classes stays with ``extract_module``, which answers it from the
    imported object; this filter only decides whether reading the file is
    worth it, and a plain ``BaseModel`` subclass with neither signal is not.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return True if a top-level public class has a public method or ``@job``."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if not isinstance(node, ast.ClassDef) or node.name.startswith("_"):
                continue
            if any(_decorator_last_name(d) == "job" for d in node.decorator_list):
                return True
            for stmt in node.body:
                if isinstance(
                    stmt, ast.FunctionDef | ast.AsyncFunctionDef
                ) and not stmt.name.startswith("_"):
                    return True
        return False

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__)


class GroupOptionsPreFilter:
    """Check for a bound ``GroupOptions`` declaration via AST parsing.

    Returns True if any top-level class lists a ``GroupOptions`` base — the
    cheap textual signal that the module declares a group's flags.

    Used in **two** places in the stack, for two distinct reasons:

    1. To exempt the module from ``DefaultModulePreFilter``. The conventional
       home for a declaration is ``jobs/deploy/_group.py``, and the leading
       underscore otherwise means "private helper, never scan me". A class
       explicitly bound with ``group=`` is a public declaration, so it earns
       the exemption the same way a display-only module earns one below.
    2. To satisfy the "module must contain something worth importing" rule,
       since a declaration module deliberately defines no jobs — exactly the
       case ``DisplayClassPreFilter`` exists for.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return True if any top-level class derives from ``GroupOptions``."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for base in node.bases:
                # Matches both `GroupOptions` and a dotted `job.GroupOptions`.
                if isinstance(base, ast.Name) and base.id == "GroupOptions":
                    return True
                if isinstance(base, ast.Attribute) and base.attr == "GroupOptions":
                    return True
        return False

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__)


class FilePrefixPreFilter:
    """Only pass files whose stem starts with the specified prefix.

    Operates on the file stem only (filename without extension), not the
    directory path or `.py` extension.

    Args:
        prefix: The string that the file stem must start with.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix

    def should_import(self, source_file: Path) -> bool:
        """Return True if the file stem starts with the configured prefix."""
        return source_file.stem.startswith(self._prefix)

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, self._prefix)


class FilePostfixPreFilter:
    """Only pass files whose stem ends with the specified postfix.

    Operates on the file stem only (filename without extension), not the
    directory path or `.py` extension.

    Args:
        postfix: The string that the file stem must end with.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(self, postfix: str) -> None:
        self._postfix = postfix

    def should_import(self, source_file: Path) -> bool:
        """Return True if the file stem ends with the configured postfix."""
        return source_file.stem.endswith(self._postfix)

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, self._postfix)


class ImportModulePreFilter:
    """Require the file to import from a specified package (via AST).

    Parses the source file's AST and returns True if any ``import`` or
    ``from ... import`` statement references a module whose path starts
    with the configured package name. Detects imports at the module top
    level as well as those nested inside ``try``/``except`` and ``if``
    blocks at module level.

    Args:
        package: The package name to look for (e.g. ``"functualize"``).

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(self, package: str) -> None:
        self._package = package

    def should_import(self, source_file: Path) -> bool:
        """Return True if the file imports from the configured package."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        return self._has_matching_import(tree.body)

    def _has_matching_import(self, stmts: list[ast.stmt]) -> bool:
        """Recursively check statements for matching imports.

        Walks into try/except and if blocks at module level to find
        conditional imports (e.g. ``try: import pkg`` patterns).
        """
        for node in stmts:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if self._matches(alias.name):
                        return True
            elif isinstance(node, ast.ImportFrom):
                if node.module and self._matches(node.module):
                    return True
            elif isinstance(node, ast.Try):
                if self._has_matching_import(node.body):
                    return True
                for handler in node.handlers:
                    if self._has_matching_import(handler.body):
                        return True
                if self._has_matching_import(node.orelse):
                    return True
                if self._has_matching_import(node.finalbody):
                    return True
            elif isinstance(node, ast.If):
                if self._has_matching_import(node.body):
                    return True
                if self._has_matching_import(node.orelse):
                    return True
        return False

    def _matches(self, module_path: str) -> bool:
        """Check if a module path starts with the configured package name."""
        return module_path == self._package or module_path.startswith(
            self._package + "."
        )

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, self._package)


class MarkerModulePreFilter:
    """Require a named module-level variable to be present.

    Parses the source file's AST and returns True only if there is a
    top-level assignment to the specified marker variable name.

    Args:
        marker: The variable name to look for (default: ``"__functualize__"``).

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(self, marker: str = "__functualize__") -> None:
        self._marker = marker

    def should_import(self, source_file: Path) -> bool:
        """Return True if the file contains a top-level assignment to the marker."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == self._marker:
                        return True
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == self._marker
            ):
                return True
        return False

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, self._marker)


def _decorator_last_name(node: ast.expr) -> str | None:
    """The decorator's own name: ``job`` for ``@job``, ``@job(...)`` and ``@a.b.job``.

    The counterpart of :func:`extract_decorator_root_name`, which walks to the
    *leftmost* name (``a`` in ``@a.b.job``) because job-level decorator filters
    match on the import root. Recognising the opt-in needs the rightmost one.
    """
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


def extract_decorator_root_name(node: ast.expr) -> str | None:
    """Extract the root (leftmost) name from a decorator AST node.

    Handles:
    - Name: ``@job`` → "job"
    - Call: ``@job(...)`` → unwrap to func, then recurse
    - Attribute: ``@foo.bar`` → walk left to the Name node
    - Call wrapping Attribute: ``@foo.bar(...)`` → "foo"
    """
    # Unwrap Call nodes: @job(...) → get the function being called
    if isinstance(node, ast.Call):
        node = node.func

    # Walk Attribute chain to the leftmost Name: @foo.bar.baz → "foo"
    while isinstance(node, ast.Attribute):
        node = node.value

    if isinstance(node, ast.Name):
        return node.id

    return None


def _decorator_root_names(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> tuple[str, ...]:
    """Root names of the decorators on one definition, in source order."""
    return tuple(
        name
        for name in (extract_decorator_root_name(d) for d in node.decorator_list)
        if name is not None
    )


def _merge_root_names(
    own: tuple[str, ...], inherited: tuple[str, ...]
) -> tuple[str, ...]:
    """``own`` first, then ``inherited`` with anything already seen dropped."""
    merged = list(own)
    for name in inherited:
        if name not in merged:
            merged.append(name)
    return tuple(merged)


def extract_function_decorators(source_file: Path) -> dict[str, tuple[str, ...]]:
    """Map each top-level function name to its decorator root names (via AST).

    The per-function counterpart to :class:`DecoratorModulePreFilter`, which can
    only answer "does this *file* contain a decorated function". Job-level
    filters (``require_job_decorators``) need to know which *functions* carry
    the decorator, and decorators are not reliably introspectable after import
    (a transparent wrapper leaves no trace on the resulting object), so the
    names are read from the source AST at extraction time and carried on the
    descriptor.

    Top-level functions are keyed by their bare name. Methods are keyed
    ``"<Class>.<method>"``, and their value also carries the class's own
    decorators — the class-level ``@job`` is what makes its methods jobs at all
    (D8), so a ``require_job_decorators`` filter must see it.

    Returns an empty mapping when the file cannot be read or parsed; callers
    treat that as "no decorators known", so a job-level decorator filter
    rejects the module rather than silently admitting it.
    """
    try:
        source = source_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(source_file))
    except (OSError, SyntaxError, ValueError) as exc:
        record_discovery_failure(source_file, exc)
        return {}

    result: dict[str, tuple[str, ...]] = {}
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            result[node.name] = _decorator_root_names(node)
        elif isinstance(node, ast.ClassDef):
            # One level of nesting, deliberately: a job method lives directly
            # in its class body, and nothing below that is addressed by a key
            # this mapping can spell. A class's own decorators belong to every
            # method in it — ``@job`` on the class is what brings the method
            # into existence — so they join the method's own under the
            # class-qualified key, the method's first.
            class_names = _decorator_root_names(node)
            for child in node.body:
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                    result[f"{node.name}.{child.name}"] = _merge_root_names(
                        _decorator_root_names(child), class_names
                    )
    return result


class DecoratorModulePreFilter:
    """Require at least one function with a qualifying decorator (via AST).

    Parses the source file's AST and returns True if any top-level function
    or async function definition has a decorator whose root name matches one
    of the configured decorator names.

    Root name extraction:
    - ``@job`` → root name is "job"
    - ``@job(...)`` → root name is "job" (Call node, unwrap func)
    - ``@foo.bar`` → root name is "foo" (Attribute node, walk to leftmost Name)
    - ``@foo.bar(...)`` → root name is "foo" (Call wrapping Attribute)

    Args:
        decorator_names: Tuple of decorator root names to match against.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(self, decorator_names: tuple[str, ...]) -> None:
        self._names = set(decorator_names)

    def should_import(self, source_file: Path) -> bool:
        """Return True if any top-level function has a matching decorator."""
        try:
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(source_file))
        except (OSError, SyntaxError, ValueError) as exc:
            record_discovery_failure(source_file, exc)
            return False

        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                for decorator in node.decorator_list:
                    root = self._extract_root_name(decorator)
                    if root in self._names:
                        return True
        return False

    _extract_root_name = staticmethod(extract_decorator_root_name)

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, *sorted(self._names))


class GlobExcludePreFilter:
    """Exclude files matching any glob pattern (evaluated against relative path).

    Matches the file's path relative to **whichever scan root contains it**
    against each configured pattern, using :mod:`fnmatch` semantics (``*``,
    ``**``, ``?`` wildcards). This is what ``docs/cli/discovery.md`` documents:
    "relative to the scanned directory".

    A single root was used until ADR-011, which meant a file under any *other*
    scan root could not be relativized and was admitted unjudged — so one
    ``exclude_patterns`` entry governed ``jobs_directories[0]`` and silently not
    the rest. It also made the digest in the cache header incomplete, because
    that root is not a ``DiscoveryConfig`` field and so was never fingerprinted.
    Judging against the containing root fixes the filter and removes the
    fingerprint gap together.

    Args:
        patterns: One or more glob pattern strings. All must be non-empty.
        base_dir: The primary scan root. Kept first and positional so existing
            single-root construction is unchanged.
        scan_roots: The remaining scan roots, if any. The deepest root that is an
            ancestor of the candidate file wins, so a nested root governs its own
            files rather than its parent doing so.

    Raises:
        ValueError: If ``patterns`` is empty or contains any empty string.

    Satisfies the ``ModulePreFilter`` Protocol via structural typing.
    """

    def __init__(
        self,
        patterns: tuple[str, ...],
        base_dir: Path,
        scan_roots: Sequence[Path] = (),
    ) -> None:
        if not patterns:
            raise ValueError("All glob patterns must be non-empty strings")
        for i, p in enumerate(patterns):
            if not isinstance(p, str) or not p:
                raise ValueError(
                    f"All glob patterns must be non-empty strings "
                    f"(pattern at index {i} is invalid)"
                )
        self._patterns = patterns
        self._base_dir = base_dir
        # Deepest-first, de-duplicated: the first root that is an ancestor of a
        # candidate is the one it is judged against.
        #
        # **Resolved.** Containment is decided by `Path.relative_to`, which is
        # textual: a relative root can never contain an absolute candidate, and
        # vice versa. So a caller passing `directories=["jobs"]` — the natural
        # spelling, and what a library-mode host writes — produced roots that
        # matched nothing, `should_import` fell through to its permissive
        # default, and **every `exclude_patterns` entry was silently ignored**.
        # `func --exclude` was unaffected only because the CLI happens to
        # resolve its roots first. Resolving both sides here makes the filter
        # independent of how its caller spelled the path, rather than making
        # every caller responsible for spelling it one way.
        ordered: list[Path] = []
        for root in (Path(base_dir), *(Path(r) for r in scan_roots)):
            resolved = root.resolve()
            if resolved not in ordered:
                ordered.append(resolved)
        self._roots = tuple(sorted(ordered, key=lambda r: len(r.parts), reverse=True))

    def should_import(self, source_file: Path) -> bool:
        """Return False if the file matches any exclusion pattern."""
        candidate = source_file.resolve()
        for root in self._roots:
            try:
                rel_str = str(candidate.relative_to(root))
            except ValueError:
                continue
            return all(
                not fnmatch.fnmatch(rel_str, pattern) for pattern in self._patterns
            )

        # Under no scan root — nothing to relativize against, so allow through.
        return True

    def fingerprint(self) -> str:
        return _fingerprint(type(self).__name__, tuple(self._patterns))
