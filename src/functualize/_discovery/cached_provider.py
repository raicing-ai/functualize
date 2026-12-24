"""Cache-backed job discovery provider — the single discovery cache system.

Contains CachedDirectoryScanProvider, a cache-first JobProvider with O(1)
name lookup. It owns the single persisted discovery cache file
(`cache.json`, resolved via ResourceLocator — see `cache_format.py` for the
format and location rules).

Satisfies the JobProvider Protocol via structural typing. Cache entries are
validated with tiered checks before use:
- Tier 1: mtime-based check (single stat() call)
- Tier 2: sha256 content hash comparison (mtime changed, content identical)
- Tier 3: dependency hash verification (first-level in-project imports)

Global invalidation triggers (checked on load; the whole cache is discarded
and the file deleted when any fires):
- cache format version change
- functualize version change
- Python version change
- pyproject.toml [project.dependencies] hash change

Negative pre-filter decisions are persisted in the same file to avoid
repeated AST parses across restarts.

Supports incremental updates on list_jobs() and single-module re-import on
get_job(name) when cache entries are stale.

Silent recovery on corrupted/missing cache — starts empty and rebuilds on demand.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import importlib
import json
import logging
import os
import pkgutil
import platform
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from functualize._discovery.collisions import resolve_name_collisions
from functualize._primitives.cache_format import (
    CACHE_FILENAME,
    CACHE_VERSION,
    DisplayCacheEntry,
    PreFilterDecision,
    compute_deps_hash,
    get_functualize_version,
)
from functualize._types.descriptors import (
    CacheInfo,
    GroupOptionsSpec,
    JobDescriptor,
)
from functualize._types.discovery_report import (
    DiscoveryFailure,
    collecting_discovery_failures,
    record_discovery_failure,
    record_discovery_finding,
)
from functualize._types.errors import GroupOptionsConflictError

if TYPE_CHECKING:
    from functualize._primitives.job_filter import JobFilter
    from functualize._primitives.locator import ResourceLocator
    from functualize._primitives.pre_filter import ModulePreFilter

logger = logging.getLogger(__name__)


class CachedDirectoryScanProvider:
    """Cache-first JobProvider with O(1) name-based lookup.

    Uses the persisted discovery cache to avoid re-importing modules on every
    boot. Cache entries are validated via tiered checks before use. Invalid
    entries trigger re-import of the affected module only.

    Satisfies the JobProvider Protocol via structural typing:
    - list_jobs() -> Sequence[JobDescriptor]
    - get_job(name: str) -> JobDescriptor | None

    Args:
        directories: List of directory paths to scan for job modules.
        locator: ResourceLocator instance for cache storage path resolution.
        pre_filter: Optional ModulePreFilter to filter modules before import.
        job_filter: Optional JobFilter for the ``require_job_*`` settings.
            Applied on *read* rather than on write, so the cache stays a
            superset of what any one filter config admits and a changed
            job-level filter takes effect without a cache rebuild.
        project_root: Project root directory, used for the deps-hash global
            invalidation check and module import context. Defaults to the
            parent of the first configured directory.
    """

    def __init__(
        self,
        directories: list[str],
        locator: ResourceLocator,
        pre_filter: ModulePreFilter | None = None,
        job_filter: JobFilter | None = None,
        project_root: Path | None = None,
        discovery_hash: str | None = None,
    ) -> None:
        self._directories = directories
        self._locator = locator
        self._pre_filter = pre_filter
        self._job_filter = job_filter
        # Fingerprint of the discovery config the above filters were built from.
        # A cache written under one filter set and replayed under another is
        # wrong in both directions, so a mismatch discards the whole file.
        #
        # None means "this provider does not know the discovery config" — not
        # "there is no config" — so such a provider skips the check rather than
        # asserting the empty config. Without the skip, a bare provider built
        # over a directory with no config in hand would fail the comparison
        # against any cache written under an active filter and delete it.
        #
        # In practice the skip only ever decides the *matching-cache* case:
        # every `func builtin` command boots a full app first (`_cli/main.py`
        # builds a FunctualizeApp in the `cli_app` callback), so a genuinely
        # stale cache has already been invalidated and rebuilt by a
        # config-aware provider before a bare one gets to read it.
        self._discovery_hash = discovery_hash
        if project_root is not None:
            self._project_root = Path(project_root)
        elif directories:
            self._project_root = Path(directories[0]).parent
        else:
            self._project_root = Path.cwd()

        # In-memory cache: keyed by composite "source_file::python_name" —
        # one entry per function, so two functions normalizing onto one job
        # name both survive. See `_entry_key`.
        self._entries: dict[str, JobDescriptor] = {}
        # O(1) name-based index: job_name -> JobDescriptor. Derived from
        # `_entries` by `_reindex_by_name`, which is where the one-name-one-
        # function rule and its diagnostic live.
        self._by_name: dict[str, JobDescriptor] = {}

        # Pre-filter decision cache: source_file -> PreFilterDecision
        # Only negative decisions (eligible=False) are stored
        self._pre_filter_decisions: dict[str, PreFilterDecision] = {}
        self._discovery_failures: list[DiscoveryFailure] = []

        # Display-provider records: source_file -> DisplayCacheEntry.
        # Written by the scan's display-detection pass; read (via the raw
        # JSON, not this provider) by the TUI so it imports only flagged
        # modules at startup.
        self._display_entries: dict[str, DisplayCacheEntry] = {}

        # Group-options records: group_path -> GroupOptionsSpec. Keyed by the
        # declared path (not the source file) because every consumer asks
        # "what flags does this group accept?"; one declaration per path is
        # enforced at record time.
        self._group_options_entries: dict[str, GroupOptionsSpec] = {}

        # Extraction findings: source_file -> the findings that module's own
        # code stated when it was last imported. `AbstractJobClass` and
        # `MethodGroupConflict` are facts about the module, not about the read,
        # so they have to outlive the pass that discovered them: a warm boot
        # validates the entry instead of importing the file, and
        # `_replay_findings` is the only thing left that can still report them.
        # Persisted for the same reason the descriptors are.
        self._finding_entries: dict[str, tuple[DiscoveryFailure, ...]] = {}

        # Set when in-memory state diverges from disk (e.g. Tier 2 mtime refresh)
        self._dirty = False

        # Load persisted cache (silent recovery on failure)
        self._load_cache()

    # =========================================================================
    # JobProvider Protocol
    # =========================================================================

    def list_jobs(self) -> Sequence[JobDescriptor]:
        """Return all valid job descriptors via incremental cache validation.

        Performs:
        1. Discover module files on disk across configured directories.
        2. Import new files not yet in cache.
        3. Re-import modified files (tiered validation failed).
        4. Remove entries for deleted files.
        5. Persist updated cache to disk.
        """
        with collecting_discovery_failures() as failures:
            jobs = self._list_jobs()
        # What this pass reports has three sources, and only the first is
        # per-scan.
        #
        # A **read** failure — parse, import, group-options conflict — happened
        # to *this* pass, and a module that fails to import leaves no cache
        # entry, so it is retried and re-reported on every pass. Nothing here
        # outlives the scan, and none of it is reported for a module the pass
        # never read.
        #
        # A **job-name collision** is not about a read: it is derived from the
        # retained entries, which a warm boot has in full, so it is reported on
        # every pass from `_reindex_by_name`. Reporting it only on a cold boot
        # would make it vanish on the second invocation, which is the
        # intermittent shape this project treats as worse than silence.
        #
        # An **extraction finding** (`AbstractJobClass`, `MethodGroupConflict`)
        # is the same shape: the module's own code states it, so it is retained
        # with that module's entry and replayed by `_replay_findings` on the
        # passes that validate the entry instead of re-importing the file. A
        # module that produced one *and* yields descriptors is otherwise
        # silent from the second boot on.
        self._discovery_failures = list(failures)
        return jobs

    @property
    def discovery_failures(self) -> list[DiscoveryFailure]:
        """What the last pass could not read, plus what its modules still say.

        Read and import failures, group-options conflicts and name collisions
        are per-scan evidence. Extraction findings are replayed from the
        retained entries, so a warm pass over an unchanged tree reports the
        same list a cold one did. Empty before the first scan.
        """
        return list(self._discovery_failures)

    def _list_jobs(self) -> Sequence[JobDescriptor]:
        on_disk = self._discover_module_files()

        cached_files = self._known_source_files()
        changed = False

        # New files: import and add to cache
        for source_file in sorted(on_disk - cached_files):
            if self._should_import_with_cache(source_file):
                descriptors = self._safe_import(source_file)
                for desc in descriptors:
                    self._add_entry(desc)
                if descriptors:
                    changed = True

        # Deleted files: remove from cache
        for source_file in sorted(cached_files - on_disk):
            self._remove_entries_for_file(source_file)
            changed = True

        # Clean up pre-filter decisions for deleted files
        for source_file in sorted(set(self._pre_filter_decisions.keys()) - on_disk):
            del self._pre_filter_decisions[source_file]
            self._dirty = True

        # Drop retained findings for files that are no longer on disk, so the
        # section cannot outlive the module it describes.
        for source_file in sorted(set(self._finding_entries) - on_disk):
            del self._finding_entries[source_file]
            self._dirty = True

        # Existing files: tiered validation, re-import if stale
        for source_file in sorted(on_disk & cached_files):
            if not self._validate_entries_for_file(source_file):
                self._remove_entries_for_file(source_file)
                descriptors = self._safe_import(source_file)
                for desc in descriptors:
                    self._add_entry(desc)
                changed = True
            else:
                # The file's findings are still true of the file we just
                # validated, and re-importing it is exactly what the cache
                # exists to avoid.
                self._replay_findings(source_file)

        if changed or self._dirty:
            self._persist_cache()

        # Authoritative index build, inside the collection scope `list_jobs`
        # opens, so a name collision is reported on a warm boot too: the
        # evidence is the retained entries, which a warm boot has, rather than
        # an import it did not perform.
        self._reindex_by_name()

        return [d for d in self._by_name.values() if self._admits(d)]

    def get_job(self, name: str) -> JobDescriptor | None:
        """Retrieve a specific job by name with O(1) dict lookup.

        Flow:
        1. Dict lookup in _by_name.
        2. If found, validate via Tier 1 (mtime) + Tier 2 (sha256).
        3. If valid, return cached descriptor.
        4. If invalid, re-import single module and update.
        5. If not in cache, attempt targeted discovery.
        """
        # O(1) lookup. Descriptors are keyed by the canonical name, so a
        # caller holding the Python spelling (`test_suite` for the registered
        # `test-suite`) is answered by the same policy every other lookup in
        # the system uses, rather than getting a bare None.
        descriptor = self._resolve_entry(name)
        if descriptor is not None:
            name = descriptor.name

        if descriptor is not None:
            if self._is_entry_valid(descriptor):
                # Tier 2 may have refreshed the entry in place
                return self._admitted(self._by_name.get(name))
            # Stale — re-import the module
            source_file = descriptor.source_file
            self._remove_entries_for_file(source_file)
            new_descriptors = self._safe_import(source_file)
            for desc in new_descriptors:
                self._add_entry(desc)
            self._persist_cache()
            return self._admitted(self._by_name.get(name))

        # Not in cache — targeted discovery
        return self._admitted(self._targeted_discovery(name))

    def get_group_options_spec(self, group_path: str) -> GroupOptionsSpec | None:
        """Return a live group declaration, including group-only modules."""
        self.list_jobs()
        return self._group_options_entries.get(group_path)

    def list_group_options_specs(self) -> list[GroupOptionsSpec]:
        """Return every live group declaration, including group-only modules."""
        self.list_jobs()
        return list(self._group_options_entries.values())

    def _admits(self, descriptor: JobDescriptor) -> bool:
        """Return True if the job-level filter admits this descriptor."""
        return self._job_filter is None or self._job_filter.should_register(descriptor)

    def _admitted(self, descriptor: JobDescriptor | None) -> JobDescriptor | None:
        """Pass the descriptor through the job-level filter (None if rejected).

        A filtered-out job must be unreachable by name too, not merely hidden
        from listings — otherwise ``func <name>`` would run a job that
        ``func`` does not list.
        """
        if descriptor is None:
            return None
        return descriptor if self._admits(descriptor) else None

    # =========================================================================
    # Cache persistence
    # =========================================================================

    def _load_cache(self) -> None:
        """Load cache from disk. Silent recovery on any failure.

        Applies the format-version check and global invalidation checks;
        when any fires, the cache starts empty and the stale file is deleted.
        """
        try:
            cache_path = self._locator.resolve_one(CACHE_FILENAME)
            if cache_path is None:
                return

            raw = Path(cache_path).read_text(encoding="utf-8")
            data = json.loads(raw)

            if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
                logger.warning("Discovery cache has invalid structure, starting empty")
                self._delete_cache_file(cache_path)
                return

            if data.get("version") != CACHE_VERSION:
                logger.warning(
                    "Cache version mismatch (expected %d, got %r), discarding",
                    CACHE_VERSION,
                    data.get("version"),
                )
                self._delete_cache_file(cache_path)
                return

            if self._is_globally_invalidated(data):
                self._delete_cache_file(cache_path)
                return

            for key, entry_data in data["entries"].items():
                try:
                    descriptor = JobDescriptor.from_dict(entry_data)
                    self._entries[key] = descriptor
                    self._claim_name(descriptor)
                except (ValueError, TypeError, KeyError) as e:
                    logger.warning("Failed to deserialize cache entry '%s': %s", key, e)

            decisions_data = data.get("pre_filter_decisions", {})
            if isinstance(decisions_data, dict):
                for key, decision_data in decisions_data.items():
                    try:
                        decision = PreFilterDecision.from_dict(decision_data)
                        self._pre_filter_decisions[key] = decision
                    except (ValueError, TypeError, KeyError) as e:
                        logger.warning(
                            "Failed to deserialize pre-filter decision '%s': %s",
                            key,
                            e,
                        )

            displays_data = data.get("displays", {})
            if isinstance(displays_data, dict):
                for key, display_data in displays_data.items():
                    try:
                        self._display_entries[key] = DisplayCacheEntry.from_dict(
                            display_data
                        )
                    except (ValueError, TypeError, KeyError) as e:
                        logger.warning(
                            "Failed to deserialize display entry '%s': %s", key, e
                        )

            group_options_data = data.get("group_options", {})
            if isinstance(group_options_data, dict):
                for key, spec_data in group_options_data.items():
                    try:
                        self._group_options_entries[key] = GroupOptionsSpec.from_dict(
                            spec_data
                        )
                    except (ValueError, TypeError, KeyError) as e:
                        logger.warning(
                            "Failed to deserialize group options entry '%s': %s", key, e
                        )

            findings_data = data.get("findings", {})
            if isinstance(findings_data, dict):
                for key, failures_data in findings_data.items():
                    try:
                        self._finding_entries[key] = tuple(
                            DiscoveryFailure(**failure_data)
                            for failure_data in failures_data
                        )
                    except (ValueError, TypeError, KeyError) as e:
                        # A malformed record cannot be replayed, and a module
                        # with no findings retained is re-expanded the moment
                        # its entry goes stale rather than never.
                        logger.warning(
                            "Failed to deserialize findings for '%s': %s", key, e
                        )
        except (OSError, json.JSONDecodeError, Exception) as e:
            logger.warning("Failed to load discovery cache (starting empty): %s", e)
            self._entries = {}
            self._by_name = {}
            self._pre_filter_decisions = {}
            self._display_entries = {}
            self._group_options_entries = {}
            self._finding_entries = {}

    def _persist_cache(self) -> None:
        """Write the current cache state to disk. Silent on failure."""
        try:
            cache_path = self._locator.writable(CACHE_FILENAME)
            known_files = self._known_source_files()
            data: dict[str, Any] = {
                "version": CACHE_VERSION,
                "functualize_version": get_functualize_version(),
                "python_version": platform.python_version(),
                "deps_hash": compute_deps_hash(self._project_root),
                "discovery_hash": self._discovery_hash,
                "generated_at": datetime.now(UTC).isoformat(),
                "entries": {
                    key: descriptor.to_dict()
                    for key, descriptor in self._entries.items()
                },
                "pre_filter_decisions": {
                    key: decision.to_dict()
                    for key, decision in self._pre_filter_decisions.items()
                },
                "displays": {
                    key: entry.to_dict() for key, entry in self._display_entries.items()
                },
                # Keyed by group path, not source file: the consumers ask
                # "what flags does `deploy` accept?", and one declaration per
                # path is enforced at record time.
                "group_options": {
                    key: spec.to_dict()
                    for key, spec in self._group_options_entries.items()
                },
                # Keyed by source file, and only for the files the cache can
                # *skip*: this section exists so a pass that validates an entry
                # instead of importing the file can still report what that
                # file says about itself. A module whose only outcome was a
                # finding has no entry, is imported on every pass, and states
                # its own finding then — a copy here would be replayed by
                # nothing.
                "findings": {
                    source_file: [
                        {
                            "module": failure.module,
                            "path": failure.path,
                            "error_type": failure.error_type,
                            "message": failure.message,
                        }
                        for failure in failures
                    ]
                    for source_file, failures in self._finding_entries.items()
                    if source_file in known_files
                },
            }
            cache_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self._dirty = False
        except Exception as e:
            logger.warning("Failed to persist discovery cache: %s", e)

    def _is_globally_invalidated(self, data: dict[str, Any]) -> bool:
        """Check if global invalidation triggers require cache discard."""
        cached_version = data.get("functualize_version")
        current_version = get_functualize_version()
        if cached_version != current_version:
            logger.warning(
                "Cache invalidated: functualize version changed "
                "(cached=%r, current=%r)",
                cached_version,
                current_version,
            )
            return True

        cached_python = data.get("python_version")
        current_python = platform.python_version()
        if cached_python != current_python:
            logger.warning(
                "Cache invalidated: Python version changed (cached=%r, current=%r)",
                cached_python,
                current_python,
            )
            return True

        cached_deps_hash = data.get("deps_hash")
        current_deps_hash = compute_deps_hash(self._project_root)
        if cached_deps_hash != current_deps_hash:
            logger.warning(
                "Cache invalidated: dependencies hash changed (cached=%r, current=%r)",
                cached_deps_hash,
                current_deps_hash,
            )
            return True

        # A provider that does not know its discovery config cannot judge the
        # cached fingerprint; skip rather than assert the empty config.
        if self._discovery_hash is not None:
            cached_discovery_hash = data.get("discovery_hash")
            if cached_discovery_hash != self._discovery_hash:
                logger.warning(
                    "Cache invalidated: discovery config changed "
                    "(cached=%r, current=%r)",
                    cached_discovery_hash,
                    self._discovery_hash,
                )
                return True

        return False

    @staticmethod
    def _delete_cache_file(cache_path: str) -> None:
        """Delete a stale cache file from disk. Logs warning on failure."""
        try:
            Path(cache_path).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Failed to delete cache file %s: %s", cache_path, e)

    # =========================================================================
    # Statistics
    # =========================================================================

    def stats(self) -> CacheInfo:
        """Return cache statistics (entry count, stale count, file size, path).

        Staleness is a Tier 1 (mtime) check only — cheap and side-effect free.
        """
        stale_count = 0
        for entry in self._entries.values():
            try:
                current_mtime = os.path.getmtime(entry.source_file)
                if current_mtime != entry.source_mtime:
                    stale_count += 1
            except (FileNotFoundError, OSError):
                stale_count += 1

        file_size = 0
        cache_path: Path | None = None
        resolved = self._locator.resolve_one(CACHE_FILENAME)
        if resolved is not None:
            try:
                p = Path(resolved)
                file_size = p.stat().st_size
                cache_path = p
            except (FileNotFoundError, OSError):
                cache_path = None

        return CacheInfo(
            entry_count=len(self._entries),
            stale_count=stale_count,
            file_size_bytes=file_size,
            cache_path=cache_path,
        )

    # =========================================================================
    # Entry management
    # =========================================================================

    @staticmethod
    def _entry_key(descriptor: JobDescriptor) -> str:
        """The retention key: one entry per *function*, not per job name.

        Keyed by the Python name rather than the job name because two
        functions in one file can normalize onto one job name (``build_wheel``
        and ``buildWheel`` both become ``build-wheel``). Keyed by job name,
        the second overwrote the first here and the collision became
        unobservable — including on a warm boot, where the loser had never
        been persisted and so could not be re-derived.

        Retaining both is what lets :meth:`_reindex_by_name` report the
        collision on every boot from cached evidence, with no separate record
        to keep in sync. ``python_name`` is empty on descriptors built by hand
        (a static provider, a dynamic registration), so the job name is the
        fallback and behaviour for those is unchanged.
        """
        identity = descriptor.python_name or descriptor.name
        # Two classes may each define ``start`` in one file; the class name is
        # what keeps their cache entries apart and a collision detectable.
        if descriptor.owner_class:
            identity = f"{descriptor.owner_class}.{identity}"
        return f"{descriptor.source_file}::{identity}"

    def _add_entry(self, descriptor: JobDescriptor) -> None:
        """Add a descriptor to both the entries dict and the name index."""
        self._entries[self._entry_key(descriptor)] = descriptor
        self._claim_name(descriptor)

    def _claim_name(self, descriptor: JobDescriptor) -> None:
        """Point the name index at ``descriptor`` if it outranks the incumbent.

        The index write on its own, with no reporting: this runs during a
        cache load and during the lazy single-job path, neither of which is
        inside a discovery-failure collection scope, so a report from here
        would be silently dropped. :meth:`_reindex_by_name` is what reports.

        Rank is the entry key, so an incremental write picks the same winner
        the authoritative rebuild would. Without the comparison the two
        disagreed whenever a collision was resolved incrementally, which is
        reachable through ``get_job``'s single-module import path.
        """
        incumbent = self._by_name.get(descriptor.name)
        if incumbent is not None and self._entry_key(incumbent) > self._entry_key(
            descriptor
        ):
            return
        self._by_name[descriptor.name] = descriptor

    def _reindex_by_name(self) -> None:
        """Rebuild the name index from retained entries, reporting collisions.

        Delegates the rule to `_discovery/collisions.py`, which the uncached
        provider and the resolution pipeline also use — four registration
        paths gave four different answers to "two functions want one job name"
        because each carried its own.
        """
        self._by_name = {
            d.name: d for d in resolve_name_collisions(self._entries.values())
        }

    def _remove_entries_for_file(self, source_file: str) -> None:
        """Remove all entries (jobs, displays, group options) for a source file.

        Its retained extraction findings go with them: they describe the code
        that produced those entries, and the re-import that follows replaces
        them with whatever that code says now.
        """
        keys_to_remove = [
            key
            for key, entry in self._entries.items()
            if entry.source_file == source_file
        ]
        for key in keys_to_remove:
            entry = self._entries.pop(key)
            # Remove from name index if it still points to this entry
            if self._by_name.get(entry.name) is entry:
                del self._by_name[entry.name]
        if source_file in self._display_entries:
            del self._display_entries[source_file]
            self._dirty = True
        if source_file in self._finding_entries:
            del self._finding_entries[source_file]
            self._dirty = True
        # Group options are keyed by group path, so the file's entries are
        # found by scanning values rather than a single key lookup.
        stale_groups = [
            group
            for group, spec in self._group_options_entries.items()
            if spec.source_file == source_file
        ]
        for group in stale_groups:
            del self._group_options_entries[group]
            self._dirty = True

    def _known_source_files(self) -> set[str]:
        """Return the set of source file paths currently in the cache.

        Includes display-only and group-options-only files so an unchanged
        module that defines no jobs is validated, not re-imported, on each
        cycle. The conventional home for a group-options declaration
        (``jobs/deploy/_group.py``) is exactly such a job-free module.
        """
        files = {entry.source_file for entry in self._entries.values()}
        files.update(self._display_entries.keys())
        files.update(
            spec.source_file
            for spec in self._group_options_entries.values()
            if spec.source_file
        )
        return files

    # =========================================================================
    # Tiered validation
    # =========================================================================

    def _is_entry_valid(self, entry: JobDescriptor) -> bool:
        """Validate a cache entry using Tier 1 (mtime) + Tier 2 (sha256).

        Tier 1: If current file mtime matches entry.source_mtime → VALID.
        Tier 2: If mtime differs but sha256 of content matches content_hash →
                update source_mtime in memory (replace entry, mark dirty), VALID.
        Both fail (or file missing) → INVALID.
        """
        try:
            current_mtime = os.path.getmtime(entry.source_file)
        except (FileNotFoundError, OSError):
            return False

        # Tier 1: mtime check
        if current_mtime == entry.source_mtime:
            return True

        # Tier 2: sha256 content hash check
        try:
            content = Path(entry.source_file).read_bytes()
        except (FileNotFoundError, OSError):
            return False

        current_hash = hashlib.sha256(content).hexdigest()
        if current_hash == entry.content_hash:
            # Content unchanged despite mtime change — refresh mtime in memory
            updated = dataclasses.replace(entry, source_mtime=current_mtime)
            self._entries[self._entry_key(entry)] = updated
            if self._by_name.get(entry.name) is entry:
                self._by_name[entry.name] = updated
            self._dirty = True
            return True

        return False

    def _is_entry_valid_deep(self, entry: JobDescriptor) -> bool:
        """Validate a cache entry using Tier 1 + Tier 2 + Tier 3 (dependencies).

        Tier 3: For each path in entry.dependencies, compute sha256 of the
        file and compare to the cached hash. If any dependency file is missing
        or its hash differs, returns False. If dependencies is empty, Tier 3
        passes vacuously.
        """
        if not self._is_entry_valid(entry):
            return False

        for dep_path, cached_hash in entry.dependencies.items():
            try:
                dep_content = Path(dep_path).read_bytes()
            except (FileNotFoundError, OSError):
                return False

            current_dep_hash = hashlib.sha256(dep_content).hexdigest()
            if current_dep_hash != cached_hash:
                return False

        return True

    def _validate_entries_for_file(self, source_file: str) -> bool:
        """Check if the entries for a source file are still valid (deep check).

        All entries for a file share source_mtime/content_hash, so validating
        one representative entry suffices. A file cached only for its
        displays (no job entries) is validated via its display entry, and one
        cached only for a group-options declaration via that spec.
        """
        for entry in list(self._entries.values()):
            if entry.source_file == source_file:
                return self._is_entry_valid_deep(entry)

        display_entry = self._display_entries.get(source_file)
        if display_entry is not None:
            return self._is_display_entry_valid(display_entry)

        for spec in list(self._group_options_entries.values()):
            if spec.source_file == source_file:
                return self._is_group_options_spec_valid(spec)

        # No entries for this file (shouldn't happen in normal flow)
        return False

    def _is_group_options_spec_valid(self, spec: GroupOptionsSpec) -> bool:
        """Tier 1 (mtime) + Tier 2 (sha256) validation for a group-options spec.

        Mirrors ``_is_display_entry_valid``: on a Tier 2 pass the mtime is
        refreshed in memory and the cache marked dirty.
        """
        try:
            current_mtime = os.path.getmtime(spec.source_file)
        except (FileNotFoundError, OSError):
            return False

        if current_mtime == spec.source_mtime:
            return True

        try:
            content = Path(spec.source_file).read_bytes()
        except (FileNotFoundError, OSError):
            return False

        if hashlib.sha256(content).hexdigest() == spec.content_hash:
            self._group_options_entries[spec.group] = dataclasses.replace(
                spec, source_mtime=current_mtime
            )
            self._dirty = True
            return True

        return False

    def _is_display_entry_valid(self, entry: DisplayCacheEntry) -> bool:
        """Tier 1 (mtime) + Tier 2 (sha256) validation for a display entry.

        Mirrors ``_is_entry_valid``: on a Tier 2 pass the mtime is refreshed
        in memory and the cache marked dirty.
        """
        try:
            current_mtime = os.path.getmtime(entry.source_file)
        except (FileNotFoundError, OSError):
            return False

        if current_mtime == entry.source_mtime:
            return True

        try:
            content = Path(entry.source_file).read_bytes()
        except (FileNotFoundError, OSError):
            return False

        if hashlib.sha256(content).hexdigest() == entry.content_hash:
            self._display_entries[entry.source_file] = dataclasses.replace(
                entry, source_mtime=current_mtime
            )
            self._dirty = True
            return True

        return False

    # =========================================================================
    # Module discovery and import
    # =========================================================================

    def _discover_module_files(self) -> set[str]:
        """Scan configured directories for Python module files (no imports).

        Returns absolute file paths for all discovered non-package modules.

        Invalidates the import system's finder caches first. ``pkgutil`` reads
        directory contents through ``FileFinder``, which memoizes a listing and
        re-reads it only when the directory's mtime changes — so a job module
        added since a previous listing, in the same mtime tick, is **invisible
        to discovery**. Reproduced: a file written after one boot, then a
        second boot in the same process, and the new module was absent from
        this set entirely while importing it directly worked and no discovery
        failure was recorded.

        That is precisely the case ``FunctualizeApp.refresh()`` exists to
        serve — a long-lived TUI or MCP server observing a file the user just
        added — so the invalidation belongs here rather than at any one caller.
        """
        importlib.invalidate_caches()
        on_disk: set[str] = set()

        for dir_path in self._directories:
            path = Path(dir_path)
            if not path.is_dir():
                continue
            try:
                for _importer, module_name, is_pkg in pkgutil.iter_modules([dir_path]):
                    if is_pkg:
                        continue
                    candidate = path / f"{module_name}.py"
                    if candidate.is_file():
                        on_disk.add(str(candidate.resolve()))
            except Exception as e:
                logger.warning("Failed to enumerate modules in '%s': %s", dir_path, e)
                # A directory that could not be listed may hold jobs, so what
                # it declares is unknown: recorded like a file that did not load.
                record_discovery_failure(dir_path, e)

        return on_disk

    def _should_import(self, source_file: str) -> bool:
        """Apply pre-filter to decide if a module should be imported.

        Returns True if no pre-filter is configured or if the filter passes.
        This method does NOT use the pre-filter decision cache — it always
        runs the actual pre-filter. Used during get_job(name) targeted discovery
        (Requirement 19.7: bypass pre-filter cache for get_job calls).
        """
        if self._pre_filter is None:
            return True
        try:
            return self._pre_filter.should_import(Path(source_file))
        except Exception as e:
            logger.warning("Pre-filter raised exception for '%s': %s", source_file, e)
            record_discovery_failure(source_file, e)
            return False

    def _should_import_with_cache(self, source_file: str) -> bool:
        """Apply pre-filter with decision caching for list_jobs() flow.

        Checks the pre-filter decision cache before running the actual pre-filter.
        Persists negative decisions to avoid repeated AST parses across restarts.

        **A negative the filter could not decide is not persisted.** The
        AST-based filters answer ``False`` both when the file genuinely holds
        nothing to import and when they could not *read* it — a ``SyntaxError``
        lands in the same return. Caching the second kind made a parse failure a
        first-run-only event: the module was skipped by the decision cache on
        every later boot, so the parse that produces the report never happened
        and `builtin info` showed a short job list with no explanation (#27),
        while a ``ModuleNotFoundError`` from the *import* stage — nothing caches
        that — repeated every run.

        Returns True if the module should be imported.
        """
        if self._pre_filter is None:
            return True

        # Check cached decision
        decision = self._pre_filter_decisions.get(source_file)
        if decision is not None:
            # Validate via mtime
            try:
                current_mtime = os.path.getmtime(source_file)
            except (FileNotFoundError, OSError):
                # File gone — remove stale decision
                del self._pre_filter_decisions[source_file]
                self._dirty = True
                return False

            if current_mtime == decision.source_mtime:
                # Mtime matches: use cached negative decision
                return decision.eligible  # Always False for persisted decisions
            else:
                # Mtime differs: re-run the pre-filter
                del self._pre_filter_decisions[source_file]
                self._dirty = True

        # Run the actual pre-filter. The scope is nested inside the scan's own,
        # so anything recorded here is invisible to the report until it is
        # re-recorded below — which is what makes "did this call reach a
        # decision?" answerable at all.
        try:
            with collecting_discovery_failures() as undecided:
                result = self._pre_filter.should_import(Path(source_file))
        except Exception as e:
            # Skipped, so not read: recorded, or a filter that cannot decide
            # would hide the file from everything that asks what did not load.
            # Nothing is cached, for the reason given for `undecided` below.
            logger.warning("Pre-filter raised exception for '%s': %s", source_file, e)
            record_discovery_failure(source_file, e)
            return False

        if undecided:
            # Cannot read the file ≠ the file has nothing in it. Forward the
            # record to the scan's collector and cache nothing: a decision this
            # run could not make is not a decision the next run may reuse, and
            # the failure is the one thing the user came to see.
            for failure in undecided:
                record_discovery_finding(failure)
            return result

        # Persist negative decisions only (Requirement 19.2)
        if not result:
            try:
                mtime = os.path.getmtime(source_file)
            except (FileNotFoundError, OSError):
                return False
            self._pre_filter_decisions[source_file] = PreFilterDecision(
                source_file=source_file,
                eligible=False,
                source_mtime=mtime,
            )
            self._dirty = True

        return result

    def _safe_import(self, source_file: str) -> list[JobDescriptor]:
        """Import a module and extract job descriptors. Silent on failure.

        Also records the module's display-provider classes into the display
        section as a side effect of the same import pass, and retains the
        findings the module's own code stated so a pass that skips the import
        can still report them (see :meth:`_replay_findings`).

        A group path this module claims a second time is recorded as a
        discovery failure and the file's entries are dropped — see the
        ``except`` below. Nothing here raises for it.
        """
        retained: list[DiscoveryFailure] = []
        try:
            from functualize._discovery.sync import extract_module

            # A private scope around the extraction: what the module's own
            # code says about itself (`AbstractJobClass`, `MethodGroupConflict`)
            # is the part that has to be retained, and the outer scope would
            # otherwise keep it only for this pass. Recorded outward below, in
            # the same order it was recorded in here.
            # What the module prints on import goes to stderr: this is a scan,
            # and stdout belongs to the command, which may be writing JSON.
            with (
                collecting_discovery_failures() as retained,
                contextlib.redirect_stdout(sys.stderr),
            ):
                extraction = extract_module(source_file, self._project_root)
        # SystemExit too: a module calling `sys.exit()` on import otherwise
        # ended the whole command, with its exit code and nothing reported.
        except (Exception, SystemExit) as e:
            # One formatted line, not a logger dump. This used to print
            # `WARNING:functualize._discovery.cached_provider:Failed to import
            # and extract from '<abs path>': ...` above every command a user
            # ran, putting an internal module path in front of them forever.
            # Whatever the extraction managed to state before it failed is
            # forwarded first, so the list reads in the order it was recorded.
            for failure in retained:
                record_discovery_finding(failure)
            logger.warning("⚠ %s not loaded — %s", Path(source_file).name, e)
            record_discovery_failure(source_file, e)
            return []

        for failure in retained:
            record_discovery_finding(failure)

        self._retain_findings(source_file, retained)
        self._record_display_entry(source_file, extraction)
        try:
            self._record_group_options_entries(source_file, extraction)
        except GroupOptionsConflictError as exc:
            # Two modules bind one group path. Reported, not raised, so a scan
            # stays a reader and the conflict joins the list that answers "why
            # is my job missing?" (ADR-018's vocabulary). `_app/boot.py` is
            # where the ambiguity becomes a rendered error and an exit code —
            # the provider has no delivery surface and must not pretend to one.
            #
            # `debug`, not `warning`. This was a warning "for the scans that
            # never boot", naming `func builtin cache rebuild` as the case — and
            # that command *does* boot, and dies at boot's rendered error before
            # its own scan is reached. So on every `func` path the line was a
            # duplicate, and the user read the same sentence twice, once with a
            # `⚠` and once with an `Error:` (adj M4). The record a non-booting
            # caller needs is `discovery_failures`, which is written either way
            # two lines below; a log line is the redundant half, not the
            # load-bearing one.
            logger.debug("group options conflict: %s", exc)
            record_discovery_failure(source_file, exc)
            self._forget_source_file(source_file, contested=exc.group)
            return []
        return extraction.jobs

    def _forget_source_file(self, source_file: str, *, contested: str) -> None:
        """Drop both claimants and the contested path from the cache.

        Called when a module binds a group path another module already owns.
        The whole of both files goes — their jobs, their display entries, their
        declarations — along with the path they both bound.

        **Nothing may be retained for either claimant**, and that is the point
        rather than tidiness: a retained job or display entry puts the file in
        :meth:`_known_source_files`, the next boot validates it by mtime,
        matches, and never re-imports it — so the conflict is reported once and
        then invisible, as a group whose flags are simply absent. *Reported
        once, then silently different* is the failure shape this cache has
        produced before (`pitfalls.md` §5 and its neighbours).

        Both, not just the loser: which file the scan reaches first is
        set-iteration order, so dropping one would leave a different half of the
        project missing per process hash seed. The contradiction has two halves
        and the message names both; the cache holds neither until they are one.
        """
        self._remove_entries_for_file(source_file)
        incumbent = self._group_options_entries.pop(contested, None)
        if incumbent is not None:
            self._dirty = True
            self._remove_entries_for_file(incumbent.source_file)

    def _record_group_options_entries(self, source_file: str, extraction: Any) -> None:
        """Sync the group-options section with what an import pass just found.

        Raises:
            GroupOptionsConflictError: Another module already declares one of
                these group paths.
        """
        # Drop this file's previous bindings first, so a declaration that was
        # renamed or removed does not linger, and so re-scanning the *same*
        # file never looks like a conflict with itself.
        for group in [
            group
            for group, spec in self._group_options_entries.items()
            if spec.source_file == source_file
        ]:
            del self._group_options_entries[group]
            self._dirty = True

        for spec in extraction.group_options:
            existing = self._group_options_entries.get(spec.group)
            if existing is not None and existing.source_file != source_file:
                raise GroupOptionsConflictError(
                    spec.group, existing.source_file, source_file
                )
            if existing != spec:
                self._group_options_entries[spec.group] = spec
                self._dirty = True

    def _retain_findings(
        self, source_file: str, failures: Sequence[DiscoveryFailure]
    ) -> None:
        """Keep a module's extraction findings beside the entry that skips it.

        Only findings a module's own code states are retained, and none of them
        carries a collision detail: a name collision is re-derived from the
        retained entries on every pass (:meth:`_reindex_by_name`), so storing
        one here would be a second copy of a fact the cache already holds and a
        shape this section cannot round-trip.

        Retention is unconditional, but only files in
        :meth:`_known_source_files` are written to disk: a module whose only
        outcome was a finding has no entry, is re-imported on every pass, and
        therefore re-states its finding itself.
        """
        retainable = tuple(f for f in failures if f.collision is None)
        if retainable == self._finding_entries.get(source_file, ()):
            return
        if retainable:
            self._finding_entries[source_file] = retainable
        else:
            self._finding_entries.pop(source_file, None)
        self._dirty = True

    def _replay_findings(self, source_file: str) -> None:
        """Re-record the findings a validated module produced when it was read.

        The counterpart of the skip in ``_list_jobs``: the file was not
        re-imported because its entry still matches, so the findings that
        module's code states are replayed from the retained copy instead of
        being lost for the rest of the cache's life. Same trade
        :meth:`_reindex_by_name` makes for a collision, and for the same reason
        — one cold boot that reports a broken module and a second that reports
        nothing is the failure shape this cache has produced before.

        Recording is a no-op outside a collection scope, so a caller that is not
        scanning loses nothing by calling this.
        """
        for failure in self._finding_entries.get(source_file, ()):
            record_discovery_finding(failure)

    def _record_display_entry(self, source_file: str, extraction: Any) -> None:
        """Sync the display section with what an import pass just found."""
        if extraction.display_classes:
            entry = DisplayCacheEntry(
                source_file=source_file,
                class_names=tuple(extraction.display_classes),
                source_mtime=extraction.source_mtime,
                content_hash=extraction.content_hash,
            )
            if self._display_entries.get(source_file) != entry:
                self._display_entries[source_file] = entry
                self._dirty = True
        elif source_file in self._display_entries:
            del self._display_entries[source_file]
            self._dirty = True

    def _targeted_discovery(self, name: str) -> JobDescriptor | None:
        """Attempt to find a job by name via targeted module discovery.

        Scans directories for a file whose stem matches the job name,
        imports it, adds discovered jobs to cache, and returns the match.

        NOTE: Pre-filter decision cache is BYPASSED during get_job(name) calls
        (Requirement 19.7). The raw _should_import method is used instead of
        _should_import_with_cache.

        Job names are canonical (`test-suite`) but *file* names are Python
        module names (`test_suite.py`), so the stem probe tries both spellings.
        Probing only the canonical form would make targeted discovery unable to
        find any job whose name contains a hyphen — which, after normalization,
        is every multi-word job.
        """
        stems = {name, name.replace("-", "_")}
        for dir_path in self._directories:
            path = Path(dir_path)
            if not path.is_dir():
                continue

            # Look for a module file whose stem matches the job name
            candidate = next(
                (
                    path / f"{stem}.py"
                    for stem in stems
                    if (path / f"{stem}.py").is_file()
                ),
                path / f"{name}.py",
            )
            if candidate.is_file():
                source_file = str(candidate.resolve())
                if not self._should_import(source_file):
                    return None
                descriptors = self._safe_import(source_file)
                for desc in descriptors:
                    self._add_entry(desc)
                if descriptors:
                    self._persist_cache()
                return self._resolve_entry(name)

        # Also scan all module files for multi-function modules
        # where the function name differs from the file stem
        on_disk = self._discover_module_files()
        cached_files = self._known_source_files()
        new_files = on_disk - cached_files

        for source_file in new_files:
            # Bypass pre-filter cache during get_job() (Requirement 19.7)
            if not self._should_import(source_file):
                continue
            descriptors = self._safe_import(source_file)
            for desc in descriptors:
                self._add_entry(desc)
            # Check if we found the target
            found = self._resolve_entry(name)
            if found is not None:
                self._persist_cache()
                return found

        # Not found anywhere
        return None

    def _resolve_entry(self, name: str) -> JobDescriptor | None:
        """Look up a descriptor by name, then by its canonical form."""
        descriptor = self._by_name.get(name)
        if descriptor is not None:
            return descriptor

        from functualize._types.naming import normalize_name

        canonical = normalize_name(name) or name
        return self._by_name.get(canonical) if canonical != name else None
