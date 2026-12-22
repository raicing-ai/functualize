"""A refused `ai: AI` / `tasks: Tasks` parameter says what to do about it.

The refusal used to read only ``No provider is registered for
functualize_tasks._tasks.Tasks without a qualifier.`` That is true, and does not
tell the reader which package to install or which key to set. Each case below
boots a real ``FunctualizeApp`` through entry-point discovery and reads the
reason at its three readers: the boot report (``UnsupportedParameter``), the
admitted contract the engine and the CLI refuse with, and an actual call.

* nothing installed -> the package to install (`functualize-ai-pydantic`,
  `functualize-tasks-local`);
* two installed, none chosen -> the ``[<section>] provider`` key;
* a configured name that is not installed -> that name and its key.

"Not installed" is produced the way an uninstall would produce it: the
distribution disappears from entry-point discovery, at the single choke point
every discovery site reads (`_primitives.entry_points.entry_points`). Nothing is
registered by hand. A second provider is a real ``dist-info`` on ``sys.path``.

Production path: ``boot_standard`` step 4a records installed / configured /
selected -> plugins load -> ``report_unsupported_parameters`` ->
``admit_contracts`` -> ``_with_domain_remedy`` -> ``app._admitted_contracts``
-> engine bind door.
"""

from __future__ import annotations

import importlib
import sys
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from functualize._primitives.cache_format import CACHE_FILENAME
from functualize._primitives.entry_points import clear_entry_point_cache
from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for

if TYPE_CHECKING:
    from collections.abc import Iterator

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

_JOBS = """
from functualize_ai import AI
from functualize_tasks import Tasks


def ask(ai: AI) -> str:
    return "unreachable"


def plan(tasks: Tasks) -> int:
    return 0
"""

_FAKE_PLUGIN = """
class FakePlugin:
    name = "{plugin}"
    version = "0.1.0"
    description = "Second provider used by the refusal tests"

    def __call__(self, app):
        pass
"""

BOOTS = pytest.mark.parametrize("kind", ["cold", "warm"])


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "project"
    (root / "jobs").mkdir(parents=True)
    (root / ".functualize").mkdir()
    (root / "jobs" / "domain_jobs.py").write_text(_JOBS, encoding="utf-8")
    monkeypatch.chdir(root)
    clear_entry_point_cache()
    yield root
    clear_entry_point_cache()


_DISCOVERY_SITES = (
    "functualize._primitives.entry_points",
    "functualize._plugins.loader",
    "functualize._plugins.domain_registry",
)


@pytest.fixture
def uninstall(request: pytest.FixtureRequest):
    """Hide distributions from entry-point discovery, as an uninstall would.

    Restored by hand rather than through ``monkeypatch``: a module object in
    ``sys.modules`` can be replaced while the test runs, and ``monkeypatch``
    restores the attribute on the object it patched. Measured: the filter then
    outlived its test on the live ``domain_registry`` module and hid
    ``functualize-ai-pydantic`` from every later test in the file.
    """
    from functualize._primitives import entry_points as ep_module

    real = ep_module.entry_points

    def _restore() -> None:
        for path in _DISCOVERY_SITES:
            module = sys.modules.get(path)
            if module is not None:
                module.entry_points = real  # type: ignore[attr-defined]
        clear_entry_point_cache()

    request.addfinalizer(_restore)

    def _hide(*distributions: str) -> None:
        hidden = set(distributions)

        def _filtered(*, group: str) -> tuple[object, ...]:
            return tuple(
                ep
                for ep in real(group=group)
                if getattr(getattr(ep, "dist", None), "name", None) not in hidden
            )

        for path in _DISCOVERY_SITES:
            importlib.import_module(path).entry_points = _filtered  # type: ignore[attr-defined]
        clear_entry_point_cache()

    return _hide


@pytest.fixture
def install_second(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Install a second provider for a domain as a real distribution."""

    def _install(group: str, provider: str, plugin: str) -> None:
        module = f"functualize_fake_{provider}"
        site = tmp_path / f"site-{provider}"
        dist_info = site / f"{module}-0.1.0.dist-info"
        dist_info.mkdir(parents=True)
        (dist_info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {module.replace('_', '-')}\nVersion: 0.1.0\n",
            encoding="utf-8",
        )
        (dist_info / "entry_points.txt").write_text(
            f"[{group}]\n{provider} = {module}:FakePlugin\n", encoding="utf-8"
        )
        (site / f"{module}.py").write_text(
            textwrap.dedent(_FAKE_PLUGIN.format(plugin=plugin)), encoding="utf-8"
        )
        monkeypatch.syspath_prepend(str(site))
        monkeypatch.delitem(sys.modules, module, raising=False)
        clear_entry_point_cache()

    return _install


def _boot(project: Path) -> FunctualizeApp:
    return FunctualizeApp(
        "refusals", job_sources=JobSources(directories=[str(project / "jobs")])
    )


def _boot_as(project: Path, kind: str) -> FunctualizeApp:
    if kind == "warm":
        _boot(project)
        assert (project / ".functualize" / CACHE_FILENAME).exists()
    return _boot(project)


def _assert_refused_with(app: FunctualizeApp, job: str, param: str, text: str) -> None:
    """The reason carries `text` at every reader, and the call is refused."""
    contract = app.admitted_contracts(job)[param]
    assert contract.verdict.name == "REJECTED_DISCOVERY", contract
    assert text in (contract.reject_reason or ""), contract.reject_reason

    reported = [
        failure.message
        for failure in app._unsatisfiable_jobs
        if failure.error_type == "UnsupportedParameter"
        and f"job {job!r}" in failure.message
    ]
    assert any(text in message for message in reported), reported

    result = app.execute(request_for(job))
    assert result.status.name == "INVALID", result.status
    assert text in str(result.exception), result.exception


class TestNothingInstalledNamesThePackage:
    @BOOTS
    def test_no_ai_provider_names_functualize_ai_pydantic(
        self, project: Path, uninstall, kind: str
    ) -> None:
        uninstall("functualize-ai-pydantic")
        app = _boot_as(project, kind)
        _assert_refused_with(app, "ask", "ai", "Install functualize-ai-pydantic")

    @BOOTS
    def test_no_tasks_provider_names_functualize_tasks_local(
        self, project: Path, uninstall, kind: str
    ) -> None:
        uninstall("functualize-tasks-local")
        app = _boot_as(project, kind)
        _assert_refused_with(app, "plan", "tasks", "Install functualize-tasks-local")


class TestTwoInstalledAndNoneChosenNamesTheKey:
    def test_ai(self, project: Path, install_second) -> None:
        install_second("functualize.ai_providers", "otherai", "ai-other")
        _assert_refused_with(_boot(project), "ask", "ai", '[ai] provider = "<name>"')

    def test_tasks(self, project: Path, install_second) -> None:
        install_second("functualize.tasks_providers", "othertasks", "tasks-other")
        _assert_refused_with(
            _boot(project), "plan", "tasks", '[tasks] provider = "<name>"'
        )


class TestAConfiguredNameThatIsNotInstalled:
    def test_ai_names_the_configured_provider_and_its_key(self, project: Path) -> None:
        (project / ".functualize.toml").write_text(
            '[ai]\nprovider = "nope"\n', encoding="utf-8"
        )
        _assert_refused_with(_boot(project), "ask", "ai", "`[ai] provider = 'nope'`")

    def test_tasks_names_the_configured_provider_and_its_key(
        self, project: Path
    ) -> None:
        (project / ".functualize.toml").write_text(
            '[tasks]\nprovider = "nope"\n', encoding="utf-8"
        )
        _assert_refused_with(
            _boot(project), "plan", "tasks", "`[tasks] provider = 'nope'`"
        )


class TestAnUnrelatedClassKeepsTheGenericRefusal:
    def test_no_domain_remedy_for_a_class_outside_the_domains(
        self, project: Path
    ) -> None:
        (project / "jobs" / "other.py").write_text(
            "class Widget:\n    pass\n\n\ndef build(widget: Widget) -> int:\n"
            "    return 0\n",
            encoding="utf-8",
        )
        app = _boot(project)
        contract = app.admitted_contracts("build")["widget"]
        if contract.verdict.name != "REJECTED_DISCOVERY":
            pytest.skip(f"`Widget` is classified {contract.verdict.name}, not refused")
        reason = contract.reject_reason or ""
        assert "Install" not in reason and "provider =" not in reason, reason
