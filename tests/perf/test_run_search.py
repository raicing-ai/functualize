"""A query over a full run log costs at most twice what `--tag` costs.

A ratio on one machine in one process, so the speed of the machine cancels out.
Reading the log is nearly all of the time, for both. The log is a real one, as
full as it gets by default: over runs that are already in memory the comparison
would only say that a query does more than one lookup in a dictionary.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize.app._run_view import list_runs
from functualize.app.utils import RunStore

#: What the run log keeps unless a project says otherwise.
_RUNS = 500


def _record(number: int) -> dict[str, Any]:
    """A run with five job tags and five start tags."""
    start = {f"s{key}": str(number % (key + 7)) for key in range(5)}
    tags: list[dict[str, Any]] = [
        {
            "name": f"j{key}",
            "value": str(number % (key + 5)),
            "from": "job",
            "text": f"j{key}={number % (key + 5)}",
        }
        for key in range(5)
    ]
    tags += [{"name": k, "value": v, "from": "start"} for k, v in start.items()]
    return {
        "job": f"group{number % 20}.job{number % 100}",
        "group": f"group{number % 20}",
        "surface": "func.job",
        "status": "success",
        "started_at": "2026-01-01T00:00:00+00:00",
        "run_tags": start,
        "tags": tags,
    }


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    store = RunStore(FunctualizeApp("searched").substrate)
    runs = {f"r{number:05}": _record(number) for number in range(_RUNS)}
    store._mutate(lambda envelope: envelope.update(runs=runs))
    assert len(store.run_ids()) == _RUNS
    yield store
    AppState.reset()


def _best(store: RunStore, **filters: Any) -> float:
    """The fastest of three: the others measure what else the machine does."""
    times = []
    for _ in range(3):
        begin = time.perf_counter()
        assert list_runs(store, limit=_RUNS, **filters) == []
        times.append(time.perf_counter() - begin)
    return min(times)


@pytest.mark.perf_budget
def test_a_query_costs_at_most_twice_a_tag_filter(store: RunStore) -> None:
    """Nothing matches, so every run is looked at and none is described."""
    tag = _best(store, tags=[("s4", "none")])
    for query in ("s4=none", "s4=none and not func.group=group1 or j1=none"):
        where = _best(store, where=query)
        assert where <= 2 * tag, f"{query}: {where:.3f} s, --tag: {tag:.3f} s"
