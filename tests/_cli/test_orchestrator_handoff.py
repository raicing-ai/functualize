"""Inline-TUI orchestrator handoff for terminal-owning (tty: TTY) jobs.

A job whose cached descriptor has requires_tty cannot run on the TUI worker
thread; run_job must step aside (request_handoff) instead of executing it, and
_run_handoff must run it via the app facade after the shell exits.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("textual")

from functualize._cli.inline_tui import _run_handoff  # noqa: E402
from functualize._cli.tui.job_execution import run_job  # noqa: E402
from functualize._types.descriptors import JobDescriptor  # noqa: E402
from tests._support.declared_fields import declared, with_contract  # noqa: E402


def _descriptor(name: str, *, requires_tty: bool) -> JobDescriptor:
    return JobDescriptor(name=name, group=None, requires_tty=requires_tty)


def _fake_tui(descriptor: JobDescriptor | None, job_name: str = "") -> MagicMock:
    app = MagicMock()
    app.workers = []  # _job_worker_running iterates this
    app._func_app.get_job.return_value = descriptor
    # run_job resolves the space-separated path first (S6b). A MagicMock would
    # hand back truthy `dotted_token`/`bad_flag` and trip the refusal branches,
    # so the walk result is stated explicitly: a plain job, nothing mid-path.
    app.resolve_command.return_value = SimpleNamespace(
        job_name=job_name or getattr(descriptor, "name", None),
        args=[],
        group_values={},
        dotted_token=None,
        bad_flag=None,
    )
    app.job_kwargs_for.return_value = {}
    return app


def test_run_job_hands_off_a_requires_tty_job() -> None:
    app = _fake_tui(_descriptor("editor", requires_tty=True))
    run_job(app, ["editor", "--path", "x"])

    app.request_handoff.assert_called_once_with(["editor", "--path", "x"])
    # It must NOT fall through to the worker-thread execution path.
    app.run_worker.assert_not_called()


def test_run_job_runs_a_normal_job_in_worker() -> None:
    app = _fake_tui(_descriptor("build", requires_tty=False))
    run_job(app, ["build"])

    app.request_handoff.assert_not_called()
    app.run_worker.assert_called_once()  # normal PANEL path preserved


def test_run_handoff_parses_tokens_and_executes() -> None:
    app = MagicMock()
    app.get_job.return_value = SimpleNamespace(
        config_fields=[
            with_contract(
                declared(
                    name="path",
                    annotation="str",
                    default=None,
                    description="",
                    required=True,
                )
            )
        ]
    )

    # `path` is a required `str`: `func editor` takes it positionally, and the
    # handoff parses with that same command (B-18).
    _run_handoff(app, ["editor", "/tmp/f"])

    # The door builds one frozen RunRequest and hands it to the facade — the
    # loose (job_name, **kwargs) spelling is gone. Surface names the door: the
    # terminal-released handoff is tui.shell (run-request-entry T9).
    app.execute.assert_called_once()
    _args, kwargs = app.execute.call_args
    request = _args[0]
    assert not kwargs
    assert request.job_name == "editor"
    assert request.surface == "tui.shell"
    assert dict(request.kwargs) == {"path": "/tmp/f"}
    assert request.group_option_values is None


def test_run_handoff_survives_job_error() -> None:
    app = MagicMock()
    app.get_job.return_value = SimpleNamespace(config_fields=[])
    app.execute.side_effect = RuntimeError("boom")
    # Must not propagate — a failed handoff still returns to the shell.
    _run_handoff(app, ["editor"])


def test_launch_loop_runs_handoff_then_relaunches() -> None:
    from unittest.mock import patch

    from functualize._cli import inline_tui

    app = MagicMock()
    tui1 = MagicMock()
    tui1.handoff_tokens = ["editor"]
    tui2 = MagicMock()
    tui2.handoff_tokens = None
    tui2.return_code = 0
    mock_class = MagicMock(side_effect=[tui1, tui2])

    with (
        patch.dict(
            "sys.modules",
            {"functualize._cli.tui.app": MagicMock(FunctualizeInlineTUI=mock_class)},
        ),
        patch.object(inline_tui, "_run_handoff") as mock_handoff,
    ):
        code = inline_tui.launch_inline_tui(app)

    assert code == 0
    mock_handoff.assert_called_once_with(app, ["editor"])
    app.refresh.assert_called_once()  # staleness hook after the handoff
    assert mock_class.call_count == 2  # shell relaunched after the handoff


def test_run_handoff_opens_the_surface_from_the_request_it_runs(monkeypatch) -> None:
    """T8.2: the handoff resolves the grant first and binds its surface to it."""
    import contextlib

    sessions: list = []

    @contextlib.contextmanager
    def session(app, descriptor=None, *, request):  # type: ignore[no-untyped-def]
        sessions.append(request)
        yield None

    monkeypatch.setattr("functualize.ui.stdout_live_session", session)
    app = MagicMock()
    app.get_job.return_value = SimpleNamespace(
        config_fields=[], uses_live=True, requires_tty=False
    )
    _run_handoff(app, ["editor"])
    request = app.execute.call_args[0][0]
    assert sessions == [request]
    assert request.interaction is not None
    assert request.interaction.terminal is True
    assert request.output_format == "auto"


# ─── optional TTY and the handoff door (spec B3, B2 H5; AC-6) ────────────────


def test_run_job_hands_off_an_optional_tty_job_and_never_reaches_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`tty: TTY | None` started from the TUI is handed the real terminal; it
    never runs on the TUI worker thread, where its handle would point at
    Textual's pretend terminal."""
    from functualize._cli.tui import job_execution

    def _worker_path(*_a: object, **_k: object) -> int:
        pytest.fail("an optional-TTY job reached the TUI worker path")

    monkeypatch.setattr(job_execution, "execute_job_sync", _worker_path)
    descriptor = JobDescriptor(name="report", group=None, optional_tty=True)
    app = _fake_tui(descriptor)
    run_job(app, ["report"])

    app.request_handoff.assert_called_once_with(["report"])
    app.run_worker.assert_not_called()


@pytest.mark.parametrize(
    ("declared", "host"),
    [
        ({}, "InlinePromptCollector"),
        ({"surface_hint": "stdout"}, "StdoutSurface"),
        ({"uses_live": True}, "StdoutSurface"),
        ({"requires_tty": True, "uses_live": True}, "InlinePromptCollector"),
    ],
    ids=["plain", "stdout-hint", "live", "tty-and-live"],
)
def test_the_handoff_picks_the_host_the_job_declares(
    monkeypatch: pytest.MonkeyPatch, declared: dict[str, object], host: str
) -> None:
    """R6: the handoff door makes the same decision as `func <job>`. A job that
    owns the terminal never gets a live zone drawn beside its own screen."""
    import functualize.app.adapters.surface_gate as gate

    monkeypatch.setattr(gate, "_is_tty", lambda _s: True)
    pushed: list[tuple[object, object]] = []
    seen: list[tuple[list[tuple[object, object]], object]] = []

    app = MagicMock()
    app._surfaces = []
    app.push_surface.side_effect = lambda s, *, lineage=None: pushed.append(
        (s, lineage)
    )
    app.pop_surface.side_effect = lambda s=None: pushed.remove(
        next(entry for entry in pushed if entry[0] is s)
    )
    app.settings.get.return_value = None
    app.get_job.return_value = SimpleNamespace(
        **{
            "config_fields": [],
            "requires_tty": False,
            "uses_live": False,
            "surface_hint": None,
            **declared,
        }
    )
    app.execute.side_effect = lambda request: seen.append(
        (list(pushed), request.interaction.lineage)
    )

    _run_handoff(app, ["notify"])

    assert len(seen) == 1
    stack, lineage = seen[0]
    assert len(stack) == 1
    collector, bound = stack[0]
    assert type(collector).__name__ == host
    # Bound to the handed-off run, so it answers that run and no other.
    assert bound is lineage
    assert pushed == []
