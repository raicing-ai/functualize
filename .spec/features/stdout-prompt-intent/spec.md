## Spec — typed prompt answers on the stdout surface and the stdin fallback

**Phase:** Specify. **Shape:** `shape.md` at `34c0d3ed1c085729dd42903276e38628419e2ae3`
(approved; the approval and its private alignment record live in the tracker, not here).
**Base:** `origin/master` `ccdf2bf05327c42caf3e3a7126727b8711e98c71`. The shape was measured
at `dfc5823d`; `git diff --stat dfc5823d ccdf2bf0` over every closure path in §2 is empty,
so its measurements still hold. **Shared primitives source:** `523ecaced25b4d445424d75f0c7c0ec337ce05ee`.
**Reused decisions:** `core-terminal-prompt-routing` spec at `e7b74dcc` — B1 (routing rule,
registered collectors below the host), B4 (one meaning per intent), B5 (cancel, timeout,
`--emit-format`), B6 (no owner, busy). They are cited by letter-number below and are not
re-decided here.

The member's decisions D1 and D2 are recorded in §8 and carried into S4, S6, C4, C7 and the
acceptance criteria. Everything else in this file is derived
from the shape, the reused decisions and the code at the base.

### Alignment

Product-reference preflight re-run for Specify on the pinned edition. Every behavior here is
ALIGNED with, or an IMPLEMENTATION-GAP against, recorded intent ("prompt intents are typed: a
negative confirmation is False, an EOF/cancel is not an approval, a secret is not echoed";
the stdout collector uses "shared typed intent semantics, not raw text"; headless never reads
or echoes). Automatic missing-input collection, command grammar and wire surfaces are
OUT-OF-SCOPE (§7). Two findings (D1's carried-test conflict, D2's registered-collector regression) were put to
the member and decided (§8); no reference-book change is proposed. The sourced matrix is the private sidecar.

### 1. Problem

A job that declares `live: Live` and runs as `func <job>` asks its questions through
`StdoutSurface`. Its `_ask` (`src/functualize/ui/stdout_surface.py:223-240`) prints one generic
`console.input()` line for every `PromptIntent` and returns the typed text. So a select
answered `2` hands the job `"2"`, not the declared choice value; any string passes as a
choice; a multi-select is one string; a secret is echoed; acknowledge returns typed text; a
destructive confirm passed through `ask()` accepts `y`; Ctrl-D returns the default labelled
`cancelled`.

The same meanings are decided a second, different way in the kernel's `StdinCollector`
(`_engine/capabilities/stdin_collector.py:67-183`), and a third way in `Prompt.ask`'s no-owner
path (`_engine/capabilities/prompt.py:127-135`). This feature makes all three use the one
shared table and plain presentation carried from `523ecace`. Machine-format runs keep stdout as
the document and prompt on stderr.

### 2. Premises, verified at the base

| # | Premise | Evidence (command or locator) |
|---|---|---|
| P1 | `_ask` returns raw text for every intent | `stdout_surface.py:223-240` |
| P2 | `rc.prompts.confirm` already coerces `"n"` to `False`; a confirm-only test cannot detect the defect | `prompt.py:170-177` |
| P3 | Off a terminal, production routing never reaches `_ask`. `StdoutSurface.needs_terminal` is `True` (`stdout_surface.py:92`), and `active_collector` skips terminal-dependent collectors unless stdin **and** stdout are TTYs (`_engine/surface_routing.py:92-106`). `Prompt.ask` then refuses or defaults (`prompt.py:127-135`). So `_ask`'s off-terminal branch (default returned even when required) and its read of piped stdin are reachable only by calling `StdoutSurface.collect` directly. **This corrects shape §3's wording, not its rule**: the low-level witness (AC-3) keeps covering the direct call | read; the `CHANGELOG.md` "redirected streams cannot answer terminal prompts" entry records the same gate |
| P4 | Exactly three production calls open a `StdoutSurface`: cold `app/adapters/lazy_command.py:119`, warm `app/adapters/click_params.py:576`, TUI handoff `_cli/inline_tui.py:227` | `rg -n "stdout_live_session" src plugins --glob '!**/tests/**'`: 3 calls plus the definition and re-export |
| P5 | The warm door opens the stdout surface **before** `build_request` resolves an ambient output format. The surface's stream and the run's format can therefore disagree for an embedded app whose root callback sets `ctx.obj["output_format"]` | `click_params.py:568-590`; `_request_builder.py:126-149` |
| P6 | The TUI handoff has no machine-format grammar. It builds `RunRequest(surface="tui.shell")` with no `output_format` (so `"auto"`), parses only job fields, writes its cursor reset to stdout and attaches a stdout log handler for the run | `_cli/inline_tui.py:200-260`. `--emit-format` is a global flag before the job name (`docs/guides/composition.md` §5.5) |
| P7 | `StdinCollector` writes questions to stdout (`print`/`input`) and reads secrets with `getpass`. It differs from B4: an empty confirm with a default is labelled `user`; an invalid select number returns the default or `cancelled`; a disabled choice returns the default labelled `user`; destructive `y e s` is `False` | `stdin_collector.py:98-183` |
| P8 | While a prompt is open the live zone is stopped, but nothing serializes writers. `handle_event`/`write` → `_print` write through the stopped `Live`'s console, and a construct update → `_refresh_live` refreshes it. Both can land in the middle of the prompt line | `stdout_surface.py:142-147, 171-221` |
| P9 | The legacy `functualize-inline` plugin registers a terminal-dependent collector (`needs_terminal` unset, so `True`). Its plain fallback prints questions and reads answers on stdout/stdin | `plugins/adapters/functualize-inline/src/functualize_inline/plugin.py:62, 207-333` |
| P10 | The carried `PlainPrompter` controls echo only through POSIX `termios`. On Windows the read is unbounded and nothing hides the secret (`plain_prompt.py` `_selectable_fd`, `_LineReader._echo_off`). Master's `StdinCollector` hides it with `getpass`. Windows builds ship | `.github/workflows/release.yml:189,298` |
| P11 | One carried test violates the approved invalid-default rule (Q-3): `test_timeout_returns_the_default_labelled_timeout` builds `SELECT` with `default="eu"` and **no choices** | `git show 523ecace:tests/primitives/test_prompt_answers.py` (lines 129-130) |
| P12 | The direct CLI's refusal contract is exit status `2` with `InputNotAvailable` in the output | `tests/integration/test_noninteractive_prompt_refusal.py:307,338,358` |
| P13 | No test pins `Prompt.ask`'s current no-owner wording | `rg -n "No InputProvider registered"`: one hit, `prompt.py:130` |

Prior art kept: ADR-001 (exactly one active collector, by stack position); the interactivity
model's prompt-door rule ("a TTY, and nothing else", so `CI` is no signal); pitfall 23
(cold/warm parity); `contributor/guides/wiring-discipline.md` (every production path named
and broken once).

### 3. User stories

- **U1.** At a terminal I pick "2. US (us)" and the job receives `"us"`. A bad number asks me
  again; it never picks for me.
- **U2.** I decline, cancel or run out of time, and the job sees exactly which one happened:
  `False`, `cancelled`, or the default labelled `timeout`.
- **U3.** In CI, with a stream redirected, no prompt reads my pipe or waits. A defaulted prompt
  uses its default; a required one stops the run with a clear message.
- **U4.** With `--emit-format json` at a terminal, I still answer on screen, and `out.json`
  holds only the document.
- **U5.** I type a secret and it never appears on screen. Where the terminal cannot hide it, I
  am not asked.
- **U6.** Live output keeps flowing around the prompt: nothing is drawn over my input line,
  and nothing is lost.

### 4. Hosts and routes this spec covers

| Route | Entered by | Collector that answers at a terminal | Claim |
|---|---|---|---|
| R1 | `func <job>` cold (no discovery cache), job with a stdout live zone | the run's `StdoutSurface` | full |
| R2 | the same, warm (cached metadata) | the run's `StdoutSurface` | full |
| R3 | bare `func` TUI → STDOUT handoff of a live job | the run's `StdoutSurface` | full, normal format only (P6) |
| R4 | `func <job>` without a live zone, or an embedder's `app.execute` at a terminal, no registered collector | `StdinCollector` | full |
| R5 | any run where nothing may answer | none: shared no-owner result | full |
| R6 | a registered collector (legacy inline plugin, embedder dialog) | that collector | **transitional, not claimed** (S10) |
| R7 | a job-owned `TextualApp` modal (`tty: TTY`) | the modal | **not touched** (S10) |

### 5. Behaviour

#### S1 — One answer table

On R1–R4, every response comes from the shared table (B4, carried
`_primitives/prompt_answers.py`). Value and source are separate observations.

| Intent | Typed answer → value, source | Empty answer → value, source |
|---|---|---|
| `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED` | `y`/`yes` (any case) → `True, user`; anything else → `False, user` | declared default → `bool(default), default`; no default → `True, user` |
| `CONFIRM_DESTRUCTIVE` | `yes` with any case and any spaces, inside or around (`y e s`) → `True, user`; anything else, including `y` → `False, user` | `False, user` |
| `SELECT` | the number of an **enabled** choice → that choice's declared `value`, `user` | valid declared default → `default, default`; no default → asked again (S2) |
| `MULTI_SELECT` | comma-separated numbers → list of the enabled declared values in choice order, `user`; unknown or disabled numbers are dropped. The presentation's **select-none** action → `[], user`, overriding any default | declared valid default → `default, default`; no default → `[], user` (M-1, amended B4) |
| `TEXT_INPUT` | the text, `user` | declared default → `default, default`; none → `"", user` |
| `SECRET_INPUT` | the text, `user`, never echoed (S5) | as `TEXT_INPUT` |
| `ACKNOWLEDGE` | Enter (any text) → `True, user` | `True, user` |

`rc.prompts.confirm/choice/text` keep their outward return types and coercions
(`prompt.py:138-226`). `rc.prompts.ask(PromptRequest(...))` returns the table's
`PromptResponse` unchanged; no convenience coercion stands between the job and the table.

#### S2 — Selection presentation

Choices are listed numbered from 1 with label, description and a `[disabled]` marker where
supplied. An invalid number, a non-number or a disabled choice prints a one-line reason and
asks again, all under one shared deadline. It never selects the default and never cancels.
The re-ask applies to explicit in-job prompts only (S9). Exact wording is the carried
presentation's (`PlainPrompter`), byte-for-byte where it already exists.

A multi-select offers an explicit **select-none** action (M-1). In the plain presentation it is
typing `-`, and the prompt line says so. That token is this presentation's convention only, not
product grammar: other presentations (widgets, panels, modals) provide their own equivalent
action.

#### S3 — Cancel, end of input, timeout

- Ctrl-C or end of input while a prompt is open → `value=None, source="cancelled"`, even with
  a default (B5). The job continues; a confirm reads `False`.
- `request.timeout` elapses on a stream whose read can be bounded → the valid declared default
  with `source="timeout"` (B5). Where the read cannot be bounded, the prompt line carries
  `(no timeout on this platform)`, the docs say so, and the read waits (B5's documented
  limitation, unchanged).

#### S4 — An invalid choice default is an invalid request (D1, decided)

A prompt request whose default cannot be selected is an **invalid prompt request**. It is not
an input-availability failure, not a cancellation and not an accepted answer.

- **Where:** one shared prompt-request validation boundary, the shared answers module. It runs
  before presentation, collection, fallback resolution and cancellation handling. No
  collector, adapter or Click path validates on its own.
- **What:** `SELECT` — a supplied default must be the value of an **effective enabled** choice
  of that request (declared, not disabled, under the request's selection constraints).
  `MULTI_SELECT` — a supplied default must be a list, and **every** item must be such a value.
- **`MULTI_SELECT` defaults (M-1 decided: option b, amending B4 for every presentation).**

  | Default | Enter (empty answer) | Select-none action | Timeout | No owner / busy |
  |---|---|---|---|---|
  | absent (`None`) | `([], "user")` | `([], "user")` | `(None, "timeout")` | required → `InputNotAvailable`; else `(None, "default")` |
  | explicitly empty `[]` | `([], "default")` | `([], "user")` | `([], "timeout")` | `([], "default")` |
  | non-empty valid `["eu"]` | `(["eu"], "default")` | `([], "user")` | `(["eu"], "timeout")` | `(["eu"], "default")` |
  | any invalid item | `ValueError` before anything is shown | — | `ValueError` | `ValueError` |

  Explicit choices return the selected values with `"user"`. Cancel and EOF stay `(None,
  "cancelled")`. Values and sources are separate observations in every case. The carried
  `prompt_answers.empty` row and the carried test row `(MULTI_SELECT, ["eu"], ([], "user"))`
  land verbatim first and are corrected in a separately identified commit.
- **Error:** `ValueError` (C4), naming the job, the question, the offending default and the
  enabled values.
- **Same outcome everywhere:** at a terminal, in the TUI, in CI, headless, on timeout, when
  busy, with no owner — and whether or not the default would have been consumed. The job
  receives no value. Nothing is drawn, paused or read first.
- **Runtime only:** prompts are validated when the request is made, from its runtime values.
  Dynamically constructed prompts are never validated statically, at discovery or import.

#### S5 — Secrets

The secret is never echoed and never appears in output, event, log, exception text or
snapshot. When the input is a terminal, echo suppression is established **before** the
question is written, and the terminal state is restored on every exit: answer, empty,
cancel, timeout, exception. POSIX uses terminal attributes around the carried bounded read.
A Windows console keeps the standard library's `getpass.getpass` no-echo console read, so the
fallback does not regress on Windows (P10). It is used only when **all** of these hold:
`sys.stdin is sys.__stdin__`, `os.isatty(sys.stdin.fileno())`, and the run's pair owns that
stdin. `getpass.win_getpass` silently switches to the echoing `fallback_getpass` when
`sys.stdin is not sys.__stdin__` (verified in the stdlib source), so that identity is checked
first. The call also runs with `GetPassWarning` escalated to an error, so no echoing path can
be reached even if the stdlib changes. The read is unbounded, which is B5's documented
limitation.
When the input is a terminal and suppression cannot be established, nothing is read. A valid
declared default resolves through the shared no-owner contract (`source="default"`).
Otherwise the run is refused with `InputNotAvailable`, whose reason says the terminal cannot
hide the input and how to proceed. A non-terminal input stream has no echo to suppress; only
test streams reach that case, because routing never hands one to a terminal collector.

#### S6 — Who may answer: the run's terminal pair

Each run selects its **terminal pair** from its own resolved output format, never from
process-wide or app-wide state:

- `json` or `ndjson` → stdin and **stderr**;
- every other format (`auto`, `raw`, `none`) → stdin and stdout.

The format is resolved **once**, by the run's request builder (`build_request`), which already
reads the flag, else the embedding root's ambient value through its app-identity guard
(`_request_builder.py:126-149`). That guard refuses a `ctx.obj` belonging to another app. The
run's surface and collectors are opened from that resolved value. No door reads `ctx.obj` or
the flag a second time to pick a stream: that would duplicate host policy in the Click
adapters and bypass the guard. **Binding (F3):** the surface is opened from the built
request's `output_format`. The value is fixed before any surface opens, on R1, R2 and R3
alike (P5); R3 is always normal format (P6).

- The run's `StdoutSurface` and the `StdinCollector` fallback are eligible only when both
  streams of the selected pair are TTYs. Then they ask (R1–R4).
- When either is not a TTY, they are not eligible. Nothing reads stdin, nothing waits, and the
  request resolves through the shared no-owner contract: the default with `source="default"`,
  or `InputNotAvailable` naming the job, the question, `no terminal owner` and the remedy
  (B6). This replaces the bespoke `Prompt.ask` wording (P13). The direct CLI keeps exit `2`
  (P12).
- Collectors explicitly marked headless (`needs_terminal = False`) stay eligible without a TTY
  (unchanged).
- **Eligibility contract (D2, decided).** A collector answers a run only if all of these hold
  for that run: (1) the run has collection authority; (2) the collector supports the
  request's intent; (3) its **actual** streams are compatible with the run's format;
  (4) it is available; (5) terminal and input safety holds (S5, no read of input the run does
  not own). There is no permanent core-vs-plugin distinction. A plugin is not inherently
  machine-incompatible, and a core collector is not inherently compatible.
- **Machine-format stream compatibility.** Under `json`/`ndjson`, stdout isolation is
  unconditional, **whether stdout is redirected or attached to a terminal**. A
  terminal-dependent collector is compatible only if the shared routing can verify that it
  presents on the run's machine-safe stream (stderr) and reads the run's stdin. One that
  cannot establish this is excluded **before** presentation or collection. The core fallback
  qualifies by its actual streams for this run, checked by the router, not by its identity.
- **0.5.0 consequences.** The run's `StdoutSurface` (opened on stderr) and the fallback (bound
  to stdin+stderr) qualify under machine formats. The legacy inline plugin cannot establish
  stream compatibility, so it is excluded from machine-format collection. That follows from
  the contract, not from a name check. It keeps its normal-format stdin+stdout eligibility.
  A future plugin collector that can show machine-safe streams is eligible under the same
  rule. This slice builds no capability-negotiation framework and does not migrate the
  plugin. Enforcement is the shared routing mechanism only: no plugin-name checks, no
  per-collector exceptions, no Click-side policy, no app-global format state.
- **Interaction grant (one carrier, P-1 as amended by S-3).** Every run carries one
  engine-resolved **interaction grant** with two parts:
  - *terminal eligibility*: may this run ever collect from a terminal;
  - *lineage*: an opaque identity shared by the root run and every run nested under it.

  Resolution, done by trusted engine logic (a pure function in `_types`, re-applied
  idempotently at `engine.run`):
  - *root door, no inherited grant*: eligibility from the door policy (`func.*`, `app.cli`,
    `app.execute`, `func.builtin`, `tui.*` → eligible; `http`, `mcp.*`, `lambda`,
    `event.job-submit` → not eligible), with a fresh lineage;
  - *nested door* (`invoke`, `invoke.parallel`, `engine.step`, `engine.dependency`,
    `app.parallel`): the parent's grant, copied by the existing `nested_request`
    delivery-input rule;
  - *re-entrant root door* (`app.execute`, `app.execute_parallel`, or another app's
    `execute`, called while a run is active in the current execution context): the
    **ambient interaction context** holds the active run's grant. It is set by `engine.run`
    for the run's duration and restored on exit; it lives in a `ContextVar`, so it is
    per-thread and per-asyncio-task, and is copied only by `contextvars.copy_context`
    (`asyncio.to_thread`). The root door's grant is the door policy **intersected** with the
    ambient grant, and the lineage is the ambient one. Ambient context can only *lower*
    eligibility or keep it; it never raises it, and nested doors never read it: their grant
    comes only from the explicit request. Worker threads started by `ThreadPoolExecutor`
    (`rc.invoke_parallel`) do not copy context; their grant arrives on the request, which stays
    authoritative. Threads created by user code start with an empty context and are out of
    scope (documented);
  - a supplied grant is intersected with the door policy, so it can lower eligibility and
    never raise it;
  - anything unresolvable is not eligible.

  No nested or re-entrant execution can hold more eligibility than its parent. An incidental
  process TTY grants nothing. Lineage is independent of the run record, so an unrecorded run
  (`run_id is None`) is still isolated.
- **Eligibility is not ownership.** Eligibility says a run *may* collect from the terminal.
  Ownership says it *is* collecting right now. One app-owned terminal-input owner (a single
  non-blocking flight) is taken around every terminal-dependent collection and released in
  `finally`. A second terminal-dependent prompt while it is held resolves as busy (B6), on
  every route: same lineage, unrelated lineage, fresh fallback instances. Nothing ever reads
  terminal input owned by another prompt. Headless collectors do not take it.
- **Run-scoped bindings.** A surface pushed for a run's window (the stdout surface, a job-owned
  `TextualApp`, the TUI panel live zone) is bound to that run's lineage. It answers prompts and
  hosts `Live` constructs only for runs of the same lineage. Registered collectors stay
  app-level capabilities, subject to eligibility and the terminal-input owner. The pushed
  stack stays app-wide in storage; only selection is lineage-scoped. Event fan-out is
  unchanged (S10).
- **Mandatory invariant.** A run never consumes terminal input owned by an unrelated execution,
  never answers through another lineage's pushed collector, and never presents in another
  lineage's live zone. Concurrent headless execution is unaffected. Simultaneous independent
  prompts on one physical terminal are **not** supported: the second is busy.
- **Physical terminal boundary (S3-A, G-07).** The terminal-input owner has two layers.
  - **In-app:** the app's `SingleFlight`, the fast path for prompts of one app.
  - **Cross-app and cross-process, POSIX:** a non-blocking exclusive `flock` on a fresh open of
    the terminal device (`os.ttyname` of the run's stdin), held for the prompt window. The
    lock lives in the OS on the terminal itself, so there is no Python-global registry.
    Verified: two independent opens of one pty exclude each other.

  If the device lock is unavailable (busy), the prompt resolves as busy. If it cannot be
  taken at all (no device name, or lock unsupported), terminal collection is refused safely
  through no-owner rather than proceeding unarbitrated. **Windows:** there is no device lock,
  so the supported boundary is **one application per process prompting at a terminal at a
  time**. Concurrent terminal prompts from two applications in one Windows process are
  unsupported and documented. The future session/host is the single owner by design.
- **No eligible collector** → the shared no-owner result: the default with `source="default"`,
  or `InputNotAvailable` (B6). Secret safety, cancellation and default semantics are unchanged.
- The pair is a property of the run, not of the process. Two runs in one process with
  different formats each use their own pair; neither inherits a stream or a cached collector
  from the other. The shared fallback instance may be reused, but its streams are chosen per
  run. **Binding (F1):** the run's pair and authority reach `active_collector` and the
  fallback through a named per-run carrier. The module-level `get_stdin_collector()` singleton
  has no run context, so it cannot be that carrier. Plan names it; AC-4's two-runs-one-process
  witness proves it.
- No routing change pre-empts the order of ADR-001/B1. A pushed surface wins, then a
  registered collector, then the fallback.

#### S7 — Where output goes

In normal format, the live zone, scrollback event lines and prompt text go to stdout, as
today. The run's diagnostics (log lines, refusal and warning text) already go to stderr
whenever `--emit-format` is set (`_cli/main.py:2206-2215`), and stay there; no writer this
feature adds may use stdout for them. Under `json`/`ndjson`, the run's live zone, its scrollback lines, the stdout surface's
prompts and the fallback's prompts all go to **stderr**; stdout carries only the machine
document(s). That holds with stdout redirected to a file and with flow-viz installed. A
surface may still render a degraded final live frame off a terminal (on stderr under machine
formats), but that never gives it prompt authority.

#### S8 — One prompt owns the window

On the stdout surface, one prompt at a time owns the whole presentation window. It runs from
before the live zone pauses, through presentation and the read, any answer, cancel, timeout
or exception, echo restoration and live-zone resume. The ownership is the app's
terminal-input owner (S6). There is no second lock: the surface keeps no `SingleFlight` of its
own. Order: `validate_request` → take the owner, or busy → pause → present and read → restore
echo → flush held output → one final refresh → release the owner.

- A second prompt that arrives while the slot is held resolves at once through the shared
  no-owner contract with reason `terminal busy with another prompt`. It never pauses, draws,
  reads, resumes or releases anything of the first.
- Event lines and scrollback writes produced during the window are not drawn while the prompt
  is up. They are held and written after the window ends, once each, in production order.
- Live-construct updates during the window are not drawn mid-prompt. On resume the zone shows
  the constructs' **final** state once, with no replay of intermediate frames.
- Producers never block on the window. Emitting an event, writing, or updating a construct
  returns without waiting for the answer. Cancellation and cleanup are never delayed by held
  output.
- If presentation raises, the slot is released, echo restored, held output flushed in order
  and the zone resumed, and then the exception propagates.
- **Flush and refresh ordering (R4).** The hold buffer and the "window open" flag change
  under one per-surface output lock. At window end the surface takes the lock, drains the
  buffer, clears the flag and performs the final refresh, all under that lock. An event that
  arrives during the drain waits for the lock and is then written directly after the drained
  lines, so nothing is lost, duplicated or reordered. A construct update during the final
  refresh is coalesced into it or applied right after it.
- **Failure during flush or refresh.** If writing raises, the remaining held lines stay
  queued, the flag is cleared, and the terminal-input owner is still released in the outer
  `finally`. Echo was already restored by the presenter before the flush. The exception then
  propagates. Ownership is never released before echo restoration, and never left held after
  the window.

#### S9 — Explicit prompts only

This changes how an explicit in-job prompt is presented and answered. It does not collect
missing inputs, add a caller-visible or wire-visible `RunRequest` input (the one internal
field Plan adds, the engine-resolved interaction grant (C10), is never parsed from a
wire payload — see plan.md decision P-1), add any command-line grammar, add a Click-specific rule,
or touch configuration, wire or HTTP formats, run records or generated files. S2's re-ask
belongs to explicit prompts. It does not change, and is not changed by, the separate
submission-level validation of automatic missing-input collection, where one invalid answer
ends a submission. Terminal ownership grants no collection authority.

#### S10 — Transitional, named

A second terminal predicate survives, and this feature does not claim it away.
`tty: TTY` admission (`app/utils.terminal_available` → `surface_gate.refuse_without_terminal`)
still requires stdin **and** stdout. So a `tty: TTY` job under `--emit-format json` with
redirected stdout is still refused, even though such a run now owns stdin+stderr for prompts.
This is pre-existing and consistent with R7 being untouched. It is parked with the later
host-routing work, not a 0.5.0 gate.

Event fan-out (`iter_fanout_surfaces`) stays app-wide. `StructuredEvent` carries no run
identity (`_events/bus.py`), and giving it one belongs to the operator-model and session
work. While two lineages run concurrently in one app, one lineage's event lines can still
appear in the other's scrollback. Prompts, terminal input and `Live` binding are
lineage-scoped (S6); output attribution is not. This is recorded as F1RB gap G-05.

**Machine stdout purity under app-wide fan-out (S3-B).** The guarantee is per CLI invocation,
and in supported configurations app-wide fan-out cannot break it:
1. A process emits at most one machine document stream, that of its `func` invocation,
   because `--emit-format` is a global, per-invocation flag.
2. Every run of that invocation shares its format: `nested_request` copies `output_format`,
   and `execute_parallel` items share the batch's request.
3. Under machine formats, every framework-owned terminal surface of the invocation is on
   stderr (C5).
4. `app.execute` pushes no surface, so a concurrent embedded run adds no framework stdout
   writer that fan-out could reach.

**Explicit restriction:** a process that emits a machine document must not also run concurrent
normal-format runs that themselves write to stdout (for example `out.emit` under `auto`).
That configuration is unsupported, because one process has one stdout. AC-15(k) is the
witness for the supported mixed-format case.

R6 and R7 keep their own per-intent implementations: the legacy plugin's widgets and plain
fallback, and the `TextualApp` modal (`ui/_prompt_modal.py`, `ui/textual_app.py`). This feature
does not claim them deduplicated. Their removal belongs to the later host-routing work, behind
a gate: every remaining `PromptCollector` traced to the shared table, cross-host B4/B5
witnesses and sabotage, and no old semantic handler left. AC-6 proves the plugin cannot
pre-empt R1/R2 (approved Q-4), and AC-14 proves it is excluded from machine-format
collection (D2), so no plugin migration is needed for this feature's claim. The retirement
boundary of the later host-routing work is unchanged.

#### S11 — Integration

The four prerequisite files are carried verbatim from `523ecace`, in their own commit:
`src/functualize/_primitives/{prompt_answers,plain_prompt}.py` and
`tests/primitives/{test_prompt_answers,test_plain_prompt}.py`. Corrections to them (S4, S5 and
the one fixture in D1) are later, separately identifiable commits. New collector witnesses
live in new test files. The later host-routing branch deduplicates against a verified base
that contains these files and reruns its own gates; no earlier green verdict transfers.

### 6. Acceptance criteria

Each criterion runs at the implementation head after `uv sync --frozen --all-extras
--all-packages`. A test that spawns `func` sets `HOME` and the three `XDG_*` roots. "No
block" means the call returns within a bounded wall-clock budget with stdin left open and
unwritten. Each criterion's expected values come from §5, not from the implementation's
current output. The names in brackets are the obligations the shape carries forward.

- **AC-1 [typed STDOUT answers; cold/warm] — PTY witness.** A pexpect test runs a real
  `live: Live` job through `func` on R1 **and** R2 and answers by keystrokes. Cases: select
  `2` for `PromptChoice(value="us", label="US")` → job sees `("us","user")`; an invalid number
  and a disabled number are each asked again before a valid answer, under one deadline;
  neutral `n` takes the decline path; destructive `y` declines and `yes`/`YES`/`y e s`
  proceed; an empty neutral confirm with `default=False` → `(False,"default")`; multi-select →
  a list; acknowledge → `True`; secret typed never appears in the transcript; Ctrl-D and
  Ctrl-C → `(None,"cancelled")` even with a default; a bounded timeout →
  `(default,"timeout")`. Values are asserted through `rc.prompts.ask` so no convenience
  coercion hides a raw response. An update before and after the prompt renders in the same
  run.
- **AC-2 [headless; MCH-333 rule] — redirect witness.** For R1, R2 and R4: stdin piped,
  stdout piped, and no controlling TTY. A required prompt exits `2` with `InputNotAvailable`,
  the job name, the question and `no terminal owner`. A defaulted prompt returns its default
  with source `default`. Each case asserts no block, that stdin is left unread (the remaining
  bytes are reported), and no echo.
- **AC-3 [low-level collector] — no terminal harness.** `StdoutSurface.collect`,
  `StdinCollector.collect`, `Prompt.ask` and the shared table are each driven with scripted
  streams. They assert S1's value and source per intent, S3's cancel/timeout, and that a
  direct `StdoutSurface.collect` with no eligible pair neither reads nor returns a default for
  a required request (P3).
- **AC-4 [machine format; cold/warm] — stream witness.** On a PTY with stdout captured
  separately, `func --emit-format json <job>` and `--emit-format ndjson` on R1 and R2: the
  question is asked and answered on stderr; stdout parses as only the document(s)
  (`json.loads` per document) and contains the answered value. stdout carries no prompt text,
  ANSI sequence or box-drawing glyph. The same with stdout redirected to a file
  (`> out.json`), with flow-viz installed and an eligible job, and for a non-live job on R4.
  With stdin or stderr not a TTY, AC-2's result. One case sets the format only through an
  embedding root's ambient value and asserts the surface used stderr (P5); one case gives the
  ambient dict of a *different* app and asserts it is ignored. **Sequential-run witness:** in
  one process, a `json` run then an `auto` run (and the reverse) each prompt on their own
  pair's stream; the second never inherits the first's.
- **AC-5 [handoff] — R3.** A live job handed off from bare `func` answers a select with the
  declared value on stdout, and the TUI returns. There is no machine-format route to test (P6).
- **AC-6 [legacy plugin cannot pre-empt; approved Q-4].** With `functualize-inline` installed
  and registered, R1 and R2 cold and warm: the run's `StdoutSurface` answers, and a spy on the
  plugin's `collect` records zero calls. In normal format, a non-live job on R4 with the
  plugin installed is still answered by the plugin (its eligibility is unchanged). Machine
  format is AC-14.
- **AC-7 [invalid choice default; D1].** For `SELECT` and `MULTI_SELECT`, each of: an unknown
  default, a disabled default, and (multi-select) a list with one invalid item among valid
  ones raises `ValueError` with job, question, default and enabled values. This holds on every
  path: a terminal answer that does not use the default, an empty answer, timeout, busy
  second prompt, no owner, normal and machine format, cold and warm. A spy proves that no
  presentation, live-zone pause, stdin read or cancellation handling happened first, and the
  job receives no value. Positive controls: every row of S4's `MULTI_SELECT` table, asserting
  value and source separately (absent, explicitly empty and non-empty valid defaults on empty
  answer, timeout and no owner). A prompt built from runtime values is validated only at the
  call.
- **AC-8 [secrets].** POSIX PTY: no echo, and terminal attributes are restored after answer,
  cancel, timeout and a raised exception (asserted with `termios.tcgetattr` before and after).
  A fake terminal whose echo cannot be disabled is never read from. With a valid default it
  returns `(default,"default")`; without one it raises `InputNotAvailable` with the secret
  reason. No default value appears in any message. The Windows no-echo path is covered by a
  unit test with the console read substituted, and by the existing Windows workflow if it is
  extended to collect it (Plan decides).
- **AC-9 [presentation ownership] — four separate tests, not one happy path.** While a first
  prompt holds the slot: (a) a second prompt from another thread resolves busy without
  touching the first; (b) events and scrollback writes from another thread do not appear
  until the prompt ends, then each appears once, in order; (c) construct updates during the
  prompt produce exactly one resume frame, showing the final state; (d) cancel, timeout and a
  raised presentation exception each release the slot, restore echo, flush held output and
  resume the zone. Producers return within the no-block budget while the prompt is open.
- **AC-10 [sabotage, independent; committed first, recorded in `tasks.md`; (1)–(12)].** Each mutation
  turns at least one named test above red and is restored:
  (1) the stdout collector returns the raw typed text instead of the table's response (AC-1,
  AC-3 red for select/secret/multi-select/acknowledge);
  (2) cold, then separately warm, the surface is opened on stdout under machine format
  (AC-4 red);
  (3) a terminal collector is allowed to read while the selected pair is absent (AC-2 red);
  (4) `StdinCollector` stops delegating to the shared presentation (AC-3 red);
  (5) the slot is released before resume (AC-9 red);
  (6) the invalid-default check is removed from the no-owner path (AC-7 red);
  (7) the fallback's stream is fixed at first use for the process instead of chosen per run
  (AC-4 sequential-run witness red);
  (8) machine-format eligibility skips the stream-compatibility check, so the legacy plugin is
  admitted (AC-14 stdout-contamination witness red);
  (9) a wire-door run is given the process's terminal pair (AC-14 unauthorized-collection
  witness red);
  (10) pushed-surface selection ignores lineage (AC-15(f) red);
  (11) a supplied grant is not intersected with the door policy (T1.2 escalation witness red);
  (12) the fallback bypasses the terminal-input owner (AC-15(c) red).
- **AC-11 [Textual floor/latest].** The interactive selection of AC-1, AC-4, AC-5, AC-6, AC-9
  and AC-14 passes with Textual pinned to the `[cli]` floor (`8.0`) and to the latest release. The
  PR names both versions.
- **AC-12 [carried tests].** The two carried test files pass unchanged at the head, except
  the one fixture D1 names, which is changed in its own commit with the reason in the
  message.
- **AC-14 [D2 eligibility evidence; cold and warm, legacy plugin installed and active].** Each
  of the following runs on R1/R2 (live) and R4 (non-live), cold and warm, with
  `functualize-inline` installed and registered, stdout and stderr captured separately:
  (a) `--emit-format json` with stdout **redirected to a file**, stdin+stderr TTYs: the
  question appears on stderr, answered by the authorized surface or the fallback; the file
  holds only the document; the plugin's `collect` and its `print`/`input` path are never
  called.
  (b) The same with stdout **attached to a terminal** (a second PTY for stdout): stdout's
  transcript holds only the document, with no prompt text from any collector.
  (c) **Incompatible collector excluded before presentation:** a test collector that cannot
  show machine-safe streams is registered; under machine format it is never called and
  writes nothing, and the fallback answers.
  (d) **Authorized fallback collection:** the fallback's actual output stream for the run is
  asserted to be stderr, not inferred from its type.
  (e) **No eligible collector:** stdin or stderr not a TTY → a defaulted prompt returns
  `(default,"default")` and a required one exits `2` with `InputNotAvailable`; nothing reads
  stdin.
  (f) **Run-specific authority:** an `http`-door and an `mcp.tool`-door run in a process
  whose stdin/stdout are TTYs never prompt; they default or refuse.
  (g) **Secret under machine format:** a secret prompt answered on stderr never echoes, and
  terminal attributes are restored (AC-8's assertions).
- **AC-15 [run-scoped ownership; S-3, mandatory].** Deterministic witnesses (events and
  barriers, no sleeps):
  (a) same-format concurrent terminal runs, two `app.execute` threads: one prompts, the
  other's simultaneous prompt is busy, and neither reads the other's input;
  (b) mixed-format concurrent runs: each binds its own stream, and the busy rule still holds;
  (c) competing fallback collectors (fresh instances): exactly one reads;
  (d) a headless run concurrent with a terminal run is never eligible and never blocks;
  (e) nested parallel (`rc.invoke_parallel`, and `app.execute_parallel` from inside a run):
  items inherit the parent's grant, a headless parent's items stay headless, and same-lineage
  items contend through the owner;
  (f) a run of another lineage never answers through, or presents in, a pushed surface;
  (g) the owner and the device lock are released after cancel, timeout, an exception in
  presentation and an exception in flush;
  (h) an unrecorded run (store write fails) keeps its own lineage and isolation;
  (i) **re-entry (S3-C):** a job inside a headless run of app A that calls `appB.execute`,
  `appA.execute` or `asyncio.to_thread(app.execute, …)` gets a non-eligible grant; the same
  calls from a terminal run keep the parent's eligibility and lineage, and never gain more;
  (j) **two apps, one terminal (S3-A, POSIX):** concurrent prompts from two app instances on
  one pty: exactly one reads, the other is busy; on Windows, the documented single-app boundary
  is asserted by test name and docs;
  (k) **mixed-format purity (S3-B):** a `--emit-format json` invocation with live, prompting
  and event-producing runs, concurrent with an `app.execute` `auto` run producing events in
  the same process: stdout parses as only the document.
- **AC-13 [governance].** The applicable obligations of the reused B1–B6 hold. B1: AC-6 for
  the order, AC-3 for the fallback rung. B4: AC-1, AC-3. B5: AC-1, AC-4. B6: AC-2, AC-9. The
  three reused answers (Q1: registered below the host; Q2: the fallback honours timeouts;
  Q3a–e: the table) are not reopened. Independent review is by an agent family other than
  the author's; QA is separate from both. No gate is satisfied by a comment or by `523ecace`'s
  old checks.

### 6a. Driver-audit findings

**Binding on Plan:**

- **F1:** the per-run carrier of the terminal pair and authority into `active_collector` and
  the fallback (S6). Witnessed by AC-4's two-runs-one-process case and sabotage (7).
- **F3:** the format is resolved once, in `build_request`, and the surface opens from the
  request's `output_format` (S6). AC-4 covers an ambient-only case and a foreign-app ambient
  case.

**Recorded, non-gating:**

- **F2:** the `tty: TTY` admission predicate stays stdin+stdout (S10). Parked with the later
  host-routing work.
- **F4:** the run's diagnostics channel stays on stderr under `--emit-format` (S7); AC-4
  enforces stdout purity empirically.
- **F5:** `stdout_live_session` gains a public keyword (C5). Plan chooses an `examples/`
  caller or a recorded exemption.

### 7. Out of scope

Automatic missing-input collection and its authorization; `RunRequest` fields; command
grammar and Click adaptation; wire, HTTP, MCP and config surfaces; the inline TUI panel
collector; the job-owned `TextualApp` modal; retiring the legacy inline plugin; host switching
and the session. None of them changes because of this feature.

### 8. Member decisions (recorded, binding)

- **D1 — decided (option A, refined).** An invalid `SELECT`/`MULTI_SELECT` default raises
  `ValueError` at the shared prompt-request validation boundary, before presentation,
  collection, fallback resolution or cancellation handling. It is checked against the effective
  enabled choices, with every `MULTI_SELECT` item validated. Absent and explicitly empty stay
  distinct. The outcome is identical on every surface and path and whether or not the default
  would be consumed. There is no per-collector, adapter or Click validation, and no static
  validation of dynamically constructed prompts. The carried files and fixture land verbatim
  first; the fixture (P11) is corrected in a separately identifiable commit. Carried in S4,
  C4, AC-7, AC-12.
- **D2 — decided (bounded option A, generic eligibility).** Eligibility derives from
  run-specific authority, supported intents, stream compatibility, availability and
  terminal/input safety, with no permanent core-vs-plugin distinction. Machine-format stdout
  isolation is unconditional, including stdout on a terminal. The fallback is verified by its
  actual streams. The legacy plugin keeps normal-format eligibility and is excluded from
  machine-format collection through the shared routing mechanism only. There is no
  negotiation framework and no plugin migration in this slice, and the later retirement
  boundary is preserved. This supersedes shape §9's "registered collectors use the run's
  pair" sentence (amended in the same commit). Carried in S6, S10, C7, AC-6, AC-14,
  AC-10 (8)–(9).
- **M-1 — decided (option b, 2026-12-09), amending B4 for every presentation.**
  - Enter with a declared valid default accepts it (`"default"`).
  - Enter without one selects nothing (`"user"`).
  - An explicit select-none action returns `[]` (`"user"`), overriding any default.
  - Explicit choices are `"user"`.
  - Timeout, cancel, no owner and invalid default keep their contracts.

  The plain presentation spells select-none `-`. That spelling is not product grammar. Carried
  in S1, S2, S4, C12 and plan §9 (PR #159 presentations).
- **S-3 clarifications — decided (2026-12-09).**
  - S3-A: two-layer terminal owner; Windows single-app boundary.
  - S3-B: machine-stdout purity argument and explicit restriction.
  - S3-C: re-entry (same app or cross-app) inherits the ambient grant by intersection only.
    This was refined on 2026-12-09 from "cross-app is not eligible" (see plan §13.7): it is
    never more permissive than the parent, and it is more accurate for a terminal parent.

  Carried in S6, S10 and AC-15 (i)–(k).
