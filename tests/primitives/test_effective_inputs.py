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
    AMBIGUOUS_GROUP_DECLARATION,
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
from functualize._types.parameter_contract import DefaultKind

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


def _discover(
    root: Path, files: dict[str, str], groups: tuple[str, ...], entry: str
) -> Iterator[Catalog]:
    """Discover ``files`` as a real project and yield its descriptors."""
    from functualize._app.state import AppState
    from functualize.app import FunctualizeApp, JobSources

    project = root / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / ".functualize").mkdir()
    for name, text in files.items():
        (jobs / name).write_text(text, encoding="utf-8")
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
                for group in groups
                if (spec := app.get_group_options_spec(group)) is not None
            }
            yield Catalog(found, specs, str(jobs / entry))
        finally:
            AppState.reset()


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalog]:
    root = tmp_path_factory.mktemp("effective-inputs")
    for found in _discover(root, {"catalog.py": _CATALOG}, _GROUPS, "catalog.py"):
        # `pg` answers with the vault facade's class-field synthesis; the
        # builder must not read it as a second declaration (asserted below).
        assert found.group_options["pg"].class_name == ""
        yield found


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
        for spelling in ("--dry-run", "--no-dry-run"):
            owner = owner_of_spelling(contract, spelling)
            assert owner is not None and owner.key == "dry_run", spelling
        # The CLI rejects the snake spellings, so the contract owns neither.
        for spelling in ("--dry_run", "--no_dry_run"):
            assert owner_of_spelling(contract, spelling) is None, spelling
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


class TestPublishedSchemaAdmittedContract:
    """Task 2.3: job_input_schema consumes the admitted effective contract."""

    def test_published_schema_refuses_clashing_contract_without_silent_winner(
        self, catalog: Catalog
    ) -> None:
        expected_refused = {"type": "object", "properties": {}, "required": []}
        for name in ("deploy.db.seed", "deploy.db.lint", "monitoring.clash"):
            descriptor = catalog.jobs[name]
            assert catalog.contract(name).admitted is False
            schema = job_input_schema(
                descriptor,
                group_options_class_names=["DeployOptions", "AppOptions"],
                group_options=catalog.group_options,
            )
            assert schema == expected_refused, name

    def test_published_schema_includes_admitted_off_path_and_class_inputs(
        self, catalog: Catalog
    ) -> None:
        check_schema = job_input_schema(
            catalog.jobs["monitoring.check"],
            group_options_class_names=["DeployOptions", "AppOptions"],
            group_options=catalog.group_options,
        )
        assert set(check_schema["properties"]) == {
            "probe",
            "target",
            "dry_run",
            "cache",
            "token",
        }
        assert check_schema["properties"]["target"]["default"] == "staging"
        assert "required" not in check_schema

        class_schema = job_input_schema(
            catalog.jobs["pg.start-up"],
            group_options=catalog.group_options,
        )
        assert set(class_schema["properties"]) == {"port", "force"}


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


# ── G1 repair witnesses (independent review R1–R6, N1) ─────────────────────

_REPAIR_PROD = """
from functualize.job import GroupOptions


class DeployOptions(GroupOptions, group="prod"):
    region: str = "us-east-1"


class MirrorOptions(GroupOptions, group="mirror.east"):
    region: str = "east"
"""

_REPAIR_STAGING = """
from functualize.job import GroupOptions


class DeployOptions(GroupOptions, group="staging"):
    zone: str = "eu-west-1"


class MirrorOptions(GroupOptions, group="mirror.west"):
    region: str = "west"
"""

_REPAIR_JOBS = """
from typing import Annotated

import eirepair_prod
from pydantic import BaseModel

from functualize.job import Option, PromptIfMissing, RunContext, job


@job(group="ops")
def deploy(prod: eirepair_prod.DeployOptions) -> str:
    return "deploy"


@job(group="ops")
def mirror(target: eirepair_prod.MirrorOptions) -> str:
    return "mirror"


@job(group="ops")
def plain(level: int = 0) -> int:
    return level


@job(group="prod")
def ship(count: int = 1) -> int:
    return count


@job(group="database")
class Database(BaseModel):
    target: str = "local"
    port: int = 5432

    def migrate(self, rc: RunContext, target: str = "remote") -> str:
        return target


@job(group="cli")
def flags(
    force: Annotated[bool, Option("--force-all")] = False,
    tag: Annotated[str, Option("-t", "--label")] = "x",
    cache: bool = True,
    no_cache: bool = False,
    dry_run: bool = False,
) -> str:
    return tag


@job(group="cli")
def collect(
    mapping: Annotated[dict[str, int], PromptIfMissing()],
    pair: tuple[int, str] = (1, "a"),
    plain: dict[str, int] | None = None,
) -> int:
    return len(mapping)


@job(group="cli")
def toggle(
    enabled: Annotated[bool, PromptIfMissing()],
    off: Annotated[bool, PromptIfMissing()] = False,
    bare: bool = False,
) -> bool:
    return enabled
"""

_REPAIR_GROUPS = (
    "ops",
    "prod",
    "staging",
    "mirror",
    "mirror.east",
    "mirror.west",
    "database",
    "cli",
)


@pytest.fixture(scope="module")
def repair(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Catalog]:
    root = tmp_path_factory.mktemp("effective-inputs-repair")
    files = {
        "eirepair_prod.py": _REPAIR_PROD,
        "eirepair_staging.py": _REPAIR_STAGING,
        "eirepair_jobs.py": _REPAIR_JOBS,
    }
    yield from _discover(root, files, _REPAIR_GROUPS, "eirepair_jobs.py")


def _ambiguous(contract: EffectiveInputContract) -> dict[str, set[str]]:
    return {
        f.name: {
            f"{c.owner.path}:{c.site.module_path or c.site.source_file}"
            for c in f.claims
        }
        for f in contract.findings
        if f.code == AMBIGUOUS_GROUP_DECLARATION
    }


def _without_identity(descriptor: JobDescriptor) -> JobDescriptor:
    """The descriptor as a source that records no declaration identity sees it."""
    omitted = tuple(
        dataclasses.replace(
            c, injection=dataclasses.replace(c.injection, declaration=None)
        )
        if c.injection is not None
        else c
        for c in descriptor.omitted_contracts
    )
    return dataclasses.replace(descriptor, omitted_contracts=omitted)


class TestSameNameDeclarations:
    """R2: a class name two declarations share is resolved by declaration
    identity (2.1), and refused — never guessed — when identity is unknown."""

    def test_identity_selects_the_injected_declaration(self, repair: Catalog) -> None:
        contract = repair.contract("ops.deploy")
        assert contract.admitted, contract.findings
        by_key = {i.key: i for i in contract.inputs}
        assert set(by_key) == {"region"}  # staging's `zone` is not an input
        region = by_key["region"]
        assert (region.owner.path, region.reach) == ("prod", InputReach.OFF_PATH)
        assert region.owner.declaration == "DeployOptions"
        assert region.site.module_path == "eirepair_prod"

    def test_identity_resolves_an_overlapping_field(self, repair: Catalog) -> None:
        contract = repair.contract("ops.mirror")
        assert contract.admitted, contract.findings
        region = {i.key: i for i in contract.inputs}["region"]
        assert (region.owner.path, region.site.module_path) == (
            "mirror.east",
            "eirepair_prod",
        )

    def test_the_injection_point_records_its_declaration(self, repair: Catalog) -> None:
        injections = {
            c.name: c.injection
            for c in repair.jobs["ops.deploy"].omitted_contracts
            if c.injection is not None
        }
        declaration = injections["prod"].declaration
        assert declaration is not None
        assert declaration.endswith("/eirepair_prod.py:DeployOptions")
        assert declaration.rpartition(":")[0] == (
            repair.group_options["prod"].source_file
        )

    @pytest.mark.parametrize("job", ["ops.deploy", "ops.mirror"])
    def test_unknown_identity_still_refuses(self, repair: Catalog, job: str) -> None:
        contract = build_effective_contract(
            _without_identity(repair.jobs[job]), repair.group_options
        )
        assert contract.admitted is False
        assert set(_ambiguous(contract)) in ({"DeployOptions"}, {"MirrorOptions"})
        owners = {c.owner.path for f in contract.findings for c in f.claims}
        assert len(owners) == 2
        assert not _conflicts(contract)
        assert not {i.key for i in contract.inputs} & {"region", "zone"}

    def test_jobs_that_do_not_inject_the_name_stay_admitted(
        self, repair: Catalog
    ) -> None:
        assert repair.contract("ops.plain").admitted
        ship = repair.contract("prod.ship")
        assert ship.admitted, ship.findings
        region = {i.key: i for i in ship.inputs}["region"]
        assert (region.reach, region.consumed) == (InputReach.PATH, False)


class TestClassFieldAndMethodParameter:
    """R3 / A2: two declarations of one name both reach admission."""

    def test_collision_names_both_owners(self, repair: Catalog) -> None:
        contract = repair.contract("database.migrate")
        assert contract.admitted is False
        assert _conflicts(contract) == {
            "target": {"class:database.target", "job:database.migrate.target"}
        }

    def test_function_job_double_record_is_one_input(self, repair: Catalog) -> None:
        descriptor = repair.jobs["ops.plain"]
        assert [f.name for f in descriptor.parameters] == ["level"]
        assert [f.name for f in descriptor.config_fields] == ["level"]
        assert [i.key for i in repair.contract("ops.plain").inputs] == ["level"]


def _rendered_spellings(descriptor: JobDescriptor) -> set[str]:
    """Every option spelling the grammar authority accepts for a job."""
    from functualize._types.flag_grammar import accepted_spellings
    from functualize._types.parameter_contract import Verdict

    fields = [
        f
        for f in (descriptor.config_fields or descriptor.parameters)
        if f.contract is not None
    ]
    siblings = {
        f.name
        for f in fields
        if f.contract is not None
        and f.contract.json_schema is not None
        and f.contract.verdict is not Verdict.INJECTED
    }
    return {
        spelling
        for f in fields
        for spelling in accepted_spellings(
            f.contract, siblings, from_config=f.from_config_model
        )
        if spelling != "--help"
    }


class TestExactCliGrammar:
    """R4/R5 / A3-A4: the contract owns exactly what the CLI accepts."""

    @pytest.mark.parametrize("job", ["cli.flags", "cli.collect", "cli.toggle"])
    def test_spellings_equal_the_rendered_cli(self, repair: Catalog, job: str) -> None:
        contract = repair.contract(job)
        owned = {s for i in contract.inputs for s in i.spellings}
        assert owned == _rendered_spellings(repair.jobs[job])

    def test_renamed_long_and_suppressed_negative(self, repair: Catalog) -> None:
        contract = repair.contract("cli.flags")
        assert contract.admitted, contract.findings
        by_key = {i.key: set(i.spellings) for i in contract.inputs}
        assert by_key["force"] == {"--force-all", "--no-force-all"}
        assert by_key["tag"] == {"--label", "-t"}
        # A sibling literally named no_cache owns `--no-cache`.
        assert by_key["cache"] == {"--cache"}
        assert by_key["no_cache"] == {"--no-cache", "--no-no-cache"}
        assert by_key["dry_run"] == {"--dry-run", "--no-dry-run"}
        for absent in ("--force", "--tag", "--dry_run", "--no_dry_run"):
            assert owner_of_spelling(contract, absent) is None, absent

    def test_invocation_only_inputs_have_no_spelling(self, repair: Catalog) -> None:
        contract = repair.contract("cli.collect")
        by_key = {i.key: i for i in contract.inputs}
        assert set(by_key) == {"mapping", "pair", "plain"}
        assert all(i.spellings == () for i in by_key.values())
        assert by_key["mapping"].prompt_if_missing is True
        assert by_key["mapping"].required is True


class TestMarkedBoolean:
    """R6 / A5: marked no-default bool is required; explicit False is ready."""

    def test_contract_requiredness(self, repair: Catalog) -> None:
        by_key = {i.key: i for i in repair.contract("cli.toggle").inputs}
        enabled, off, bare = by_key["enabled"], by_key["off"], by_key["bare"]
        assert (enabled.required, enabled.prompt_if_missing) == (True, True)
        assert enabled.contract is not None
        assert enabled.contract.default_kind is DefaultKind.REQUIRED
        assert enabled.positional is False
        assert set(enabled.spellings) == {"--enabled", "--no-enabled"}
        assert (off.required, off.contract.default_json) == (False, False)  # type: ignore[union-attr]
        assert (bare.required, bare.contract.default_json) == (False, False)  # type: ignore[union-attr]
        assert bare.prompt_if_missing is False


class TestRefusedLookup:
    """N1: a refused contract names no winner for a contested spelling."""

    def test_refused_contract_has_no_owner(self, catalog: Catalog) -> None:
        refused = catalog.contract("deploy.db.seed")
        assert refused.admitted is False
        assert owner_of_spelling(refused, "--target") is None
        assert owner_of_spelling(refused, "-t") is None
        admitted = catalog.contract("deploy.db.migrate")
        owner = owner_of_spelling(admitted, "--target")
        assert owner is not None and owner.owner.path == "deploy"


class TestSpellingAuthorityAndScoping:
    """2.0 / G1 follow-up: single spelling authority, value-only siblings, per-reach scoping."""

    def test_injected_non_value_no_cache_preserves_cache_negative(self) -> None:
        from functualize._primitives.effective_inputs import build_effective_contract
        from functualize._primitives.parameter_contract import build_contracts
        from functualize._types.descriptors import FieldDescriptor, JobDescriptor
        from functualize._types.parameter_contract import (
            ParameterContract,
            Verdict,
        )

        def _injected_param(name: str) -> FieldDescriptor:
            contract = ParameterContract(
                name=name,
                verdict=Verdict.INJECTED,
                shape=None,
                required=False,
                default_json=None,
                cli=None,
                json_schema=None,
            )
            return FieldDescriptor(
                name=name,
                default=None,
                description="",
                required=False,
                contract=contract,
            )

        def _run_sig(cache: bool = True) -> None:
            pass

        cache_contract = build_contracts(_run_sig)[0]
        descriptor = JobDescriptor(
            name="deploy.run",
            group="deploy",
            parameters=[
                FieldDescriptor(
                    name="cache",
                    default=True,
                    description="",
                    required=False,
                    contract=cache_contract,
                ),
                _injected_param("no_cache"),
            ],
            source_file="deploy.py",
            module_path="deploy",
        )
        contract = build_effective_contract(descriptor, group_options={})
        assert contract.admitted is True
        cache_item = next(item for item in contract.inputs if item.key == "cache")
        assert cache_item.spellings == ("--cache", "--no-cache")
        assert all(item.key != "no_cache" for item in contract.inputs)

    def test_cross_owner_equal_spelling_refuses_and_per_reach_unrelated_group_stays_valid(
        self,
    ) -> None:
        from tests._support.declared_fields import declared

        from functualize._primitives.effective_inputs import build_effective_contract
        from functualize._primitives.parameter_contract import build_contracts
        from functualize._types.descriptors import (
            FieldDescriptor,
            GroupOptionsSpec,
            JobDescriptor,
        )

        def _clash(dry_run: bool = False) -> None:
            pass

        clash_descriptor = JobDescriptor(
            name="deploy.run",
            group="deploy",
            parameters=[
                FieldDescriptor(
                    name="dry_run",
                    default=False,
                    description="",
                    required=False,
                    contract=build_contracts(_clash)[0],
                )
            ],
            source_file="deploy.py",
            module_path="deploy",
        )
        deploy_spec = GroupOptionsSpec(
            group="deploy",
            class_name="DeployOptions",
            fields=[declared("dry_run", "bool", default=False, group=True)],
            source_file="deploy.py",
            module_path="deploy",
        )
        refused = build_effective_contract(
            clash_descriptor, group_options={"deploy": deploy_spec}
        )
        assert refused.admitted is False
        assert owner_of_spelling(refused, "--dry-run") is None

        # Per-reach sibling scoping: unrelated group `other` has `no_cache`,
        # which must NOT suppress `--no-cache` on `deploy.cache` or clash with it.
        def _cache_job(cache: bool = True) -> None:
            pass

        scoped_descriptor = JobDescriptor(
            name="deploy.clean",
            group="deploy",
            parameters=[
                FieldDescriptor(
                    name="cache",
                    default=True,
                    description="",
                    required=False,
                    contract=build_contracts(_cache_job)[0],
                )
            ],
            source_file="deploy.py",
            module_path="deploy",
        )
        other_spec = GroupOptionsSpec(
            group="other",
            class_name="OtherOptions",
            fields=[declared("no_cache", "bool", default=False, group=True)],
            source_file="other.py",
            module_path="other",
        )
        admitted = build_effective_contract(
            scoped_descriptor, group_options={"other": other_spec}
        )
        assert admitted.admitted is True
        cache_item = next(item for item in admitted.inputs if item.key == "cache")
        assert cache_item.spellings == ("--cache", "--no-cache")
        owner = owner_of_spelling(admitted, "--no-cache")
        assert owner is not None and owner.key == "cache"
