"""Wave-0 falsifying witnesses for input preparation on the unfixed engine."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from functualize._app.state import AppState
from functualize._primitives.argument_binding import ArgumentBinder, BindRefusal
from functualize._primitives.parameter_contract import build_contracts
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize.app.core import FunctualizeApp, request_for
from functualize.job import RunStatus
from functualize.types import RunRequest


@pytest.fixture(autouse=True)
def isolated_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
    ):
        monkeypatch.setenv(name, str(home / suffix))
    monkeypatch.setattr(Path, "home", lambda: home)
    AppState.reset()
    yield
    AppState.reset()


def test_current_binder_stops_at_first_missing_input() -> None:
    """The present first-refusal behavior that Wave 3 must replace at submission."""

    def job(first: str, second: int) -> None:
        pass

    contracts = build_contracts(job)
    with pytest.raises(BindRefusal) as caught:
        ArgumentBinder().bind(job, contracts, {}, surface="app.execute")
    assert caught.value.argument == "first"
    assert "second" not in str(caught.value)


@pytest.mark.xfail(
    reason="unfixed engine reports only the first missing input", strict=True
)
def test_submission_reports_both_independent_missing_inputs() -> None:
    app = FunctualizeApp(name="baseline")

    def job(first: str, second: int) -> None:
        pass

    app.register_dynamic_job("job", job)
    result = app.execute(RunRequest(job_name="job", surface="app.execute"))
    assert result.status is RunStatus.INVALID
    assert "first" in str(result.exception)
    assert "second" in str(result.exception)


def test_null_false_and_empty_are_supplied_values() -> None:
    def job(optional: str | None, enabled: bool = False, label: str = "x") -> None:
        pass

    bound = ArgumentBinder().bind(
        job,
        build_contracts(job),
        {"optional": None, "enabled": False, "label": ""},
        surface="app.execute",
    )
    assert bound == {"optional": None, "enabled": False, "label": ""}


def test_discovery_metadata_does_not_run_model_default_factory() -> None:
    calls: list[str] = []

    def make_value() -> str:
        calls.append("called")
        return "value"

    class Config(BaseModel):
        value: str = Field(default_factory=make_value)

    app = FunctualizeApp(name="baseline")

    def job(config: Config) -> str:
        return config.value

    job.__annotations__["config"] = Config
    app.register_dynamic_job("job", job, config_class=Config)
    assert app.get_job("job") is not None
    assert app.admitted_contracts("job") is not None
    assert calls == []


def test_run_request_declares_explicit_collector_capability() -> None:
    assert "input_collector" in {item.name for item in fields(RunRequest)}


class _Collector:
    def __init__(self) -> None:
        self.requests: list[PromptRequest] = []

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        return PromptResponse(value="Kyoto")


@pytest.mark.xfail(reason="T45 still accepts an ambient app surface", strict=True)
def test_ambient_collector_does_not_authorize_unmarked_missing_config() -> None:
    class Config(BaseModel):
        city: str

    app = FunctualizeApp(name="baseline")

    def job(config: Config) -> str:
        return config.city

    app.register_dynamic_job("job", job, config_class=Config)
    collector = _Collector()
    app.extensions.register_surface(collector)
    result = app.execute(request_for("job"))
    assert result.status is RunStatus.FAILURE
    assert collector.requests == []


# ── Task 3.2 unit witnesses: shared preparation & private one-use token ────


def _real_field_resolver(chain):
    from functualize._config.job_config import JobConfigView
    from functualize._config.resolved_field import resolve_job_fields

    def _resolve(
        config_class: type,
        section: str,
        *,
        scope: str = "job",
        cli_values: dict[str, object] | None = None,
        evaluate_defaults: bool = True,
    ):
        view = JobConfigView(
            resolution_chain=chain, default_section_prefix=section, scope=scope
        )
        return resolve_job_fields(
            config_class,
            section,
            view,
            cli_values=cli_values,
            scope=scope,
            evaluate_defaults=evaluate_defaults,
        )

    return _resolve


class TestSharedInputPreparation:
    """Task 3.2: D13-D19 / D23-D29 / Q2 unit witnesses (before Task 6.4 cutover)."""

    def test_aggregates_all_findings_without_stopping_at_first(self) -> None:

        from functualize._config.chain import ResolutionChain
        from functualize._config.sources import DefaultSource, EnvSource
        from functualize._engine.input_preparation import InputPreparationService
        from functualize._primitives.effective_inputs import build_effective_contract
        from functualize._types.descriptors import FieldDescriptor, JobDescriptor
        from functualize.job import Option

        class BadCfg(BaseModel):
            port: int

        def work(first: str, second: int, config: BadCfg) -> None:
            pass

        contracts = build_contracts(work)
        chain = ResolutionChain([EnvSource(), DefaultSource({"work": {"port": "bad"}})])
        service = InputPreparationService(
            binder=ArgumentBinder(), field_resolver=_real_field_resolver(chain)
        )
        descriptor = JobDescriptor(
            name="work",
            parameters=[
                FieldDescriptor(
                    name=c.name,
                    default=None,
                    description="",
                    required=c.required,
                    contract=c,
                )
                for c in contracts
            ],
        )
        eff = build_effective_contract(descriptor, group_options={})

        # Also pass an unconsumed group option key
        outcome = service.prepare(
            job_name="work",
            function=work,
            contracts=contracts,
            kwargs={},
            group_option_values={"stray": "x"},
            surface="app.execute",
            config_class=BadCfg,
            config_section="work",
            effective_contract=eff,
        )
        assert outcome.ready is False
        assert outcome.token is None
        codes_fields = {(f.code, f.field) for f in outcome.findings}
        assert ("input_missing", "first") in codes_fields
        assert ("input_missing", "second") in codes_fields
        assert ("input_invalid", "port") in codes_fields
        assert ("unused_group_option", "stray") in codes_fields
        # C6 finding dict shape
        for finding in outcome.findings:
            as_dict = finding.to_dict()
            assert set(as_dict) == {
                "code",
                "owner",
                "scope",
                "field",
                "source",
                "severity",
                "message",
            }
        # Opt-in explicit Option annotations stay accepted without issues
        assert Option("-p") is not None

    def test_explicit_null_falsy_and_invalid_values_never_prompt(self) -> None:
        from typing import Annotated

        from functualize._config.chain import ResolutionChain
        from functualize._config.sources import DefaultSource
        from functualize._engine.input_preparation import InputPreparationService
        from functualize.job import PromptIfMissing

        class Cfg(BaseModel):
            port: Annotated[int, PromptIfMissing()]

        def work(
            opt: Annotated[str | None, PromptIfMissing()],
            flag: Annotated[bool, PromptIfMissing()],
            count: Annotated[int, PromptIfMissing()],
            text: Annotated[str, PromptIfMissing()],
            config: Cfg,
        ) -> None:
            pass

        collector = _Collector()
        chain = ResolutionChain([DefaultSource({"work": {"port": "not-an-int"}})])
        service = InputPreparationService(
            binder=ArgumentBinder(), field_resolver=_real_field_resolver(chain)
        )
        outcome = service.prepare(
            job_name="work",
            function=work,
            contracts=build_contracts(work),
            kwargs={"opt": None, "flag": False, "count": 0, "text": ""},
            surface="app.execute",
            config_class=Cfg,
            config_section="work",
            input_collector=collector,
        )
        assert outcome.ready is False
        assert [(f.code, f.field) for f in outcome.findings] == [
            ("input_invalid", "port")
        ]
        assert collector.requests == []

    def test_secret_value_never_leaks_and_default_factory_runs_once_when_ready(
        self,
    ) -> None:
        from functualize._config.chain import ResolutionChain
        from functualize._config.sources import DefaultSource
        from functualize._engine.input_preparation import InputPreparationService
        from functualize.types import Secret  # noqa: TC001

        calls: list[str] = []

        def _gen() -> str:
            calls.append("ran")
            return "generated"

        class SecretCfg(BaseModel):
            api_key: Secret[str]
            retries: int
            stamp: str = Field(default_factory=_gen)

        def work(config: SecretCfg) -> None:
            pass

        # Refused run (missing retries) calls factory 0 times and hides secret
        chain = ResolutionChain(
            [DefaultSource({"work": {"api_key": "super-secret-val"}})]
        )
        service = InputPreparationService(
            binder=ArgumentBinder(), field_resolver=_real_field_resolver(chain)
        )
        refused = service.prepare(
            job_name="work",
            function=work,
            contracts=build_contracts(work),
            kwargs={},
            config_class=SecretCfg,
            config_section="work",
        )
        assert refused.ready is False
        assert calls == []
        assert "super-secret-val" not in repr(refused)

        # Ready run calls factory once, hides secret in token/provenance repr
        ready_chain = ResolutionChain(
            [DefaultSource({"work": {"api_key": "super-secret-val", "retries": 2}})]
        )
        ready_service = InputPreparationService(
            binder=ArgumentBinder(), field_resolver=_real_field_resolver(ready_chain)
        )
        ready = ready_service.prepare(
            job_name="work",
            function=work,
            contracts=build_contracts(work),
            kwargs={},
            config_class=SecretCfg,
            config_section="work",
            generation="g1",
        )
        assert ready.ready is True
        assert ready.token is not None
        assert calls == ["ran"]
        assert "super-secret-val" not in repr(ready.token)
        assert "super-secret-val" not in repr(ready)
        values = ready_service.consume(ready.token, job_name="work", generation="g1")
        assert isinstance(values.config_model, SecretCfg)
        assert values.config_model.stamp == "generated"

    def test_opt_in_collection_eligibility_cancel_invalid_and_json_types(self) -> None:
        from typing import Annotated

        from functualize._engine.input_preparation import InputPreparationService
        from functualize.job import PromptIfMissing

        class ScriptedCollector:
            def __init__(self, responses: list[PromptResponse]) -> None:
                self._responses = list(responses)
                self.requests: list[PromptRequest] = []

            def collect(self, request: PromptRequest) -> PromptResponse:
                self.requests.append(request)
                return self._responses.pop(0)

        def mixed(
            unmarked: str,
            marked: Annotated[str, PromptIfMissing()],
        ) -> None:
            pass

        service = InputPreparationService(binder=ArgumentBinder())
        collector = ScriptedCollector([PromptResponse(value="ok")])
        # Unmarked missing field disqualifies collection entirely
        blocked = service.prepare(
            job_name="mixed",
            function=mixed,
            contracts=build_contracts(mixed),
            kwargs={},
            input_collector=collector,
        )
        assert blocked.ready is False
        assert collector.requests == []
        assert {(f.code, f.field) for f in blocked.findings} == {
            ("input_missing", "unmarked"),
            ("input_missing", "marked"),
        }

        def prompted_only(
            count: Annotated[int, PromptIfMissing()],
            tags: Annotated[dict[str, int], PromptIfMissing()],
            pair: Annotated[tuple[int, str], PromptIfMissing()],
            confirm: Annotated[bool, PromptIfMissing()],
        ) -> None:
            pass

        # Cancelled stops immediately with cancelled=True
        cancel_collector = ScriptedCollector(
            [PromptResponse(value=None, source="cancelled")]
        )
        cancelled = service.prepare(
            job_name="prompted_only",
            function=prompted_only,
            contracts=build_contracts(prompted_only),
            kwargs={},
            input_collector=cancel_collector,
        )
        assert cancelled.ready is False
        assert cancelled.cancelled is True
        assert len(cancel_collector.requests) == 1
        assert cancelled.findings[0].code == "collection_cancelled"

        # Invalid collected answer stops on first failure without re-prompting
        bad_collector = ScriptedCollector(
            [PromptResponse(value="not-int", source="user")]
        )
        invalid = service.prepare(
            job_name="prompted_only",
            function=prompted_only,
            contracts=build_contracts(prompted_only),
            kwargs={},
            input_collector=bad_collector,
        )
        assert invalid.ready is False
        assert invalid.cancelled is False
        assert len(bad_collector.requests) == 1
        assert invalid.findings[0].code == "input_invalid"
        assert invalid.findings[0].source == "collector"

        # Valid answers (including JSON array/object for invocation-only types & bool)
        good_collector = ScriptedCollector(
            [
                PromptResponse(value="3"),
                PromptResponse(value='{"a": 1}'),
                PromptResponse(value='[7, "hi"]'),
                PromptResponse(value="true"),
            ]
        )
        ok = service.prepare(
            job_name="prompted_only",
            function=prompted_only,
            contracts=build_contracts(prompted_only),
            kwargs={},
            input_collector=good_collector,
            generation="gen1",
        )
        assert ok.ready is True
        assert ok.token is not None
        consumed = service.consume(
            ok.token, job_name="prompted_only", generation="gen1"
        )
        assert consumed.kwargs == {
            "count": 3,
            "tags": {"a": 1},
            "pair": (7, "hi"),
            "confirm": True,
        }

    def test_private_token_one_use_dispose_and_q2_stale_generation_no_reread(
        self,
    ) -> None:
        from functualize._config.chain import ResolutionChain
        from functualize._config.sources import DefaultSource
        from functualize._engine.input_preparation import (
            InputPreparationService,
            PreparedTokenError,
        )

        class Cfg(BaseModel):
            host: str

        read_count = 0

        def work(config: Cfg) -> None:
            pass

        chain = ResolutionChain([DefaultSource({"work": {"host": "localhost"}})])
        base_resolver = _real_field_resolver(chain)

        def counting_resolver(config_class: type, section: str, **kw):
            nonlocal read_count
            read_count += 1
            return base_resolver(config_class, section, **kw)

        service = InputPreparationService(
            binder=ArgumentBinder(), field_resolver=counting_resolver
        )
        outcome = service.prepare(
            job_name="work",
            function=work,
            contracts=build_contracts(work),
            kwargs={},
            config_class=Cfg,
            config_section="work",
            generation="gen-1",
        )
        assert outcome.ready is True and outcome.token is not None
        assert read_count == 1

        # Q2: stale generation refuses without a second source read
        with pytest.raises(PreparedTokenError):
            service.consume(outcome.token, job_name="work", generation="gen-2")
        assert read_count == 1

        # Second consume after error is also refused (token disposed on mismatch)
        with pytest.raises(PreparedTokenError):
            service.consume(outcome.token, job_name="work", generation="gen-1")
        assert read_count == 1

        # New submission against new generation succeeds
        fresh = service.prepare(
            job_name="work",
            function=work,
            contracts=build_contracts(work),
            kwargs={},
            config_class=Cfg,
            config_section="work",
            generation="gen-2",
        )
        assert fresh.ready is True and fresh.token is not None
        with (
            pytest.raises(RuntimeError),
            service.use(fresh.token, job_name="work", generation="gen-2") as vals,
        ):
            assert vals.config_model.host == "localhost"
            raise RuntimeError("boom")
        with pytest.raises(PreparedTokenError):
            service.consume(fresh.token, job_name="work", generation="gen-2")
