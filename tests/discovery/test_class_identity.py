"""A class method's cache identity includes its declaring class."""

from __future__ import annotations

from functools import wraps
from pathlib import Path
from types import ModuleType

import pytest

from functualize._discovery.cached_provider import CachedDirectoryScanProvider
from functualize._discovery.collisions import (
    _PROVENANCE_MARKERS,
    claim_order,
    resolve_name_collisions,
    strict_collision,
)
from functualize._discovery.providers import DirectoryScanProvider
from functualize._primitives.job_identity import (
    PROVENANCE_MARKERS,
    callable_site,
    descriptor_site,
    identity_for,
    real_source_path,
)
from functualize._primitives.locator import ResourceLocator
from functualize._types.descriptors import JobDescriptor
from functualize._types.discovery_report import (
    CLASS_JOB_NAME_COLLISION,
    collecting_discovery_failures,
)
from functualize._types.errors import AmbiguousJobError


def _provider(tmp_path: Path) -> CachedDirectoryScanProvider:
    cache_dir = tmp_path / "cache"
    locator = (
        ResourceLocator()
        .search_explicit(str(cache_dir))
        .write_to_explicit(str(cache_dir))
    )
    return CachedDirectoryScanProvider(
        directories=[], locator=locator, project_root=tmp_path
    )


def test_distinct_classes_keep_both_method_claims(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    source_file = str(tmp_path / "databases.py")
    descriptors = [
        JobDescriptor(
            name="postgres.start",
            group="postgres",
            source_file=source_file,
            python_name="start",
            owner_class=owner,
        )
        for owner in ("OtherPostgres", "LocalPostgres")
    ]

    for descriptor in descriptors:
        provider._add_entry(descriptor)

    assert set(provider._entries) == {
        f"{source_file}::OtherPostgres.start",
        f"{source_file}::LocalPostgres.start",
    }
    assert len(provider._entries) == 2
    assert [
        descriptor.owner_class for descriptor in sorted(descriptors, key=claim_order)
    ] == [
        "LocalPostgres",
        "OtherPostgres",
    ]
    for descriptor in descriptors:
        assert provider._entry_key(descriptor) == (
            f"{claim_order(descriptor)[0]}::{claim_order(descriptor)[1]}"
        )

    # Both claims reach the collision resolver instead of being overwritten,
    # and a class job makes the collision strict: neither claim is registered.
    with collecting_discovery_failures() as findings:
        assert resolve_name_collisions(provider._entries.values()) == []
    (finding,) = findings
    assert finding.error_type == CLASS_JOB_NAME_COLLISION
    assert finding.collision is not None
    assert [name for name, _ in finding.collision.claimants] == [
        "LocalPostgres.start",
        "OtherPostgres.start",
    ]


def test_plain_function_identity_is_unchanged_on_directory_scan(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    source_file = jobs_dir / "plain.py"
    source_file.write_text("def alpha(): pass\n\ndef beta(): pass\n")
    descriptors = DirectoryScanProvider(
        directories=[str(jobs_dir)], project_root=tmp_path
    ).list_jobs()

    assert {descriptor.python_name for descriptor in descriptors} == {"alpha", "beta"}
    assert all(descriptor.owner_class is None for descriptor in descriptors)
    assert {claim_order(descriptor) for descriptor in descriptors} == {
        (str(source_file), "alpha"),
        (str(source_file), "beta"),
    }
    provider = _provider(tmp_path)
    assert {provider._entry_key(descriptor) for descriptor in descriptors} == {
        f"{source_file}::alpha",
        f"{source_file}::beta",
    }


def _job_function(source_file: Path, module_name: str):
    """Import the same source under arbitrary names without a registry."""
    module = ModuleType(module_name)
    exec(compile(source_file.read_text(), str(source_file), "exec"), module.__dict__)
    return module.ship_by_string


def test_same_file_duplicate_import_and_lazy_descriptor_reuse_registered_name(
    tmp_path: Path,
) -> None:
    source = tmp_path / "deploy.py"
    source.write_text("def ship_by_string(): pass\n")
    first = _job_function(source, "first_deploy")
    second = _job_function(source, "second_deploy")
    descriptor = JobDescriptor(
        name="ops.ship-by-string",
        group="ops",
        function=None,
        source_file=str(source),
        python_name="ship_by_string",
    )

    assert first is not second
    assert first.__module__ != second.__module__
    assert callable_site(first) == callable_site(second) == descriptor_site(descriptor)
    assert identity_for(second, "ship_by_string", source, [descriptor]) == (
        "ops.ship-by-string"
    )

    @wraps(second)
    def wrapped():
        return second()

    assert callable_site(wrapped) == descriptor_site(descriptor)


def test_symlink_and_parent_path_resolve_to_one_site(tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    source = jobs / "deploy.py"
    source.write_text("def ship_by_string(): pass\n")
    alias = tmp_path / "alias.py"
    alias.symlink_to(source)
    function = _job_function(source, "deploy")
    descriptor = JobDescriptor(
        name="ship-by-string",
        group=None,
        source_file=str(jobs / ".." / "alias.py"),
        python_name="ship_by_string",
    )

    assert real_source_path(alias) == source.resolve()
    assert descriptor_site(descriptor) == callable_site(function)
    assert identity_for(function, "ship_by_string", alias, [descriptor]) == (
        "ship-by-string"
    )


def test_different_file_copy_uses_qualified_canonical_name(tmp_path: Path) -> None:
    project_source = tmp_path / "deploy.py"
    copy = tmp_path / "copy_of_deploy.py"
    source = "def ship_by_string(): pass\n"
    project_source.write_text(source)
    copy.write_text(source)
    function = _job_function(copy, "deploy")
    descriptor = JobDescriptor(
        name="ship-by-string",
        group=None,
        source_file=str(project_source),
        python_name="ship_by_string",
    )

    assert descriptor_site(descriptor) != callable_site(function)
    assert identity_for(function, "ship_by_string", copy, [descriptor]) == (
        "copy-of-deploy.ship-by-string"
    )
    grouped = JobDescriptor(
        name="infra.ship-by-string",
        group="infra",
        source_file=str(project_source),
        python_name="ship_by_string",
    )
    assert identity_for(function, "infra.ship_by_string", copy, [grouped]) == (
        "copy-of-deploy.infra.ship-by-string"
    )


def test_free_canonical_group_name_and_provenance_markers(tmp_path: Path) -> None:
    source = tmp_path / "infra.py"
    source.write_text("def ship_by_string(): pass\n")
    function = _job_function(source, "infra")
    assert identity_for(function, "infra.ship_by_string", source, []) == (
        "infra.ship-by-string"
    )
    for marker in ("", "<entry_point>", "<dynamic>"):
        descriptor = JobDescriptor(
            name="infra.ship-by-string",
            group="infra",
            source_file=marker,
            python_name="ship_by_string",
        )
        assert real_source_path(marker) is None
        assert descriptor_site(descriptor) is None


def test_class_owner_is_part_of_definition_site(tmp_path: Path) -> None:
    source = tmp_path / "jobs.py"
    source.write_text(
        "class First:\n"
        "    def run(self): pass\n"
        "class Second:\n"
        "    def run(self): pass\n"
    )
    module = ModuleType("jobs")
    exec(compile(source.read_text(), str(source), "exec"), module.__dict__)
    first = JobDescriptor(
        name="first.run",
        group="first",
        source_file=str(source),
        python_name="run",
        owner_class="First",
    )
    second = JobDescriptor(
        name="second.run",
        group="second",
        source_file=str(source),
        python_name="run",
        owner_class="Second",
    )

    assert callable_site(module.First.run) == descriptor_site(first)
    assert callable_site(module.First.run) != descriptor_site(second)
    assert identity_for(module.First.run, "first.run", source, [first, second]) == (
        "first.run"
    )


def test_two_registrations_at_one_site_keep_ambiguity(tmp_path: Path) -> None:
    source = tmp_path / "deploy.py"
    source.write_text("def ship_by_string(): pass\n")
    function = _job_function(source, "deploy")
    descriptors = [
        JobDescriptor(
            name=name,
            group=None,
            source_file=str(source),
            python_name="ship_by_string",
        )
        for name in ("one.ship-by-string", "two.ship-by-string")
    ]

    with pytest.raises(AmbiguousJobError) as error:
        identity_for(function, "ship_by_string", source, descriptors)
    assert error.value.candidates == ["one.ship-by-string", "two.ship-by-string"]


def test_discovery_uses_the_shared_marker_set() -> None:
    assert _PROVENANCE_MARKERS is PROVENANCE_MARKERS


def test_claim_order_keeps_the_original_path_spelling(tmp_path: Path) -> None:
    source = tmp_path / "deploy.py"
    source.write_text("def ship_by_string(): pass\n")
    alias = tmp_path / "alias.py"
    alias.symlink_to(source)
    descriptor = JobDescriptor(
        name="ship-by-string",
        group=None,
        source_file=str(alias),
        python_name="ship_by_string",
    )

    assert descriptor_site(descriptor) == callable_site(_job_function(source, "deploy"))
    assert claim_order(descriptor) == (str(alias), "ship_by_string")


def test_collision_diagnostic_keeps_the_callable_source_spelling(
    tmp_path: Path,
) -> None:
    source = tmp_path / "deploy.py"
    source.write_text("def ship_by_string(): pass\n")
    alias = tmp_path / "alias.py"
    alias.symlink_to(source)
    function = _job_function(alias, "aliased_deploy")
    claimants = [
        JobDescriptor(
            name="ship-by-string",
            group=None,
            source_file="<entry_point>",
            python_name="ship_by_string",
            function=function,
        ),
        JobDescriptor(
            name="ship-by-string",
            group=None,
            source_file=str(source),
            python_name="ship_by_string",
        ),
    ]

    record = strict_collision("ship-by-string", claimants)
    assert record.collision is not None
    assert [path for _, path in record.collision.claimants] == [str(alias), str(source)]
