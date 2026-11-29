"""`ai: AI` and `tasks: Tasks` behave the same through every door.

`contributor/architecture/surface-boundary.md`: injection is about *the
program*, so it must align across `func` and a `FunctualizeApp`. Three doors:

* ``func caps.py <job>`` — single-file dispatch (`_handle_single_file`);
* ``func <job>`` — CWD discovery (`_handle_job`);
* ``FunctualizeApp(...).execute`` — the direct door.

Every door then takes the same path: boot (domain selection -> loader ->
ready hooks -> DI) -> admission -> engine -> job body. The AI job reaches
PydanticAI's ``TestModel`` through ``AI_MODEL=test``, so nothing leaves the
machine.

**Cold and warm.** CWD discovery and the app door write a discovery cache in
``.functualize/``; the warm row runs after a cold run wrote it. Single-file
mode imports the named file explicitly on every run and writes no discovery
cache (measured: ``.functualize/`` holds no ``cache.json`` after it). Its warm
row is a second run, and asserts that absence instead of pretending a cache
was used.

All boots use real entry-point discovery (``installed_plugins``). "Not
installed" hides the distribution from discovery; a second provider is a real
``dist-info`` on ``sys.path`` (fixtures shared with the refusal tests).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from functualize._primitives.cache_format import CACHE_FILENAME
from functualize._primitives.entry_points import clear_entry_point_cache
from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for
from functualize.app.utils import job_input_schema
from tests.integration.test_domain_provider_refusals import (  # noqa: F401 (fixtures)
    install_second,
    uninstall,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

for _module in (
    "functualize_ai",
    "functualize_ai_pydantic",
    "functualize_tasks",
    "functualize_tasks_local",
):
    pytest.importorskip(
        _module, reason="workspace plugins not installed; run `uv sync --all-packages`"
    )

pytestmark = pytest.mark.installed_plugins

_CAPS = """
from functualize_ai import AI
from functualize_tasks import Tasks


def ask(ai: AI) -> str:
    answer = ai.complete("Say something.")
    print(f"answer={answer}")
    return answer


def plan(tasks: Tasks) -> int:
    tasks.add("write the migration")
    count = len(tasks.list())
    print(f"count={count}")
    return count
"""

#: What PydanticAI's `TestModel` answers a plain-text completion with.
TEST_MODEL_ANSWER = "success (no tool calls)"

#: `cli_run` doors. `file` is single-file dispatch and exists on `func` only
#: (reaching a file is about how you reach the program, so it may be
#: `func`-only); `cwd` runs on both `cli_run` surfaces — `func` and an app
#: script's own CLI.
CLI_DOORS = pytest.mark.parametrize("door", ["file", "cwd"])
BOOTS = pytest.mark.parametrize("kind", ["cold", "warm"])


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    (root / "caps.py").write_text(_CAPS, encoding="utf-8")
    monkeypatch.chdir(root)
    # The AI plugin resolves `[ai]` through the chain; the environment rung is
    # the one this test controls. `test` selects PydanticAI's TestModel.
    monkeypatch.setenv("AI_MODEL", "test")
    clear_entry_point_cache()
    yield root
    clear_entry_point_cache()


class _Run:
    """One invocation through a door: exit code and everything it printed."""

    def __init__(self, exit_code: int, output: str) -> None:
        self.exit_code = exit_code
        self.output = output


def _cli(
    request: pytest.FixtureRequest,
    cli_run: Callable[..., Any],
    door: str,
    job: str,
    project: Path,
) -> _Run:
    if door == "file" and request.node.callspec.params.get("cli_run") != "func":
        pytest.skip("single-file dispatch is a `func` door; an app script has none")
    args = ["caps.py", job] if door == "file" else [job]
    result = cli_run(args, cwd=project)
    return _Run(result.exit_code, result.stdout + result.stderr)


def _app(job: str, project: Path) -> _Run:
    app = FunctualizeApp("parity", job_sources=JobSources(directories=[str(project)]))
    run = app.execute(request_for(job))
    if run.status.name == "SUCCESS":
        # The job prints its marker; the direct door reads the return value.
        marker = "answer" if job == "ask" else "count"
        return _Run(0, f"{marker}={run.return_value}")
    return _Run(1, f"{run.status.name}: {run.exception!s}")


def _warm_first(door: str, run: _Run, project: Path) -> None:
    """Check the warm row's first run left the cache state its door implies."""
    assert run.exit_code == 0, run.output
    cache = project / ".functualize" / CACHE_FILENAME
    if door == "file":
        assert not cache.exists(), "single-file mode wrote a discovery cache"
    else:
        assert cache.exists(), f"{door}: the cold run wrote no discovery cache"


class TestInjectionThroughTheCliDoors:
    @CLI_DOORS
    @BOOTS
    def test_ai_reaches_the_test_model(
        self, request, project: Path, cli_run, door: str, kind: str
    ) -> None:
        if kind == "warm":
            _warm_first(door, _cli(request, cli_run, door, "ask", project), project)
        run = _cli(request, cli_run, door, "ask", project)
        assert run.exit_code == 0, run.output
        assert f"answer={TEST_MODEL_ANSWER}" in run.output, run.output

    @CLI_DOORS
    @BOOTS
    def test_tasks_is_injected(
        self, request, project: Path, cli_run, door: str, kind: str
    ) -> None:
        if kind == "warm":
            _warm_first(door, _cli(request, cli_run, door, "plan", project), project)
        run = _cli(request, cli_run, door, "plan", project)
        assert run.exit_code == 0, run.output
        assert "count=" in run.output, run.output


class TestInjectionThroughTheAppDoor:
    @BOOTS
    def test_ai_reaches_the_test_model(self, project: Path, kind: str) -> None:
        if kind == "warm":
            _warm_first("app", _app("ask", project), project)
        run = _app("ask", project)
        assert run.output == f"answer={TEST_MODEL_ANSWER}", run.output

    @BOOTS
    def test_tasks_is_injected(self, project: Path, kind: str) -> None:
        if kind == "warm":
            _warm_first("app", _app("plan", project), project)
        run = _app("plan", project)
        assert run.exit_code == 0 and run.output.startswith("count="), run.output


class TestNeitherParameterIsACallerInput:
    @CLI_DOORS
    @pytest.mark.parametrize(("job", "flag"), [("ask", "--ai"), ("plan", "--tasks")])
    def test_help_offers_no_flag(
        self, request, project: Path, cli_run, door: str, job: str, flag: str
    ) -> None:
        if door == "file" and request.node.callspec.params.get("cli_run") != "func":
            pytest.skip("single-file dispatch is a `func` door")
        args = ["caps.py", job, "--help"] if door == "file" else [job, "--help"]
        result = cli_run(args, cwd=project)
        assert result.exit_code == 0, result.stderr
        assert "Usage" in result.stdout, result.stdout
        assert flag not in result.stdout, result.stdout

    def test_app_schema_names_neither_parameter(self, project: Path) -> None:
        app = FunctualizeApp(
            "parity", job_sources=JobSources(directories=[str(project)])
        )
        for job, param in (("ask", "ai"), ("plan", "tasks")):
            schema = job_input_schema(app.get_job(job))
            assert param not in schema.get("properties", {}), schema
            assert param not in schema.get("required", []), schema


def _configure_pydantic_beside_a_second_provider(project: Path, install) -> None:
    install("functualize.ai_providers", "otherai", "ai-other")
    (project / ".functualize.toml").write_text(
        '[ai]\nprovider = "pydantic"\n', encoding="utf-8"
    )


class TestSelectionThroughEveryDoor:
    @CLI_DOORS
    def test_cli_two_installed_providers_use_the_configured_one(
        self,
        request,
        project: Path,
        cli_run,
        install_second,
        door: str,  # noqa: F811
    ) -> None:
        _configure_pydantic_beside_a_second_provider(project, install_second)
        run = _cli(request, cli_run, door, "ask", project)
        assert run.exit_code == 0, run.output
        assert f"answer={TEST_MODEL_ANSWER}" in run.output, run.output

    def test_app_two_installed_providers_use_the_configured_one(
        self,
        project: Path,
        install_second,  # noqa: F811
    ) -> None:
        _configure_pydantic_beside_a_second_provider(project, install_second)
        run = _app("ask", project)
        assert run.output == f"answer={TEST_MODEL_ANSWER}", run.output

    @CLI_DOORS
    def test_cli_no_provider_exits_nonzero_naming_the_package(
        self,
        request,
        project: Path,
        cli_run,
        uninstall,
        door: str,  # noqa: F811
    ) -> None:
        uninstall("functualize-ai-pydantic")
        run = _cli(request, cli_run, door, "ask", project)
        assert run.exit_code != 0, run.output
        assert "functualize-ai-pydantic" in run.output, run.output

    def test_app_no_provider_is_refused_naming_the_package(
        self,
        project: Path,
        uninstall,  # noqa: F811
    ) -> None:
        uninstall("functualize-ai-pydantic")
        run = _app("ask", project)
        assert run.exit_code != 0, run.output
        assert "functualize-ai-pydantic" in run.output, run.output
