"""StdoutSurface — one Rich surface, one writer (scrollback + live zone + prompt).

The rich stdout rendering path is a single object that owns the cursor. It
satisfies both ``Surface`` (events append to scrollback) and ``PromptCollector``
(``collect`` pauses the live zone, asks, resumes), and it hosts ``LiveConstruct``
objects in a ``rich.live.Live`` region — so the ``Live`` capability's STDOUT
binding is this surface's live zone.

This replaces the collision class that shipped before: flow-viz used to run its
own daemon thread writing ANSI cursor moves while a blocked ``input()`` sat on
the same terminal — two writers, one cursor. Here one object owns both the live
refresh and the prompt, so it pauses the refresh while asking. The "raw" fallback
is Rich's own degradation: off a TTY, ``rich.live.Live`` prints final state only
and ``Console`` drops colour — no second renderer.

**Prompts** are answered by the shared plain presenter and answer table
(:mod:`functualize._primitives.plain_prompt`), so a confirm answered ``n`` is
``False`` here exactly as in the stdin fallback. One prompt at a time owns the
whole *presentation window*: the live zone pauses, event lines and scrollback
writes produced meanwhile are held (never drawn over the input line), construct
updates are coalesced, and when the window closes the held lines are written once
each, in order, followed by one final refresh. Producers never wait for the
answer. Arbitration between prompts is not this surface's: the router takes the
app's terminal owner around every terminal collection.

**Streams.** The surface draws on its console's stream: stdout in normal output
formats, **stderr** under ``json``/``ndjson`` so stdout carries only the machine
document. :func:`stdout_live_session` picks it from the run's request.

Lives in ``functualize.ui`` (the ``[cli]`` extra); imports Rich at load.
"""

from __future__ import annotations

import contextlib
import sys
import threading
from collections.abc import Iterator
from typing import IO, TYPE_CHECKING, Any

from rich.console import Console, Group
from rich.live import Live

from functualize._primitives import prompt_answers
from functualize._primitives.plain_prompt import PlainPrompter
from functualize._types.run_request import is_machine_format

if TYPE_CHECKING:
    from functualize._events.bus import StructuredEvent
    from functualize._types.interactivity import (
        LiveConstruct,
        PromptRequest,
        PromptResponse,
    )
    from functualize._types.run_request import RunRequest

__all__ = ["StdoutLiveHandle", "StdoutSurface", "stdout_live_session"]


@contextlib.contextmanager
def stdout_live_session(
    app: Any, descriptor: Any = None, *, request: RunRequest
) -> Iterator[StdoutSurface]:
    """Push a ``StdoutSurface`` as the active surface for one run's duration.

    Pushed onto the surface stack (not merely registered) so it becomes the
    active terminal surface: the ``Live`` capability binds to its live zone,
    events fan out to it, and — because it is an exclusive terminal surface —
    other terminal surfaces (a stray self-rendering flow-viz) are skipped for
    the window, so there is exactly one writer. Popped and closed in ``finally``.

    Args:
        app: The application whose surface stack to push onto.
        descriptor: The job about to run, used to decide which ambient
            constructs to pre-mount. None mounts none.
        request: The run's request, with its interaction grant resolved. Its
            ``output_format`` picks the stream (stderr under ``json``/
            ``ndjson``) and its lineage binds the push, so only that run's
            prompts and ``Live`` constructs use this surface. One source for
            both: a door cannot open the surface on one stream and run on
            another.
    """
    machine = is_machine_format(request.output_format)
    surface = StdoutSurface(console=Console(stderr=True) if machine else None)
    surface.adopt_ambient(app, descriptor)
    grant = request.interaction
    app.push_surface(surface, lineage=grant.lineage if grant is not None else None)
    try:
        yield surface
    finally:
        app.pop_surface(surface)
        surface.close()


class StdoutLiveHandle:
    """Handle to a construct mounted in the StdoutSurface live zone.

    Returned by ``StdoutSurface.add`` / ``.panel`` and used as the ``_bound``
    of a ``LiveHandle`` — ``update`` re-renders the live region, ``remove``
    drops the construct.
    """

    def __init__(self, surface: StdoutSurface, construct: LiveConstruct) -> None:
        self._surface = surface
        self._construct = construct

    def update(self) -> None:
        self._surface._refresh_live()

    def remove(self) -> None:
        self._surface._remove_construct(self._construct)


class StdoutSurface:
    """One Rich surface: scrollback + a live zone of constructs + prompts.

    Satisfies ``Surface`` and ``PromptCollector`` and provides the ``Live``
    capability's STDOUT binding (``add`` / ``panel``). ``needs_terminal`` is
    True — it is suspended while a job owns the screen.
    """

    name: str = "stdout"
    needs_terminal: bool = True

    def __init__(
        self, console: Console | None = None, *, stdin: IO[str] | None = None
    ) -> None:
        self._console = console or Console()
        self._stdin = stdin
        self._constructs: list[LiveConstruct] = []
        self._live: Live | None = None
        # Names of ambient constructs mounted here, so an imperative
        # ``live.suppress(name)`` can find and drop them mid-run.
        self._ambient_names: dict[int, str] = {}
        # The presentation window (spec S8). The held lines and the "window
        # open" flag change only under this lock; the prompt itself runs
        # without it, so producers never wait for an answer.
        self._output_lock = threading.RLock()
        self._window_open = False
        self._held: list[Any] = []
        self._dirty = False

    @property
    def prompt_output(self) -> IO[str]:
        """The stream questions are written to: the console's own stream.

        The router reads it to verify stream compatibility under machine
        formats (it must be stderr there) instead of trusting the type.
        """
        return self._console.file

    # ─── Ambient constructs ─────────────────────────────────────────────

    def adopt_ambient(self, app: Any, descriptor: Any = None) -> None:
        """Pre-mount the ambient constructs eligible for this job."""
        from functualize._engine.ambient import resolve_ambient_constructs

        for construct in resolve_ambient_constructs(app, descriptor):
            name = getattr(construct, "name", type(construct).__name__)
            self._ambient_names[id(construct)] = str(name)
            self._constructs.append(construct)

    def suppress_ambient(self, name: str) -> None:
        """Drop a mounted ambient construct by name (``live.suppress``)."""
        for construct in list(self._constructs):
            if self._ambient_names.get(id(construct)) == name:
                self._remove_construct(construct)
                self._ambient_names.pop(id(construct), None)

    def suppress_all_ambient(self) -> None:
        """Drop every mounted ambient construct (``live.suppress_all``)."""
        for construct in list(self._constructs):
            if id(construct) in self._ambient_names:
                self._remove_construct(construct)
                self._ambient_names.pop(id(construct), None)

    # ─── Live zone (the Live capability's STDOUT binding) ───────────────

    def _renderable(self) -> Group:
        return Group(*[c for c in self._constructs])

    def _ensure_live(self) -> None:
        if self._live is None:
            self._live = Live(
                self._renderable(),
                console=self._console,
                auto_refresh=False,
                transient=False,
                # Rich redirects stdout into the live console by default. On
                # stderr (a machine-format run) that would carry the job's
                # document off stdout, so only the drawn stream is redirected.
                redirect_stdout=not self._console.stderr,
            )
            self._live.start()

    def _refresh_live(self) -> None:
        with self._output_lock:
            if self._window_open:
                # Coalesced: the window's end draws the final state once.
                self._dirty = True
                return
            if not self._constructs:
                return
            self._ensure_live()
            assert self._live is not None
            self._live.update(self._renderable(), refresh=True)

    def _remove_construct(self, construct: LiveConstruct) -> None:
        with self._output_lock:
            try:
                self._constructs.remove(construct)
            except ValueError:
                return
            if self._window_open:
                self._dirty = True
            elif self._live is not None:
                self._live.update(self._renderable(), refresh=True)

    def add(self, construct: LiveConstruct) -> StdoutLiveHandle:
        """Mount a passive construct (a Rich renderable) in the live zone."""
        self._constructs.append(construct)
        self._refresh_live()
        return StdoutLiveHandle(self, construct)

    def panel(self, construct: LiveConstruct) -> StdoutLiveHandle:
        """Mount an interactive construct. STDOUT has no event loop, so it
        degrades to a passive render (identical to :meth:`add`); interactivity
        needs PANEL or EXCLUSIVE."""
        return self.add(construct)

    # ─── Surface ────────────────────────────────────────────────────────

    def handle_event(self, event: StructuredEvent) -> None:
        """Append an event line to scrollback, above the live zone.

        A hosted construct that also consumes events (e.g. a flow tree built
        from the stream) is forwarded to and the live zone re-rendered.
        """
        forwarded = False
        for construct in self._constructs:
            handler = getattr(construct, "handle_event", None)
            if callable(handler):
                handler(event)
                forwarded = True
        if forwarded:
            self._refresh_live()
            return

        # Otherwise, print a one-line summary into scrollback. rich.live.Live
        # prints above the live region when active.
        line = f"[dim]⚡ {event.event_name}[/dim]"
        resource = getattr(event, "resource", "")
        if resource:
            line += f" [dim]({resource})[/dim]"
        self._print(line)

    def write(self, text: str) -> None:
        """Write a scrollback line (used by log rendering)."""
        self._print(text)

    def _print(self, renderable: Any) -> None:
        with self._output_lock:
            if self._window_open:
                self._held.append(renderable)
                return
            if self._live is not None:
                self._live.console.print(renderable)
            else:
                self._console.print(renderable)

    # ─── PromptCollector ────────────────────────────────────────────────

    def collect(self, request: PromptRequest) -> PromptResponse:
        """Ask ``request`` inside the presentation window; typed per intent.

        Validates first, so an invalid choice default raises before anything
        pauses, draws or reads. Off a terminal pair (a direct call the router
        would never make) nothing is read: the request resolves through the
        shared no-owner contract, so a required prompt is refused rather than
        defaulted.
        """
        prompt_answers.validate_request(request)
        stdin = self._stdin if self._stdin is not None else sys.stdin
        if not (_is_tty(stdin) and self._console.is_terminal):
            return prompt_answers.no_owner(request, prompt_answers.NO_TERMINAL_OWNER)
        with self._presentation_window():
            return PlainPrompter(stdin, self.prompt_output).ask(request)

    @contextlib.contextmanager
    def _presentation_window(self) -> Iterator[None]:
        """Pause the zone for one prompt; then drain held output and refresh.

        Opens under the output lock: the flag is set and the live zone stopped,
        so nothing draws over the prompt line. The prompt runs without the
        lock. On exit, under the lock: held lines are written once each, in
        production order, the flag is cleared, and the zone resumes with one
        final frame. If a write raises, the lines not yet written stay queued,
        the flag is still cleared, and the exception propagates.
        """
        with self._output_lock:
            self._window_open = True
            self._dirty = False
            was_live = self._live is not None
            if self._live is not None:
                self._live.stop()
        try:
            yield
        finally:
            with self._output_lock:
                try:
                    while self._held:
                        self._console.print(self._held[0])
                        del self._held[0]
                finally:
                    self._window_open = False
                if self._constructs and (was_live or self._dirty):
                    # Resume with the constructs' final state, once.
                    self._live = None
                    self._refresh_live()

    def close(self) -> None:
        """Stop the live zone (idempotent)."""
        if self._live is not None:
            self._live.stop()
            self._live = None


def _is_tty(stream: IO[str]) -> bool:
    try:
        return stream.isatty()
    except Exception:  # noqa: BLE001 — custom streams may raise any ordinary error
        return False
