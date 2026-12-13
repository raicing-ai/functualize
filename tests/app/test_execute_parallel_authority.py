"""``app.execute_parallel`` gives its items the caller's grant (T7.5, R2).

From outside any run it is a root program door: one terminal-eligible grant
and one lineage for the whole batch, whose items then contend for the terminal
through the app's owner. From inside a run it inherits that run's grant, so a
headless job cannot mint terminal items.
"""

from __future__ import annotations

import os
import select
import sys
import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from functualize._app.state import AppState
from functualize._types.interactivity import PromptRequest, PromptResponse
from functualize._types.run_request import RunRequest
from functualize.app.core import FunctualizeApp
from functualize.job import RunContext  # noqa: TC001 - resolved at runtime for DI


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


def test_items_run_from_a_wire_door_job_are_not_eligible() -> None:
    app = FunctualizeApp(name="batch")
    seen: dict[str, Any] = {}

    def probe(rc: RunContext) -> None:
        grant = rc._parent_request.interaction
        seen.setdefault("items", []).append((grant.terminal, grant.lineage))

    def root(rc: RunContext) -> None:
        seen["root"] = rc._parent_request.interaction
        results = app.execute_parallel(["probe", "probe"])
        assert all(r.status.value == "Success" for r in results)

    app.register_dynamic_job("probe", probe)
    app.register_dynamic_job("root", root)
    result = app._execution_engine.run(RunRequest(job_name="root", surface="http"))
    assert result.status.value == "Success", result.exception
    assert len(seen["items"]) == 2
    for terminal, lineage in seen["items"]:
        assert terminal is False
        assert lineage is seen["root"].lineage


def test_items_of_a_top_level_batch_share_one_eligible_lineage() -> None:
    app = FunctualizeApp(name="batch")
    seen: list[tuple[str, bool, object]] = []

    def probe(rc: RunContext) -> None:
        grant = rc._parent_request.interaction
        seen.append((rc._parent_request.surface, grant.terminal, grant.lineage))

    app.register_dynamic_job("probe", probe)
    results = app.execute_parallel(["probe", "probe", "probe"])
    assert all(r.status.value == "Success" for r in results)
    assert {surface for surface, _, _ in seen} == {"app.parallel"}
    assert all(terminal for _, terminal, _ in seen)
    assert len({lineage for _, _, lineage in seen}) == 1


@pytest.mark.skipif(os.name != "posix", reason="pty-driven")
def test_items_of_one_batch_contend_one_prompts_the_other_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    master, slave = os.openpty()
    reader = os.fdopen(os.dup(slave), "r")
    writer = os.fdopen(os.dup(slave), "w")
    monkeypatch.setattr(sys, "stdin", reader)
    monkeypatch.setattr(sys, "stdout", writer)
    first_shown, second_done = threading.Event(), threading.Event()
    app = FunctualizeApp(name="batch")

    def first(rc: RunContext) -> Any:
        return rc.prompts.ask(PromptRequest("First?"))

    def second(rc: RunContext) -> Any:
        assert first_shown.wait(10)
        try:
            return rc.prompts.ask(PromptRequest("Second?", default="d"))
        finally:
            second_done.set()

    app.register_dynamic_job("first", first)
    app.register_dynamic_job("second", second)
    out: dict[str, Any] = {}
    t = threading.Thread(
        target=lambda: out.setdefault("r", app.execute_parallel(["first", "second"]))
    )
    try:
        t.start()
        shown = b""
        while b"First?" not in shown:
            ready, _, _ = select.select([master], [], [], 10)
            assert ready, "the first item never asked"
            shown += os.read(master, 4096)
        first_shown.set()
        # Answer only once the second item has resolved, so it cannot read it.
        assert second_done.wait(10)
        os.write(master, b"mine\n")
        t.join(10)
    finally:
        reader.close()
        writer.close()
        os.close(master)
        os.close(slave)
    first_result, second_result = out["r"]
    assert first_result.return_value == PromptResponse("mine", "user")
    assert second_result.return_value == PromptResponse("d", "default")
