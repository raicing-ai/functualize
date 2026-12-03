## Spec — core terminal prompt routing across existing hosts

**Phase:** Specify; revised in Plan (B2 H3, B5 `--emit-format`, B7, AC-13 — see `plan.md` §6). **Shape:** `shape.md` at `f0d7526f4ba4df77c986d685e86a9262329b91c2`,
approved by the reporter with `Shape approved at f0d7526f4ba4df77c986d685e86a9262329b91c2.`
(MCH-288, 2026-11-30 22:38 UTC). This spec states behaviour and acceptance only; `plan.md`
decides the mechanism. A citation `shape:Lnn` is a line of that file at that SHA.

### Alignment

The shape's §7 **binding** items are carried and are not reopened here (shape:L179-L183):

- `functualize.ui` under the `[cli]` extra owns the terminal UI; `functualize-inline` is
  retired; the job API `rc.prompts.*` and `tty.run` is unchanged.
- The host matrix of shape §5 (direct CLI, inline TUI PANEL, STDOUT handoff, EXCLUSIVE
  handoff, job-owned `TextualApp`, MCP/CI): terminal ownership and exactly one collector.
- `tty: TTY`, `tty: TTY | None`, `live: Live`, PANEL/STDOUT/EXCLUSIVE route and refuse as
  shape §5 says.
- `PromptIntent` families, `PromptResponse`, `InputNotAvailable` and `StdinCollector` remain.
- A pending prompt and an event are keyed to a run/scope and the attached host answers it, as
  a boundary MCH-311/MCH-312 must keep (shape:L183).

The **provisional** items (shape:L184) — widget classes, key bindings, busy wording, serialized
fields, test file names — are settled in §5 below where behaviour needs them, otherwise left to
Plan. The shape's one open question (shape:L223-L232, the no-owner/busy diagnostic) is settled
in §5 B6, inside the behaviour the shape fixed.

**In scope** (shape:L197): host-owned routing for the existing hosts, a real inline TUI panel
collector, TTY/Live intersections, one meaning per prompt intent, tests for the existing host
matrix, and retirement of `functualize-inline` with its full hit set (§5 B9, re-measured here).

**Out of scope** (shape:L199): the full-screen host and layouts (MCH-313), the in-process
session and switching (MCH-312), the operator model's serialized contract (MCH-311), lifecycle
delivery to flow-viz (MCH-310), and the `StdoutSurface` intent fix (MCH-309). The STDOUT
typed-answer cells depend on MCH-309 and are not waived (shape:L119, L199).

### 1. Problem

Who asks and who answers a prompt depends today on which plugins are installed, not on which
host owns the terminal (shape:L43). `active_collector` picks the top pushed collector, then the
first registered one, then a TTY-gated `StdinCollector`, from app-wide lists
(`src/functualize/_engine/surface_routing.py:79-95`). The only registered collector in
production is the `functualize-inline` plugin (`git grep -n "register_surface(" -- src plugins`
→ one call, `plugins/adapters/functualize-inline/src/functualize_inline/plugin.py:62`), and its
widgets never render because it passes `inline=True` to `App.__init__` (`apps.py:45`), so every
prompt falls back to `input()`. The inline TUI has no collector at all (P3), so a PANEL job's
prompt reaches that plugin (a second Textual app started from a worker thread inside the
running TUI) or `StdinCollector` (`input()` while Textual owns the screen).

### 2. Premises, verified at `d58500f7` (the shape's base; branch head `f0d7526f`)

`origin/master` is `736375b0` (#151). `git diff --stat d58500f7 736375b0` touches none of the
files cited below except `src/functualize/_app/boot.py`, whose cited lines are only the
gate-strategy wiring (P10); Plan re-reads them at its own base.

| # | Claim | Command | Result |
|---|---|---|---|
| P1 | Routing is top pushed → first registered → TTY-gated stdin | `sed -n 79,95p src/functualize/_engine/surface_routing.py` | Confirmed. The stdin rung is `get_stdin_collector()`, `None` unless stdin **and** stdout are TTYs (`stdin_collector.py:49-58`) |
| P2 | No collector means default or `InputNotAvailable` | `sed -n 114,136p src/functualize/_engine/capabilities/prompt.py` | Confirmed: required with no default raises; otherwise `source="default"` |
| P3 | The inline TUI defines no collector | `git grep -n "collect(\|PromptCollector\|PromptRequest" -- src/functualize/_cli` | **0 hits.** `PanelLiveZone` has `add`/`panel`/`handle_event`/`close` and no `collect` (`_cli/tui/panel_live_zone.py:76-280`) |
| P4 | PANEL runs on a TUI thread worker; STDOUT and required-TTY jobs hand off | `sed -n 526,615p src/functualize/_cli/tui/job_execution.py` | Confirmed: one job worker at a time (`:549-551`); `requires_tty` → `request_handoff` (`:589-591`); resolved STDOUT → `request_handoff` (`:599-608`); PANEL pushes `PanelLiveZone` (`:62-98`) |
| P5 | The only production registrant of a surface is the inline plugin | `git grep -n "register_surface(" -- src plugins` | One call site outside the definitions: `functualize_inline/plugin.py:62`. Production pushers: `TTY.run` (`_engine/capabilities/tty.py:96`), `stdout_live_session` (`ui/stdout_surface.py:56`), `_panel_live_zone` (`_cli/tui/job_execution.py:85`) |
| P6 | Direct CLI pushes `StdoutSurface` on two dispatch paths | `git grep -n "wants_stdout_surface" -- src` | Cold `app/adapters/click_params.py:564-576`, warm `app/adapters/lazy_command.py:110-119`; the decision is `surface_gate.wants_stdout_surface` (`:85-105`): `live`, an eligible ambient construct, or an explicit STDOUT preference, never for `requires_tty` |
| P7 | The STDOUT handoff pushes `StdoutSurface` only for `live` jobs | `sed -n 215,235p src/functualize/_cli/inline_tui.py` | Confirmed: `uses_live and not requires_tty`. A STDOUT-hinted job without `live` gets no host collector after handoff |
| P8 | `tty: TTY \| None` is injected whenever stdin and stdout are TTYs | `sed -n 1926,1944p src/functualize/_engine/executor.py`; `sed -n 105,116p src/functualize/_engine/capabilities/tty.py` | Confirmed: degrades to `None` only when `terminal_available()` is false. Inside the inline TUI it is true, so a PANEL job receives a live handle whose `tty.run` would start a second Textual app (`research.md` R3) |
| P9 | `TextualApp.collect` answers only while mounted | `sed -n 97,122p src/functualize/ui/textual_app.py` | Confirmed: unmounted → `source="default"`; honours `request.timeout` → `value=default, source="timeout"`; cancel → `value=None, source="cancelled"` |
| P10 | Gate prompts use the same routing | `git grep -n "active_collector" -- src/functualize/_app/boot.py`; `sed -n 50,66p src/functualize/_gate/prompt_strategy.py` | `boot.py:580-582,859-861` inject `active_collector` into the prompt gate strategy, which asks with `TEXT_INPUT` (`prompt_strategy.py:120`). Gate prompts therefore follow every rule below |
| P11 | Four per-intent implementations exist | `grep -n "def _confirm\|def _select\|def _text" src/functualize/_engine/capabilities/stdin_collector.py`; `grep -n "intent ==\|intent in" src/functualize/ui/_prompt_modal.py`; `grep -c "class .*Widget" plugins/adapters/functualize-inline/src/functualize_inline/widgets.py`; `grep -n "def _cli_" .../plugin.py` | `StdinCollector`, `PromptModal`, 7 plugin widgets, the plugin's `_cli_*` copy. Where they disagree: `research.md` R4 |
| P12 | The plugin's 49 + 1 tests patch the path they should cover | `grep -c "def test_" plugins/adapters/functualize-inline/tests/*.py`; `grep -c "_is_inline_available\|patch.*input" .../test_inline_plugin.py` | 49 and 1 tests; 85 patch sites of `_is_inline_available` or `input` |
| P13 | `[cli]` already carries Textual | `sed -n 103,108p pyproject.toml` | `textual>=8.0`, `textual[syntax]>=8.0`. The plugin declares `textual>=0.40.0` (`plugins/adapters/functualize-inline/pyproject.toml`) |
| P14 | pexpect and the snapshot plugin are dev dependencies | `grep -n "pexpect\|snapshot" pyproject.toml` | `pexpect>=4.9.0` (`:58`), `pytest-textual-snapshot>=1.0.0` (`:59`) |
| P15 | Events carry no run identity | `sed -n 37,60p src/functualize/_events/bus.py` | `trace_id`, `span_id`; no run or scope id (shape:L53) |

### 3. Prior art this spec keeps or contradicts

- **ADR-001** (`contributor/adr/001-surface-architecture-collapse.md:79-80`) rejected *widget
  embedding* — jobs mounting their own widgets in the host TUI — and named structured prompts
  rendered by the host as "the better path". This spec is that path: the host renders a
  `PromptRequest`; no job code mounts a widget. Kept.
- **`contributor/architecture/interactivity-model.md:60-90`** states the routing contract this
  spec replaces. Its inline-TUI row names an "in-app collector (SmartBar / `DynamicInputBar`)"
  that does not exist (P3). The row is rewritten by B9. Its invariant — the stdin fallback
  activates only at a TTY, and *the prompt door asks "should someone be asked?": a TTY, and
  nothing else* — is kept, and is the reason B5 treats `CI` as no signal of its own.
- **Its `tty: TTY | None` row** ("injected when EXCLUSIVE can be granted, else `None`") is the
  rule B3 keeps. The code today checks only `isatty`, which inside the TUI is Textual's
  pretend-terminal (P8, `research.md` R10). Under Q4's refined (b) the TUI hands the job the
  real terminal, so EXCLUSIVE *can* be granted and a handle is injected. That is the
  documented rule, enforced newly.
- **Pitfall 7** (`contributor/reference/pitfalls.md:155`): the inline TUI cannot suspend, so
  anything needing the terminal must hand off. Kept: B2 never runs a terminal-owning UI from
  inside the TUI.
- **Pitfall 10** (`pitfalls.md:185`) and `contributor/guides/steering_textual_tui.md` §2.5:
  nothing that can block runs on the event loop. B2's panel collector blocks the job worker,
  never the loop. Kept.
- **Pitfall 23** (`pitfalls.md:429`, two dispatch paths, one contract; cited at `app/adapters/surface_gate.py:132-149`): the
  direct CLI has two dispatch paths (P6). Every direct-CLI criterion runs on both (AC-4).

### 4. User stories

The five use cases are the shape's, unchanged: UC-1 direct CLI on a terminal (shape:L64-L70),
UC-2 inline TUI PANEL job (shape:L72-L78), UC-3 handoff to STDOUT or EXCLUSIVE
(shape:L80-L86), UC-4 headless caller with and without a default (shape:L88-L94), UC-5 a future
attached host re-presents a pending prompt (shape:L96-L102; boundary only, B7).

### 5. Behaviour

#### B1 — The routing rule

Exactly one collector answers a prompt, chosen by **who owns the terminal for this run right
now** (shape:L57, L180). In order:

1. **The attached host's collector.** A host that owns the terminal for a run attaches its
   collector for the run's window and detaches it when the window ends, including on error.
   The hosts are the direct CLI (B2 rows H1, H2), the inline TUI (H4), and a job-owned
   `TextualApp` while mounted (H6, H7). Where windows nest — a `TextualApp` started by
   `tty.run` inside a direct CLI run — the innermost window answers.
2. **No host, interactive terminal, no UI host claims it** — an embedder calling
   `app.execute` from its own program at a TTY: `StdinCollector`, unchanged (shape:L143,
   L194).
3. **Nobody owns a terminal**: the request's default with `source="default"`, or
   `InputNotAvailable` when it is required with no default (shape:L112, L117).

While a host owns the terminal, no rung that reads or draws on the terminal for a different
owner is consulted: no `input()` and no Textual app other than the owner's (shape:L58, L192).
**Registered collectors (Q1 → a).** A collector registered with
`app.extensions.register_surface` sits between rungs 1 and 2: it answers only when no host owns
the terminal for the run, so it can never pre-empt the direct CLI, the TUI or a job-owned app.
An embedder's GUI dialog or a test recorder keeps working.

Each rung has a test that turns red when that rung is removed (AC-9).

#### B2 — Host matrix

Rows follow shape §5 (shape:L108-L117). "Live pause" means the host's live output stops
refreshing while the prompt holds the cursor or focus and resumes in the same run after the
answer (shape:L128-L129).

| # | Host / job | Terminal owner | Collector | Behaviour |
|---|---|---|---|---|
| H1 | Direct `func <job>`, stdin and stdout TTYs, no live zone | Direct CLI | Core inline Textual prompt (`functualize.ui`) | One inline widget per prompt, closed after the answer; no full-screen takeover, no `input()`. Defaults, cancel, timeout per B4–B5 (shape:L110) |
| H2 | Direct CLI on a TTY with `live: Live`, an eligible ambient construct, or an explicit STDOUT preference (the P6 predicate) | Direct CLI and its STDOUT zone | The STDOUT zone's prompt (`StdoutSurface`) | Live pause. Typed answers by intent once MCH-309 lands; cancel never returns a guessed default (shape:L111, L119) |
| H3 | Direct CLI, stdin or stdout not a TTY (pipe, CI, redirected); under `--emit-format json`/`ndjson`, stdin or stderr not a TTY (B5) | Nobody | None | Rung 3. No `input()`, no Textual app, returns before any read (shape:L112) |
| H4 | Inline TUI, PANEL job | The running inline TUI | **New** in-panel collector of the same Textual app | The prompt appears inside the TUI; the TUI stays mounted with its surrounding output; the job worker waits while the event loop stays responsive; no nested app, no stdin read (shape:L76-L78, L113) |
| H5 | Inline TUI → STDOUT handoff | Direct CLI after the TUI exits | As H1, or as H2 when the run pushes a STDOUT zone | Behaves exactly as the direct CLI row it matches, then the TUI may return (shape:L114, L84-L86). Today a STDOUT handoff without `live` gets no host collector (P7); after this feature it gets the same collector the same job gets run directly: the STDOUT zone's prompt when the P6 predicate holds (explicit STDOUT preference included), H1's widget otherwise. |
| H6 | Inline TUI → EXCLUSIVE handoff (required `tty: TTY`) | Job-owned `TextualApp` | Its modal | The TUI draws and collects nothing until the job returns; the modal answers (shape:L115) |
| H7 | Job-owned `TextualApp` launched directly by a `tty: TTY` job | That app | Its modal, only while mounted | Same intent meanings as H1/H4 (shape:L116; P9) |
| H8 | MCP, HTTP, Lambda, other headless adapter | Nobody | None, unless the adapter supplies a headless policy | Rung 3; required `tty: TTY` refuses before the body; no Textual app or `input()` (shape:L117, L92) |

Gate prompts (P10) follow the same rows.

#### B3 — TTY × Live

| Declaration | Behaviour | Shape |
|---|---|---|
| `tty: TTY` | EXCLUSIVE on a real terminal; refused before the body off one, with the existing actionable message and `ExitCode.REFUSED` (`surface_gate.refuse_without_terminal`). `tty.run(app)` attaches that app's modal for its window | L125, L92 |
| `tty: TTY \| None` | Does not itself force EXCLUSIVE. Direct CLI on a TTY: a handle is injected and the job may call `tty.run`. No terminal: `None`, and the job takes its non-TTY path. **Started from the inline TUI (Q4 → b, refined; confirmed as A):** the job never runs in PANEL. The TUI hands the terminal off as for STDOUT (H5), the job gets a real handle, and calling `tty.run` makes that window EXCLUSIVE. If the job does not call it, its output goes to the terminal scrollback; the TUI returns afterwards either way. A job that wants to stay inside the TUI declares `live: Live` and uses `live.panel`, not an optional TTY | L126 |
| No `tty` | PANEL in the inline TUI; the direct CLI or a handoff may use STDOUT. No implicit terminal takeover | L127 |
| `live: Live` in PANEL | Updates stay in `PanelLiveZone`; a prompt takes panel focus; updates made while the prompt is open are shown after it closes, in the same panel and run | L128 |
| `live: Live` in STDOUT | Updates stay in the stdout live zone; its refresh pauses for the prompt and resumes after the answer in the same run | L129 |

#### B4 — One meaning per intent

Each intent has one meaning, implemented once and shared by the inline widget (H1), the panel
collector (H4) and the modal (H6, H7); layouts may differ (shape:L143, L193). `StdinCollector`
stays the plain fallback in presentation (`input()`/`getpass`), but its answers follow this
table too (Q3d → yes). That gives MCH-309 one table to match for `StdoutSurface`. Q3a–Q3e were
answered as recommended.

| Intent | Returned `value` on an answer (`source="user"`) | Empty answer | Notes |
|---|---|---|---|
| `CONFIRM_DESTRUCTIVE` | `True` only for an explicit typed affirmative (`yes`, case- and space-insensitive); anything else `False` | `False` | One keypress cannot confirm a destructive prompt. All three implementations agree today (R4) |
| `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED` | `True` for `y`/`yes`, `False` otherwise | Explicit default with `source="default"`; with no default, `True` (Q3a → keep) | |
| `SELECT` | The `value` of exactly one **enabled** choice | Explicit default with `source="default"` | A disabled choice is never returned by any presentation, the plain fallback included (Q3b) |
| `MULTI_SELECT` | A list of enabled choice values, in choice order; may be empty | `[]` | |
| `TEXT_INPUT` | The text | Explicit default with `source="default"` (Q3c) | |
| `SECRET_INPUT` | The text; never echoed, never in a snapshot, transcript, log or event | Explicit default with `source="default"` (Q3c) | |
| `ACKNOWLEDGE` | `True` | `True` | |

The job-facing coercions in `rc.prompts.confirm/choice/text` are unchanged
(`_engine/capabilities/prompt.py:138-229`).

#### B5 — Cancel, EOF, interrupt, timeout, terminal variants

| Event | Result | Shape |
|---|---|---|
| Cancel key, Ctrl-C or EOF while a prompt is open | `PromptResponse(value=None, source="cancelled")`; the job continues (a confirm reads `False`). Never a guessed default. In H4, cancel closes only the prompt; the TUI stays mounted | L110-L111, L113, L140 |
| `request.timeout` elapses (H1, H4, H6, H7) | `value=request.default, source="timeout"` (Q3e); the prompt closes | L170, L215 |
| `request.timeout` elapses on the plain fallback (`StdinCollector`) | The same result (Q2 → b). Honoured on POSIX; on a platform where the read cannot be bounded, the fallback says so in its prompt line and the docs say so. Plan picks the mechanism | — |
| `NO_COLOR` set | Same routing and answers; presentation carries no colour | L215, L221 |
| `TERM=dumb` on a TTY (H1) | Same answers through the plain prompt presentation instead of a Textual widget (Q5 → a) | L215, L221 |
| 40-column terminal | The widget and panel prompt render without truncating the question or the choices off-screen, and answer normally | L215, L221 |
| `CI` set, real PTY | No effect of its own: routing follows terminal ownership (interactivity-model prompt-door rule) | L215, L221 |
| `--emit-format json` / `ndjson` with an interactive terminal | Prompts are still asked (Q6 → b), drawn on stderr, never on stdout. stdout carries only the document: no Textual or box-drawing glyphs and no prompt text; a STDOUT live zone, if the job has one, renders on stderr too. **Ownership under these formats is judged on stdin and stderr**, so `func <job> --emit-format json > out.json` at a terminal still asks (*revised in Plan*: as first written, H3's "stdout not a TTY → nobody" contradicted AC-10, which captures stdout separately). A job that wants scripted behaviour implements it itself (for example with `default=`). With stdin or stderr not a TTY this is rung 3 as usual | L141 |

#### B6 — No owner, and a busy terminal (settles shape §12)

Fixed by the shape: refuse to draw and give a typed no-owner result; never read stdin, never
start another Textual app (shape:L225-L230). Settled here:

- **No owner** is rung 3 of B1. The result is the request's default (`source="default"`), or
  `InputNotAvailable` when required with no default. No new exception type is introduced
  (shape:L182 makes `InputNotAvailable` binding).
- **Busy**: a second prompt reaches a host while that host already shows one for the same run
  (a job prompting from two threads). The host does not stack, queue or nest it: the second
  request resolves as no-owner — its default, or `InputNotAvailable`. The first prompt is
  unaffected.
- The `InputNotAvailable` message names the job, the question and the reason — `no terminal
  owner` or `terminal busy with another prompt` — and how to proceed (pass `default=`, or run at
  a terminal). Exact wording is Plan's (shape:L184).

#### B7 — Session boundary (UC-5)

MCH-288 builds no session, store of pending prompts or run identity on events (shape:L102,
L195). It must leave routing expressible as "the attached host answers the pending prompt
of run R" (shape:L183):

- A host's collector is attached for a run's window and detached at its end; no collector
  instance outlives the host window that attached it.
- A prompt's routing depends only on the host attached for that run, not on module-level state
  or on which plugins are installed. The cached `StdinCollector` instance
  (`stdin_collector.py:186-202`, a module-level singleton) is **removed**: the collector is
  stateless and `get_stdin_collector()` returns a new instance. *(Revised in Plan:
  `.spec/CONSTITUTION.md` → Forbidden Patterns rules out module-level singletons, and Plan
  rewrites that module, so the AFTER may not carry it — `plan.md` §4 item 5.)*
- A `PromptRequest` keeps `source_job` filled by `Prompt.ask` (`prompt.py:125`); no field is
  removed from `PromptRequest`/`PromptResponse`.
- One PANEL job at a time stays as today (`job_execution.py:549-551`; shape:L232).

#### B8 — Packaging

`pip install "functualize[cli]"` supplies every terminal presentation. No separate
distribution, `[all]` member, catalog entry, scaffold dependency or entry point named
`functualize-inline`/`functualize_inline` remains in the workspace (shape:L137). One
exception (Q7′ → a): a code-free tombstone directory stays until the release that publishes
it is tagged, then the first commit after the tag deletes it (B10). Core's Textual
floor stays `textual>=8.0`, tested at that floor and at the latest release (K-T6;
shape:L137, L221).

#### B9 — Retirement hit set (re-measured)

Command: `git grep -n "functualize-inline\|functualize_inline" -- . ':!plugins/adapters/functualize-inline'`
at `f0d7526f`. It returns more than chapter 08 §3.8 lists; the extra rows are marked **+**.
`plugins/adapters/functualize-inline/**` (15 tracked files) is deleted.

| Area | Hits | Change |
|---|---|---|
| Packaging | `pyproject.toml:116` (`[all]`), `:151` (`[tool.uv.sources]`); `uv.lock` (5); **+** `examples/project/monorepo_children/uv.lock`, **+** `examples/project/weather_app/uv.lock` (1 each) | Remove; regenerate locks |
| Catalog | `src/functualize/_cli/data/plugin_catalog.toml:57-62`; `tests/cli/test_plugin_catalog.py` (recommended == `[all]`) | Remove the row; the test keeps passing on the smaller sets |
| Scaffold | `_cli/scaffold/registry.py:33`; templates `full-interactivity/pyproject.toml.j2:9,18`, `main.py.j2:12`, `README.md.j2:85` | Remove the dependency and entry point; describe the core UI |
| Source prose | `_primitives/entry_point_groups.py:15`; **+** `_cli/plugin_cmd.py:10,17` (historical docstring) | Correct; the docstring may keep a history line without naming an installable package |
| Tests | `tests/conftest.py:465`; `_cli/test_builtin_command_pilot.py:452`; `_cli/test_manifest.py:117,128`; `_cli/test_plugin_cmd.py:4,62,82,117,124`; `_cli/test_self_management_surfaces.py:144`; `scaffold/test_registry.py:105`; `scaffold/test_full_interactivity_template.py:181,190` (`:264,274` already assert absence — keep); `spec/test_the_spec_gate_survives_nesting.py:79`; `spec/test_every_declared_group_has_a_reader.py:12` | Re-point at an installed workspace plugin or delete the assertion; `tests/test_tests_for_diff.py:143-149` uses a synthetic path and is unchanged |
| User docs | `docs/guides/interactivity.md:170`; `docs/guides/plugins.md:501,523`; `docs/contributing.md:88` | Describe core prompts under `[cli]` |
| Contributor docs | `plugins/PUBLISHING.md:112,208,253`; `contributor/architecture/codemaps/modules.md:153`; `contributor/architecture/interactivity-model.md:115` (and its routing table `:65-75`); `contributor/reference/code-map.md:261`; **+** `contributor/reference/testing-strategy.md:142`; **+** `.spec/ARCHITECTURE.md:369,378`; **+** `AGENTS.md:50,255,331`; **+** `CONTRIBUTING.md:55`; **+** `.agents/skills/release/SKILL.md:414`; **+** `.agents/skills/release/references/release-checklist.md:218` | Correct to match code |
| Record | `CHANGELOG.md` (1 historical hit) | Keep history; add an `[Unreleased]` entry for the retirement |
| Generated | `graphify-out/graph.json` (802) | Regenerated, not hand-edited |

`plugins/PUBLISHING.md` also states the package count: "builds **fourteen** distributions … the
thirteen plugins" (`:243-244`) and "fourteen in total" trusted publishers (`:270`). Both counts
drop by one.

#### B10 — Retiring the published distribution (Q7 → b)

Ten versions are on PyPI, `0.1.0` to `0.4.0` (`https://pypi.org/pypi/functualize-inline/json`,
read 2026-12-01). `release.yml` publishes every workspace member
(`uv build --all-packages`, `.github/workflows/release.yml:95-98`; members are `plugins/*/*`,
`pyproject.toml:146`). Deleting the directory is therefore what stops later releases from
building and uploading it. The retirement follows the usual PyPI practice:

1. **No yank and no delete.** Yanking is for broken releases, and both yanking and deleting
   break installs pinned to an old version.
2. **One final tombstone release.** It has a version above `0.4.0`, `Development Status :: 7 -
   Inactive`, no code and no entry point, a dependency on `functualize[cli]>=<the core release>`,
   and a README that says the prompts now ship in `functualize[cli]` and to uninstall this
   package. `pip install -U functualize-inline` then moves a user onto core and leaves nothing
   active behind.
3. **Archive the project on PyPI** (owner action, project settings; available since
   2025-01-30). It shows an "archived" banner and accepts no further uploads. Then remove its
   trusted publisher.
4. **Core refuses the stale plugin** (Q8 → yes). A user who upgrades `functualize` but keeps an old
   `functualize-inline` still has its `functualize.plugins` entry point. Its collector would be
   consulted whenever no host owns the terminal (B1, Q1 → a), and its fallback calls `input()`,
   so a piped run could block. Recommended: the plugin loader skips that one distribution's entry
   point and logs once: *"functualize-inline is retired; its prompts are built into
   functualize[cli]. Run `pip uninstall functualize-inline`."*

5. **Tombstone build route (Q7′ → a).** This feature cuts
   `plugins/adapters/functualize-inline/` down to the tombstone: `pyproject.toml` (new version,
   `7 - Inactive`, the `functualize[cli]` dependency, no entry point), `README.md`, `LICENSE`,
   `NOTICE`. `src/`, `tests/` and `examples/` are deleted. It stays a workspace member, so the
   next core release publishes it once through `release.yml` and its existing trusted
   publisher. It is **not** in `[all]`, the catalog, the scaffold or `[tool.uv.sources]`. The
   directory carries a `TRANSITIONAL(retire-after-tag)` marker in its README and
   `plugins/PUBLISHING.md` row. The first commit after that release tag deletes it and drops
   the PUBLISHING counts by one. Archiving the project and removing its trusted publisher are
   member actions after the upload.

### 6. Acceptance criteria

Each criterion runs at the implementation head after `uv sync --frozen --all-extras
--all-packages`. A test that spawns `func` sets `HOME` and the three `XDG_*` roots
(`contributor/reference/testing-strategy.md`). "No block" means the call returns within a
bounded wall-clock budget with stdin left open and unwritten.

- **AC-1 (B2 H1; K-T2).** A pexpect PTY test runs the shape §1 job (`confirm(destructive=True)`
  then `choice`) through `func <file> run`, answers by keystrokes, and asserts the region value
  on stdout and exit 0. The transcript shows the widget, and no `Traceback` or `falling back to
  CLI` text.
- **AC-2 (B2 H4; K-T1, K-T2).** A Textual `run_test` pilot starts the inline TUI, runs a PANEL
  job that prompts, answers in the panel, and asserts: the TUI is still mounted, exactly one
  `App` instance exists for the whole run, `input` is never called (asserted by a spy that
  fails the test, not by a patch that replaces the path), and the job receives the answer. A
  pexpect PTY test of bare `func` does the same by keystrokes.
- **AC-3 (B1, B2 H3/H8, B6; K-T3).** For each headless entry — `func` with stdin piped, stdout
  piped, `CI=1` without a PTY, an MCP-style `app.execute` with no host — a required prompt raises
  `InputNotAvailable` (direct CLI: non-zero exit, message on stderr) and a prompt with a default
  returns it; each asserts no block, no Textual app constructed and no `input` call.
- **AC-4 (B2 H1/H2/H3; pitfall 23).** AC-1, AC-3 and AC-7 pass on both the cold and the warm
  dispatch path (`click_params.py` and `lazy_command.py`).
- **AC-5 (B2 H5/H6, B3).** PTY tests: a STDOUT-hinted job without `live` started from bare
  `func` is answered by the STDOUT zone's prompt (H2) after handoff; a required `tty: TTY`
  job is answered by its `TextualApp` modal while the TUI draws nothing; both return to the TUI
  afterwards. Routing is proven green with a text-intent answer; the select/typed-intent cell is
  a strict xfail tied to MCH-309 (AC-7).
- **AC-6 (B3 `tty: TTY | None`; Q4 → b, refined).** A job declaring `tty: TTY | None`, started
  from bare `func`, is handed off. Its `tty.run(TextualApp(...))` window is answered by the modal
  while the TUI draws nothing. A run that does not call `tty.run` prints to the scrollback, and
  the TUI returns in both cases. The same job gets a handle on a direct CLI TTY run and `None`
  off a terminal. No such job ever runs on the TUI worker thread (a spy on the worker path fails
  the test).
- **AC-7 (B3 live; K-T5).** PTY tests with `live: Live` in PANEL and in STDOUT: an update before
  the prompt, a prompt, an update after; the after-update renders in the same run and the
  prompt is answered once. The STDOUT typed-answer assertions (confirm `n` → decline path,
  select returns a declared value) are **blocked on MCH-309** and are reported red, not skipped,
  until it lands (shape:L199).
- **AC-8 (B4, B5; K-T1, K-T3).** Per intent, a pilot test of the shared implementation in each of
  H1, H4 and H6 asserts the B4 value and source for an answer, an empty answer with and
  without a default, cancel, and timeout; `pytest-textual-snapshot` baselines exist for every
  widget and the panel prompt at 80 and 40 columns, with no secret in any baseline. PTY tests
  cover `NO_COLOR`, `TERM=dumb` (per Q5), Ctrl-C and EOF mid-prompt.
- **AC-9 (B1 sabotage).** For each routing rung — host attach in H1, H4 and H6; the stdin
  fallback; the headless rung; the busy refusal — removing it turns at least one named test red.
  The sabotage is committed-first and recorded in `tasks.md` per
  `contributor/guides/wiring-discipline.md` §3.
- **AC-10 (B5 `--emit-format`; K-T5; Q6 → b).** On a PTY, `func <job> --emit-format json` asks
  its prompt where the operator sees it, and the operator answers by keystrokes. stdout,
  captured separately, is accepted by `json.loads`, contains the answered value, and has no
  box-drawing or ANSI sequence and no prompt text. The same with flow-viz installed and an
  eligible job. With stdin piped, the run is rung 3.
- **AC-11 (B6).** A job that prompts from two threads at once in H1 and H4: the first prompt is
  shown and answered; the second resolves as no-owner within the no-block budget; the
  `InputNotAvailable` text contains the job name, the question and `busy`.
- **AC-12 (B8; K-T6).** The interactive test selection (AC-1, AC-2, AC-8) passes with Textual
  pinned to the `[cli]` floor (`8.0`) and to the latest release; the PR names both versions.
- **AC-13 (B8, B9).** `git grep -n "functualize-inline\|functualize_inline" -- . ':!CHANGELOG.md' ':!graphify-out'`
  returns nothing except the B9 rows explicitly kept (historical `plugin_cmd.py` line if kept,
  the absence assertions in `test_full_interactivity_template.py`, the synthetic path in
  `test_tests_for_diff.py`, and — *revised in Plan* — the retired-distribution constant in
  `_plugins/loader.py` with its AC-17 test, which must name what they refuse). `uv lock --check` passes. `func builtin plugins` (catalog) and a
  scaffolded `full-interactivity` project name no such package, and the scaffolded project's
  prompt still renders (one PTY test). `plugins/PUBLISHING.md` states the reduced counts.
  Under Q7′ (a), the only remaining hits until the tag are the tombstone directory and
  its `PUBLISHING.md` row. They are marked `TRANSITIONAL(retire-after-tag)` and removed by the
  first commit after the release tag.
- **AC-17 (B10, Q8 → yes).** With an old `functualize-inline` (≤ `0.4.0`) installed beside the new
  core, a piped `func <job>` that prompts does not block. It logs the retirement line once, and
  `app.extensions` holds no collector from that distribution. Removing the loader guard turns the
  test red.
- **AC-18 (B10, release-time; not a PR gate).** The tombstone version is on PyPI with
  `7 - Inactive` and the `functualize[cli]` dependency, the project shows as archived, and
  `release.yml`'s next run uploads one distribution fewer. Reported by the release owner, not
  claimed by the PR.
- **AC-14 (docs match code).** `uv run pytest tests/skills/ -q` passes, and the routing table in
  `contributor/architecture/interactivity-model.md` and the prompt section of
  `docs/guides/interactivity.md` state the B2 rows. `docs/guides/interactivity.md`'s Python
  blocks parse (`ast.parse`).
- **AC-15 (quality gates).** `ruff check`, `ruff format --check`, `mypy src/`, `lint-imports` and
  the step-tier selection for the diff pass; `tests/test_typer_isolation.py` passes (the kernel
  imports no Textual).
- **AC-16 (dead-code delta, advisory).** `uv run python .github/scripts/dead_code_delta.py
  <base> <head>` is run and every finding is classified KNOWN or UNMARKED in the hand-off.

### 7. Member answers

**Answered on MCH-288 (2026-12-01):** Q1 → (a), registered collectors sit below the attached
host (B1). Q2 → (b), the plain fallback honours timeouts (B5). Q3 → 3a keep, 3b never return a
disabled choice, 3c default labelled `default`, 3d yes, 3e the default (B4, B5). Q5 → (a),
`TERM=dumb` uses the plain prompt (B5). Q6 → (b), prompts are still asked under
`--emit-format json`/`ndjson`, off stdout, because a job author can implement their own
non-interactive behaviour (B5, AC-10). Q7 → (b), publish a final release and stop publishing
afterwards (B10).

**Q4 → (b), refined** — confirmed (A). Assessment in `research.md` R10; behaviour in B3 and
AC-6. The refined form keeps shape:L126 true, so the approved shape stands.

**Q7′ → (a)** — confirmed (B). The tombstone rides the next core release; the directory is
deleted by the first commit after that tag (B10 step 5, AC-13).

**Q8 → yes** — confirmed (C). The loader skips a stale `functualize-inline` entry point and
logs once (B10 step 4, AC-17).

**Q9 → out of scope** — confirmed (D). A PANEL job's lost `print()` output is tracked
separately as MCH-334 (`research.md` R10).

No open questions remain. Specify is complete; Plan starts from this spec.
