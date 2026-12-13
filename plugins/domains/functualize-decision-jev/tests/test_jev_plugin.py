"""The plugin's boot path: ``[jev]`` resolved through the chain, on a real app.

Each test boots a ``FunctualizeApp`` in its own project directory, so the
installed ``jev`` entry point, the configuration chain and the plugin's
``APP_READY`` hook all run for real. Where a request is sent, it goes through
the real provider and ``UrllibTransport`` to a stub on the loopback interface
that records what it received, so the ``Authorization`` header is observed on
the wire rather than inferred.

A sentinel key stands in for a real one: a leak is a string search away.
"""

from __future__ import annotations

import json
import logging
import threading
import warnings
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal

import pytest
from functualize_decision_jev import JevConfig
from pydantic import BaseModel

from functualize._app.state import AppState
from functualize.app import FunctualizeApp
from functualize.job import RunStatus
from functualize.types import RunRequest
from functualize.workflow import (
    END,
    ChoiceDecision,
    Edge,
    FromStep,
    Gate,
    Step,
    workflow,
)

#: A credential no real account has.
_SENTINEL = "sk-sentinel-5be1d0a2-never-print-me"
_LOGGER = "functualize_decision_jev"
_SCOPE = "parcel-1"

_ACCEPTED = json.dumps(
    {
        "answers": {
            "decision": {
                "choice": "shipping",
                "confidence": 0.9,
                "probabilities": {"shipping": 0.9, "human_review": 0.1},
                "type": "choice",
            }
        },
        "model": "jev-1.13-free",
        "usage": {"input_tokens": 321, "output_tokens": 33},
    }
)


class RouteChoice(BaseModel):
    route: Literal["shipping", "human_review"]


@dataclass
class Stub:
    """A Jev endpoint on the loopback interface that records each request."""

    url: str
    received: list[dict[str, str]] = field(default_factory=list)


@contextmanager
def _stub_endpoint(body: str) -> Iterator[Stub]:
    stub = Stub(url="")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            stub.received.append({k.lower(): v for k, v in self.headers.items()})
            payload = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        stub.url = f"http://127.0.0.1:{server.server_address[1]}/v1/systemone"
        yield stub
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    """A fresh project, home and state root per test."""
    home = tmp_path / "home"
    for name, sub in (
        ("HOME", ""),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        path = home / sub if sub else home
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(path))
    project = tmp_path / "project"
    (project / ".functualize").mkdir(parents=True)
    monkeypatch.chdir(project)
    AppState.reset()
    yield project
    AppState.reset()


def _boot() -> FunctualizeApp:
    app = FunctualizeApp(name="parcel-desk")

    def intake() -> str:
        return "Where is my parcel? It was due on Monday."

    def ship() -> str:
        return "shipped"

    @workflow(
        steps=[
            Step("intake"),
            Gate(
                name="route",
                awaits=RouteChoice,
                decide=ChoiceDecision(
                    field="route",
                    instructions="Route this request.",
                    options={
                        "shipping": "the parcel's journey",
                        "human_review": "a person should look",
                    },
                    state=FromStep("intake"),
                    accept_at=0.70,
                    min_margin=0.10,
                ),
            ),
            Step("ship"),
        ],
        edges=[Edge("intake", "route"), Edge("route", "ship"), Edge("ship", END)],
    )
    def parcel() -> str:
        return "routed"

    app.register_dynamic_job("intake", intake)
    app.register_dynamic_job("ship", ship)
    app.register_dynamic_job("parcel", parcel)
    return app


def _run(app: FunctualizeApp) -> Any:
    return app.execute(
        RunRequest(job_name="parcel", surface="app.execute", workflow_scope_id=_SCOPE)
    )


def _provider(app: FunctualizeApp) -> Any:
    """The provider the plugin registered, the way the core e2e test reaches it."""
    return app._gate_registry.get_strategy("decision")._provider


def _jev_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(_LOGGER) and record.levelno >= logging.WARNING
    ]


def _assert_no_sentinel(
    caplog: pytest.LogCaptureFixture,
    caught: list[warnings.WarningMessage],
    *texts: str,
) -> None:
    """(e): the key appears in no log, warning, exception text or ``repr``."""
    assert _SENTINEL not in caplog.text
    assert all(_SENTINEL not in str(item.message) for item in caught)
    assert all(_SENTINEL not in text for text in texts)


def test_a_key_in_the_environment_is_sent_and_the_endpoint_kept(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """(a) ``JEV_API_KEY`` is the bearer; ``JEV_ENDPOINT`` stays; no warning."""
    caplog.set_level(logging.WARNING)
    with (
        _stub_endpoint(_ACCEPTED) as stub,
        warnings.catch_warnings(record=True) as caught,
    ):
        warnings.simplefilter("always")
        monkeypatch.setenv("JEV_API_KEY", _SENTINEL)
        monkeypatch.setenv("JEV_ENDPOINT", stub.url)
        app = _boot()

        result = _run(app)
        provider = _provider(app)

    assert result.status is RunStatus.SUCCESS
    assert provider._config.endpoint == stub.url
    assert [request["authorization"] for request in stub.received] == [
        f"Bearer {_SENTINEL}"
    ]
    assert _jev_warnings(caplog) == []
    _assert_no_sentinel(
        caplog, caught, repr(provider), repr(provider._config), str(result.metadata)
    )


def test_without_a_key_the_gate_records_not_configured(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """(b) No ``JEV_API_KEY``: the refusal names it and nothing is sent."""
    caplog.set_level(logging.WARNING)
    with _stub_endpoint(_ACCEPTED) as stub:
        app = _boot()
        result = _run(app)

    assert result.status is RunStatus.BLOCKED
    assert (
        "jev not_configured: JEV_API_KEY is not set"
        in (result.metadata["blocked_reason"])
    )
    assert stub.received == []
    assert _jev_warnings(caplog) == []


def test_unknown_keys_change_nothing_and_say_nothing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    _project: Path,
) -> None:
    """(c) A stray ``JEV_*`` and a file typo leave the configured endpoint.

    The section is written to ``config.base.toml``: plugin sections resolve
    from the job configuration files, not from ``.functualize.toml``.
    """
    caplog.set_level(logging.WARNING)
    configured = "http://127.0.0.1:9/v1/systemone"
    (_project / "config.base.toml").write_text(
        f'[jev]\nendpoint = "{configured}"\nendpiont = "typo"\n'
    )
    monkeypatch.setenv("JEV_FOO", "x")
    monkeypatch.setenv("JEV_API_KEY", _SENTINEL)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        app = _boot()
        provider = _provider(app)

    assert provider._config.endpoint == configured
    assert provider._config.api_key is not None
    assert _jev_warnings(caplog) == []
    _assert_no_sentinel(caplog, caught, repr(provider), repr(provider._config))


def test_an_unusable_timeout_falls_back_and_names_only_the_field(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """(d) One warning naming ``timeout_seconds``; no value, no key, defaults."""
    caplog.set_level(logging.WARNING)
    monkeypatch.setenv("JEV_TIMEOUT_SECONDS", "soon")
    monkeypatch.setenv("JEV_API_KEY", _SENTINEL)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        app = _boot()
        provider = _provider(app)

    (warning,) = _jev_warnings(caplog)
    assert "timeout_seconds" in warning
    assert "soon" not in warning
    assert provider._config == JevConfig()
    _assert_no_sentinel(caplog, caught, repr(provider), repr(provider._config))
