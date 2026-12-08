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

Open decisions for the member are in §8 (D1, D2). Everything else in this file is derived
from the shape, the reused decisions and the code at the base.

### Alignment

Product-reference preflight re-run for Specify on the pinned edition. Every behavior here is
ALIGNED with, or an IMPLEMENTATION-GAP against, recorded intent ("prompt intents are typed: a
negative confirmation is False, an EOF/cancel is not an approval, a secret is not echoed";
the stdout collector uses "shared typed intent semantics, not raw text"; headless never reads
or echoes). Automatic missing-input collection, command grammar and wire surfaces are
OUT-OF-SCOPE (§7). Two findings below (D1's carried-test conflict, D2's registered-collector
regression) are resolved inside this spec only if the member accepts the recommendations; no
reference-book change is proposed. The sourced matrix is the private sidecar.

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
| `MULTI_SELECT` | comma-separated numbers → list of the enabled declared values in choice order, `user`; unknown or disabled numbers are dropped | `[], user` |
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

#### S3 — Cancel, end of input, timeout

- Ctrl-C or end of input while a prompt is open → `value=None, source="cancelled"`, even with
  a default (B5). The job continues; a confirm reads `False`.
- `request.timeout` elapses on a stream whose read can be bounded → the valid declared default
  with `source="timeout"` (B5). Where the read cannot be bounded, the prompt line carries
  `(no timeout on this platform)`, the docs say so, and the read waits (B5's documented
  limitation, unchanged).

#### S4 — An invalid choice default is an invalid request (pending D1)

A `SELECT` whose `default` is not the value of an enabled declared choice is an invalid
request. It is never returned as a value through any route: empty answer, timeout, busy or
no owner. The check lives once, in the shared module. Under D1's recommendation:

- the error is `ValueError`, naming the job, the question, the offending default and the
  enabled values;
- it is raised before any live-zone pause, prompt text or input read, on every route
  including no-owner and busy. A broken request fails the same way at a terminal and in CI;
- `MULTI_SELECT` follows the same rule: a default must be a list of enabled declared values.

#### S5 — Secrets

The secret is never echoed and never appears in output, event, log, exception text or
snapshot. When the input is a terminal, echo suppression is established **before** the
question is written, and the terminal state is restored on every exit: answer, empty,
cancel, timeout, exception. POSIX uses terminal attributes. A Windows console uses its
no-echo read, as `getpass` does today (P10), so the fallback does not regress on Windows.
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

That resolution is the same one the run's `RunRequest.output_format` receives: the flag
value, else the embedding root's ambient value. It is decided before any surface is opened,
on R1, R2 and R3 alike (P5). R3 is always normal format (P6).

- The run's `StdoutSurface` and the `StdinCollector` fallback are eligible only when both
  streams of the selected pair are TTYs. Then they ask (R1–R4).
- When either is not a TTY, they are not eligible. Nothing reads stdin, nothing waits, and the
  request resolves through the shared no-owner contract: the default with `source="default"`,
  or `InputNotAvailable` naming the job, the question, `no terminal owner` and the remedy
  (B6). This replaces the bespoke `Prompt.ask` wording (P13). The direct CLI keeps exit `2`
  (P12).
- Collectors explicitly marked headless (`needs_terminal = False`) stay eligible without a TTY
  (unchanged).
- Registered terminal-dependent collectors: see D2. Under the recommendation they keep
  today's stdin-and-stdout eligibility in every format.
- No routing change pre-empts the order of ADR-001/B1. A pushed surface wins, then a
  registered collector, then the fallback.

#### S7 — Where output goes

In normal format, the live zone, scrollback event lines and prompt text go to stdout, as
today. Under `json`/`ndjson`, the run's live zone, its scrollback lines, the stdout surface's
prompts and the fallback's prompts all go to **stderr**; stdout carries only the machine
document(s). That holds with stdout redirected to a file and with flow-viz installed. A
surface may still render a degraded final live frame off a terminal (on stderr under machine
formats), but that never gives it prompt authority.

#### S8 — One prompt owns the window

On the stdout surface, one prompt at a time owns the whole presentation window. It runs from
before the live zone pauses, through presentation and the read, any answer, cancel, timeout
or exception, echo restoration and live-zone resume, until the slot is released (`SingleFlight`,
B6).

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

#### S9 — Explicit prompts only

This changes how an explicit in-job prompt is presented and answered. It does not collect
missing inputs, change `RunRequest`, add any command-line grammar, add a Click-specific rule,
or touch configuration, wire or HTTP formats, run records or generated files. S2's re-ask
belongs to explicit prompts. It does not change, and is not changed by, the separate
submission-level validation of automatic missing-input collection, where one invalid answer
ends a submission. Terminal ownership grants no collection authority.

#### S10 — Transitional, named

R6 and R7 keep their own per-intent implementations: the legacy plugin's widgets and plain
fallback, and the `TextualApp` modal (`ui/_prompt_modal.py`, `ui/textual_app.py`). This feature
does not claim them deduplicated. Their removal belongs to the later host-routing work, behind
a gate: every remaining `PromptCollector` traced to the shared table, cross-host B4/B5
witnesses and sabotage, and no old semantic handler left. AC-6 proves the plugin cannot
pre-empt R1/R2 (approved Q-4), so no plugin migration is needed for this feature's claim.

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
  embedding root's ambient value and asserts the surface used stderr (P5).
- **AC-5 [handoff] — R3.** A live job handed off from bare `func` answers a select with the
  declared value on stdout, and the TUI returns. There is no machine-format route to test (P6).
- **AC-6 [legacy plugin cannot pre-empt; approved Q-4].** With `functualize-inline` installed
  and registered, R1 and R2 cold and warm: the run's `StdoutSurface` answers, and a spy on the
  plugin's `collect` records zero calls. Under D2's recommendation, `func --emit-format json
  <non-live job> > out.json` at a terminal is answered on stderr by the fallback; the plugin
  is not called, and `out.json` holds only the document.
- **AC-7 [invalid choice default] — pending D1.** For `SELECT` (and `MULTI_SELECT` under D1),
  an unknown and a disabled default each raise D1's error on each path: empty answer at a
  terminal, timeout, busy second prompt and no owner. The job receives no value. Neither the
  live zone nor stdin is touched before the raise.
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
- **AC-10 [sabotage, independent; committed first, recorded in `tasks.md`].** Each mutation
  turns at least one named test above red and is restored:
  (1) the stdout collector returns the raw typed text instead of the table's response (AC-1,
  AC-3 red for select/secret/multi-select/acknowledge);
  (2) cold, then separately warm, the surface is opened on stdout under machine format
  (AC-4 red);
  (3) a terminal collector is allowed to read while the selected pair is absent (AC-2 red);
  (4) `StdinCollector` stops delegating to the shared presentation (AC-3 red);
  (5) the slot is released before resume (AC-9 red);
  (6) the invalid-default check is removed from the no-owner path (AC-7 red).
- **AC-11 [Textual floor/latest].** The interactive selection of AC-1, AC-4, AC-5, AC-6 and
  AC-9 passes with Textual pinned to the `[cli]` floor (`8.0`) and to the latest release. The
  PR names both versions.
- **AC-12 [carried tests].** The two carried test files pass unchanged at the head, except
  the one fixture D1 names, which is changed in its own commit with the reason in the
  message.
- **AC-13 [governance].** The applicable obligations of the reused B1–B6 hold. B1: AC-6 for
  the order, AC-3 for the fallback rung. B4: AC-1, AC-3. B5: AC-1, AC-4. B6: AC-2, AC-9. The
  three reused answers (Q1: registered below the host; Q2: the fallback honours timeouts;
  Q3a–e: the table) are not reopened. Independent review is by an agent family other than
  the author's; QA is separate from both. No gate is satisfied by a comment or by `523ecace`'s
  old checks.

### 7. Out of scope

Automatic missing-input collection and its authorization; `RunRequest` fields; command
grammar and Click adaptation; wire, HTTP, MCP and config surfaces; the inline TUI panel
collector; the job-owned `TextualApp` modal; retiring the legacy inline plugin; host switching
and the session. None of them changes because of this feature.

### 8. Decisions for the member

- **D1 — invalid choice default: error type, timing, multi-select, one carried fixture.**
  Recommended: `ValueError`, raised before anything is drawn or read, on every route.
  `MULTI_SELECT` follows the same rule. The carried timeout test's `SELECT` fixture gains the
  `choices` its default needs, in its own commit (P11).
- **D2 — registered collectors under machine formats.** Shape §9 lets registered
  terminal-dependent collectors use the run's pair. With the legacy plugin installed, that
  would let it print into a redirected `out.json` (P9), a regression master does not have.
  Recommended: only the run's own `StdoutSurface` and the `StdinCollector` fallback use the
  machine pair. Registered terminal-dependent collectors keep today's stdin-and-stdout
  eligibility in every format. Left as named transitional: with stdout itself a terminal, a
  registered plugin can still draw its prompt on stdout, as today, until the plugin retires.
