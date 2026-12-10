"""The wire body is an envelope: job arguments nested, control inputs beside.

Spec AC-5, AC-6, AC-9. The flat body this replaces is what let a caller's key
bind to a control parameter — send `{"scope_id": "x"}` and you were choosing the
workflow scope the run joined, not passing an argument (**spec AC-17a** —
corrected from "risk R-a", which is T11's risk; three of the four copies of
this note cited the wrong criterion, rre F12).

**Breaking, deliberately.** Job parameters used to be the whole body (HTTP) or
the `kwargs` key (Lambda); they are now under `arguments`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from functualize_lambda import LambdaAdapter, _envelope

from functualize._primitives.run_store import RunStore
from functualize.app.core import FunctualizeApp

_SURFACE = "lambda"


def test_lambda_request_records_project_defaults_without_wire_tag_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wire cannot set run tags; the project's defaults label the run.

    This test used to send ``run_tags`` on the event and assert ``200``: the key
    was dropped in silence, which is the defect the event-key refusal removes.
    Now the wire attempt is *refused* and leaves no run behind, and a plain
    event still records the project default.
    """
    project = tmp_path / "lambda"
    project.mkdir()
    (project / ".functualize.toml").write_text('[run]\ntags = ["door:lambda"]\n')
    monkeypatch.chdir(project)
    app = FunctualizeApp("lambda")

    def greet() -> str:
        return "hello"

    app.register_dynamic_job("greet", greet)
    adapter = LambdaAdapter()
    adapter(app)
    store = RunStore(app.execution_engine._state_store().substrate)

    refused = adapter.run({"job": "greet", "run_tags": {"door": "wire"}}, None)
    assert refused["statusCode"] == 400
    assert refused["status"] == "Invalid"
    assert "'run_tags'" in refused["error"]
    assert list(store.run_ids()) == [], "a refused event must not start a run"

    response = adapter.run({"job": "greet"}, None)

    assert response["statusCode"] == 200
    records = [store.get_run(run_id) for run_id in store.run_ids()]
    assert [record["run_tags"] for record in records if record] == [{"door": "lambda"}]


def _greeting_app() -> tuple[LambdaAdapter, list[str]]:
    """A real app with ``greet(name="World")``, recording every call it receives."""
    calls: list[str] = []
    app = FunctualizeApp("lambda-keys")

    def greet(name: str = "World") -> str:
        calls.append(name)
        return f"Hello, {name}!"

    app.register_dynamic_job("greet", greet)
    adapter = LambdaAdapter()
    adapter(app)
    return adapter, calls


_ACCEPTED = "Accepted keys: arguments, force, group_option_values, job, scope_id."


class TestAnUnknownEventKeyIsRefused:
    """The legacy ``kwargs`` event used to answer ``200`` and run the defaults.

    ``{"job": "greet", "kwargs": {"name": "Old"}}`` returned ``200 Success`` with
    ``Hello, World!``: the parser never read ``kwargs``, so the caller's value
    was dropped and nothing said so. A refusal is the honest answer; it has the
    shape the engine already gives an unknown *argument*.
    """

    def test_the_legacy_kwargs_event_is_refused_and_names_arguments(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        adapter, calls = _greeting_app()

        response = adapter.run({"job": "greet", "kwargs": {"name": "Old"}}, None)

        assert response == {
            "statusCode": 400,
            "status": "Invalid",
            "body": None,
            "error": (
                "Unknown event key 'kwargs'. Job arguments go under 'arguments', "
                'for example {"job": "greet", "arguments": {...}}. ' + _ACCEPTED
            ),
        }
        assert calls == [], "the job must not run on a refused event"

    def test_the_thin_handler_refuses_it_too(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        adapter, calls = _greeting_app()
        handler = adapter.make_handler("greet")

        refused = handler({"kwargs": {"name": "Old"}}, None)

        assert refused["statusCode"] == 400
        assert refused["status"] == "Invalid"
        assert refused["body"] is None
        assert "'kwargs'" in refused["error"]
        assert '{"job": "greet", "arguments": {...}}' in refused["error"]
        assert calls == []

    def test_the_documented_envelope_still_runs_on_both_handlers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        adapter, calls = _greeting_app()

        fat = adapter.run({"job": "greet", "arguments": {"name": "New"}}, None)
        thin = adapter.make_handler("greet")(
            {"job": "greet", "arguments": {"name": "Thin"}}, None
        )

        assert (fat["statusCode"], fat["body"]) == (200, "Hello, New!")
        assert (thin["statusCode"], thin["body"]) == (200, "Hello, Thin!")
        assert calls == ["New", "Thin"]

    def test_every_unknown_key_is_named_sorted(self, fake_app: Any) -> None:
        adapter = LambdaAdapter()
        adapter(fake_app)

        response = adapter.run(
            {"job": "deploy", "run_tags": {}, "argumnets": {"target": "prod"}}, None
        )

        assert response["statusCode"] == 400
        assert response["error"].startswith(
            "Unknown event keys 'argumnets', 'run_tags'. "
        )
        assert response["error"].endswith(_ACCEPTED)
        assert not hasattr(fake_app, "last_request"), "nothing reached execute()"

    @pytest.mark.parametrize("shape", ["fat", "thin"])
    def test_every_envelope_field_is_accepted_and_reaches_the_request(
        self, fake_app: Any, shape: str
    ) -> None:
        """The allow-list restates the parser's fields; this pins the two together.

        A field the shared parser reads but the allow-list lacks would be
        refused here — loudly, but wrongly — so every parser field is sent
        through both handlers at once.
        """
        adapter = LambdaAdapter()
        adapter(fake_app)
        event = {
            "job": "deploy",
            "arguments": {"target": "prod"},
            "group_option_values": {"env": "stg"},
            "scope_id": "run-42",
            "force": True,
        }

        if shape == "fat":
            response = adapter.run(event, None)
        else:
            response = adapter.make_handler("deploy")(event, None)

        assert response["statusCode"] == 200
        request = fake_app.last_request
        assert request.kwargs == {"target": "prod"}
        assert request.group_option_values == {"env": "stg"}
        assert request.workflow_scope_id == "run-42"
        assert request.force is True

    @pytest.mark.parametrize("shape", ["fat", "thin"])
    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("arguments", "not-an-object"),
            ("arguments", [1, 2, 3]),
            ("group_option_values", 7),
            ("scope_id", 42),
            # Falsey wrong types. The shared parser reads `payload.get(field) or
            # {}` / `or None` before checking the type, so these used to pass as
            # "absent" and run the job with its defaults: 200 Success, the
            # caller's malformed event answered as if it were well formed.
            ("arguments", []),
            ("arguments", 0),
            ("arguments", False),
            ("arguments", ""),
            ("group_option_values", []),
            ("group_option_values", 0),
            ("group_option_values", False),
            ("group_option_values", ""),
            ("scope_id", 0),
            ("scope_id", False),
        ],
    )
    def test_a_wrong_typed_field_is_the_callers_fault(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        field: str,
        value: Any,
        shape: str,
    ) -> None:
        """It used to be a ``500`` — a server fault — for a fault in the event.

        Driven through a real app on both handler shapes, because the falsey
        rows did not fail with the wrong status: they *succeeded*, and only a
        job that records its calls can show that it never ran.
        """
        monkeypatch.chdir(tmp_path)
        adapter, calls = _greeting_app()
        event = {"job": "greet", field: value}

        if shape == "fat":
            response = adapter.run(event, None)
        else:
            response = adapter.make_handler("greet")(event, None)

        assert response["statusCode"] == 400
        assert response["status"] == "Invalid"
        assert response["body"] is None
        assert f"'{field}'" in response["error"]
        assert calls == [], "the job must not run on a malformed event"

    @pytest.mark.parametrize("field", ["arguments", "group_option_values", "scope_id"])
    def test_a_null_field_is_read_as_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
    ) -> None:
        """JSON ``null`` for an optional field means "not given", as it always did.

        This is the one falsey value the parser treats as absence by contract
        (``scope_id`` has always accepted it), so the type check must not
        swallow it along with ``[]`` and ``0``.
        """
        monkeypatch.chdir(tmp_path)
        adapter, calls = _greeting_app()

        response = adapter.run({"job": "greet", field: None}, None)

        assert (response["statusCode"], response["body"]) == (200, "Hello, World!")
        assert calls == ["World"]

    def test_a_failure_inside_the_run_is_still_a_500(self, failing_app: Any) -> None:
        adapter = LambdaAdapter()
        adapter(failing_app)

        response = adapter.run({"job": "deploy", "arguments": {}}, None)

        assert response == {"statusCode": 500, "body": "deploy failed"}


class TestJobArgumentsAreNested:
    def test_arguments_reach_the_job_as_kwargs(self) -> None:
        request = _envelope({"arguments": {"target": "prod"}}, "deploy")

        assert request.kwargs == {"target": "prod"}
        assert request.job_name == "deploy"
        assert request.surface == _SURFACE

    def test_an_empty_body_is_an_empty_call(self) -> None:
        request = _envelope({}, "deploy")

        assert request.kwargs == {}
        assert request.group_option_values is None
        assert request.workflow_scope_id is None
        assert request.force is False


class TestAControlInputCannotArriveAsAnArgument:
    """AC-9 — the whole reason for the nesting."""

    def test_a_job_parameter_named_scope_id_stays_an_argument(self) -> None:
        request = _envelope(
            {"arguments": {"scope_id": "a-job-argument"}, "scope_id": "the-real-scope"},
            "deploy",
        )

        assert request.kwargs == {"scope_id": "a-job-argument"}
        assert request.workflow_scope_id == "the-real-scope"

    def test_a_bare_scope_id_at_the_top_addresses_a_scope_not_the_job(self) -> None:
        """The old flat shape read this as a job argument; now it is a control input.

        Both readings are defensible in isolation. What is not defensible is a
        body where the *caller* decides which one it gets by choosing a key
        name — that is the accidental channel this envelope removes.
        """
        request = _envelope({"scope_id": "run-42"}, "deploy")

        assert request.workflow_scope_id == "run-42"
        assert request.kwargs == {}

    def test_group_options_do_not_leak_into_the_job(self) -> None:
        request = _envelope(
            {"arguments": {"target": "prod"}, "group_option_values": {"env": "stg"}},
            "deploy",
        )

        assert request.kwargs == {"target": "prod"}
        assert request.group_option_values == {"env": "stg"}

    def test_force_is_a_control_input_too(self) -> None:
        request = _envelope({"arguments": {}, "force": True}, "deploy")

        assert request.force is True
        assert request.kwargs == {}


class TestAGatedWorkflowCanBeResumedOverTheWire:
    """AC-6 — the story D-6 recorded as impossible.

    Start a gated workflow, read the scope id back, answer the gate, send the
    same id again. It was impossible not because the engine could not do it but
    because **the wire had no field to put the id in**: the body was the job's
    arguments and nothing else. These assert the field exists and round-trips;
    the engine half is covered by the workflow suites.
    """

    def test_a_scope_id_sent_back_addresses_the_same_scope(self) -> None:
        started = _envelope({"arguments": {"city": "Tokyo"}}, "trip-planner")
        assert started.workflow_scope_id is None, "a first run names no scope"

        resumed = _envelope(
            {"arguments": {"city": "Tokyo"}, "scope_id": "trip-1"}, "trip-planner"
        )

        assert resumed.workflow_scope_id == "trip-1"
        assert resumed.kwargs == started.kwargs, (
            "resuming must not change what the job is asked to do"
        )


class TestAMalformedEnvelopeIsRefused:
    @pytest.mark.parametrize(
        "payload",
        [
            {"arguments": "not-an-object"},
            {"arguments": [1, 2, 3]},
            {"group_option_values": "not-an-object"},
            {"scope_id": 42},
        ],
    )
    def test_it_raises_rather_than_guessing(self, payload: dict[str, Any]) -> None:
        with pytest.raises(ValueError):
            _envelope(payload, "deploy")


class TestLambdaWireHasNoCollectorOrTty:
    """D28: Lambda ingress rejects unknown collector keys and runs collector-free."""

    def test_spoofed_input_collector_is_refused_and_valid_event_has_no_collector(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".functualize").mkdir()

        with pytest.raises(ValueError, match="input_collector"):
            _envelope({"arguments": {}, "input_collector": "spoofed"}, "greet")

        adapter, calls = _greeting_app()
        engine = adapter._app.execution_engine
        assert engine is not None
        seen_collectors: list[Any] = []
        orig_run = engine.run

        def spy_run(request: Any, *args: Any, **kwargs: Any) -> Any:
            seen_collectors.append(request.input_collector)
            return orig_run(request, *args, **kwargs)

        monkeypatch.setattr(engine, "run", spy_run)
        monkeypatch.setattr(
            "functualize.app.utils.terminal_available",
            lambda: (_ for _ in ()).throw(AssertionError("Lambda must not probe TTY")),
        )
        import getpass

        monkeypatch.setattr(
            getpass,
            "getpass",
            lambda *_a, **_kw: (_ for _ in ()).throw(
                AssertionError("Lambda must not call getpass")
            ),
        )

        refused = adapter.run({"job": "greet", "input_collector": "spoofed"}, None)
        assert refused["statusCode"] == 400
        assert refused["status"] == "Invalid"
        assert "'input_collector'" in refused["error"]
        assert calls == []

        ok = adapter.run({"job": "greet"}, None)
        assert ok["statusCode"] == 200
        assert calls == ["World"]
        assert seen_collectors == [None]
