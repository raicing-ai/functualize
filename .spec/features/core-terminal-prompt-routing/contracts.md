## Contracts — core-terminal-prompt-routing

External interfaces only: what a job author, a plugin author, an embedder, an operator at a
terminal and a packager can observe. The behaviour behind each is in `spec.md` §5. Names
marked *provisional* follow shape §7 (shape:L184) and may be renamed in Plan without reopening
the spec.

### C1 — Job authoring surface: unchanged

```python
from functualize.job import RunContext, TTY, Live

def run(rc: RunContext, tty: TTY | None, live: Live) -> str:
    rc.prompts.confirm(question, *, destructive=False, default=None,
                       context_message=None, context_data=None) -> bool
    rc.prompts.choice(question, choices, *, default=None, context_message=None) -> str
    rc.prompts.text(question, *, default=None, secret=False, placeholder=None,
                    validator=None, context_message=None) -> str
    rc.prompts.ask(request: PromptRequest) -> PromptResponse
    tty.run(app) -> Any
```

No signature, default or exception changes (shape:L135, L179). What changes is *who answers*
(C4), and where a `tty: TTY | None` job runs when started from bare `func`: it is handed the
real terminal (never run in PANEL) and receives a live handle; calling `tty.run` makes that
window EXCLUSIVE (member decision A; `spec.md` B3).

### C2 — Shared vocabulary: unchanged types

From `functualize.plugin` / `functualize.job` (defined in `_types/interactivity.py`):

| Type | Contract kept |
|---|---|
| `PromptIntent` | The eight members `CONFIRM_DESTRUCTIVE`, `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED`, `SELECT`, `MULTI_SELECT`, `TEXT_INPUT`, `SECRET_INPUT`, `ACKNOWLEDGE` |
| `PromptRequest` | Every field kept; `source_job` filled by `Prompt.ask` |
| `PromptResponse` | `value`, `source ∈ {"user", "default", "timeout", "cancelled"}`; the `was_cancelled` / `was_timeout` / `is_user_input` properties |
| `InputNotAvailable` | Raised for a required prompt with no default when no collector may answer (no owner, or busy — `spec.md` B6). No new exception type |
| `PromptCollector` | `collect(request) -> PromptResponse`, blocking the caller's thread until answered, timed out or cancelled |
| `Surface`, `LiveConstruct`, `needs_terminal` | Unchanged |

The **value** returned per intent is `spec.md` B4; the **source** per event is B4–B5.

### C3 — Plugin and embedder surface

| Surface | Contract |
|---|---|
| `FunctualizeApp.push_surface(s)` / `pop_surface(s)` | Unchanged signatures. A pushed collector answers only for the window it was pushed for; the innermost window wins (`spec.md` B1.1) |
| `app.extensions.register_surface(s)` | Unchanged signature. A registered **Surface** still receives events. A registered **collector** answers only when no host has attached a collector for the run (Q1 → a; `spec.md` B1) |
| `functualize.plugins` entry point named `inline` | **Removed** with the distribution. Nothing in the workspace declares it (`spec.md` B9) |
| A stale `functualize-inline` (≤ `0.4.0`) installed beside the new core | Its `functualize.plugins` entry point is **skipped** by the loader, with one log line: *"functualize-inline is retired; its prompts are built into functualize[cli]. Run `pip uninstall functualize-inline`."* (`spec.md` B10 step 4) |
| `functualize.ui` public exports | Today `MODAL_CSS`, `Display`, `FuncEvent`, `PromptModal`, `StdoutSurface`, `TextualApp`, `stdout_live_session` — all kept; `stdout_live_session` gains keyword `stderr: bool = False`. **Plan adds two** (`plan.md` §5, ADR-046, pending member confirmation): `PromptDock` — a Textual widget that is a `PromptCollector` rendering prompts inside any layout (the TUI panel uses it; `_cli` may only use public names) — and `inline_prompt_session(app)` — the context manager attaching the direct-CLI inline collector. The per-intent presentation, the inline collector class and the thread bridge stay internal. Each new name gets an `examples/` caller |
| `functualize.app.adapters.surface_gate.terminal_host(app, descriptor, *, uses_live, output_format=None)` | **New** (Plan). The one decision every direct-run door uses (cold, warm, TUI handoff): STDOUT zone, inline collector, or nothing |
| Kernel imports | `functualize.app`, `functualize.job` and every `_`-prefixed kernel layer still import no Textual (`tests/test_typer_isolation.py`; shape:L155, L192) |

### C4 — Routing contract (observable)

The host matrix of `spec.md` B2, restated as the contract a test asserts:

| Context | Answers | Never happens |
|---|---|---|
| `func <job>`, stdin and stdout TTYs, no STDOUT zone | inline Textual prompt from `functualize.ui` | `input()`; full-screen takeover |
| `func <job>` with a STDOUT zone | `StdoutSurface` prompt, live paused | a Textual app competing with the zone |
| `func <job>`, either stream not a TTY | nobody → default / `InputNotAvailable` | any read of stdin; any Textual app |
| bare `func` → PANEL job | the running inline TUI, inside its panel | a second `App`; `input()`; the TUI unmounting |
| bare `func` → STDOUT handoff | as the matching direct-CLI row | the TUI drawing during the run |
| bare `func` → required `tty: TTY` | the job's `TextualApp` modal | the TUI drawing or collecting during the run |
| `tty.run(TextualApp(...))` | that app's modal while mounted | a modal from an unmounted app |
| MCP / HTTP / Lambda / CI | nobody, unless the adapter supplies a headless policy | Textual; `input()` |
| a second concurrent prompt to a host already showing one | nobody → default / `InputNotAvailable` (`busy`) | a stacked or nested prompt |

Gate prompts (`PromptStrategy`) obey the same rows.

### C5 — Command line

| Invocation | Contract |
|---|---|
| `func <job>` on a TTY | Shows host-owned prompts; exit code from the job as today |
| `func <job>` piped / in CI | A required prompt fails promptly: `InputNotAvailable` text on stderr, non-zero exit; never waits on stdin (shape:L136) |
| `func <job>` declaring `tty: TTY`, no terminal | Existing refusal text, `ExitCode.REFUSED` (3), before the body |
| `func <job> --emit-format json` / `ndjson` | stdout parses as the declared format and carries no box-drawing or ANSI glyphs (shape:L141); prompt placement per Q6 |
| bare `func` | PANEL prompts appear in the TUI's own panel |

No new flag, setting or environment variable is added. `NO_COLOR`, `TERM` and `CI` are read
only as `spec.md` B5 states.

### C6 — Diagnostics (*provisional wording*)

`InputNotAvailable` text names, in this order: the job, the question, the reason (`no terminal
owner` | `terminal busy with another prompt`), and the remedy (`pass default=` or run at an
interactive terminal). Secrets never appear in it.

### C7 — Packaging

| Item | Before | After |
|---|---|---|
| `functualize[cli]` | `textual>=8.0`, `textual[syntax]>=8.0`, `textual-autocomplete>=4.0.0` | Unchanged; supplies every terminal prompt presentation |
| `functualize[all]` | includes `functualize-inline` | does not |
| `[tool.uv.sources]`, workspace members | include `functualize-inline` | do not |
| `func builtin plugins` catalog | row `inline` / `functualize-inline`, `recommended = true` | row removed |
| `func scaffold full-interactivity` | depends on `functualize-inline>=0.1.0`, entry point `inline = "functualize_inline.plugin:InlinePlugin"` | neither; prompts come from `functualize[cli]` |
| Tested Textual versions | — | the `[cli]` floor (`8.0`) and the latest release (K-T6) |
| `functualize-inline` on PyPI | `0.1.0`–`0.4.0`, active plugin | One final tombstone version, published once by the next core release: `Development Status :: 7 - Inactive`, depends on `functualize[cli]>=<that release>`, no code, no entry point, README pointing at `functualize[cli]`. The project is then archived; later releases do not build it (`spec.md` B10) |

### C8 — Observable test artefacts

Named by the shape (shape:L141, L221); file names *provisional*:

- `pytest-textual-snapshot` baselines for each shared intent presentation (inline widget and
  panel prompt) at 80 and 40 columns; none contains a secret value.
- pexpect PTY transcripts for `func <job>` and bare `func` answering by keystrokes.
- No new user-facing file is written at runtime.
