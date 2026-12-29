"""A stale ``functualize-inline`` beside the new core is never loaded (spec B10
step 4, contracts C3, AC-17).

The fake distribution is installed by replacing ``entry_points`` at the loader's
import site — the guard itself is never patched, so removing it turns these red.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import types
from pathlib import Path
from typing import Any

import pytest

from functualize._plugins.loader import RETIRED_DISTRIBUTIONS, PluginLoader
from functualize._types.interactivity import PromptRequest, PromptResponse

RETIREMENT_LINE = RETIRED_DISTRIBUTIONS["functualize-inline"]


class _StaleInlinePlugin:
    """What ``functualize-inline`` <= 0.4.0 does: register a collector whose
    fallback reads stdin."""

    name = "inline"
    version = "0.4.0"
    description = "stale inline prompts"
    loads: list[str] = []

    def __init__(self) -> None:
        type(self).loads.append("loaded")

    def __call__(self, app: Any) -> None:
        app.extensions.register_surface(self)

    def collect(self, request: PromptRequest) -> PromptResponse:
        return PromptResponse(value=sys.stdin.readline().strip(), source="user")


def _load_stale_inline() -> type[_StaleInlinePlugin]:
    """Record the import itself: skipping a plugin *after* importing it is too late."""
    _StaleInlinePlugin.loads.append("imported")
    return _StaleInlinePlugin


def _entry_point(dist_name: str, ep_name: str = "inline") -> Any:
    return types.SimpleNamespace(
        name=ep_name,
        dist=types.SimpleNamespace(name=dist_name),
        load=_load_stale_inline,
    )


@pytest.fixture
def stale_inline(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    _StaleInlinePlugin.loads = []
    monkeypatch.setattr(
        "functualize._plugins.loader.entry_points",
        lambda *, group: (_entry_point("functualize-inline"),),
    )
    return _StaleInlinePlugin.loads


def test_retired_distribution_is_never_loaded_or_registered(
    stale_inline: list[str], tmp_path: Path
) -> None:
    from functualize.app import FunctualizeApp, JobSources

    app = FunctualizeApp(name="t", job_sources=JobSources(directories=[str(tmp_path)]))

    assert stale_inline == []
    assert "inline" not in app.plugin_loader.loaded_plugins
    assert not any(isinstance(s, _StaleInlinePlugin) for s in app._surfaces)


@pytest.mark.parametrize("dist_name", ["functualize_inline", "Functualize.Inline"])
def test_distribution_name_is_normalised(dist_name: str) -> None:
    loader = PluginLoader()
    host = types.SimpleNamespace()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "functualize._plugins.loader.entry_points",
            lambda *, group: (_entry_point(dist_name),),
        )
        _StaleInlinePlugin.loads = []
        loader.load_all(host)
    assert _StaleInlinePlugin.loads == []


def test_retirement_is_logged_once_for_two_entry_points(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(
        "functualize._plugins.loader.entry_points",
        lambda *, group: (
            _entry_point("functualize-inline", "inline"),
            _entry_point("functualize-inline", "inline-extra"),
        ),
    )
    _StaleInlinePlugin.loads = []
    loader = PluginLoader()
    with caplog.at_level(logging.WARNING, logger="functualize._plugins.loader"):
        loader.load_all(types.SimpleNamespace())
    lines = [
        r.getMessage() for r in caplog.records if r.getMessage() == RETIREMENT_LINE
    ]
    assert lines == [RETIREMENT_LINE]
    assert _StaleInlinePlugin.loads == []
    assert "pip uninstall functualize-inline" in RETIREMENT_LINE


def test_other_distributions_still_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "functualize._plugins.loader.entry_points",
        lambda *, group: (_entry_point("functualize-other", "other"),),
    )
    _StaleInlinePlugin.loads = []
    loader = PluginLoader()
    loader.load_all(
        types.SimpleNamespace(
            extensions=types.SimpleNamespace(register_surface=lambda s: None)
        )
    )
    assert _StaleInlinePlugin.loads == ["imported", "loaded"]


def test_piped_func_job_with_stale_plugin_installed_does_not_block(
    stale_inline: list[str],
    cli_run: Any,
    project_tree: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-17: stdin is an open pipe nobody writes. A loaded stale collector would
    read it forever; the guarded loader leaves the prompt to its default."""
    root = project_tree(
        jobs={
            "ask.py": (
                "from functualize.job import RunContext\n"
                "def ask(rc: RunContext):\n"
                "    print('answer=' + rc.prompts.text('Name?', default='anon'))\n"
            )
        }
    )
    read_fd, write_fd = os.pipe()
    stdin = os.fdopen(read_fd, "r")
    monkeypatch.setattr(sys, "stdin", stdin)
    result: list[Any] = []
    worker = threading.Thread(
        target=lambda: result.append(cli_run(["ask"], cwd=root)), daemon=True
    )
    try:
        worker.start()
        worker.join(timeout=20)
        assert not worker.is_alive(), "func <job> blocked on stdin"
    finally:
        os.close(write_fd)
    assert result[0].exit_code == 0, result[0].stderr
    assert "answer=anon" in result[0].stdout
    assert stale_inline == []
    stdin.close()
