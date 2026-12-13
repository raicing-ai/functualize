"""Asking for missing config, and the far more important case of not asking (T45).

The resolution chain has four places to look for a required field — default,
config file, environment, CLI — and when all four come up empty the only source
left is the person running the job. On an interactive surface, asking is
strictly better than failing: the value exists, it just was not written down
anywhere yet.

Off an interactive surface, asking is the **worst** possible behaviour. A prompt
written to a pipe, to CI, or to an MCP session is a hang: nothing there can
answer, and the process waits forever holding whatever it had already started.
So the whole feature is gated on a collector actually existing, and the
non-interactive path is left exactly as it was.

"Exactly as it was" is deliberate and is what most of this file pins. The
pre-existing `ValidationError` is a *better* error than any typed substitute
this feature could raise: it drives the CLI's field-level panel and the
config-source hint, which names the files that were really read, the
`config.<slot>.<ext>` rule, and `JOB__<FIELD>`. An earlier cut of T45 replaced
it with a one-line `MissingValueError` and made the CI diagnostic worse while
adding a feature CI can never use. These tests exist so that cannot come back.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from functualize._app.state import AppState
from functualize._primitives.argument_binding import BindRefusal
from functualize._types.interactivity import (
    PromptIntent,
    PromptRequest,
    PromptResponse,
)
from functualize.app.core import FunctualizeApp, request_for
from functualize.job import PromptIfMissing, RunStatus


@pytest.fixture(autouse=True)
def _isolated_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[None]:
    """An empty project with no config anywhere above it, and no inherited env.

    HOME is redirected because discovery silently falls back to the user config
    directory; without this a developer's own config would satisfy the field
    and every test here would pass vacuously.
    """
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("REPORT_CITY", raising=False)
    monkeypatch.delenv("REPORT__CITY", raising=False)
    monkeypatch.chdir(project)
    AppState.reset()
    yield
    AppState.reset()


class NeedsCity(BaseModel):
    city: Annotated[str, PromptIfMissing()] = Field(description="Required; no default")
    days: int = 3


class UnmarkedNeedsCity(BaseModel):
    city: str = Field(description="Required; no default")
    days: int = 3


class NeedsSecret(BaseModel):
    # The flag spelling rather than `Secret[str]`: a *required* `Secret[str]`
    # field needs `arbitrary_types_allowed`, so the flag is what a config author
    # actually reaches for here. Both markers feed the same `is_secret_field`.
    api_key: Annotated[str, PromptIfMissing()] = Field(
        json_schema_extra={"secret": True}
    )


class NeedsPositive(BaseModel):
    days: Annotated[int, PromptIfMissing()] = Field(gt=0)


class Inner(BaseModel):
    host: str


class NeedsNested(BaseModel):
    db: Inner


class NeedsTags(BaseModel):
    tags: list[str]


class NeedsOptionalCity(BaseModel):
    city: Annotated[str | None, PromptIfMissing()]


class _Collector:
    """A scripted headless surface that records what it was asked."""

    needs_terminal = False

    def __init__(self, *answers: str | None, source: str = "prompt") -> None:
        self._answers = list(answers)
        self._source = source
        self.requests: list[PromptRequest] = []

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.requests.append(request)
        value = self._answers.pop(0) if self._answers else None
        return PromptResponse(value=value, source=self._source)


def _app(config_class: type = NeedsCity, collector: object | None = None):
    app = FunctualizeApp(name="cfgtest")

    def report(config) -> str:  # type: ignore[no-untyped-def]
        return repr(config)

    # The parameter is bound by its *annotation*, so it has to carry the model
    # under test — an unannotated `config` is simply never injected.
    report.__annotations__["config"] = config_class

    app.register_dynamic_job("report", report, config_class=config_class)
    if collector is not None:
        app.extensions.register_surface(collector)
    return app


def _req(collector: object | None = None, **kwargs: object):
    req = request_for("report", **kwargs)
    return req.replace(input_collector=collector) if collector is not None else req


class TestNoSurfaceToAsk:
    """The non-interactive contract, which is the one CI depends on."""

    def test_the_bind_refusal_and_findings_are_preserved(self) -> None:
        result = _app().execute(_req())

        assert result.status is RunStatus.INVALID
        assert isinstance(result.exception, BindRefusal)
        assert any(
            f.get("field") == "city" and f.get("code") == "input_missing"
            for f in result.metadata.get("preparation_findings", ())
        )

    def test_unflagged_collector_cannot_answer_off_terminal(self, monkeypatch) -> None:
        monkeypatch.delattr(_Collector, "needs_terminal")
        collector = _Collector("Kyoto")

        result = _app(collector=collector).execute(request_for("report"))

        assert result.status is RunStatus.INVALID
        assert isinstance(result.exception, BindRefusal)
        assert collector.requests == []

    def test_it_fails_rather_than_waiting_for_an_answer(self) -> None:
        assert _app().execute(_req()).status is RunStatus.INVALID

    def test_ambient_surface_collector_never_prompts_unmarked_or_marked(self) -> None:
        ambient = _Collector("Kyoto")
        for cfg in (NeedsCity, UnmarkedNeedsCity):
            result = _app(cfg, collector=ambient).execute(_req())
            assert result.status is RunStatus.INVALID
        assert ambient.requests == []

    def test_the_job_body_never_runs(self) -> None:
        app = FunctualizeApp(name="cfgtest")
        ran: list[str] = []

        def report(config: NeedsCity) -> str:
            ran.append("body")
            return "never"

        app.register_dynamic_job("report", report, config_class=NeedsCity)
        app.execute(_req())

        assert ran == []


class TestAskingWhenSomethingCanAnswer:
    def test_a_missing_field_is_collected_and_the_job_runs(self) -> None:
        collector = _Collector("Kyoto")
        result = _app().execute(_req(collector))

        assert result.status is RunStatus.SUCCESS
        assert "Kyoto" in str(result.return_value)

    def test_the_question_names_the_field_and_its_section(self) -> None:
        collector = _Collector("Kyoto")

        _app().execute(_req(collector))

        question = collector.requests[0].question
        assert "city" in question
        assert collector.requests[0].context_data.get("owner") == "report"

    def test_a_field_the_chain_supplied_is_not_asked_for(self) -> None:
        (Path.cwd() / "config.base.toml").write_text('[report]\ncity = "Osaka"\n')
        AppState.reset()
        collector = _Collector("unused")

        result = _app().execute(_req(collector))

        assert result.status is RunStatus.SUCCESS
        assert collector.requests == []

    def test_a_secret_field_is_collected_masked(self) -> None:
        collector = _Collector("sk-live-1234")

        _app(NeedsSecret).execute(_req(collector))

        assert collector.requests[0].intent is PromptIntent.SECRET_INPUT

    def test_a_non_secret_field_is_collected_as_plain_text(self) -> None:
        collector = _Collector("Kyoto")

        _app().execute(_req(collector))

        assert collector.requests[0].intent is PromptIntent.TEXT_INPUT


class TestWhatIsNotWorthAsking:
    def test_a_constraint_violation_is_never_prompted(self) -> None:
        collector = _Collector("5")

        result = _app(NeedsPositive).execute(_req(collector, days=-1))

        assert result.status is RunStatus.INVALID
        assert collector.requests == []

    def test_a_field_whose_type_is_a_sub_model_is_never_prompted(self) -> None:
        collector = _Collector("localhost")

        result = _app(NeedsNested).execute(_req(collector))

        assert result.status is RunStatus.INVALID
        assert collector.requests == []

    def test_a_field_inside_a_sub_model_is_never_prompted(self) -> None:
        collector = _Collector("localhost")

        result = _app(NeedsNested).execute(_req(collector, db={}))

        assert result.status is RunStatus.INVALID
        assert collector.requests == []

    def test_a_list_field_is_never_prompted(self) -> None:
        collector = _Collector("a,b")

        result = _app(NeedsTags).execute(_req(collector))

        assert result.status is RunStatus.INVALID
        assert collector.requests == []


class TestWhatIsStillWorthAsking:
    def test_an_int_is_promptable_because_pydantic_coerces_it(self) -> None:
        collector = _Collector("7")

        result = _app(NeedsPositive).execute(_req(collector))

        assert result.status is RunStatus.SUCCESS
        assert "days=7" in str(result.return_value)

    def test_an_optional_field_is_promptable(self) -> None:
        collector = _Collector("Kyoto")

        result = _app(NeedsOptionalCity).execute(_req(collector))

        assert result.status is RunStatus.SUCCESS
        assert collector.requests != []


class TestDeclining:
    def test_cancelled_collection_ends_the_run(self) -> None:
        collector = _Collector(None, source="cancelled")
        result = _app().execute(_req(collector))

        assert result.status is RunStatus.CANCELLED

    def test_the_user_is_asked_exactly_once(self) -> None:
        collector = _Collector(None, source="cancelled")

        _app().execute(_req(collector))

        assert len(collector.requests) == 1

    def test_an_answer_that_still_does_not_validate_is_not_re_asked(self) -> None:
        collector = _Collector("not-a-number", "12")

        result = _app(NeedsPositive).execute(_req(collector))

        assert result.status is RunStatus.INVALID
        assert len(collector.requests) == 1


class TestTheRunsRequestDecidesWhoIsAsked:
    """Missing-config prompting routes with the asking run's own request (T7.2)."""

    @pytest.fixture
    def attach_terminal(self, monkeypatch):
        import os
        import sys

        if os.name != "posix":
            pytest.skip("pty-driven")
        master, slave = os.openpty()
        reader = os.fdopen(os.dup(slave), "r")
        writer = os.fdopen(os.dup(slave), "w")

        def attach() -> None:
            monkeypatch.setattr(sys, "stdin", reader)
            monkeypatch.setattr(sys, "stdout", writer)

        yield attach
        reader.close()
        writer.close()
        os.close(master)
        os.close(slave)

    @pytest.mark.parametrize(
        ("surface", "asked"), [("func.job", True), ("http", False), ("lambda", False)]
    )
    def test_a_terminal_collector_is_asked_only_for_a_terminal_door(
        self, attach_terminal, monkeypatch, surface: str, asked: bool
    ) -> None:
        from functualize.app.adapters._request_builder import build_request

        ambient = _Collector("must not be used")
        ambient.needs_terminal = True
        app = _app(collector=ambient)
        attach_terminal()
        reads: list[str] = []

        def answer() -> str:
            reads.append("tty")
            return "Kyoto"

        monkeypatch.setattr("builtins.input", answer)
        request = build_request("report", kwargs={}, surface=surface, app=app)  # type: ignore[arg-type]
        result = app.execute(request)

        assert ambient.requests == []
        if asked:
            assert result.status is RunStatus.SUCCESS
            assert "Kyoto" in result.return_value
            assert reads == ["tty"]
        else:
            assert result.status is RunStatus.INVALID
            assert isinstance(result.exception, BindRefusal)
            assert reads == []
