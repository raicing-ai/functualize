# Core terminal prompt routing across existing hosts

| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed |
| Owner | Functualize maintainers |
| Product | Functualize |
| Last reviewed | 2026-11-29 |
| Carried by | MCH-288, phase 1 of MCH-308 |
| Depends on | MCH-309 for the `StdoutSurface` intent bug; MCH-311/MCH-312 for the later run-scoped operator model and session |
| Related | SD/3080295 v3; delivery plan chapter 08, SD/30376045 v3, DP-9 |

## 1. The shape at a glance

The same job declaration works through whichever host currently owns the terminal:

```python
from functualize.job import RunContext

def run(rc: RunContext) -> str:
    if not rc.prompts.confirm("Deploy to production?", destructive=True):
        return "cancelled"
    return rc.prompts.choice("Which region?", ["us-east-1", "eu-west-1"])
```

```text
$ func deploy.py run                 # direct CLI on a real TTY
┌─ Deploy to production? ─────────┐  # core inline Textual prompt
│ destructive confirmation        │
└─────────────────────────────────┘
┌─ Which region? ──────────────────┐  # core selection prompt
│ us-east-1   eu-west-1           │
└─────────────────────────────────┘
eu-west-1
```

When launched from the inline TUI, the same prompts appear **inside its panel**, with no second Textual app. Off a terminal, the example's required confirmation is refused rather than read with `input()`. Borders and option keys above are illustrative; the terminal owner and answer semantics are binding.

## 2. Problem

Today the retired-to-be `functualize-inline` plugin tries `App.__init__(inline=True)` and logs `InlinePlugin: Textual inline failed (App.__init__() got an unexpected keyword argument 'inline'), falling back to CLI`. During a PANEL job the inline TUI owns the screen, yet has no collector, so a registered plugin may try to start another Textual app or plain `input()` may compete for that screen. A live STDOUT surface can also intercept a prompt before the plugin. The user cannot predict who will ask or answer.

## 3. Current reality

Measured against `origin/master` at `d58500f76ba65ba169451e3cb4af3820e271e266`:

- `src/functualize/_engine/surface_routing.py:79-96` selects the top pushed collector, then a registered collector, then TTY-gated `StdinCollector`; the lists are app-wide (`app/core.py:136-137,717-739`). `src/functualize/_engine/capabilities/prompt.py:114-136` returns a default or raises `InputNotAvailable` when no collector exists.
- `src/functualize/_cli/tui/app.py:125` owns the inline Textual app. `src/functualize/_cli/tui/panel_live_zone.py:76` provides a live zone but no `collect`; `src/functualize/_cli/tui/job_execution.py:584-608` hands STDOUT/EXCLUSIVE jobs away and keeps PANEL jobs in the TUI.
- `src/functualize/ui/textual_app.py:97-127` answers through `PromptModal`; `src/functualize/ui/stdout_surface.py:207-240` pauses live output while asking but returns raw strings for intents (MCH-309). The plugin owns another set of widgets and a copy of CLI fallback. `src/functualize/_engine/capabilities/stdin_collector.py:49-58` is TTY-gated.
- `pyproject.toml:106` already puts `textual>=8.0` in `[cli]`; `:116,151`, `src/functualize/_cli/data/plugin_catalog.toml:59`, and `src/functualize/_cli/scaffold/registry.py:33` still name `functualize-inline`.
- `src/functualize/_events/bus.py:37-60` has trace and span IDs but no run/scope ID. The later multi-run session needs a run identity before it can safely attach prompts and events (chapter 08 §7.8).

| Before | After |
| --- | --- |
| A registered plugin may answer regardless of which host owns the screen. | The attached, terminal-owning core host answers; no owner means default or refusal. |
| A PANEL prompt can start a nested app or call `input()`. | The existing inline TUI presents and collects the prompt within its panel. |
| Widget and modal intent handling can diverge. | Each intent has one shared meaning across the core widget and modal presentations. |
| Plugin, catalog and scaffold promise a separate inline package. | Core `[cli]` owns the terminal UI; the plugin is retired. |

## 4. Use cases

### UC-1: Direct CLI operator on a terminal

**Actor and goal:** An operator runs the §1 job and wants to confirm a deployment and choose a region.

**Walkthrough:** `func deploy.py run` claims the direct CLI's terminal prompt slot. The core inline widget asks confirmation, closes, then the core selection widget asks for a region. Choosing `eu-west-1` returns that value. With `live: Live`, a STDOUT live zone pauses while the prompt owns the cursor and resumes after the answer.

**Outcome:** One answer per prompt, no second app, successful job exit. Cancelling confirmation yields `False` to the job and `cancelled`; no region prompt appears.

### UC-2: Inline TUI operator runs a PANEL job

**Actor and goal:** An operator starts `run` in the bare-`func` inline TUI and wants to answer without leaving it.

**Walkthrough:** The job runs in the TUI worker. The host displays the confirmation inside its own prompt panel; the worker waits while the Textual loop stays responsive. On answer, the panel closes and the job continues. If the job has `live: Live`, its panel zone pauses the relevant output while the prompt is active, then resumes it.

**Outcome:** The TUI stays mounted, retains its surrounding output, and never starts a second Textual app or calls terminal `input()`.

### UC-3: Handoff to STDOUT or EXCLUSIVE

**Actor and goal:** An operator starts a job whose surface resolves to STDOUT, or one declaring required `tty: TTY`.

**Walkthrough:** The inline TUI releases the terminal. For STDOUT, the direct CLI host answers and its live zone pauses/resumes around a prompt. For EXCLUSIVE, the job's `TextualApp` owns the terminal and its modal answers; the inline TUI does not draw or collect until the job returns.

**Outcome:** Exactly one host owns the cursor throughout each phase, then the inline TUI may return.

### UC-4: Headless caller with and without a default

**Actor and goal:** CI, MCP, or a piped CLI invokes a prompting job without terminal ownership.

**Walkthrough:** A prompt with `default=False` resolves to `False` immediately. The required confirmation in §1 has no default, so it raises `InputNotAvailable` without attempting `input()` or starting Textual. A required `tty: TTY` job is refused before its body (`surface_gate.py:125-158`).

**Outcome:** No block; the caller receives a default or a clear refusal. Cancellation is a user action only when an attached host can accept it.

### UC-5: Future attached host re-presents a pending prompt

**Actor and goal:** The MCH-312 in-process session switches hosts while a run waits for a response.

**Walkthrough:** A pending prompt belongs to the run, not to a widget instance. The old host detaches; the newly attached terminal owner presents the same pending request and submits one answer. Events and prompts carry a run/scope identity so concurrent runs cannot cross-answer. During an EXCLUSIVE run the switch is refused (chapter 08 §5).

**Outcome:** This shape supplies a routing contract for MCH-311/MCH-312. It does not build the session or mode switch in MCH-288.

## 5. The shape, surface by surface

### Host routing contract

| Host / job | Terminal owner | Collector that answers | Default, refusal, cancellation |
| --- | --- | --- | --- |
| Direct `func <job>`, TTY, no live | Direct CLI | Core inline Textual prompt | Empty input may choose an explicit default; cancel returns `source=cancelled`. |
| Direct CLI TTY with `live: Live` or STDOUT preference | Direct CLI and its STDOUT zone | Core STDOUT-host prompt, with shared intent semantics after MCH-309 | Live output pauses for the prompt and resumes afterwards; cancel does not manufacture a default. |
| Direct CLI non-TTY, pipe, CI | Nobody | None | Explicit default returns immediately; required prompt raises `InputNotAvailable`; required TTY job refuses before execution; no `input()`. |
| Inline TUI PANEL job | Existing inline TUI | New in-panel collector of that same Textual app | Prompt appears in panel; cancel returns `source=cancelled`; no nested app or stdin read. |
| Inline TUI → STDOUT handoff | Direct CLI after TUI exits | Core STDOUT-host prompt | As direct CLI STDOUT; live zone pauses/resumes. |
| Inline TUI → EXCLUSIVE handoff / required `tty: TTY` | Job-owned `TextualApp` | Its modal collector | TUI relinquishes screen; app modal returns or cancels; no competing host. |
| Job-owned `TextualApp` launched directly | That app | Its modal collector | Same intent meanings as core inline widgets; only mounted app may show modal. |
| MCP / other headless adapter | Nobody | None unless adapter explicitly supplies a headless policy | Default or `InputNotAvailable`; required TTY refuses; no Textual app or `input()`. |

The direct CLI's inline widget and its STDOUT prompt are different presentations of the same prompt intents. MCH-309 fixes the existing STDOUT raw-string defect; approving this shape does not assert that defect is already fixed.

### TTY × Live interaction

| Declaration / location | Visible behavior |
| --- | --- |
| `tty: TTY` required | EXCLUSIVE ownership on a real terminal; refuse on non-TTY. `tty.run(MyTextualApp())` pushes the app's modal collector for its window. |
| `tty: TTY | None` optional | Terminal present: a TTY handle is available but does not itself force EXCLUSIVE; the job may choose to call `tty.run`. No terminal: inject `None` and continue on the job's non-TTY path. |
| No `tty: TTY` | PANEL inside inline TUI; direct CLI or handoff may use STDOUT. No implicit job-owned terminal takeover. |
| `live: Live` in PANEL | Updates stay in `PanelLiveZone`; a prompt temporarily owns the panel focus, then live output resumes in that panel. |
| `live: Live` in STDOUT | Updates stay in the stdout live zone; a prompt pauses its cursor refresh, collects one answer, then resumes in the same run. |

### Other surfaces

| Surface | Concrete shape |
| --- | --- |
| Authoring / library API | Existing `rc.prompts.confirm`, `choice`, `text` and `tty.run` calls remain; no `functualize_inline` import or new job declaration is needed. |
| Command line | `func deploy.py run` on a TTY shows a host-owned prompt; bare `func` shows PANEL prompts in its own TUI. On a pipe, required prompts fail promptly rather than waiting for stdin. |
| Configuration / packaging | `pip install "functualize[cli]"` supplies the Textual UI. No separate `functualize-inline` distribution, `[all]` member, plugin catalog entry, or scaffold dependency remains. The `[cli]` Textual floor is tested at minimum and latest. |
| Wire / HTTP / file formats | No new wire format in MCH-288. For MCH-311/MCH-312, a pending prompt and emitted event must be identifiable by run/scope, but the serialized schema is set there. |
| UI | Inline widget in direct CLI; in-panel prompt in inline TUI; modal in job-owned `TextualApp`. One owner at a time. Layout, borders and keystroke spelling are provisional. |
| Errors and refusals | Headless required prompt: `InputNotAvailable`; headless required TTY: existing actionable refusal; an unowned/busy terminal refuses to draw rather than nesting another app. Cancel returns a cancellation response, not a guessed default. |
| Observable artifacts | A PTY transcript and widget/panel snapshots show routing. With `--emit-format json`, stdout remains machine-readable without Textual glyphs. No new user file is generated. |

One intent definition is shared by widget and modal presentations: destructive/neutral/proceed confirmation returns a boolean; select returns one enabled value; multi-select returns selected values; text returns text; secret input masks it; acknowledge records acknowledgement. `StdinCollector` remains the plain TTY-gated fallback for an embedder without a UI host. This is one *meaning* per intent; the screen layouts may differ.

## 6. Diagrams

```text
Structure (target)
job rc.prompts -> core prompt request / per-run identity
               -> attached host owns terminal?
                    +-- direct CLI -> core inline widget or STDOUT prompt
                    +-- inline TUI -> in-panel collector + PanelLiveZone
                    +-- job TextualApp -> modal collector
                    +-- no host -> default / InputNotAvailable
kernel and operator model -> no Textual import
functualize.ui [cli] -> Textual presentations
```

```text
Behavior (PANEL, live, prompt)
operator -> inline TUI -> start run R (worker)
run R -> PanelLiveZone -> update panel
run R -> prompt R/P -> inline TUI collector -> show in-panel prompt
operator -> answer R/P -> collector -> run R resumes
PanelLiveZone -> resume updates -> operator
```

```text
Lifecycle / future session boundary
run R: running -> prompt pending(R,P) -> answered/cancelled/timeout -> running
host: attached -> released for STDOUT/EXCLUSIVE or later detach -> attached
exclusive window: job app owns terminal; another host cannot attach or draw
```

## 7. Binding, provisional and illustrative

| Names / behavior shown | Status | Approval fixes |
| --- | --- | --- |
| `functualize.ui`, `[cli]`, retirement of `functualize-inline`; no job API change to `rc.prompts.*` or `tty.run` | Binding | Core owns the existing terminal UI contract and packaging. |
| Direct CLI, inline TUI PANEL, STDOUT handoff, EXCLUSIVE handoff, job-owned `TextualApp`, MCP/CI matrix | Binding | Terminal ownership and exactly one collector follow §5. |
| `tty: TTY`, `tty: TTY | None`, `live: Live`, PANEL/STDOUT/EXCLUSIVE | Binding | Their routing and refusal behavior follows §5. |
| `PromptIntent` families, `PromptResponse`, `InputNotAvailable`, `StdinCollector` | Binding | Existing semantic types and plain fallback remain. |
| Pending prompt and event keyed to a run/scope; attached host answers it | Binding boundary | MCH-311/MCH-312 may choose the representation, not lose the identity or ownership rule. |
| Exact UI widget classes, key bindings, busy error wording, event/prompt serialized fields, test file names | Provisional | The spec or later session contract chooses their spelling. |
| `deploy.py`, region choices, box drawing, example run ID `R/P` | Illustrative | They demonstrate the interaction without freezing demo data or pixels. |
| Current SHA, paths and line numbers | Illustrative evidence | They identify the measured baseline, not implementation files. |

## 8. Boundaries and non-goals

| Surface | Owner | Boundary rule |
| --- | --- | --- |
| Prompt semantics, routing eligibility, default/refusal, run identity | Core | The kernel stays Textual-free; an unowned terminal cannot be read or drawn. |
| Direct CLI widget, inline TUI panel, job-owned modal | `functualize.ui` under `[cli]` | Host owns focus and cursor; one semantic implementation per intent serves widget and modal. |
| Plain fallback | `StdinCollector` | Used only where both stdin and stdout are TTYs and no UI host claims the terminal. |
| Future pending-prompt store, multi-run dispatch, host switching | MCH-311/MCH-312 | This shape supplies the host contract; those issues define the representation and lifecycle. |

**In scope:** host-owned routing for existing hosts, a real inline TUI panel collector, TTY/Live intersections, shared prompt-intent semantics, tests for the existing host matrix, and retirement of `functualize-inline`. The removal sweep includes `pyproject.toml` workspace/`[all]`/source entries and lock, catalog plus its test, scaffold registry and full-interactivity templates, plugin package, roughly ten affected tests, docs and architecture maps listed in chapter 08 §3.8. The precise hit set is rechecked during Specify.

**Out of scope:** the full-screen host and layouts (MCH-313), the in-process session and switching (MCH-312), the operator model's serialized contract (MCH-311), lifecycle delivery to flow-viz (MCH-310), and the existing `StdoutSurface` intent bug (MCH-309). MCH-309 must be green before the STDOUT confirm/select cells can honestly pass; this shape does not waive those cells.

## 9. Candidate models

**Selected by DP-9: core host-owned routing.** `func deploy.py run` shows a core inline widget on a TTY; the inline TUI shows its own panel prompt; a job-owned app shows a modal. Core can know and enforce terminal ownership.

**Rejected: repair the registered `functualize-inline` plugin.** The same command might show a widget, but a PANEL run still risks a nested app, live STDOUT still outranks it, and headless fallback may read stdin. It cannot decide ownership for every host.

**Rejected: route all prompts through `StdinCollector`.** The direct command asks plain `input()` and a PANEL job competes with Textual for the terminal. It discards the promised widget and cannot handle host switching.

## 10. Hypotheses and risks

- A core-owned collector can be attached to the existing PANEL worker without touching Textual widgets off the event loop; a pilot must falsify that if wrong.
- `StdoutSurface` currently returns raw input for prompt intents. MCH-309 owns that fix; until it lands, a live STDOUT confirmation may not have the target semantics.
- App-wide `_surface_stack` and events without run identity make a future concurrent session unsafe. MCH-311/MCH-312 must key events and pending prompts per run before enabling multiple simultaneous jobs.
- The removal touch list in chapter 08 §3.8 is a measured baseline, not permission to delete unrelated UI or tests. The later spec must re-run its search against its own base SHA.
- Narrow terminals, `TERM=dumb`, `NO_COLOR`, EOF, Ctrl-C and timeout may expose different behavior. The test matrix below is the falsifier, not a claim of passing behavior.

## 11. Next falsifiable experiment

On a real PTY with the `[cli]` extra, run the §1 command directly, then start it from bare `func` as a PANEL job. Drive confirmation and selection by keystrokes. Expected: direct CLI renders a widget; PANEL renders inside the already-running TUI; both return the chosen region, with no nested Textual process or `input()` sweep. Falsifier: either route blocks, nests an app, sends a prompt to the wrong host, or returns a different intent value. Repeat with `live: Live` adding a panel or stdout update before and after the prompt; output must pause for input and resume in the same run.

The implementation evidence must cover chapter 08 §6: K-T1 Textual `run_test` pilot and snapshot per widget/panel (no patched availability check), K-T2 pexpect PTY for each published command, K-T3 pipe/`TERM=dumb`/`NO_COLOR`/CI/40-column/Ctrl-C/EOF/timeout-to-default, K-T5 coexistence with `StdoutSurface`, flow-viz and `--emit-format json`, K-T6 tested Textual minimum and latest. Every headless cell asserts no blocking. Sabotaging each routing rung must turn its matching test red.

## 12. Open questions

The exact no-owner/busy diagnostic is left to Specify; the behavior is fixed:

```text
Recommended: refuse to draw and return a typed no-owner result; no stdin read.
Rejected: start another Textual app or silently call input().
```

The recommendation preserves terminal ownership. Work on the host matrix and panel collector proceeds regardless of the final diagnostic wording. Whether the later session allows several simultaneous jobs is MCH-312's decision (chapter 08 §10); MCH-288 remains one active PANEL job as it is today.

## 13. Outcome

Proposed after the 2026-11-29 DP-9 re-scope. Shape `4e16e690e4272e6d9ca72c8b108006eefea5ee93` is withdrawn. This document needs the MCH-288 reporter's approval at its own commit SHA before Specify.
