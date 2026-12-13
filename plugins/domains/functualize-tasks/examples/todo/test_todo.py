"""Tests for the todo example: as a unit, and with the framework injecting Tasks."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from functualize_tasks.testing import MockTasks

sys.path.insert(0, str(Path(__file__).parent))

from todo import plan_release


def test_completed_task_leaves_the_list():
    tasks = MockTasks()
    remaining = plan_release(tasks, MagicMock())
    assert remaining == ["Run smoke tests", "Tag release"]


def test_the_framework_injects_tasks(tmp_path, monkeypatch):
    """No `Tasks` is constructed by the caller: the installed provider supplies it."""
    pytest.importorskip(
        "functualize_tasks_local",
        reason="workspace plugins not installed; run `uv sync --all-packages`",
    )
    from functualize.app import FunctualizeApp, JobSources
    from functualize.app.core import request_for

    # The local provider stores tasks in the project's substrate.
    monkeypatch.chdir(tmp_path)
    app = FunctualizeApp("todo", job_sources=JobSources(functions=[plan_release]))
    result = app.execute(request_for("plan_release"))
    assert result.exception is None, repr(result.exception)
    assert result.return_value == ["Run smoke tests", "Tag release"]
