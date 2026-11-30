"""Probe 4c: two answers racing one parked workflow gate.

A workflow build -> gate(approval) -> deploy is parked (BLOCKED). Two threads
then call resume_scope with the same gate input at the same moment. What is
measured: each caller's response, and how many times `deploy` actually ran.

Usage: python probe_gate_race.py [file|sqlite]
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from pydantic import BaseModel, Field

from functualize import FunctualizeApp
from functualize._app.state import AppState
from functualize._config.chain import ResolutionChain
from functualize._config.sources import DefaultSource
from functualize.app._workflow_control import resume_scope
from functualize.app.config import ConfigSources, JobSources, PluginSources
from functualize.app.utils import ScopeStore
from functualize.types import RunRequest
from functualize.workflow import END, Edge, Gate, Step, workflow

STORE = sys.argv[1] if len(sys.argv) > 1 else "file"
ran: list = []
rlock = threading.Lock()


class Deployment(BaseModel):
    environment: str = Field(description="Target environment")
    replicas: int = Field(description="Replica count")


def build() -> str:
    with rlock:
        ran.append("build")
    return "artifact-1"


def deploy() -> str:
    with rlock:
        ran.append("deploy")
    time.sleep(0.5)
    return "deployed"


def release_body() -> str:
    return "release complete"


@workflow(
    steps=[
        Step("build"),
        Gate(name="approval", awaits=Deployment, tools=["build"]),
        Step("deploy"),
    ],
    edges=[
        Edge(source="build", target="approval"),
        Edge(source="approval", target="deploy"),
        Edge(source="deploy", target=END),
    ],
)
def release() -> str:
    return release_body()


def main() -> None:
    project = Path(os.environ["PROBE_PROJECT"])
    (project / ".functualize").mkdir(parents=True, exist_ok=True)
    os.chdir(project)
    AppState.reset()

    kwargs: dict = {
        "job_sources": JobSources(functions=[build, deploy, release]),
    }
    if STORE == "sqlite":
        from functualize_substrate_sqlite import SQLiteSubstratePlugin

        kwargs["config_sources"] = ConfigSources(
            config_resolution_chain=ResolutionChain(
                [DefaultSource({"runtime_store": {"url": "sqlite:"}})]
            )
        )
        kwargs["plugin_sources"] = PluginSources(
            entry_point_group="", explicit_plugins=[SQLiteSubstratePlugin()]
        )
    app = FunctualizeApp("probe-gate", **kwargs)
    # `@workflow` on a plain function is registered as a job by discovery; with
    # static job sources it must be registered explicitly.
    for name, fn in (("release", release), ("build", build), ("deploy", deploy)):
        if app.get_job(name) is None:
            app.register_dynamic_job(name, fn)

    store = (
        app.execution_engine._runtime_store
        if STORE == "sqlite"
        else ScopeStore.for_project(project)
    )
    out: dict = {"probe": "gate_race", "store": STORE}

    blocked = app.execute(
        RunRequest(job_name="release", surface="app.execute", workflow_scope_id="rel-1")
    )
    out["parked_status"] = str(blocked.status)
    out["ran_before"] = list(ran)

    replies: list = []
    barrier = threading.Barrier(2)

    def answer(i: int) -> None:
        barrier.wait()
        try:
            r = resume_scope(
                app,
                store,
                "rel-1",
                input={"environment": "prod", "replicas": i + 1},
                source=f"racer-{i}",
            )
            rec = {
                "i": i,
                "status": r.get("status"),
                "error": r.get("error"),
                "message": (r.get("message") or "")[:90],
            }
        except Exception as e:  # noqa: BLE001
            rec = {"i": i, "exc": repr(e)}
        with rlock:
            replies.append(rec)

    threads = [threading.Thread(target=answer, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)

    out["replies"] = sorted(replies, key=lambda r: r["i"])
    out["deploy_runs"] = ran.count("deploy")
    out["ran"] = list(ran)
    try:
        proj = resume_scope(app, store, "rel-1")
        out["after_status"] = proj.get("status")
    except Exception as e:  # noqa: BLE001
        out["after_error"] = repr(e)
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
