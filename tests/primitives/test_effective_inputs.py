"""One job's effective input namespace: owner, site, address and placement.

Every expectation below is written from the declarations in ``_CATALOG``, not
read back from the builder. The descriptors themselves come from real
discovery of a temporary project, then a cache-only copy (no callable) proves
the contract needs no live source.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from functualize._primitives import effective_inputs as module
from functualize._primitives.effective_inputs import (
    INPUT_NAME_CONFLICT,
    UNUSED_GROUP_OPTION,
    build_effective_contract,
    build_effective_contracts,
    may_appear_at,
    owner_of_spelling,
    unused_group_options,
)
from functualize._primitives.job_schema import job_input_schema
from functualize._types.effective_inputs import (
    EffectiveInputContract,
    InputReach,
    OwnerKind,
    StorageAddress,
)
from functualize._types.naming import GroupTrie

if TYPE_CHECKING:
    from collections.abc import Iterator

    from functualize._types.descriptors import GroupOptionsSpec, JobDescriptor

_CATALOG = """
from typing import Annotated

from pydantic import BaseModel, Field

from functualize.job import GroupOptions, Option, RunContext, job

CALLS = []


def _counted() -> str:
    CALLS.append("factory")
    return "made"


class DeployOptions(GroupOptions, group="deploy"):
    target: Annotated[str, Option("-t")] = "staging"
    dry_run: bool = False
    cache: bool = True
    token: str = Field(default_factory=_counted)


class AppOptions(GroupOptions, group="deploy.app"):
    revision: str = "head"
    target: str = "app"


@job(group="deploy.app")
def web(
    image: str,
    opts: DeployOptions,
    app: AppOptions,
    verbose: Annotated[bool, Option("-v")] = False,
) -> str:
    return image


@job(group="deploy.app")
def logs(lines: int = 10) -> int:
    return lines


@job(group="deploy.db")
def migrate(opts: DeployOptions, steps: int = 1) -> int:
    return steps


@job(group="deploy.db")
def status(level: int = 0) -> int:
    return level


@job(group="deploy.db")
def seed(opts: DeployOptions, target: str = "local") -> str:
    return target


@job(group="deploy.db")
def lint(tag: Annotated[str, Option("-t")] = "all") -> str:
    return tag


@job(group="deploy.db")
def warm(no_cache: bool = False) -> bool:
    return no_cache


@job(group="deploy.db")
def plan(dry: Annotated[bool, Option("--dry_run")] = False) -> bool:
    return dry


@job(group="deploy.db")
def broken(
    opts: DeployOptions,
    target: str = "x",
    tag: Annotated[str, Option("-t")] = "y",
    no_cache: bool = False,
) -> str:
    return target


@job(group="monitoring")
def check(opts: DeployOptions, probe: str = "ping") -> str:
    return probe


@job(group="monitoring")
def clash(opts: DeployOptions, target: str = "own") -> str:
    return target


@job(group="monitoring")
def twice(first: DeployOptions, second: DeployOptions) -> str:
    return first.target


@job(group="staging")
def push(target: str = "s") -> str:
    return target


@job(group="pg")
class LocalDb(BaseModel):
    port: int = 5432

    def start_up(self, rc: RunContext, force: bool = False) -> str:
        return "up"
"""

_GROUPS = ("deploy", "deploy.app", "deploy.db", "monitoring", "staging", "pg")


@dataclasses.dataclass(frozen=True)
class Catalog:
    jobs: dict[str, JobDescriptor]
    group_options: dict[str, GroupOptionsSpec]
    source: str

    def contract(self, name: str) -> EffectiveInputContract:
        return build_effective_contract(self.jobs[name], self.group_options)


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalog]:
    from functualize._app.state import AppState
    from functualize.app import FunctualizeApp, JobSources

    root = tmp_path_factory.mktemp("effective-inputs")
    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / ".functualize").mkdir()
    source = jobs / "catalog.py"
    source.write_text(_CATALOG, encoding="utf-8")
    home = root / "home"
    home.mkdir()
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(project)
        patch.setenv("HOME", str(home))
        for key, suffix in (
            ("XDG_CONFIG_HOME", ".config"),
            ("XDG_DATA_HOME", ".local/share"),
            ("XDG_CACHE_HOME", ".cache"),
            ("XDG_STATE_HOME", ".local/state"),
        ):
            patch.setenv(key, str(home / suffix))
        patch.setattr(Path, "home", lambda: home)
        AppState.reset()
        try:
            app = FunctualizeApp(
                name="effective", job_sources=JobSources(directories=[str(jobs)])
            )
            found = {d.name: d for d in app.get_jobs()}
            specs = {
                group: spec
                for group in _GROUPS
                if (spec := app.get_group_options_spec(group)) is not None
            }
            # `pg` answers with the vault facade's class-field synthesis; the
            # builder must not read it as a second declaration (asserted below).
            assert specs["pg"].class_name == ""
            yield Catalog(found, specs, str(source))
        finally:
            AppState.reset()


def _keys(contract: EffectiveInputContract) -> dict[str, tuple[OwnerKind, str]]:
    return {i.key: (i.owner.kind, i.owner.path) for i in contract.inputs}


def _conflicts(contract: EffectiveInputContract) -> dict[str, set[str]]:
    return {
        f.name: {f"{c.owner.kind.value}:{c.owner.path}.{c.field}" for c in f.claims}
        for f in contract.findings
        if f.code == INPUT_NAME_CONFLICT
    }


class TestOwnerSiteAddressPlacement:
    """D22/D26 metadata on admitted jobs."""

    def test_path_job_records_every_owner_and_storage_section(
        self, catalog: Catalog
    ) -> None:
        contract = catalog.contract("deploy.db.migrate")
        assert contract.admitted, contract.findings
        assert contract.command_path == ("deploy", "db", "migrate")
        assert _keys(contract) == {
            "steps": (OwnerKind.JOB, "deploy.db.migrate"),
            "target": (OwnerKind.GROUP, "deploy"),
            "dry_run": (OwnerKind.GROUP, "deploy"),
            "cache": (OwnerKind.GROUP, "deploy"),
            "token": (OwnerKind.GROUP, "deploy"),
        }
        by_key = {i.key: i for i in contract.inputs}
        assert by_key["steps"].address == StorageAddress(
            OwnerKind.JOB, "deploy.db.migrate"
        )
        assert by_key["target"].address == StorageAddress(OwnerKind.GROUP, "deploy")
        assert by_key["target"].owner.declaration == "DeployOptions"
        assert {i.site.source_file for i in contract.inputs} == {catalog.source}
        assert by_key["target"].reach is InputReach.PATH
        assert by_key["target"].consumed is True
        assert by_key["target"].earliest == ("deploy",)
        assert by_key["steps"].earliest == ("deploy", "db", "migrate")

    def test_class_fields_are_job_facing_but_stored_at_the_class_group(
        self, catalog: Catalog
    ) -> None:
        contract = catalog.contract("pg.start-up")
        assert contract.admitted, contract.findings
        by_key = {i.key: i for i in contract.inputs}
        assert set(by_key) == {"port", "force"}
        port, force = by_key["port"], by_key["force"]
        assert (port.owner.kind, port.owner.path, port.owner.declaration) == (
            OwnerKind.CLASS,
            "pg",
            "LocalDb",
        )
        assert port.address == StorageAddress(OwnerKind.CLASS, "pg")
        assert force.address == StorageAddress(OwnerKind.JOB, "pg.start-up")
        # Typed after the job token, like any own input.
        assert port.earliest == force.earliest == ("pg", "start-up")

    def test_aliases_are_normalized_and_owned_once(self, catalog: Catalog) -> None:
        contract = catalog.contract("deploy.db.migrate")
        dry_run = {i.key: i for i in contract.inputs}["dry_run"]
        assert set(dry_run.spellings) == {"--dry-run", "--no-dry-run"}
        for spelling in ("--dry_run", "--dry-run", "--no_dry_run", "--no-dry-run"):
            owner = owner_of_spelling(contract, spelling)
            assert owner is not None and owner.key == "dry_run", spelling
        target = owner_of_spelling(contract, "-t")
        assert target is not None and target.owner.path == "deploy"
        assert owner_of_spelling(contract, "--target=prod") is target
        assert owner_of_spelling(contract, "--nope") is None

    def test_placement_follows_the_declaring_node(self, catalog: Catalog) -> None:
        """D18: declaring/deeper/end legal; before owner and wrong sibling not."""
        web_path = catalog.contract("deploy.db.migrate")
        by_key = {i.key: i for i in web_path.inputs}
        group, own = by_key["target"], by_key["steps"]
        legal = [("deploy",), ("deploy", "db"), ("deploy", "db", "migrate")]

        def at(item, node):  # noqa: ANN001, ANN202
            return may_appear_at(web_path, item, node)

        assert [at(group, node) for node in legal] == [True, True, True]
        assert at(group, ()) is False  # before its owner
        assert at(group, ("deploy", "app")) is False  # wrong sibling
        assert at(group, ("deploy", "app", "web")) is False  # another job
        assert [at(own, node) for node in legal] == [False, False, True]

    def test_off_path_injection_keeps_its_group_and_is_terminal(
        self, catalog: Catalog
    ) -> None:
        """D22: an off-path group's field is typed only after the job."""
        contract = catalog.contract("monitoring.check")
        assert contract.admitted, contract.findings
        target = {i.key: i for i in contract.inputs}["target"]
        assert target.reach is InputReach.OFF_PATH
        assert target.owner.path == "deploy"
        assert target.address == StorageAddress(OwnerKind.GROUP, "deploy")
        assert target.earliest == ("monitoring", "check")
        assert may_appear_at(contract, target, ("monitoring",)) is False
        assert may_appear_at(contract, target, ("deploy",)) is False
        assert may_appear_at(contract, target, ("monitoring", "check")) is True

    def test_the_same_declaration_injected_twice_is_one_owner(
        self, catalog: Catalog
    ) -> None:
        contract = catalog.contract("monitoring.twice")
        assert contract.admitted, contract.findings
        assert [i.key for i in contract.inputs].count("target") == 1


class TestCollisionFindings:
    """D06/D07/D22: one owner per key and normalized spelling per path."""

    @pytest.mark.parametrize(
        ("job", "expected"),
        [
            pytest.param(
                "deploy.db.seed",
                {"target": {"job:deploy.db.seed.target", "group:deploy.target"}},
                id="own-vs-path-key",
            ),
            pytest.param(
                "deploy.db.lint",
                {"-t": {"job:deploy.db.lint.tag", "group:deploy.target"}},
                id="short-alias",
            ),
            pytest.param(
                "deploy.db.warm",
                {"--no-cache": {"job:deploy.db.warm.no_cache", "group:deploy.cache"}},
                id="bool-negative",
            ),
            pytest.param(
                "deploy.db.plan",
                {"--dry-run": {"job:deploy.db.plan.dry", "group:deploy.dry_run"}},
                id="underscore-normalized-long",
            ),
            pytest.param(
                "deploy.app.web",
                {"target": {"group:deploy.target", "group:deploy.app.target"}},
                id="ancestor-vs-descendant",
            ),
            pytest.param(
                "monitoring.clash",
                {"target": {"job:monitoring.clash.target", "group:deploy.target"}},
                id="off-path-vs-own",
            ),
        ],
    )
    def test_conflict_names_every_claimant(
        self, catalog: Catalog, job: str, expected: dict[str, set[str]]
    ) -> None:
        contract = catalog.contract(job)
        assert contract.admitted is False
        assert _conflicts(contract) == expected
        assert {f.code for f in contract.findings} == {INPUT_NAME_CONFLICT}
        for finding in contract.findings:
            assert finding.job == job
            assert {c.site.source_file for c in finding.claims} == {catalog.source}

    def test_independent_conflicts_are_aggregated_not_first_wins(
        self, catalog: Catalog
    ) -> None:
        contract = catalog.contract("deploy.db.broken")
        assert set(_conflicts(contract)) == {"target", "-t", "--no-cache"}

    def test_conflicts_refuse_only_the_affected_job(self, catalog: Catalog) -> None:
        """D07: siblings reuse names; group-only navigation is untouched."""
        contracts = build_effective_contracts(
            catalog.jobs.values(), catalog.group_options
        )
        refused = {name for name, c in contracts.items() if not c.admitted}
        # The deploy/deploy.app `target` overlap refuses every job on that
        # path, whether or not it injects either declaration.
        assert refused == {
            "deploy.app.web",
            "deploy.app.logs",
            "deploy.db.seed",
            "deploy.db.lint",
            "deploy.db.warm",
            "deploy.db.plan",
            "deploy.db.broken",
            "monitoring.clash",
        }
        # Sibling reuse: `target` is own here and a group field elsewhere.
        assert contracts["staging.push"].admitted
        assert contracts["deploy.db.status"].admitted
        assert contracts["deploy.db.migrate"].admitted
        assert contracts["pg.start-up"].admitted
        # Group-only nodes carry no contract, so nothing refuses them.
        assert not set(contracts) & {"deploy", "deploy.app", "deploy.db"}
        trie = GroupTrie.from_cache(
            [(d.group, d.name, "job") for d in catalog.jobs.values()],
            builtin=False,
            group_options=catalog.group_options,
        )
        app_children = {n.segment for n in trie.children(("deploy", "app"))}
        assert app_children == {"web", "logs"}


class TestUnconsumedGroupOption:
    """D08: a supplied group value the job does not inject refuses."""

    def test_path_option_not_injected_is_unused(self, catalog: Catalog) -> None:
        contract = catalog.contract("deploy.db.status")
        target = {i.key: i for i in contract.inputs}["target"]
        assert target.reach is InputReach.PATH and target.consumed is False
        findings = unused_group_options(contract, ["target", "nope"])
        assert [(f.code, f.name) for f in findings] == [
            (UNUSED_GROUP_OPTION, "nope"),
            (UNUSED_GROUP_OPTION, "target"),
        ]
        assert findings[1].claims[0].owner.path == "deploy"
        assert findings[0].claims == ()

    def test_injected_option_is_consumed(self, catalog: Catalog) -> None:
        assert (
            unused_group_options(catalog.contract("deploy.db.migrate"), ["target"])
            == ()
        )
        assert (
            unused_group_options(catalog.contract("monitoring.check"), ["target"]) == ()
        )

    def test_an_own_input_is_not_a_group_value(self, catalog: Catalog) -> None:
        findings = unused_group_options(
            catalog.contract("deploy.db.migrate"), ["steps"]
        )
        assert [f.name for f in findings] == ["steps"]


class TestNoLiveSource:
    """Metadata only: no callable, factory, env or value enters the contract."""

    def test_cache_only_descriptors_build_the_same_contract(
        self, catalog: Catalog
    ) -> None:
        for name, descriptor in catalog.jobs.items():
            cold = build_effective_contract(descriptor, catalog.group_options)
            warm = build_effective_contract(
                dataclasses.replace(descriptor, function=None), catalog.group_options
            )
            assert cold == warm, name

    def test_default_factory_and_env_are_not_consulted(
        self, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import sys

        module_calls = next(
            m.CALLS
            for m in list(sys.modules.values())
            if getattr(m, "__file__", None) == catalog.source
        )
        before = list(module_calls)
        monkeypatch.setenv("DEPLOY__TARGET", "LIVE_ENV_VALUE")
        contracts = build_effective_contracts(
            catalog.jobs.values(), catalog.group_options
        )
        assert module_calls == before
        token = {i.key: i for i in contracts["deploy.db.migrate"].inputs}["token"]
        assert token.required is False and token.contract is not None
        assert token.contract.default_json is None
        assert "LIVE_ENV_VALUE" not in repr(contracts)
        assert "made" not in repr(token)


class TestLegacyCompatibility:
    """Q1: G1 changes no live surface; the old silent winner is still in place."""

    def test_published_schema_still_lets_the_own_field_win(
        self, catalog: Catalog
    ) -> None:
        # TRANSITIONAL(2.3): the schema switches to the admitted contract there.
        seed = catalog.jobs["deploy.db.seed"]
        schema = job_input_schema(
            seed,
            group_options_class_names=["DeployOptions", "AppOptions"],
            group_options=catalog.group_options,
        )
        assert schema["properties"]["target"]["default"] == "local"
        assert catalog.contract("deploy.db.seed").admitted is False


def test_builder_imports_no_peer_layer() -> None:
    tree = ast.parse(inspect.getsource(module))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    internal = {name for name in imported if name.startswith("functualize")}
    assert internal and all(name.startswith("functualize._types") for name in internal)
