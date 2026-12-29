# Interactivity

How a job talks to a human — prompts, live output, and job-owned UIs. A job
never imports a UI; it speaks only to its `RunContext` (`rc`), and the framework
routes that to whatever surface is active.

## The two channels

The engine's entire live conversation with a UI is two one-method protocols:

- **`Surface`** — `handle_event(event)`. The engine fans every non-framework
  event out to every registered surface (the TUI panel, a stdout renderer, a
  log file, a job-owned app).
- **`PromptCollector`** — `collect(request) -> response`. Exactly one active
  collector answers `rc.prompt_*()` at a time.

They are independent — a render-only surface has no `collect`; the stdin
fallback collects but renders nothing; a full-screen app does both. Register
either (or both) with `app.extensions.register_surface(obj)`.

## Where a job renders: three surfaces

| Surface | Terminal owner | Job renders via |
|---|---|---|
| **PANEL** | the `func` TUI | events → the TUI output panel |
| **STDOUT** | the `func` Rich runtime | events → scrollback + a live zone |
| **EXCLUSIVE** | the job itself | the job draws directly (`TTY`) |

The surface is resolved by a ladder (top wins): a `tty: TTY` requirement forces
EXCLUSIVE; otherwise a job hint → the `tui.default_surface` setting
(`panel`/`stdout`) → the framework default. EXCLUSIVE needs a real terminal, so
a `tty: TTY` job run over a pipe/CI/MCP is refused with `TerminalUnavailable`.

## Prompting — `rc.prompt_*()`

From any job, ask the user a question; it renders as terminal input, a Textual
modal, or an MCP gate depending on the active collector:

```python
def deploy(config: DeployConfig, rc: RunContext) -> str:
    if not rc.prompts.confirm("Deploy to production?", default=False):
        return "cancelled"
    region = rc.prompts.choice("Region", ["us-east-1", "eu-west-1"])
    return f"deploying to {region}"
```

At an interactive terminal with no active host, a built-in TTY-gated stdin
collector answers. In a non-terminal context (piped, CI, MCP, background),
prompts resolve to their `default`, or raise `InputNotAvailable` when required
with no default — a job never blocks a headless run.

### Where a prompt goes

The same `rc.prompt_*()` call reaches a different collector depending on how the
job was started. The job does not choose, and does not need to know:

| Caller context | Active `PromptCollector` | Headless / timeout behavior |
|---|---|---|
| CLI direct (`func deploy`, no TUI), no live zone | core inline Textual prompt (H1); plain fallback when Textual cannot draw | non-TTY → `default` / `InputNotAvailable`; **never blocks** |
| CLI direct with `live: Live`, an eligible ambient construct, or explicit STDOUT preference | core STDOUT zone's prompt (H2) | non-TTY prompts use the headless rung |
| Inline TUI (bare `func`), PANEL job | the running TUI's `PromptDock` (H4) | TUI remains mounted |
| Inline TUI → STDOUT handoff | same collector as direct CLI for that job (H5): H2 when the STDOUT predicate holds, H1 otherwise | TUI returns after the job |
| Inline TUI → required `tty: TTY` handoff | the job-owned `TextualApp` modal while mounted (H6) | TUI draws nothing until return |
| Direct job-owned `TextualApp` | its modal while mounted (H7) | interactive |
| MCP tool call | gate strategy — **no** interactive collector | never blocks; gate checkpoint or `default` |
| Inbound AI | AI gate strategy | policy-driven default |
| Outbound AI job | none interactive | `default` or job-supplied value |
| Non-interactive / background | none | `default` / `InputNotAvailable`; never blocks |
| Test | `TestRunContext` / mock collector | deterministic from the fixture |

The kernel stdin collector activates only at a TTY and only when no host or
registered collector can answer. A registered collector is a fallback, not an
override of the active host. MCP, CI, and background runs stay inert unless
their adapter supplies an explicit policy.

When Textual cannot draw (for example `TERM=dumb` or a worker thread), H1 uses
the plain prompt. On POSIX, its read has a bounded timeout; on other platforms
the prompt says `(no timeout on this platform)`. A timeout returns the default
with source `timeout`, or raises when the prompt requires an answer.
With `--emit-format json` or `ndjson`, prompts and live output use stderr so
stdout remains a clean document; terminal ownership checks stdin and stderr.

### What an answer means

Every terminal collector — the CLI's stdout surface for a `live: Live` job, the
kernel stdin collector — answers from one shared table, so the value a job gets
does not depend on which of them asked. `rc.prompts.ask(PromptRequest(...))`
returns that response unchanged:

| Intent | Typed answer | Empty answer (Enter) |
|---|---|---|
| neutral / proceed confirm | `y`/`yes` → `True`; anything else → `False` | the declared default (`"default"`); `True` with none |
| destructive confirm | only `yes` (any case or spacing) → `True`; `y` → `False` | `False` |
| select | the number of an enabled choice → that choice's **value** | the declared default; with none, asked again |
| multi-select | comma-separated numbers → the enabled values, in choice order; `-` selects none | the declared default (`"default"`); `[]` with none |
| text / secret | the text | the declared default; `""` with none |
| acknowledge | `True` | `True` |

- A widget that highlights or ticks the declared default reports `"default"` when
  you accept it unchanged, exactly like Enter in the plain prompt.
- An unknown or disabled number is asked again under the same deadline; it never
  picks the default for you.
- Ctrl-C or end of input is `value=None, source="cancelled"`, even with a default.
  An elapsed `timeout=` is the default with `source="timeout"`.
- `-` is the plain terminal's spelling of *select none*; other presentations offer
  their own equivalent action.
- A secret is never echoed: on a POSIX terminal echo is turned off before the
  question is written and restored on every exit. If the terminal cannot hide
  input, nothing is read and the prompt resolves like an unanswerable one (its
  default, or `InputNotAvailable` saying the terminal cannot hide secret input).
  On Windows the console's own no-echo read is used, only for the real console
  stdin.
- A `select` default must be one of its enabled choices, and every item of a
  `multi-select` default too: anything else raises `ValueError` naming the job,
  the question, the default and the enabled values — before anything is drawn,
  and the same at a terminal, headless, on timeout or busy.

### Machine formats and concurrent prompts

Under `--emit-format json` or `ndjson`, stdout carries only the document: the
live zone, scrollback lines and every prompt move to **stderr**, and a run asks
only when stdin and stderr are terminals. In normal formats the pair is stdin and
stdout, as before. The format is the run's own, resolved once, so two runs in one
process can use different pairs.

Each run carries its own authority to prompt. A run started from a terminal door
(`func <job>`, the TUI, `app.execute`) may ask; a run started over HTTP, MCP, Lambda
or an event submission never asks, even when the server process happens to own a
TTY — and nothing nested under it, or re-entered from it, gains that authority.
A surface a run opens (the stdout surface, a job-owned app, the TUI's live panel)
answers prompts and hosts `Live` constructs **for that run only**.

One prompt owns the terminal at a time. A second prompt that arrives while one is
open — another run, another parallel item, another app in the same process, or
another `func` process on the same terminal — does not wait and does not read:
it resolves at once like an unanswerable one, with the reason *terminal busy with
another prompt*. On POSIX this uses an advisory lock on the terminal device, so it
also serializes prompts of separate processes sharing one terminal. On Windows the
supported boundary is one application per process prompting at a terminal at a
time. While a prompt is open on the stdout surface, live updates and event lines
are held and drawn once afterwards, in order.

One restriction keeps stdout pure: a process that emits a machine document must
not also run concurrent normal-format runs that write to stdout themselves (for
example `out.emit` from an `auto` run started with `app.execute`). Event-only
concurrent runs are fine.

Embedders opening the stdout surface themselves pass the run's request:
`stdout_live_session(app, descriptor, request=request)`, where `request` comes
from `functualize.app.utils.with_interaction(RunRequest(...))` and is the same
request handed to the run. Its `output_format` picks the stream and its grant
binds the surface to the run. A terminal collector that wants to be eligible
under machine formats exposes `prompt_output`, the stream it writes questions to,
which must be stderr there.

## Live output — the `Live` capability

A job that wants a live-updating view declares `live: Live` and pushes a
construct (a Rich renderable):

```python
class SyncTable:
    def __init__(self, total): self.total, self.done = total, 0
    def __rich__(self):
        from rich.table import Table
        t = Table(title=f"Syncing {self.done}/{self.total}")
        t.add_column("progress"); t.add_row("█" * self.done)
        return t

def sync(config: SyncConfig, rc: RunContext, live: Live) -> str:
    table = SyncTable(config.files)
    handle = live.add(table)
    for i in range(config.files):
        table.done = i + 1
        handle.update()          # the surface owns the cursor + repaint
    return "done"
```

`live` is always injected and degrades: it renders into a `rich.live` zone on
`func sync`, and no-ops where there is no live surface. The construct owns only
its state; the surface owns the cursor. The raw fallback is Rich's own off-TTY
degradation — no second renderer.

## Job-owned UIs — the `TTY` capability

A job that draws its own full-screen UI declares `tty: TTY` and runs a
`TextualApp` (from `functualize.ui`, the `[cli]` extra):

```python
from functualize.ui import TextualApp

def edit(rc: RunContext, tty: TTY) -> str:
    class EditorApp(TextualApp[None]):
        BINDINGS = [("q", "quit", "Quit")]
        def compose(self):
            from textual.widgets import TextArea
            yield TextArea("Edit me. q to quit.")
    tty.run(EditorApp())
    return "edited"
```

`TextualApp` is the batteries-included base: engine events reach `on_func_event`
(marshaled onto the loop thread, buffered until mount) and `rc.prompt_*()` is
answered by a modal — no threading work from you. `tty.ctx` is the `RunContext`,
the sanctioned API handle for the app.

**Selecting a `tty: TTY` job in the `func` TUI hands off:** the shell steps
aside, the app owns the screen, and the shell relaunches when the app exits.

### Adaptive jobs

`tty: TTY | None` is a preference — injected when the job can own the terminal,
`None` otherwise; `live: Live` is always injected and degrades when no live zone
is available. One job renders two ways from its signature:

```python
def report(config: ReportConfig, rc: RunContext, live: Live,
           tty: TTY | None = None) -> str:
    if tty is not None:
        tty.run(ReportApp())          # full-screen when we own the terminal
    else:
        live.add(ReportTable())       # a live table otherwise
    return "reported"
```

## Custom surfaces

A plugin renders events by implementing `Surface` and registering it:

```python
from functualize.plugin import PluginHost

class LogFileSurface:
    needs_terminal = False            # keep receiving even while a job owns the screen
    def handle_event(self, event):
        with open("run.log", "a") as f:
            f.write(f"{event.event_name} {event.payload}\n")

class MyPlugin:
    name = "log-file"
    def __call__(self, app: PluginHost) -> None:
        app.extensions.register_surface(LogFileSurface())
```

`handle_event` is called on worker threads; a UI surface must marshal onto its
own loop (use `TextualApp`). Exceptions are logged and swallowed — one bad
surface never breaks a job or its peers.

## Built-in and plugin surfaces

- **stdin fallback** (kernel) — a zero-config `PromptCollector` for `rc.prompt_*`
  at a terminal when no host or registered collector answers.
- **`StdoutSurface`** (`functualize.ui`, `[cli]`) — the one-writer rich stdout
  runtime: scrollback + a live zone + prompts. Hosts `live: Live` constructs.
- **`PromptDock` and `inline_prompt_session`** (`functualize.ui`, `[cli]`) —
  host-owned Textual prompts in the TUI panel and direct CLI, respectively.
- **`functualize-flow-viz`** — an inline execution-tree visualization.

See `examples/standalone/showcase/` (the `jobs/surfaces.py` module) for a
runnable project exercising every surface, and
`contributor/architecture/interactivity-model.md` for the internals.
