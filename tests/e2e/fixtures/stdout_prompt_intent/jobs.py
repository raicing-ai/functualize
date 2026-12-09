"""Jobs the typed-prompt end-to-end witnesses run through a real ``func``.

Each job asks one prompt, chosen by ``PROBE_CASE``, through ``rc.prompts.ask``
so no convenience coercion hides the raw response, and prints the response as
``RESULT:<value!r>|<source>``. ``live_ask`` declares ``live: Live`` (so a direct
run gets the stdout surface, routes R1/R2); ``plain_ask`` does not (R4, the
stdin fallback). ``emit_ask`` writes the answer as its machine document.
"""

from __future__ import annotations

import os

from rich.text import Text

from functualize.job import (  # noqa: TC001 - resolved at runtime for DI
    Live,
    RunContext,
    Stdout,
)
from functualize.plugin import PromptChoice, PromptIntent, PromptRequest

CHOICES = [
    PromptChoice(value="eu", label="EU"),
    PromptChoice(value="us", label="US"),
    PromptChoice(value="ap", label="AP", disabled=True),
]


def _shown(value: object) -> str:
    """The value as printed; a secret is printed by length only."""
    if os.environ.get("PROBE_CASE") == "secret" and isinstance(value, str):
        return f"<{len(value)} chars>"
    return repr(value)


def _request() -> PromptRequest:
    case = os.environ.get("PROBE_CASE", "select")
    default = os.environ.get("PROBE_DEFAULT")
    timeout = (
        float(os.environ["PROBE_TIMEOUT"]) if "PROBE_TIMEOUT" in os.environ else None
    )
    cases = {
        "select": dict(intent=PromptIntent.SELECT, choices=CHOICES),
        "multi": dict(intent=PromptIntent.MULTI_SELECT, choices=CHOICES),
        "neutral": dict(intent=PromptIntent.CONFIRM_NEUTRAL),
        "destructive": dict(intent=PromptIntent.CONFIRM_DESTRUCTIVE),
        "ack": dict(intent=PromptIntent.ACKNOWLEDGE),
        "text": dict(intent=PromptIntent.TEXT_INPUT),
        "secret": dict(intent=PromptIntent.SECRET_INPUT),
    }
    kw: dict[str, object] = dict(cases[case])
    if default is not None:
        kw["default"] = (
            {"true": True, "false": False}.get(default, default)
            if case in ("neutral", "destructive")
            else default
        )
    return PromptRequest(question=f"Q-{case}?", timeout=timeout, **kw)  # type: ignore[arg-type]


class _Phase:
    def __init__(self) -> None:
        self.phase = "before"

    def __rich__(self) -> Text:
        return Text(f"phase={self.phase}")


def live_ask(rc: RunContext, live: Live) -> None:
    """R1/R2: asks through the run's stdout surface, with a live construct."""
    phase = _Phase()
    handle = live.add(phase)
    handle.update()
    try:
        response = rc.prompts.ask(_request())
    finally:
        _report_pipe()
    phase.phase = "after"
    handle.update()
    print(f"RESULT:{_shown(response.value)}|{response.source}")


def plain_ask(rc: RunContext) -> None:
    """R4: no live zone, so the stdin fallback asks."""
    try:
        response = rc.prompts.ask(_request())
    finally:
        _report_pipe()
    print(f"RESULT:{_shown(response.value)}|{response.source}")


def _report_pipe() -> None:
    """With ``PROBE_READ_PIPE=1``, print what is left unread on stdin."""
    if os.environ.get("PROBE_READ_PIPE") == "1":
        import sys

        print(f"PIPE:{sys.stdin.buffer.read()!r}", flush=True)


def emit_ask(rc: RunContext, live: Live, out: Stdout) -> None:
    """Machine format: the answer becomes the document on stdout."""
    live.add(_Phase())
    response = rc.prompts.ask(_request())
    out.emit({"value": response.value, "source": response.source})


def emit_plain(rc: RunContext, out: Stdout) -> None:
    """Machine format without a live zone (R4)."""
    response = rc.prompts.ask(_request())
    out.emit({"value": response.value, "source": response.source})


def fanout(rc: RunContext) -> None:
    """AC-15 (e): ``rc.invoke_parallel`` items share the run's grant and owner."""
    rc.invoke_parallel([("plain_ask", {}), ("plain_ask", {})])


def chatter(rc: RunContext) -> None:
    """An ``auto`` run that only produces events (never writes stdout itself)."""
    import time

    for i in range(40):
        rc.events.emit("chatter.tick", resource=f"tick-{i}")
        time.sleep(0.01)


def purity(rc: RunContext, live: Live, out: Stdout) -> None:
    """AC-15 (k): a json run that prompts and emits events while an ``auto``
    ``app.execute`` run in the same process produces events concurrently."""
    import threading

    from functualize.types import RunRequest

    app = rc._execution_engine.host
    worker = threading.Thread(
        target=lambda: app.execute(
            RunRequest(job_name="chatter", surface="app.execute")
        )
    )
    worker.start()
    live.add(_Phase())
    rc.events.emit("purity.before", resource="r")
    response = rc.prompts.ask(_request())
    rc.events.emit("purity.after", resource="r")
    worker.join()
    out.emit({"value": response.value, "source": response.source})
