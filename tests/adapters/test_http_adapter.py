"""Unit tests for HttpAdapter, HttpServerPlugin, and HttpServerCore (Task 17.3).

Tests the core logic (route building, request handling) without actually
starting a server. Uses a mock FunctualizeApp to isolate adapter behavior.

# Feature: unified-architecture-redesign, Task 17.3
"""

from __future__ import annotations

import asyncio
import datetime
import enum
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from functualize_http import HttpAdapter, HttpServerCore, HttpServerPlugin
from pydantic import BaseModel

from functualize.app.adapters import AdapterPlugin
from functualize.app.core import FunctualizeApp
from functualize.types import RunStatus


class HostReport(BaseModel):
    """A model a test job returns."""

    host: str
    free_gb: int


class Colour(enum.Enum):
    RED = "red"


@dataclass(frozen=True)
class MachineStatus:
    """A dataclass a test job returns, with a date and an enum."""

    host: str
    when: datetime.date
    colour: Colour


class _OpaqueThing:
    """An object the JSON-safe rule cannot convert."""

    def __str__(self) -> str:
        return "opaque-thing-repr"


def _sole_request(app):
    """The single RunRequest the door handed to the facade."""
    app.execute.assert_called_once()
    (request,), kwargs = app.execute.call_args
    assert not kwargs, f"a door must pass only the request, got {kwargs}"
    return request


# =============================================================================
# Helpers / Fixtures
# =============================================================================


@dataclass(frozen=True)
class FakeJobDescriptor:
    """Minimal job descriptor for testing."""

    name: str
    group: str | None = None
    docstring: str | None = None
    module_path: str = "<test>"
    source_file: str = "<test>"
    source_mtime: float = 0.0
    content_hash: str = ""
    config_fields: list[Any] = field(default_factory=list)
    dependencies: dict[str, Any] = field(default_factory=dict)
    metadata: Any = None


# `status` carries a real `RunStatus`, not a look-alike. A fake that mistypes
# the field under test is how the adapter could report 200 for every outcome
# with a green suite: `result.status` was never read, and nothing here could
# have noticed. See remote-source-activation/4.2.


@dataclass(frozen=True)
class FakeJobResult:
    """Minimal job result for testing."""

    status: RunStatus
    duration_ms: float
    return_value: Any
    exception: BaseException | None = None
    job_name: str = "test-job"
    metadata: dict[str, Any] = field(default_factory=dict)


def make_mock_app(
    jobs: list[FakeJobDescriptor] | None = None,
    execute_result: FakeJobResult | None = None,
    execute_side_effect: Exception | None = None,
) -> MagicMock:
    """Create a mock FunctualizeApp with configurable jobs and execution."""
    app = MagicMock()
    app.get_jobs.return_value = jobs or []

    def get_job(name: str) -> FakeJobDescriptor | None:
        for j in jobs or []:
            if j.name == name:
                return j
        return None

    app.get_job.side_effect = get_job

    if execute_side_effect:
        app.execute.side_effect = execute_side_effect
    elif execute_result:
        app.execute.return_value = execute_result
    else:
        app.execute.return_value = FakeJobResult(
            status=RunStatus.SUCCESS,
            duration_ms=42.0,
            return_value=None,
        )

    app.extensions.register_plugin_command = MagicMock()
    app.extensions.get_plugin_commands.return_value = []

    return app


# =============================================================================
# Unit Tests: HttpAdapter Protocol Compliance
# =============================================================================


class TestHttpAdapterProtocol:
    """Verify HttpAdapter satisfies the AdapterPlugin Protocol."""

    def test_satisfies_adapter_protocol(self):
        """HttpAdapter passes isinstance check for AdapterPlugin."""
        adapter = HttpAdapter()
        assert isinstance(adapter, AdapterPlugin)

    def test_adapter_type_is_http(self):
        """HttpAdapter.adapter_type is 'http'."""
        adapter = HttpAdapter()
        assert adapter.adapter_type == "http"

    def test_has_required_fields(self):
        """HttpAdapter has name, version, description, adapter_type."""
        adapter = HttpAdapter()
        assert adapter.name == "functualize-http"
        assert adapter.version == "1.0.0"
        assert (
            adapter.description
            == "HTTP delivery adapter plugin for functualize using asyncio"
        )
        assert adapter.adapter_type == "http"

    def test_call_stores_app_reference(self):
        """__call__(app) stores the app and creates HttpServerCore."""
        adapter = HttpAdapter()
        mock_app = make_mock_app()
        adapter(mock_app)
        assert adapter._app is mock_app
        assert adapter._core is not None

    def test_run_raises_if_not_initialized(self):
        """run() raises RuntimeError if __call__ was not invoked first."""
        adapter = HttpAdapter()
        with pytest.raises(RuntimeError, match="called before __call__"):
            adapter.run()

    def test_shutdown_no_op_when_no_server(self):
        """shutdown() does not raise when no server is running."""
        adapter = HttpAdapter()
        adapter.shutdown()  # Should not raise


# =============================================================================
# Unit Tests: HttpServerCore Route Building
# =============================================================================


class TestHttpServerCoreRouteBuilding:
    """Test route building logic in HttpServerCore."""

    def test_build_routes_empty_when_no_jobs(self):
        """build_routes() returns empty dict when no jobs registered."""
        app = make_mock_app(jobs=[])
        core = HttpServerCore(app)
        routes = core.build_routes()
        assert routes == {}

    def test_build_routes_maps_jobs_to_post_endpoints(self):
        """Each job maps to POST /jobs/{name}/execute."""
        jobs = [
            FakeJobDescriptor(name="deploy"),
            FakeJobDescriptor(name="test"),
            FakeJobDescriptor(name="build"),
        ]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)
        routes = core.build_routes()

        assert "/jobs/deploy/execute" in routes
        assert "/jobs/test/execute" in routes
        assert "/jobs/build/execute" in routes

        for _path, route_info in routes.items():
            assert route_info["method"] == "POST"

    def test_build_routes_includes_job_name_in_info(self):
        """Route info contains the job_name for dispatching."""
        jobs = [FakeJobDescriptor(name="migrate")]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)
        routes = core.build_routes()

        assert routes["/jobs/migrate/execute"]["job_name"] == "migrate"


# =============================================================================
# Unit Tests: HttpServerCore Request Handling
# =============================================================================


class TestHttpServerCoreRequestHandling:
    """Test request handling logic in HttpServerCore."""

    def test_health_endpoint(self):
        """GET /health returns 200 with healthy status."""
        app = make_mock_app()
        core = HttpServerCore(app)

        status, body = asyncio.run(core.handle_request("GET", "/health", b""))
        assert status == 200
        assert body == {"status": "healthy"}

    def test_list_jobs_endpoint(self):
        """GET /jobs returns list of registered jobs."""
        jobs = [
            FakeJobDescriptor(name="deploy", group="ops", docstring="Deploy stuff"),
            FakeJobDescriptor(name="test", group=None, docstring=None),
        ]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)

        status, body = asyncio.run(core.handle_request("GET", "/jobs", b""))
        assert status == 200
        assert len(body["jobs"]) == 2
        assert body["jobs"][0]["name"] == "deploy"
        assert body["jobs"][0]["group"] == "ops"
        assert body["jobs"][0]["docstring"] == "Deploy stuff"
        assert body["jobs"][1]["name"] == "test"
        assert body["jobs"][1]["group"] is None

    def test_execute_job_success(self):
        """POST /jobs/{name}/execute with valid job returns 200."""
        jobs = [FakeJobDescriptor(name="deploy")]
        result = FakeJobResult(
            status=RunStatus.SUCCESS,
            duration_ms=123.4,
            return_value={"deployed": True},
            job_name="deploy",
        )
        app = make_mock_app(jobs=jobs, execute_result=result)
        core = HttpServerCore(app)

        body = json.dumps({"arguments": {"env": "prod"}}).encode()
        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/deploy/execute", body)
        )

        assert status == 200
        # `RunStatus.SUCCESS.value` is "Success". The old fake carried a
        # look-alike whose `.value` was lowercase, so this assertion was
        # documenting the fake rather than the wire.
        assert response["status"] == "Success"
        assert response["duration_ms"] == 123.4
        assert response["return_value"] == {"deployed": True}
        # The door now hands over one RunRequest (run-request-entry T7); the
        # body's keys are its kwargs, and the surface names the door.
        request = _sole_request(app)
        assert request.job_name == "deploy"
        assert request.surface == "http"
        assert dict(request.kwargs) == {"env": "prod"}

    def test_execute_job_with_empty_body(self):
        """POST /jobs/{name}/execute with empty body passes no kwargs."""
        jobs = [FakeJobDescriptor(name="test")]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)

        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/test/execute", b"")
        )

        assert status == 200
        request = _sole_request(app)
        assert request.job_name == "test"
        assert request.surface == "http"
        assert dict(request.kwargs) == {}

    def test_execute_job_not_found(self):
        """POST /jobs/{name}/execute for unknown job returns 404."""
        app = make_mock_app(jobs=[])
        core = HttpServerCore(app)

        body = json.dumps({}).encode()
        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/unknown/execute", body)
        )

        assert status == 404
        assert "not found" in response["error"].lower()

    def test_execute_job_invalid_json(self):
        """POST with invalid JSON body returns 400."""
        jobs = [FakeJobDescriptor(name="deploy")]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)

        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/deploy/execute", b"not json{")
        )

        assert status == 400
        assert "Invalid JSON" in response["error"]

    def test_execute_job_non_object_body(self):
        """POST with JSON array body (not object) returns 400."""
        jobs = [FakeJobDescriptor(name="deploy")]
        app = make_mock_app(jobs=jobs)
        core = HttpServerCore(app)

        body = json.dumps([1, 2, 3]).encode()
        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/deploy/execute", body)
        )

        assert status == 400
        assert "must be a JSON object" in response["error"]

    def test_execute_job_raises_exception(self):
        """Execution error returns 500 with error message."""
        jobs = [FakeJobDescriptor(name="fail")]
        app = make_mock_app(
            jobs=jobs,
            execute_side_effect=RuntimeError("Boom!"),
        )
        core = HttpServerCore(app)

        body = json.dumps({}).encode()
        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/fail/execute", body)
        )

        assert status == 500
        assert "Boom!" in response["error"]

    def test_unknown_path_returns_404(self):
        """Request to unknown path returns 404."""
        app = make_mock_app()
        core = HttpServerCore(app)

        status, response = asyncio.run(core.handle_request("GET", "/unknown", b""))

        assert status == 404
        assert response["path"] == "/unknown"

    def test_post_to_health_returns_404(self):
        """POST to /health (wrong method) returns 404."""
        app = make_mock_app()
        core = HttpServerCore(app)

        status, response = asyncio.run(core.handle_request("POST", "/health", b""))

        assert status == 404


class TestHttpServerCoreReturnValues:
    """What ``return_value`` reads on the HTTP wire — through the real door.

    The old rows here called the serializer directly against a fake with
    plain values, which is how a model became ``"host='db1' free_gb=42"`` on
    the wire with a green suite: the stand-in could only produce what the
    tests already assumed. These rows run a real ``FunctualizeApp`` with
    dynamically registered jobs through ``HttpServerCore.handle_request``
    (feature: adapter-result-fidelity, spec AC-1); the rule itself is
    ``functualize.types.json_safe``, row-tested in
    ``tests/types/test_return_wire.py``.
    """

    @pytest.fixture
    def project_app(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        project = tmp_path / "http-fidelity"
        project.mkdir()
        (project / ".functualize.toml").write_text("[run]\n")
        monkeypatch.chdir(project)
        app = FunctualizeApp("http-fidelity")

        def model_report(host: str) -> HostReport:
            return HostReport(host=host, free_gb=42)

        def nested_reports(host: str) -> dict:
            return {"reports": [HostReport(host=host, free_gb=42)]}

        def machine_log(host: str) -> MachineStatus:
            return MachineStatus(
                host=host,
                when=datetime.date(2026, 12, 23),
                colour=Colour.RED,
            )

        def plain(host: str) -> dict:
            return {"host": host, "count": 2, "items": [1, "two", None]}

        def opaque(host: str):
            return _OpaqueThing()

        for name, fn in [
            ("model_report", model_report),
            ("nested_reports", nested_reports),
            ("machine_log", machine_log),
            ("plain", plain),
            ("opaque", opaque),
        ]:
            app.register_dynamic_job(name, fn)
        return app

    def _execute(self, app, job: str) -> dict[str, Any]:
        status, body = asyncio.run(
            HttpServerCore(app).handle_request(
                "POST",
                f"/jobs/{job}/execute",
                json.dumps({"arguments": {"host": "db1"}}).encode(),
            )
        )
        assert status == 200
        assert body["status"] == "Success"
        return body

    def test_a_model_arrives_as_its_fields(self, project_app):
        body = self._execute(project_app, "model_report")
        assert body["return_value"] == {"host": "db1", "free_gb": 42}

    def test_a_model_nested_in_a_list_in_a_dict_converts(self, project_app):
        body = self._execute(project_app, "nested_reports")
        assert body["return_value"] == {
            "reports": [{"host": "db1", "free_gb": 42}]
        }

    def test_a_dataclass_with_a_date_and_an_enum_arrives_json_safe(
        self, project_app
    ):
        body = self._execute(project_app, "machine_log")
        assert body["return_value"] == {
            "host": "db1",
            "when": "2026-12-23",
            "colour": "red",
        }

    def test_plain_values_are_unchanged(self, project_app):
        body = self._execute(project_app, "plain")
        assert body["return_value"] == {
            "host": "db1",
            "count": 2,
            "items": [1, "two", None],
        }

    def test_an_unconvertible_object_still_answers_as_str(self, project_app):
        body = self._execute(project_app, "opaque")
        assert body["return_value"] == str(_OpaqueThing())

    def test_the_response_is_json_encodable(self, project_app):
        body = self._execute(project_app, "model_report")
        json.dumps(body)  # must not raise

    def test_none_value_serializes_to_none(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        project = tmp_path / "http-none"
        project.mkdir()
        (project / ".functualize.toml").write_text("[run]\n")
        monkeypatch.chdir(project)
        app = FunctualizeApp("http-none")

        def nothing() -> None:
            return None

        app.register_dynamic_job("nothing", nothing)
        status, body = asyncio.run(
            HttpServerCore(app).handle_request(
                "POST", "/jobs/nothing/execute", b""
            )
        )
        assert status == 200
        assert body["return_value"] is None


# =============================================================================
# Unit Tests: HttpServerPlugin
# =============================================================================


class TestHttpServerPlugin:
    """Test HttpServerPlugin registers serve command."""

    def test_plugin_registers_serve_command(self):
        """Plugin registers 'serve' command via register_plugin_command."""
        app = make_mock_app()
        plugin = HttpServerPlugin()
        plugin(app)

        app.extensions.register_plugin_command.assert_called_once()
        call_args = app.extensions.register_plugin_command.call_args
        assert call_args.kwargs.get("name") or call_args[0][0] == "serve"

    def test_plugin_stores_app_reference(self):
        """Plugin stores the app reference."""
        app = make_mock_app()
        plugin = HttpServerPlugin()
        plugin(app)
        assert plugin._app is app

    def test_plugin_creates_core(self):
        """Plugin creates an HttpServerCore instance."""
        app = make_mock_app()
        plugin = HttpServerPlugin()
        plugin(app)
        assert plugin._core is not None
        assert isinstance(plugin._core, HttpServerCore)

    def test_plugin_is_not_adapter(self):
        """HttpServerPlugin is NOT an AdapterPlugin (no run/shutdown/adapter_type)."""
        plugin = HttpServerPlugin()
        assert not isinstance(plugin, AdapterPlugin)

    def test_plugin_has_name_and_version(self):
        """Plugin has identifying metadata."""
        plugin = HttpServerPlugin()
        assert plugin.name == "functualize-http-server"
        assert plugin.version == "1.0.0"


# =============================================================================
# Unit Tests: Async-to-Sync Bridging
# =============================================================================


class TestAsyncToSyncBridging:
    """Test that kernel execution is properly bridged to async context."""

    def test_execute_calls_app_execute_via_thread(self):
        """Job execution goes through app.execute() (sync call in thread)."""
        jobs = [FakeJobDescriptor(name="sync-job")]
        result = FakeJobResult(
            status=RunStatus.SUCCESS,
            duration_ms=10.0,
            return_value="done",
            job_name="sync-job",
        )
        app = make_mock_app(jobs=jobs, execute_result=result)
        core = HttpServerCore(app)

        body = json.dumps({"arguments": {"x": 1}}).encode()
        status, response = asyncio.run(
            core.handle_request("POST", "/jobs/sync-job/execute", body)
        )

        assert status == 200
        assert response["return_value"] == "done"
        # Verify app.execute was called (proving async-to-sync bridge worked)
        request = _sole_request(app)
        assert request.job_name == "sync-job"
        assert dict(request.kwargs) == {"x": 1}


# =============================================================================
# Unit Tests: HttpServerCore shared usage
# =============================================================================


class TestHttpServerCoreShared:
    """Verify that both HttpAdapter and HttpServerPlugin use HttpServerCore."""

    def test_adapter_and_plugin_use_same_core_class(self):
        """Both HttpAdapter and HttpServerPlugin create HttpServerCore instances."""
        app = make_mock_app()

        adapter = HttpAdapter()
        adapter(app)

        plugin = HttpServerPlugin()
        plugin(app)

        assert isinstance(adapter._core, HttpServerCore)
        assert isinstance(plugin._core, HttpServerCore)

    def test_core_accepts_functualize_app(self):
        """HttpServerCore accepts a FunctualizeApp-like object."""
        app = make_mock_app()
        core = HttpServerCore(app)
        assert core._app is app
