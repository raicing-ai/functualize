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


@pytest.mark.xfail(
    reason="unfixed admission calls the model default factory", strict=True
)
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


@pytest.mark.xfail(
    reason="unfixed request has no explicit run-scoped collector", strict=True
)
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
