"""The execution door binds declared caller values before running a job."""

from __future__ import annotations

import gc
import sys
import weakref
from collections.abc import Generator
from enum import Enum
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from pydantic import BaseModel, Field
from tests._support.engine_storage import engine_storage
from tests._support.parameter_matrix import ROWS, module_source

from functualize._app.state import AppState
from functualize._engine.context import ExecutionContext
from functualize._engine.executor import JobExecutionEngine
from functualize._engine.resolution import build_resolution_plan
from functualize._primitives.argument_binding import ArgumentBinder, BindRefusal
from functualize._primitives.di import DIRegistry
from functualize._primitives.parameter_contract import build_contracts
from functualize._types.enums import RunStatus
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize._types.parameter_contract import Verdict
from functualize.app.config import JobSources
from functualize.app.core import FunctualizeApp, request_for
from functualize.job import GroupOptions, PromptIfMissing, RunContext
from functualize.types import RunRequest, Secret  # noqa: TC001
from functualize.workflow import FromStep


class Service:
    """Unmarked injected class with a module-level resolvable annotation."""


class Color(Enum):
    RED = "red"
    GREEN = "green"


class Config(BaseModel):
    city: str = "Tokyo"


PAINT_SEEN: list[Color] = []


def paint(color: Color) -> None:
    PAINT_SEEN.append(color)


def step_job(planned: Annotated[str, FromStep("plan")]) -> str:
    return planned


@pytest.fixture(autouse=True)
def _reset_state() -> Generator[None]:
    AppState.reset()
    yield
    AppState.reset()


@pytest.fixture(scope="module", autouse=True)
def _matrix_provider_module() -> Generator[None]:
    module = ModuleType("provlib")
    module.ProvWidget = type("ProvWidget", (), {"__module__": "provlib"})
    previous = sys.modules.get("provlib")
    sys.modules["provlib"] = module
    yield
    if previous is None:
        sys.modules.pop("provlib", None)
    else:
        sys.modules["provlib"] = previous


def _run(app: FunctualizeApp, name: str, **kwargs: object):
    return app.execution_engine.run(
        RunRequest(job_name=name, surface="app.execute", kwargs=kwargs)
    )


def test_dynamic_job_is_admitted_and_converts_supplied_values() -> None:
    app = FunctualizeApp(name="door-test")

    def job(count: int = 1) -> int:
        return count

    app.register_dynamic_job("job", job)
    contracts = app.admitted_contracts("job")
    assert contracts is not None
    assert set(contracts) == {"count"}
    result = _run(app, "job", count="5")
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == 5
    assert type(result.return_value) is int


def test_discovered_cold_and_warm_jobs_are_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "count.py").write_text("def count(value: int = 1) -> int: return value\n")
    monkeypatch.chdir(tmp_path)
    for _ in range(2):
        app = FunctualizeApp(
            name="door-test", job_sources=JobSources(directories=["jobs"])
        )
        contracts = app.admitted_contracts("count")
        assert contracts is not None
        assert set(contracts) == {"value"}
        assert _run(app, "count", value="5").return_value == 5


def test_missing_provider_is_reported_once_and_refused_at_the_door() -> None:
    app = FunctualizeApp(name="door-test")

    def job(service: Service) -> None:
        pass

    app.register_dynamic_job("job", job)
    reports = [
        failure
        for failure in app._unsatisfiable_jobs
        if failure.error_type == "UnsupportedParameter" and "service" in failure.message
    ]
    assert len(reports) == 1
    assert "Register one" in reports[0].message
    assert _run(app, "job").status is RunStatus.INVALID
    assert _run(app, "job").status is RunStatus.INVALID
    assert (
        len([failure for failure in app._unsatisfiable_jobs if failure in reports]) == 1
    )


def test_config_field_is_resolved_outside_the_binder() -> None:
    app = FunctualizeApp(name="door-test")

    def job(config: Config) -> str:
        return config.city

    app.register_dynamic_job("job", job, config_class=Config)
    result = _run(app, "job", city="Kyoto")
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == "Kyoto"


def test_descriptor_only_lazy_command_delivers_an_enum_member() -> None:
    from functualize.app.adapters.lazy_command import make_lazy_command

    PAINT_SEEN.clear()
    app = FunctualizeApp(name="door-test")
    app.register_dynamic_job("paint", paint)
    descriptor = app.job_registry.get_descriptor("paint")
    command = make_lazy_command(descriptor, app, surface="app.cli")
    outcome = CliRunner().invoke(command, ["red"])
    assert outcome.exit_code == 0, outcome.output
    assert PAINT_SEEN == [Color.RED]


@pytest.mark.parametrize("name", ["plain", "workflow"])
def test_unknown_keyword_is_invalid_before_body(name: str) -> None:
    app = FunctualizeApp(name="door-test")
    called: list[bool] = []

    def job(version: str = "1") -> str:
        called.append(True)
        return version

    if name == "workflow":
        from functualize.workflow import END, Edge, Step, workflow

        app.register_dynamic_job("work", lambda: called.append(True))
        job = workflow(steps=[Step("work")], edges=[Edge("work", END)])(job)
    app.register_dynamic_job(name, job)
    result = _run(app, name, zzz=1)
    assert result.status is RunStatus.INVALID
    assert "zzz" in str(result.exception)
    assert called == []


def test_var_keyword_does_not_swallow_undeclared_input() -> None:
    app = FunctualizeApp(name="door-test")

    def job(version: str = "1", **kwargs: object) -> str:
        return version

    app.register_dynamic_job("job", job)
    result = _run(app, "job", zzz=1)
    assert result.status is RunStatus.INVALID
    assert "Unknown argument 'zzz'" in str(result.exception)


def test_unannotated_parameter_is_text_even_for_an_in_process_call() -> None:
    app = FunctualizeApp(name="door-test")

    def job(value="default") -> str:
        return value

    app.register_dynamic_job("job", job)
    refused = _run(app, "job", value=1)
    assert refused.status is RunStatus.INVALID
    assert "value" in str(refused.exception)
    accepted = _run(app, "job", value="1")
    assert accepted.status is RunStatus.SUCCESS
    assert accepted.return_value == "1"
    assert type(accepted.return_value) is str


def test_absent_repeatable_option_uses_its_declared_default() -> None:
    from functualize._discovery.providers import extract_signature
    from functualize._types.descriptors import JobDescriptor
    from functualize.app.utils import (
        build_effective_contract,
        build_group_trie,
        reduce,
        scan,
    )

    def job(items: list[str] | None = None, other: list[str] = []) -> None:  # noqa: B006
        pass

    contracts = build_contracts(job)
    ec = build_effective_contract(
        JobDescriptor(
            name="job", group=None, parameters=extract_signature(job).parameters
        ),
        {},
    )
    trie = build_group_trie([("", "job", "job")], builtin=False)

    empty_parsed = scan(trie, lambda _j: ec, ["job"])
    assert not empty_parsed.findings
    empty_reduced = reduce(empty_parsed, ec)
    assert dict(empty_reduced.kwargs) == {}
    bound = ArgumentBinder().bind(
        job, contracts, dict(empty_reduced.kwargs), surface="app.cli"
    )
    assert bound == {"items": None, "other": []}

    supplied_parsed = scan(trie, lambda _j: ec, ["job", "--items", "a", "--other", "b"])
    assert not supplied_parsed.findings
    supplied_reduced = reduce(supplied_parsed, ec)
    assert {k: tuple(v) for k, v in supplied_reduced.kwargs.items()} == {
        "items": ("a",),
        "other": ("b",),
    }


def test_caller_cannot_supply_a_from_step_value() -> None:
    app = FunctualizeApp(name="door-test")
    app.register_dynamic_job("step-job", step_job)
    assert app.admitted_contracts("step-job") == {}
    result = _run(app, "step-job", planned="caller")
    assert result.status is RunStatus.INVALID
    assert "Unknown argument 'planned'" in str(result.exception)


def test_a_value_for_an_injected_parameter_is_refused() -> None:
    def job(service: Service) -> None:
        pass

    contracts = build_contracts(job)
    with pytest.raises(BindRefusal, match="framework"):
        ArgumentBinder().bind(
            job, contracts, {"service": Service()}, surface="app.execute"
        )


@pytest.mark.parametrize("pep563", [False, True])
def test_field_constraint_is_invalid_before_body(pep563: bool) -> None:
    app = FunctualizeApp(name="door-test")
    module = ModuleType("door_field_constraint")
    source = "from __future__ import annotations\n" if pep563 else ""
    source += (
        "from typing import Annotated\n"
        "from pydantic import Field\n"
        "CALLED = []\n"
        "def job(count: Annotated[int, Field(ge=1)] = 1) -> int:\n"
        "    CALLED.append(True)\n"
        "    return count\n"
    )
    exec(source, module.__dict__)
    app.register_dynamic_job("job", module.job)
    result = _run(app, "job", count=0)
    assert result.status is RunStatus.INVALID
    assert module.CALLED == []


def test_binding_is_idempotent_for_caller_values() -> None:
    def job(count: int = 1, label: str = "a") -> tuple[int, str]:
        return count, label

    contracts = build_contracts(job)
    binder = ArgumentBinder()
    first = binder.bind(job, contracts, {"count": "5"}, surface="app.execute")
    second = binder.bind(job, contracts, first, surface="app.execute")
    assert first == second == {"count": 5, "label": "a"}


def test_plan_sources_are_the_contracts_injection_sources() -> None:
    def job(service: Service, count: int = 1) -> None:
        pass

    contracts = build_contracts(job)
    plan = build_resolution_plan(contracts)
    by_name = {binding.name: binding for binding in plan.params}
    for contract in contracts:
        binding = by_name[contract.name]
        if contract.verdict is Verdict.INJECTED:
            assert binding.source == "di"
            assert binding.annotation == contract.injection.provider_type
        else:
            assert binding.source == "skip"


@pytest.mark.parametrize("future", [False, True], ids=["live", "pep563"])
@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["id"])
def test_matrix_resolution_source_follows_each_injection(
    row: dict, future: bool
) -> None:
    if row["id"] == "E142" and not future:
        pytest.skip("FromJob[...] raises at import in the live declaration")
    module = ModuleType(f"door_matrix_{row['id'].lower()}_{int(future)}")
    sys.modules[module.__name__] = module
    try:
        source = module_source(row, future_annotations=future)
        exec(
            compile(source, module.__name__, "exec", dont_inherit=True), module.__dict__
        )
        rid = row["id"].lower()
        if row["declaration"].startswith("CLASS:"):
            function = getattr(module.__dict__[f"K_{rid}"], row["path"][-1])
        else:
            function = module.__dict__[row["path"][-1]]
        contracts = build_contracts(function)
        plan = build_resolution_plan(contracts)
        assert [binding.name for binding in plan.params] == [
            contract.name for contract in contracts
        ]
        for contract, binding in zip(contracts, plan.params, strict=True):
            injection = contract.injection
            if contract.verdict is not Verdict.INJECTED or injection is None:
                expected = "skip"
            elif injection.from_job is not None:
                expected = "from_job"
            elif injection.capability == "RunContext":
                expected = "runcontext"
            elif injection.capability is not None:
                expected = "capability"
            elif injection.provider_type is not None:
                expected = "di"
            else:
                expected = "skip"
            assert binding.source == expected, row["id"]
    finally:
        sys.modules.pop(module.__name__, None)


def test_a_str_provider_does_not_turn_middleware_text_into_di() -> None:
    from functualize._engine.middleware import _resolve_middleware_kwargs

    def middleware(value: str) -> Generator[None]:
        yield

    registry = DIRegistry()
    registry.provide(str, "provider")
    context = ExecutionContext(
        job_name="job", function=lambda: None, call_kwargs={}, capabilities={}
    )
    cache = weakref.WeakKeyDictionary()
    assert (
        _resolve_middleware_kwargs(
            middleware,
            context=context,
            di_registry=registry,
            resolution_plan_cache=cache,
        )
        is None
    )
    assert cache[middleware].params[0].source == "skip"


def test_unresolvable_bare_capability_name_still_injects() -> None:
    module = ModuleType("door_bare_capability")
    exec(
        "from __future__ import annotations\n"
        "def job(log: Log) -> str:\n"
        "    return type(log).__name__\n",
        module.__dict__,
    )
    contracts = build_contracts(module.job)
    assert contracts[0].verdict is Verdict.INJECTED
    assert contracts[0].injection.capability == "Log"

    app = FunctualizeApp(name="door-test")
    app.register_dynamic_job("job", module.job)
    result = _run(app, "job")
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == "Log"


@pytest.mark.parametrize("annotation", ["Optional[Log]", "Annotated[Log, object()]"])
def test_unresolvable_wrapped_capability_stays_refused(annotation: str) -> None:
    module = ModuleType("door_wrapped_capability")
    exec(
        "from __future__ import annotations\n"
        "from typing import Annotated, Optional\n"
        f"def job(log: {annotation}) -> None: pass\n",
        module.__dict__,
    )
    assert build_contracts(module.job)[0].verdict is Verdict.REJECTED_DISCOVERY


def _hostless_engine() -> JobExecutionEngine:
    return JobExecutionEngine(
        di_registry=DIRegistry(),
        event_bus=MagicMock(),
        hook_registry=MagicMock(),
        middleware_chain=MagicMock(),
        **engine_storage(),
    )


def test_an_address_collision_never_reuses_another_functions_contracts() -> None:
    engine = _hostless_engine()

    def first(alpha: int = 1) -> None:
        pass

    # Force the old id-keyed implementation to see one address for both
    # callables. The weak-keyed implementation never consults that address.
    with patch("functualize._engine.executor.id", return_value=42, create=True):
        first_contracts = engine._contracts_for_job("first", first)
        first_plan = engine._get_resolution_plan(first, first_contracts)
    assert [contract.name for contract in first_contracts] == ["alpha"]
    first_ref = weakref.ref(first)
    del first
    gc.collect()
    assert first_ref() is None
    assert not engine._hostless_contract_cache
    assert not engine._resolution_plan_cache

    def second(beta: int = 2) -> None:
        pass

    with patch("functualize._engine.executor.id", return_value=42, create=True):
        second_contracts = engine._contracts_for_job("second", second)
        second_plan = engine._get_resolution_plan(second, second_contracts)
    assert [contract.name for contract in second_contracts] == ["beta"]
    assert second_plan is not first_plan
    assert [binding.name for binding in second_plan.params] == ["beta"]


@pytest.mark.parametrize("hashable", [False, True])
def test_uncacheable_callables_still_build_a_contract_and_plan(hashable: bool) -> None:
    engine = _hostless_engine()

    class Unweakrefable:
        __slots__ = ()

        def __call__(self, value: int = 1) -> int:
            return value

    class Unhashable:
        __hash__ = None  # type: ignore[assignment]

        def __call__(self, value: int = 1) -> int:
            return value

    job = Unweakrefable() if hashable else Unhashable()
    first = engine._contracts_for_job("job", job)
    second = engine._contracts_for_job("job", job)
    assert first == second
    assert engine._get_resolution_plan(job, first) == engine._get_resolution_plan(
        job, second
    )
    assert not engine._hostless_contract_cache
    assert not engine._resolution_plan_cache


# ── Task 3.3 staged seam witnesses (before Task 6.4 cutover) ─────────────

_DOOR_FACTORY_CALLS: list[str] = []


def _door_stamp() -> str:
    _DOOR_FACTORY_CALLS.append("ran")
    return "stamp-once"


class _DoorBadConfig(BaseModel):
    port: int


class _DoorPromptConfig(BaseModel):
    token: Annotated[str, PromptIfMissing()]


class _DoorRichConfig(BaseModel):
    host: str
    api_key: Secret[str]
    stamp: str = Field(default_factory=_door_stamp)


class _DoorGenerationConfig(_DoorRichConfig):
    region: Annotated[str, PromptIfMissing()]


class _DoorDeployGroup(GroupOptions, group="deploy"):
    region: str
    dry_run: bool = False


class _DoorCollector:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.requests: list[PromptRequest] = []

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        return PromptResponse(value=self.answer)


def _boot_isolated_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    job_sources: JobSources | None = None,
) -> FunctualizeApp:
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(home))
    AppState.reset()
    return FunctualizeApp(name="staged-door", job_sources=job_sources)


def test_staged_prepare_and_run_aggregates_findings_and_blocks_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)
    monkeypatch.setenv("WORK_PORT", "bad")
    body_calls: list[str] = []

    def work(first: str, second: int, cfg: _DoorBadConfig) -> None:
        body_calls.append("ran")

    app.register_dynamic_job("work", work, config_class=_DoorBadConfig)
    request = RunRequest(
        job_name="work",
        surface="app.execute",
        kwargs={},
        group_option_values={"stray": "x"},
    )
    outcome = app.execution_engine.prepare_request(request)
    assert outcome.ready is False
    assert outcome.token is None
    assert {(f.code, f.field) for f in outcome.findings} >= {
        ("input_missing", "first"),
        ("input_missing", "second"),
        ("input_invalid", "port"),
        ("unused_group_option", "stray"),
    }

    result = app.execution_engine.run_prepared(request)
    assert result.status is RunStatus.INVALID
    assert body_calls == []
    assert "preparation_findings" in result.metadata
    assert app.execution_engine._input_preparation._store == {}


def test_staged_opt_in_prompt_ignores_ambient_and_uses_explicit_collector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)

    def job(cfg: _DoorPromptConfig) -> str:
        return cfg.token

    app.register_dynamic_job("job", job, config_class=_DoorPromptConfig)
    ambient = _DoorCollector("from-ambient")
    app.extensions.register_surface(ambient)

    without_cap = app.execution_engine.run_prepared(
        RunRequest(job_name="job", surface="app.execute")
    )
    assert without_cap.status is RunStatus.INVALID
    assert ambient.requests == []
    assert any(
        f.get("code") == "input_missing" and f.get("field") == "token"
        for f in without_cap.metadata.get("preparation_findings", ())
    )

    explicit = _DoorCollector("from-explicit")
    with_cap = app.execution_engine.run_prepared(
        RunRequest(job_name="job", surface="app.execute", input_collector=explicit)
    )
    assert with_cap.status is RunStatus.SUCCESS
    assert with_cap.return_value == "from-explicit"
    assert len(explicit.requests) == 1
    assert ambient.requests == []


def test_staged_config_and_group_options_single_read_factory_and_class_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _DOOR_FACTORY_CALLS.clear()
    app = _boot_isolated_app(tmp_path, monkeypatch)
    monkeypatch.setenv("WORK_HOST", "db.internal")
    monkeypatch.setenv("WORK_API_KEY", "s3cr3t-value")
    monkeypatch.setenv("DEPLOY__REGION", "eu-west-1")

    seen_rc: list[Any] = []

    def work(
        rc: RunContext,
        config: _DoorRichConfig,
        opts: _DoorDeployGroup = None,  # type: ignore[assignment]
    ) -> tuple[str, str, str]:
        seen_rc.append(rc.job_config)
        return (config.host, config.stamp, opts.region)

    app.register_dynamic_job("work", work, config_class=_DoorRichConfig)
    request = RunRequest(job_name="work", surface="app.execute")
    outcome = app.execution_engine.prepare_request(request, generation="g1")
    assert outcome.ready is True
    assert outcome.token is not None
    assert _DOOR_FACTORY_CALLS == ["ran"]

    result = app.execution_engine.run_prepared(
        request, generation="g1", prepared_outcome=outcome
    )
    assert result.status is RunStatus.SUCCESS
    assert result.return_value == ("db.internal", "stamp-once", "eu-west-1")
    assert _DOOR_FACTORY_CALLS == ["ran"]
    assert isinstance(seen_rc[0], _DoorRichConfig)
    assert "s3cr3t-value" not in repr(result.metadata)
    assert "input_provenance" in result.metadata
    assert app.execution_engine._input_preparation._store == {}

    # Class-job method injection rebinds `self` to prepared config_model
    jobs_dir = tmp_path / "project" / "jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "deploy.py").write_text(
        "from __future__ import annotations\n"
        "from pydantic import BaseModel\n"
        "from functualize.job import GroupOptions, job\n"
        "class DeployOpts(GroupOptions, group='deploy'):\n"
        "    region: str\n"
        "    dry_run: bool = False\n"
        "@job(group='deploy')\n"
        "class Deploy(BaseModel):\n"
        "    target: str\n"
        "    def ship(self, opts: DeployOpts = None) -> str:\n"
        "        return f'{self.target}:{opts.region}:{opts.dry_run}'\n"
    )
    monkeypatch.setenv("DEPLOY__TARGET", "staging")
    cls_app = _boot_isolated_app(
        tmp_path, monkeypatch, job_sources=JobSources(directories=["jobs"])
    )
    cls_res = cls_app.execution_engine.run_prepared(
        RunRequest(job_name="deploy.ship", surface="app.execute")
    )
    assert cls_res.status is RunStatus.SUCCESS
    assert cls_res.return_value == "staging:eu-west-1:False"


def test_staged_q2_stale_generation_refuses_without_reread_or_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)
    monkeypatch.setenv("WORK_PORT", "8080")
    body_calls: list[str] = []

    def work(cfg: _DoorBadConfig) -> int:
        body_calls.append("ran")
        return cfg.port

    app.register_dynamic_job("work", work, config_class=_DoorBadConfig)
    prep_service = app.execution_engine._input_preparation
    read_count = 0
    orig_resolver = prep_service._field_resolver
    assert orig_resolver is not None

    def counting_resolver(*args: object, **kwargs: object):
        nonlocal read_count
        read_count += 1
        return orig_resolver(*args, **kwargs)

    monkeypatch.setattr(prep_service, "_field_resolver", counting_resolver)

    request = RunRequest(job_name="work", surface="app.execute")
    outcome = app.execution_engine.prepare_request(request, generation="v1")
    assert outcome.ready is True
    assert read_count == 1

    stale = app.execution_engine.run_prepared(
        request, generation="v2", prepared_outcome=outcome
    )
    assert stale.status is RunStatus.INVALID
    assert read_count == 1
    assert body_calls == []
    assert prep_service._store == {}
    assert any(
        f.get("code") == "prepared_token_invalid"
        for f in stale.metadata.get("preparation_findings", ())
    )


def test_catalog_change_refuses_normal_ingress_without_repreparing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)
    monkeypatch.setenv("WORK_HOST", "before-change")
    monkeypatch.setenv("WORK_API_KEY", "private-sentinel")
    _DOOR_FACTORY_CALLS.clear()
    body_calls = []

    def work(config: _DoorGenerationConfig) -> str:
        body_calls.append(config.region)
        return config.host

    def newcomer() -> None:
        pass

    app.register_dynamic_job("work", work, config_class=_DoorGenerationConfig)
    engine = app.execution_engine
    service = engine._input_preparation
    prepared = engine.prepare_request
    resolver = service._field_resolver
    assert resolver is not None
    reads = []
    generations = []

    def count_reads(*args: Any, **kwargs: Any):
        fields = resolver(*args, **kwargs)
        reads.extend(field.name for field in fields)
        return fields

    def prepare_then_register(request: RunRequest, *, generation: Any = None):
        outcome = prepared(request, generation=generation)
        assert outcome.ready and outcome.token is not None
        generations.append(generation)
        app.register_dynamic_job("newcomer", newcomer)
        return outcome

    monkeypatch.setattr(service, "_field_resolver", count_reads)
    monkeypatch.setattr(engine, "prepare_request", prepare_then_register)
    collector = _DoorCollector("collected-region")
    request = request_for("work").replace(input_collector=collector)
    stale = app.execute(request)
    assert stale.status is RunStatus.INVALID
    assert [finding["code"] for finding in stale.metadata["preparation_findings"]] == [
        "prepared_token_invalid"
    ]
    assert generations[0] is not None and generations[0] < app.catalog_generation
    assert sorted(reads) == ["api_key", "host", "region", "stamp"]
    assert _DOOR_FACTORY_CALLS == ["ran"]
    assert len(collector.requests) == 1
    assert body_calls == []
    assert service._store == {}
    assert "private-sentinel" not in repr(stale.metadata)
    assert "collected-region" not in repr(stale.metadata)

    monkeypatch.setattr(engine, "prepare_request", prepared)
    monkeypatch.setenv("WORK_HOST", "after-change")
    fresh_generation = app.catalog_generation
    reads.clear()
    fresh = app.execute(request)
    assert fresh.status is RunStatus.SUCCESS
    assert fresh.return_value == "after-change"
    assert sorted(reads) == ["api_key", "host", "region", "stamp"]
    assert _DOOR_FACTORY_CALLS == ["ran", "ran"]
    assert len(collector.requests) == 2
    assert body_calls == ["collected-region"]
    assert app.catalog_generation == fresh_generation
    assert service._store == {}


def test_catalog_generation_advances_only_for_semantic_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "project" / "jobs"
    jobs.mkdir(parents=True)
    source = jobs / "count.py"
    source.write_text("def count(value: int = 1) -> int: return value\n")
    sources = JobSources(directories=["jobs"], lazy=True)
    _boot_isolated_app(tmp_path, monkeypatch, job_sources=sources)
    app = _boot_isolated_app(tmp_path, monkeypatch, job_sources=sources)
    generation = app.catalog_generation

    assert app.execute(request_for("count")).return_value == 1
    assert app.catalog_generation == generation
    with pytest.raises(ValueError, match="already exists"):
        app.register_dynamic_job("count", lambda: None)
    assert app.catalog_generation == generation

    app.refresh()
    assert app.catalog_generation == generation
    source.write_text("def count(value: int = 20) -> int: return value\n")
    app.refresh()
    assert app.catalog_generation > generation
    assert app.execute(request_for("count")).return_value == 20


def test_failed_refresh_leaving_catalog_in_place_keeps_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)
    app.register_dynamic_job("keep", lambda: 23)
    generation = app.catalog_generation

    def fail_before_discovery(_app: FunctualizeApp) -> None:
        raise OSError("provider unavailable")

    monkeypatch.setattr(
        "functualize._app.boot.resolve_and_register_jobs", fail_before_discovery
    )
    with pytest.raises(OSError, match="provider unavailable"):
        app.refresh()
    assert app.catalog_generation == generation
    assert app.execute(request_for("keep")).return_value == 23


def test_legacy_execute_unchanged_while_preparation_seam_is_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _boot_isolated_app(tmp_path, monkeypatch)

    def echo(value: int = 1) -> int:
        return value * 2

    app.register_dynamic_job("echo", echo)
    res = app.execute(
        RunRequest(job_name="echo", surface="app.execute", kwargs={"value": "5"})
    )
    assert res.status is RunStatus.SUCCESS
    assert res.return_value == 10


def test_engine_run_routes_through_preparation_and_resolves_pd3_variadic_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import inspect

    from functualize._primitives.occurrence_reduction import reduce

    assert "include_transitional_defaults" not in inspect.signature(reduce).parameters

    app = _boot_isolated_app(tmp_path, monkeypatch)

    def empty_tuple(items: tuple[str, ...] = ()) -> tuple[str, ...]:
        return items

    def defaulted_tuple(items: tuple[str, ...] = ("a", "b")) -> tuple[str, ...]:
        return items

    def required_tuple(items: tuple[str, ...]) -> tuple[str, ...]:
        return items

    app.register_dynamic_job("empty-tuple", empty_tuple)
    app.register_dynamic_job("defaulted-tuple", defaulted_tuple)
    app.register_dynamic_job("required-tuple", required_tuple)

    r_empty = app.execute(RunRequest(job_name="empty-tuple", surface="app.execute"))
    assert r_empty.status is RunStatus.SUCCESS
    assert r_empty.return_value == ()

    r_def = app.execute(RunRequest(job_name="defaulted-tuple", surface="app.execute"))
    assert r_def.status is RunStatus.SUCCESS
    assert r_def.return_value == ("a", "b")

    r_over = app.execute(
        RunRequest(
            job_name="defaulted-tuple",
            surface="app.execute",
            kwargs={"items": ("x",)},
        )
    )
    assert r_over.status is RunStatus.SUCCESS
    assert r_over.return_value == ("x",)

    r_req = app.execute(RunRequest(job_name="required-tuple", surface="app.execute"))
    assert r_req.status is RunStatus.INVALID
