# Interactivity Model

How a job talks to a human. The design collapses to a small number of concepts;
see `contributor/adr/001-surface-architecture-collapse.md` for the full rationale.

## Two channels, and only two

The engine's entire live conversation with a UI is two one-method protocols
(both in `functualize.plugin` / `_types.interactivity`):

```python
@runtime_checkable
class Surface(Protocol):                       # engine → UI, 1:N fan-out
    def handle_event(self, event: StructuredEvent) -> None: ...

@runtime_checkable
class PromptCollector(Protocol):               # UI → engine, 1:1 active collector
    def collect(self, request: PromptRequest) -> PromptResponse: ...
```

They are independent: a render-only surface (flow-viz) has no `collect`; the
stdin fallback collects but renders nothing; a full-screen app satisfies both.
`needs_terminal(surface)` is a module-level helper (not a protocol member) that
marks surfaces suspended while a job owns the screen.

A job never touches a Surface. Its whole conversational API is `rc`
(`log`/`emit`/`set_phase`/`prompt_*`); the engine turns those into
`StructuredEvent`s and `PromptRequest`s. That ignorance is what lets one
unmodified job render in a TUI panel, in plain stdout, in a job-owned app, as
MCP gate checkpoints, or under a test double.

## Three rendering surfaces

Who owns the terminal while a job runs, and who draws on it:

| Surface | Terminal owner | Job thread | Job I/O path |
|---|---|---|---|
| **PANEL** | the func TUI | worker thread | events → the TUI output panel |
| **STDOUT** | the func Rich runtime (host exited) | main thread | events → scrollback + a `rich.live` zone (`StdoutSurface`) |
| **EXCLUSIVE** | the job | main thread | the job draws directly via `TTY` |

Resolution ladder (top wins, `_cli/orchestrator.resolve_surface`): a `tty: TTY`
requirement → EXCLUSIVE; else a job hint (`@surface_hint("stdout"|"panel")`,
cached on the descriptor) → the `tui.default_surface` setting → the framework
default. Clamped by the capability floor: EXCLUSIVE needs a real terminal, so
MCP/CI/piped contexts refuse a `tty: TTY` job with `TerminalUnavailable`.
Direct `func <job>` runs consult only the *explicit* rungs
(`explicit_surface` + `app/adapters/surface_gate.wants_stdout_surface`): a
`StdoutSurface` is registered when the job `uses_live`, an ambient construct
is eligible, or hint/setting say STDOUT — otherwise plain output is untouched.

## Job-facing capabilities

A job declares where it renders in its signature; the markers (plus
`@suppress_live`/`@surface_hint` declarations) are harvested statically into
the descriptor cache (v7), so warm/lazy boot routes without importing the job:

| Capability | Meaning |
|---|---|
| `tty: TTY` | HARD requirement: terminal ownership. `tty.run(app)` runs a job-owned UI; `tty.ctx` is the `RunContext`. Forces EXCLUSIVE; refused off a terminal. |
| `tty: TTY \| None` | preference: injected when EXCLUSIVE can be granted, else `None` — an adaptive job branches. |
| `live: Live` | per-surface live-display channel. `live.add(construct)` renders a `LiveConstruct` (a Rich renderable); `live.panel(construct)` additionally mounts it as an interactive PanelHost panel in the func TUI (passive render on STDOUT). Always injected, degrading to a no-op where there is no live surface. |

## Prompt routing — which collector answers

`rc.prompt_*()` is context-free at the call site: the job asks, and the *caller's*
context decides who answers. This table is the contract every prompt path must
satisfy.

| Caller context | Active `PromptCollector` | Headless / timeout behavior |
|---|---|---|
| CLI direct at a TTY, no STDOUT zone | core inline Textual collector (H1); plain fallback when it cannot draw | non-TTY → `default` / `InputNotAvailable`; **never blocks** |
| CLI direct with live, ambient, or explicit STDOUT preference | `StdoutSurface` prompt (H2) | non-TTY prompts use the headless rung |
| Inline TUI, PANEL job | `PromptDock` in the running TUI (H4) | TUI remains mounted |
| Inline TUI → STDOUT handoff | direct CLI's H1 or H2, through the same terminal gate (H5) | TUI returns after the job |
| Inline TUI → required `tty: TTY` handoff | job-owned `TextualApp` modal while mounted (H6) | TUI draws nothing until return |
| Direct job-owned `TextualApp` | its modal while mounted (H7) | interactive |
| MCP tool call | gate strategy — **no** interactive collector | never blocks; gate checkpoint or `default` |
| Inbound AI | AI gate strategy | policy-driven default |
| Outbound AI job | none interactive | `default` or job-supplied value |
| Non-interactive / background | none | `default` / `InputNotAvailable`; never blocks |
| Test | `TestRunContext` / mock collector | deterministic from the fixture |

**Invariant: the kernel stdin collector activates only at a TTY and when no
host or registered collector answers** (`_engine/capabilities/stdin_collector.py`).
MCP, CI, and background runs stay inert unless an adapter supplies a policy.
The host's stack outranks registered collectors, which outrank stdin fallback.
Plain fallback reads are bounded on POSIX; `--emit-format json`/`ndjson` routes
prompts to stderr so stdout remains a document.

> Vocabulary note: this is the `Surface` / `PromptCollector` model
> (`_types/interactivity.py`). The dynamic-input-bar proposal states the same
> table in terms of `InputProvider`, which ADR-001 collapsed — see
> `contributor/adr/001-surface-architecture-collapse.md`. Prefer this one.

## The surface stack

`app._surfaces` holds boot-registered surfaces; `app._surface_stack` holds
phase-scoped ones (a job-owned app pushed by `TTY.run` for its window,
`finally`-popped). `_engine/surface_routing` fans events to all surfaces except,
while an exclusive terminal window is active, other terminal surfaces (headless
ones — log files, MCP progress, test recorders — always receive). Prompts resolve
top-of-stack; `Live` binds to the active live-capable surface.

## Where code lives

| Concern | Location | Public API |
|---|---|---|
| `Surface` / `PromptCollector` / `LiveConstruct` | `_types/interactivity.py` + `plugin/` re-export | `from functualize.plugin import Surface, PromptCollector, LiveConstruct` |
| `PromptRequest`/`Response` | `_types/` + `plugin/`/`job/` re-export | `from functualize.plugin import PromptRequest` |
| `TTY` / `Live` capabilities | `_engine/capabilities/{tty,live}.py` | `from functualize.job import TTY, Live` |
| Surface routing (fan-out, collect, live zone) | `_engine/surface_routing.py` | internal |
| Surface stack (`push_surface`/`pop_surface`) | `app/core.py` | `FunctualizeApp` |
| `rc.emit` / `rc.prompt_*` | `_engine/capabilities/runcontext.py` | `rc.emit(...)` / `rc.prompt_*(...)` |
| Kernel stdin fallback | `_engine/capabilities/stdin_collector.py` | internal |
| `TextualApp` / `StdoutSurface` / `PromptDock` / inline prompts | `functualize/ui/` (the `[cli]` extra) | `from functualize.ui import TextualApp, StdoutSurface, PromptDock, inline_prompt_session` |
| Surface-resolution ladder + terminal host + handoff | `app/adapters/surface_gate.py`, `_cli/orchestrator.py`, `_cli/inline_tui.py` | `terminal_host` is public at the adapter path |
| Inactive inline compatibility package | `plugins/adapters/functualize-inline/` | no module or entry point |
| Flow visualization plugin | `plugins/adapters/functualize-flow-viz/` | separate package |

## The parameter door keeps the same rule

`Stdin`-parameter resolution (`_engine/stdin_reader.py`) states the same rule
the prompt door above is built on — a run blocks on a human or on data only
when the human or the data is actually there — but the two doors project it
differently, deliberately. The prompt door asks "should someone be asked?": a
TTY, and nothing else. The parameter door asks "what did the user pipe?":
nothing — a terminal, a pipe that is never written, or an empty stream — keeps
the parameter's own default; content deposits the content. An iterator-typed
parameter is the documented opt-in to waiting and gets the lazy NDJSON stream
on any non-TTY. Decision record:
`contributor/adr/033-optional-stdin-empty-stream.md`.

## Design principle

> The engine emits `StructuredEvent`s to every registered `Surface` and routes a
> `PromptRequest` to one active `PromptCollector`. It never knows which UI is
> active. A job never knows either — it only speaks `rc`.

Exceptions inside a surface's `handle_event` are logged and swallowed — one
misbehaving surface never interrupts a job or starves its peers.

## Design State and Contracts (`0.6.0` Consolidation)

### As-built (`0.6.0`)

- **Run-owned prompt authority & explicit collection:** Governed by
  [`ADR-048`](../adr/048-a-run-owns-its-prompts.md),
  [`ADR-049`](../adr/049-explicit-input-collection.md), and
  [`ADR-050`](../adr/050-host-owned-terminal-prompts.md). Wire doors (`http`,
  `lambda`, `mcp`) have no terminal authority; nested and re-entrant authority
  only narrows; missing required inputs prompt only when explicitly opted in
  via `PromptIfMissing` and an authorized `RunRequest.input_collector`.
- **Headless execution vs headless behavioral components:** *Headless
  execution* runs without a local terminal UI and must never implicitly prompt
  stdin. *Headless behavioral components* (reusable interaction state/behavior
  decoupled from rendering) are a separate concept still in unapproved research.
- **Plain-output capture invariants:** The terminal host owns plain stdout and
  stderr capture; capture lifecycle is bounded to execution; partial lines are
  buffered; structured `out.emit()` remains separate from plain output; plain
  `print()` is outside the secrets non-disclosure guarantee.
- **Shipped presentation SPIs verified in `src/functualize/`:**
  - `_types/interactivity.py`: `Surface`, `PromptCollector`, `LiveConstruct`
  - `_types/input_modes.py`: `InputMode`, `InputModeRegistry`
  - `_types/run_request.py`: `SurfacePolicy`
  - `plugin/protocols.py`: `SignatureProvider`, `InteractiveContent`,
    `DisplayProvider`, `PanelProvider`, `BarRenderer`
  - `_cli/tui/insert_mode.py`: `SmartBarProtocol`
- **Known scaffold drift (not implemented protocols):** Scaffold templates
  under `src/functualize/_cli/scaffold/` still reference `OutputRenderer` and
  `InputProvider`, neither of which exists in `src/functualize/`.

### Approved Target (Unbuilt Session & Operator Contracts)

- **Operator model & event stability:** Versioned read/command vocabulary
  over runs, scopes, jobs, settings, and pending prompts, with stable event ids
  and per-run ordering.
- **Host-switch restoration & slow-screen isolation:** Interaction resources
  restore on every managed exit; a failed restore releases the claim, reports
  the failure, and refuses the next prompt until safe; runs never block on a
  slow screen.
- **Separate outcome semantics:** Ordinary input, ordinary confirmation, and
  Gate resolution maintain distinct outcome/timeout/cancel semantics.

### Proposed Evolution (Not Approved)

- Headless behavioral component abstractions (for example DataTable, SmartBar
  state extraction, and composable Blocks) separating Domain state, Semantic
  interaction state, Headless component state, and Renderer state.
- Optional cross-frontend adapter targets and behavioral conformance suites.
- Do not introduce a new presentation registry before auditing overlap among
  the existing SPIs above and removing the phantom scaffold references.
