"""Probe 8: the flow-viz ambient construct under two interleaved runs.

One FlowVizConstruct instance is registered per app (an ambient factory), and
its tree state is a single `_root` + `_node_stack`. This probe feeds it the
event order two concurrent runs produce (both emit at invoke_depth 0, plus one
custom event each) and records what the rendered tree contains.

Usage: python probe_flowviz.py
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from rich.console import Console

from functualize_flow_viz import FlowVizConstruct


def ev(name: str, resource: str, **payload) -> SimpleNamespace:
    return SimpleNamespace(event_name=name, resource=resource, payload=payload)


def render(c: FlowVizConstruct) -> list[str]:
    console = Console(record=True, width=80, force_terminal=False)
    console.print(c.__rich__())
    return [ln.rstrip() for ln in console.export_text().splitlines() if ln.strip()]


def main() -> None:
    out: dict = {"probe": "flowviz_concurrent"}

    # ---- single run baseline
    a = FlowVizConstruct()
    a.handle_event(ev("job.execute.start", "alpha", job_name="alpha", invoke_depth=0))
    a.handle_event(ev("build.step.finished", "alpha", invoke_depth=0))
    a.handle_event(ev("job.execute.end", "alpha", job_name="alpha", invoke_depth=0, status="success"))
    out["single_run"] = render(a)

    # ---- two concurrent runs, interleaved the way threads deliver them
    c = FlowVizConstruct()
    c.handle_event(ev("job.execute.start", "alpha", job_name="alpha", invoke_depth=0))
    c.handle_event(ev("job.execute.start", "beta", job_name="beta", invoke_depth=0))
    c.handle_event(ev("alpha.step.done", "alpha", invoke_depth=0))
    c.handle_event(ev("beta.step.done", "beta", invoke_depth=0))
    c.handle_event(ev("job.execute.end", "alpha", job_name="alpha", invoke_depth=0, status="success"))
    c.handle_event(ev("job.execute.end", "beta", job_name="beta", invoke_depth=0, status="success"))
    out["interleaved_tree"] = render(c)
    out["root_label"] = c._root.label if c._root else None
    out["stack_len"] = len(c._node_stack)

    # ---- a custom event from run B lands on run A's node when A is current
    d = FlowVizConstruct()
    d.handle_event(ev("job.execute.start", "alpha", job_name="alpha", invoke_depth=0))
    d.handle_event(ev("beta.step.done", "beta", invoke_depth=0))  # run B's event
    out["cross_run_custom"] = render(d)
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
