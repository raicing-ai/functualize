"""A selected domain provider is activated by the plugin loader.

The defect this file defends: boot selected a provider per domain —
``func domains list`` named it — and nothing ever called it. Domain selection
ran *after* the plugin loader and handed it nothing, so ``PydanticAIPlugin`` and
``LocalTasksPlugin`` were never invoked, no ``AI`` / ``TaskProvider`` binding
existed, and every job declaring ``ai: AI`` or ``tasks: Tasks`` was refused.

Every boot here goes through real entry-point discovery: no
``explicit_plugins``, no ``entry_point_group`` override, no patched
``entry_points``. The installed workspace providers (``uv sync --all-packages``)
are the single-provider case; the two-provider cases add a second distribution
on ``sys.path`` — a real ``dist-info`` directory that ``importlib.metadata``
finds the way it finds an installed wheel.

Production path: ``boot_standard`` -> step 4a ``boot_domain_registry`` (scan and
select) -> ``DomainRegistry.active_entry_points`` -> ``PluginLoader.load_all``
(``domain_providers=``) -> the provider's ``__call__`` -> its ``APP_READY`` hook
-> ``DIRegistry``. Both boots of each pair run it: cold (no discovery cache) and
warm (cache present, no job module imported).
"""

from __future__ import annotations

import logging
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from functualize._primitives.cache_format import CACHE_FILENAME
from functualize._primitives.entry_points import clear_entry_point_cache
from functualize.app import FunctualizeApp, JobSources

if TYPE_CHECKING:
    from collections.abc import Iterator

functualize_ai = pytest.importorskip(
    "functualize_ai",
    reason="workspace plugins not installed; run `uv sync --all-packages`",
)
pytest.importorskip(
    "functualize_ai_pydantic",
    reason="workspace plugins not installed; run `uv sync --all-packages`",
)
functualize_tasks = pytest.importorskip(
    "functualize_tasks",
    reason="workspace plugins not installed; run `uv sync --all-packages`",
)
pytest.importorskip(
    "functualize_tasks_local",
    reason="workspace plugins not installed; run `uv sync --all-packages`",
)

AI = functualize_ai.AI
TaskProvider = functualize_tasks.TaskProvider

#: The subject is real discovery, so the root suite's ambient-plugin filter
#: (`tests/conftest.py::_hide_default_changing_plugins`) is switched off.
pytestmark = pytest.mark.installed_plugins

_FAKE_AI_MODULE = '''
"""A second `functualize.ai_providers` distribution, for the ambiguity cases."""

CALLED = []


class FakeAIPlugin:
    name = "ai-fake"
    version = "0.1.0"
    description = "Second AI provider used by the activation tests"

    def __call__(self, app):
        CALLED.append(app)
'''


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A project with one job module and a local state directory, entered.

    ``.functualize/`` keeps the discovery cache inside the project, so the
    second boot of a test is a warm boot against the cache the first wrote.
    """
    root = tmp_path / "project"
    (root / "jobs").mkdir(parents=True)
    (root / ".functualize").mkdir()
    (root / "jobs" / "work.py").write_text(
        "def ping() -> str:\n    return 'pong'\n", encoding="utf-8"
    )
    monkeypatch.chdir(root)
    clear_entry_point_cache()
    yield root
    clear_entry_point_cache()


@pytest.fixture
def second_ai_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Install a second `functualize.ai_providers` entry point named ``fake``."""
    site = tmp_path / "site"
    dist_info = site / "functualize_fake_ai-0.1.0.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: functualize-fake-ai\nVersion: 0.1.0\n",
        encoding="utf-8",
    )
    (dist_info / "entry_points.txt").write_text(
        "[functualize.ai_providers]\nfake = functualize_fake_ai:FakeAIPlugin\n",
        encoding="utf-8",
    )
    (site / "functualize_fake_ai.py").write_text(
        textwrap.dedent(_FAKE_AI_MODULE), encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.delitem(__import__("sys").modules, "functualize_fake_ai", raising=False)
    clear_entry_point_cache()
    yield
    clear_entry_point_cache()


def _boot(project: Path) -> FunctualizeApp:
    return FunctualizeApp(
        "activation", job_sources=JobSources(directories=[str(project / "jobs")])
    )


def _boot_cold_then_warm(project: Path) -> list[tuple[str, FunctualizeApp]]:
    cold = _boot(project)
    assert (project / ".functualize" / CACHE_FILENAME).exists(), (
        "the cold boot wrote no discovery cache, so the second boot is not warm"
    )
    return [("cold", cold), ("warm", _boot(project))]


class TestASingleInstalledProviderIsActivated:
    def test_both_domain_providers_load_and_bind_on_cold_and_warm_boot(
        self, project: Path
    ) -> None:
        for label, app in _boot_cold_then_warm(project):
            loaded = app.plugin_loader.loaded_plugins
            assert loaded.get("ai-pydantic") == "pydantic", (label, loaded)
            assert loaded.get("tasks-local") == "local", (label, loaded)
            assert app._di_registry.has(AI), f"{label}: no AI binding"
            assert app._di_registry.has(TaskProvider), (
                f"{label}: no TaskProvider binding"
            )

    def test_a_disabled_provider_is_not_activated(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.app import PluginSources

        app = FunctualizeApp(
            "activation",
            job_sources=JobSources(directories=[str(project / "jobs")]),
            plugin_sources=PluginSources(disabled=["ai-pydantic"]),
        )
        assert "ai-pydantic" not in app.plugin_loader.loaded_plugins
        assert not app._di_registry.has(AI)
        # The other domain is untouched by disabling this one.
        assert "tasks-local" in app.plugin_loader.loaded_plugins

    def test_a_configured_name_that_is_not_installed_does_not_fall_back(
        self, project: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        (project / ".functualize.toml").write_text(
            '[ai]\nprovider = "nope"\n', encoding="utf-8"
        )
        with caplog.at_level(logging.WARNING):
            app = _boot(project)
        # One provider is installed, so auto-selection *would* pick it; a
        # configured name is an instruction, and a wrong one selects nothing.
        assert "ai-pydantic" not in app.plugin_loader.loaded_plugins
        assert not app._di_registry.has(AI)
        assert "provider = 'nope' is not installed" in caplog.text, caplog.text


@pytest.mark.usefixtures("second_ai_provider")
class TestTwoInstalledProviders:
    def test_the_configured_provider_is_activated_and_the_other_is_not(
        self, project: Path
    ) -> None:
        (project / ".functualize.toml").write_text(
            '[ai]\nprovider = "fake"\n', encoding="utf-8"
        )
        for label, app in _boot_cold_then_warm(project):
            loaded = app.plugin_loader.loaded_plugins
            assert loaded.get("ai-fake") == "fake", (label, loaded)
            assert "ai-pydantic" not in loaded, (label, loaded)

    def test_no_configured_provider_activates_neither_and_says_so(
        self, project: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            apps = _boot_cold_then_warm(project)
        for label, app in apps:
            loaded = app.plugin_loader.loaded_plugins
            assert "ai-fake" not in loaded, (label, loaded)
            assert "ai-pydantic" not in loaded, (label, loaded)
            assert not app._di_registry.has(AI), label
        assert '[ai] provider = "<name>"' in caplog.text, caplog.text
