"""The grant (engine) and the router, end to end through real apps (T6.1, R6).

Each case runs real jobs through ``engine.run`` and asks the host for the
collector with the run's own request — the call every in-run prompt site makes
once migrated. Terminal and headless roots; nested, same-engine re-entrant and
cross-app re-entrant runs; two lineages with a pushed surface; competing
fallbacks; two apps on one pseudo-terminal (S3-A). Synchronized with events.
"""

from __future__ import annotations

import os
import select
import sys
import threading
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import IO, Any

import pytest

from functualize._app.state import AppState
from functualize._engine.capabilities.stdin_collector import StdinCollector
from functualize._engine.surface_routing import _Arbitrated
from functualize._primitives import prompt_answers as pa
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize._types.run_request import RunRequest
from functualize.app.core import FunctualizeApp
from functualize.job import RunContext  # noqa: TC001 - resolved at runtime for DI

pytestmark = pytest.mark.skipif(os.name != "posix", reason="pty-driven")


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


class _Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.read: IO[str] = os.fdopen(os.dup(self.slave), "r")
        self.write: IO[str] = os.fdopen(os.dup(self.slave), "w")
        self._shown = b""

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def wait_for(self, text: str) -> None:
        while text.encode() not in self._shown:
            ready, _, _ = select.select([self.master], [], [], 5)
            assert ready, f"{text!r} never appeared"
            self._shown += os.read(self.master, 4096)

    def close(self) -> None:
        self.read.close()
        self.write.close()
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def pty(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Pty]:
    """A pty whose streams the test attaches as the process's, in its body.

    Attached in the call phase: pytest re-installs its own capture streams
    between fixture setup and the test call.
    """
    p = _Pty()
    p.attach = lambda: [  # type: ignore[attr-defined]
        monkeypatch.setattr(sys, name, stream)
        for name, stream in (
            ("stdin", p.read),
            ("stdout", p.write),
            ("stderr", p.write),
        )
    ]
    try:
        yield p
    finally:
        p.close()


def _collector(app: FunctualizeApp, rc: RunContext) -> Any:
    return app.collector(rc._parent_request)


def _run(app: FunctualizeApp, name: str, surface: str = "func.job") -> Any:
    result = app._execution_engine.run(RunRequest(job_name=name, surface=surface))  # type: ignore[arg-type]
    assert result.status.value == "Success", result.exception
    return result.return_value


# ── roots, nesting and re-entry ─────────────────────────────────────────────


@pytest.mark.parametrize(("door", "eligible"), [("func.job", True), ("http", False)])
def test_roots_nested_and_re_entrant_runs_share_the_roots_eligibility(
    pty: _Pty, door: str, eligible: bool
) -> None:
    pty.attach()  # type: ignore[attr-defined]
    app_a, app_b = FunctualizeApp(name="a"), FunctualizeApp(name="b")
    seen: dict[str, Any] = {}

    def probe(rc: RunContext) -> None:
        name = rc._parent_request.surface
        app = app_b if rc._parent_request.job_name == "probe_b" else app_a
        seen[f"{name}:{rc._parent_request.job_name}"] = _collector(app, rc)

    def root(rc: RunContext) -> None:
        seen["root"] = _collector(app_a, rc)
        rc.invoke("probe")  # nested
        app_a.execute(RunRequest(job_name="probe", surface="app.execute"))  # re-entry
        app_b.execute(
            RunRequest(job_name="probe_b", surface="app.execute")
        )  # cross-app

    app_a.register_dynamic_job("root", root)
    app_a.register_dynamic_job("probe", probe)
    app_b.register_dynamic_job("probe_b", probe)
    _run(app_a, "root", surface=door)
    assert set(seen) == {
        "root",
        "invoke:probe",
        "app.execute:probe",
        "app.execute:probe_b",
    }
    for name, selected in seen.items():
        if eligible:
            assert isinstance(selected, _Arbitrated), name
            assert isinstance(selected.inner, StdinCollector), name
        else:
            assert selected is None, name


def test_a_terminal_root_answers_through_the_fallback(pty: _Pty) -> None:
    pty.attach()  # type: ignore[attr-defined]
    app = FunctualizeApp(name="a")

    def ask(rc: RunContext) -> Any:
        return _collector(app, rc).collect(PromptRequest("Region?"))

    app.register_dynamic_job("ask", ask)
    result: dict[str, Any] = {}
    t = threading.Thread(target=lambda: result.setdefault("r", _run(app, "ask")))
    t.start()
    pty.wait_for("Region?")
    pty.type(b"eu\n")
    t.join(10)
    assert result["r"] == PromptResponse("eu", "user")


# ── two lineages, one app ───────────────────────────────────────────────────


class _Pushed:
    needs_terminal = False  # headless: only the lineage decides

    def __init__(self) -> None:
        self.calls = 0

    def handle_event(self, event: object) -> None:
        pass

    def collect(self, request: PromptRequest) -> PromptResponse:
        self.calls += 1
        return PromptResponse("pushed", "user")

    def add(self, construct: object) -> None:
        pass

    def panel(self, construct: object) -> None:
        pass


def test_a_pushed_surface_serves_only_its_own_lineage(pty: _Pty) -> None:
    pty.attach()  # type: ignore[attr-defined]
    app = FunctualizeApp(name="a")
    pushed = _Pushed()
    holding, released = threading.Event(), threading.Event()
    seen: dict[str, Any] = {}

    def owner(rc: RunContext) -> None:
        grant = rc._parent_request.interaction
        app.push_surface(pushed, lineage=grant.lineage)
        try:
            rc.invoke("probe")  # same lineage: sees it
            holding.set()
            assert released.wait(10)
        finally:
            app.pop_surface(pushed)

    def probe(rc: RunContext) -> None:
        seen[f"probe-{len(seen)}"] = (
            _collector(app, rc),
            app.live_zone(rc._parent_request),
        )

    app.register_dynamic_job("owner", owner)
    app.register_dynamic_job("probe", probe)
    t = threading.Thread(target=lambda: _run(app, "owner"))
    t.start()
    assert holding.wait(10)
    _run(app, "probe")  # another root, another lineage, while the push is live
    released.set()
    t.join(10)
    (mine_collector, mine_zone), (theirs_collector, theirs_zone) = (
        seen["probe-0"],
        seen["probe-1"],
    )
    assert mine_collector is pushed
    assert mine_zone is pushed
    assert theirs_collector is not pushed
    assert theirs_zone is None


# ── one terminal: competing fallbacks, and two apps (S3-A) ──────────────────


@pytest.mark.parametrize("apps", ["one-app", "two-apps"])
def test_competing_terminal_prompts_one_reads_the_other_is_busy(
    pty: _Pty, apps: str
) -> None:
    pty.attach()  # type: ignore[attr-defined]
    app_a = FunctualizeApp(name="a")
    app_b = app_a if apps == "one-app" else FunctualizeApp(name="b")
    result: dict[str, Any] = {}

    def first(rc: RunContext) -> Any:
        return _collector(app_a, rc).collect(PromptRequest("First?"))

    def second(rc: RunContext) -> Any:
        selected = _collector(app_b, rc)
        assert isinstance(selected, _Arbitrated)
        busy = selected.collect(PromptRequest("Second?", default="d"))
        with pytest.raises(pa.InputNotAvailable, match=pa.TERMINAL_BUSY):
            selected.collect(PromptRequest("Second?", source_job="second"))
        return busy

    app_a.register_dynamic_job("first", first)
    app_b.register_dynamic_job("second", second)
    t = threading.Thread(
        target=lambda: result.setdefault("first", _run(app_a, "first"))
    )
    t.start()
    pty.wait_for("First?")
    assert _run(app_b, "second") == PromptResponse("d", "default")
    pty.type(b"mine\n")
    t.join(10)
    assert result["first"] == PromptResponse("mine", "user")
    assert not app_a._terminal_owner.busy
    assert not app_b._terminal_owner.busy
