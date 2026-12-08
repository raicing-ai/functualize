| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed (revision 4 — second-review corrections, MCH-309 comment 01a2548f, 2026-12-08); reporter approval pending |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | 2026-12-08 (revision 4) |
| Carried by | MCH-309 |
| Depends on | MCH-333's off-terminal refusal rule (merged, master `9fd7f14d`); no code dependency assumed |
| Built on | PR #159 `523ecace` shared primitives and their two test files; narrow consumer and routing integration against master `dfc5823d`; MCH-288 approved Specify/Plan `e7b74dcc` |
| Related | MCH-308 phase 0; delivery-plan chapter 08 §3.2 (SD/30376045 v11); MCH-288 owns later host routing; MCH-343 owns collection authorization and B′ grammar (CG-01–CG-08); F1RB v12 (manifest blob `d8350a15aa4f3340a410942b2e419d0c9157691a`) ch-03 "Explicit input collection" and "Agreed Specify refinements", ch-10 "Session versus host", "Operator model", "MCH-343 and terminal delivery"; Alignment Hub (SD/9863169 v27), Shape Intent template (SD/3080295 v6), authority policy (SD/3080274 v3) |

**Review orientation.** This targeted revision corrects revision 3 (`19a92543`): integration closure, machine-format routing, selection retry and default validity, response provenance, secret echo failure, and the complete prompt ownership window. PR #159's shared architecture, MCH-288 B1–B6, MCH-333 headless rule, MCH-343 autonomy, and revision 3's unaffected boundaries remain. The reviewer answered the old Q-1/Q-2; §12 records only remaining questions. This Shape is proposed, not approved.

## 1. The shape at a glance

A direct `func` job with a `live: Live` parameter asks through its stdout surface. On a real terminal, a numbered selection returns the declared choice **value**; a confirmation returns a boolean; a secret is not echoed. For normal format, redirected stdin or stdout means no terminal owner: a required prompt without a default is refused, and a valid default resolves without reading stdin. MCH-333 owns that off-terminal rule; this shape preserves it while fixing the terminal collector.

Under `--emit-format json` / `ndjson` at a terminal, prompting still works and is drawn on **stderr**: stdout carries only the machine document, with no prompt text or box-drawing glyphs. Ownership under those formats is judged on stdin and stderr even when document stdout is redirected. This is approved MCH-288 B5 behavior on PR #159's head, not yet master; §9 names the required routing closure.

```text
$ func release                       # stdin and stdout are TTYs
Region
  1. Europe (eu)
  2. US (us)
Select (number): 2
job sees "us"                       # never "2" or an undeclared string

$ printf '2\n' | func release        # stdin is a pipe
Error: InputNotAvailable: …         # required prompt; job body does not continue

$ func release | cat                 # stdout is redirected
Error: InputNotAvailable: …         # stdin is not read as an answer
```

Names and sample output in this sketch are classified in §7. The exact refusal text and exit status remain the existing `InputNotAvailable` contract; the spec will pin their current forms.

## 2. Problem

`StdoutSurface._ask` currently builds one free-text prompt and returns the raw input for every `PromptIntent` (`src/functualize/ui/stdout_surface.py:219-240` at `origin/master` `dfc5823d`). Thus a terminal user typing `2` for a select can give the job `"2"` instead of the selected choice value `"us"`; an arbitrary string can pass through `Prompt.ask` without belonging to the declared choices. A destructive confirmation accepts `y` through the convenience method even though the shared answers table requires the full word `yes`. Secret input echoes, multi-select is one string, and acknowledge returns typed text rather than `True`.

The issue title's example is wrong: `rc.prompts.confirm("…")` already coerces the raw string `"n"` to `False` (`src/functualize/_engine/capabilities/prompt.py:170-176`). The reachable defect is the collector's untyped response, especially `SELECT` and the low-level `rc.prompts.ask(PromptRequest(...))` door. A test that checks only `confirm("n")` would pass without this fix.

## 3. Current reality

At `origin/master` `dfc5823dcb2067ae5b4d77519bf6147ff95981df`, `stdout_live_session` pushes `StdoutSurface` for eligible direct jobs. `collect` stops the live region before `_ask` and resumes it afterwards (`stdout_surface.py:204-217`). `_ask` checks `Console.is_terminal`, not the complete stdin-and-stdout terminal condition: when stdout is a terminal and stdin is piped, it can read the pipe; when stdout is redirected, its non-terminal branch returns the declared default with `source="default"` — even for a **required** request with no default — instead of the `InputNotAvailable` refusal (`stdout_surface.py:222-240`). Master's `_primitives/` carries neither `prompt_answers.py` nor `plain_prompt.py` (44 other modules; measured); they exist only on the PR #159 head `523ecace`.

PR #159 (MCH-288, approved Plan `e7b74dcc`) already supplies the seam this revision adopts:

- `_primitives/prompt_answers.py` — the one table of meanings per intent: `answer`, `empty`, `cancelled`, `timed_out`, `no_owner` (default or `InputNotAvailable`), `enabled_values`, and the `SingleFlight` busy rule. Every presentation hands its raw result here; layouts may differ, meanings may not.
- `_primitives/plain_prompt.py` — `PlainPrompter`, the plain terminal presentation: numbered choice lists, the bounded POSIX read that honours `request.timeout`, `termios` echo-off for `SECRET_INPUT`, and Ctrl-C/EOF as `cancelled`, never a guessed default.
- Consumers on that head: `StdinCollector` delegates `collect` to `PlainPrompter` (`stdin_collector.py:81`); the engine convenience door resolves nobody-owns through `prompt_answers.no_owner` (`prompt.py:129`); the inline presentation under machine output formats binds `PlainPrompter(stdout=sys.stderr)` (`ui/_inline_prompt.py:97`). Master retains the first two independent handlers and has no inline presentation, so four carried files plus stdout wiring alone do not establish one authority there.
- What is still raw: on that head, `StdoutSurface._ask` keeps its own `console.input` and raw-string return — this shape's defect, and the two strict xfails AC-7 pins on MCH-309 (spec.md at `d198702b^`, AC-7). Measured: the master↔#159 diff on `stdout_surface.py` touches only `stdout_live_session`'s `stderr` parameter and the non-terminal branch; the interactive raw-string return is unchanged by #159. `_types/interactivity.py` is byte-identical; the shared primitives exist only on #159.

### Product Alignment (preflight record)

Preflight run per Alignment Hub SD/9863169 v27 before drafting. Book: **F1RB revision 12**, manifest blob `d8350a15aa4f3340a410942b2e419d0c9157691a` (funccloud `docs/reference/functualize-1.0/manifest.toml`, resolved at funccloud main `5eed2024`); actual sections read from `reference-v12.html`: ch-03 "Explicit input collection" (lines 2119+) and "Agreed Specify refinements — presence, typed collection and request authority" (lines 2918+), ch-05 "The semantic architecture and module boundaries" (2991+), ch-10 lines 4475–4568. Accepted Confluence read live this session: SD/9863169 v27, SD/3080295 v6, SD/3080274 v3 (all updated 2026-12-07); accepted repo authorities: MCH-288 approved shape `f0d7526f` and Plan `e7b74dcc`, MCH-333 merged contract, MCH-343 B′ decision (CG-01–CG-08, Multica comment 01a2534e 01:40Z). Evidence freshness: all source and measurements re-verified at `dfc5823d` / `523ecace` this session.

| Behavior / surface | Book section | Accepted authority | Current evidence | Classification | Invariant / delta |
| --- | --- | --- | --- | --- | --- |
| Typed intent answers at the stdout collector (select → declared value; confirm → bool; destructive typed `yes`; cancel/EOF never an approval; secret not echoed) | F1RB v12 ch-10 ("Prompt intents are typed…", MCH-309 row: "shared typed intent semantics, not raw text") | MCH-288 spec AC-7; reporter decisions 01a253df/01a25400 | master `_ask` raw string (`stdout_surface.py:219-240`) | IMPLEMENTATION-GAP | This issue's work closes the gap against the recorded intent; no policy change |
| One meaning per intent through the shared `prompt_answers` seam; no new parallel implementation | F1RB v12 ch-10 delivery row for PR 159 ("Reuse its … shared prompt_answers seam… Do not create competing host policy or widget implementations") | MCH-288 Plan `e7b74dcc`; reporter decision 1 | seam exists only on `523ecace`; master retains independent stdin, legacy plugin and modal handlers | IMPLEMENTATION-GAP | Carry four files and migrate named 0.5.0 consumers; classify 0.6.0 duplicates (§9) |
| Off-terminal: no stdin read; default, or `InputNotAvailable` when required | F1RB v12 ch-03 ("requiredness does not authorize an interruption"); ch-10 | MCH-333 merged contract | master `_ask` non-terminal branch returns default even when required | IMPLEMENTATION-GAP | The wiring carried in §9 routes it through `prompt_answers.no_owner` |
| Machine-format stderr prompting, stdout document-only | F1RB v12 ch-10 delivery row for PR 159 ("Preserve machine-format stdout and authorized stderr prompt routing") | MCH-288 spec AC-10 | #159 has stderr route; master cold/warm omit it and upstream probes stdin+stdout | IMPLEMENTATION-GAP | Wire all named doors and upstream ownership (§9) |
| Automatic missing-input collection authorization | F1RB v12 ch-03 five-condition gate; "Agreed Specify refinements" (run-scoped `input_collector`; headless wire cannot supply it) | MCH-343 ownership; B′ CG | not touched by this shape | OUT-OF-SCOPE | MCH-309 owns how an authorized collector answers, never who may collect |
| Cancel/EOF/timeout responses and `SingleFlight` busy rule | F1RB v12 ch-10 ("an EOF/cancel is not an approval") | MCH-288 spec AC-8/AC-11 | `prompt_answers.cancelled`/`timed_out`, `SingleFlight` on `523ecace` | ALIGNED | Cite and preserve |
| Command grammar, Click adaptation, wire/HTTP/config surfaces | F1RB v12 ch-10 delivery table | B′ CG-05/CG-07 | not touched | OUT-OF-SCOPE | reasoned exclusion: no grammar or delivery-adapter change here |

Revision 4's design gaps are the measured integration and shared edge cases in §9–§12. No F1RB intent change is proposed. Reference-book impact is recorded in §13.

## 4. Use cases

**UC-1 — Operator chooses a region on a terminal.** A live job declares `PromptChoice(value="us", label="US")` and asks to select. The operator sees `2. US (us)` and enters `2`. The job receives `"us"`, not `"2"`. An invalid number or disabled choice re-prompts in the carried plain presentation under the same deadline. A bad line alone neither chooses the default nor cancels.

**UC-2 — Operator declines, cancels, or runs out of time.** A neutral `confirm` answered `n` yields `False` (already true at the convenience door). A destructive confirmation answered `y` yields `False`; `yes`, `YES`, and `y e s` yield `True` under approved B4 normalization. Empty neutral confirmation with a declared default returns that boolean with `source="default"`, distinct from a typed answer. Ctrl-D/Ctrl-C produces `value=None, source="cancelled"`, even with a default. An elapsed `request.timeout` yields the valid declared default with `source="timeout"`. The live zone resumes after the prompt finishes.

**UC-3 — CI redirects a stream (the non-human actor).** `printf 'yes\n' | func release` has no human prompt. For a required request, the job receives the established `InputNotAvailable` refusal and stdin remains unread. For a defaulted request, the default is returned. The same applies to `func release | cat`. This is the off-terminal boundary owned by MCH-333; MCH-309 tests that the new intent behavior does not weaken it.

**UC-4 — Machine format at a terminal.** `func release --emit-format json` run at a real terminal still asks; the prompt is drawn on stderr and stdout carries only the JSON document. With stdin or stderr not a TTY under those formats, rung 3 (MCH-333) applies as usual.

## 5. The shape, surface by surface

The existing authoring API and request/response types stay in place. The proposed collector-level behavior on a terminal is:

| Intent | Operator input | `PromptResponse` value and source |
| --- | --- | --- |
| `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED` | typed `y` / `yes`, typed `n`, empty with or without default | `True, user` / `False, user`; empty with declared default → `bool(default), default`; empty without default → `True, user` |
| `CONFIRM_DESTRUCTIVE` | typed `yes` with any case or internal/outer spaces; other text including `y`, or empty | normalized `yes` → `True, user`; otherwise `False, user`; the original shared test's `y e s` remains binding |
| `SELECT` | displayed number for an enabled choice; invalid or disabled number; empty | enabled declared `value, user`; invalid/disabled re-prompt under one deadline; empty with valid declared default → `default, default`; empty without one continues to seek a choice until cancel/timeout |
| `MULTI_SELECT` | comma-separated displayed numbers, or empty | list of enabled declared values; empty gives `[]`, never one raw string; unusable entries cannot create undeclared values |
| `TEXT_INPUT` | free text or empty | entered text with `source="user"`; empty uses a declared default with `source="default"` |
| `SECRET_INPUT` | secret text | text without terminal echo; default behavior follows text input |
| `ACKNOWLEDGE` | Enter | `True`, `source="user"` |
| Any intent | EOF or interrupt | `None`, `source="cancelled"`, not the default |
| Any intent | elapsed `request.timeout` where the read can be bounded | valid declared default, `source="timeout"`; on platforms without bounded terminal reads show the approved limitation in the prompt and docs, then read unboundedly |

`Prompt.ask` must receive those typed responses directly; convenience methods may preserve their existing outward return types. Context messages, choice labels/descriptions and disabled markers are presented where supplied. The spec will settle exact visual wording; it must not weaken the value/source rules above.

Off a terminal the collector must not read stdin. A valid declared default resolves with `source="default"`; a required request with no default raises `InputNotAvailable` through shared `no_owner`. This includes redirected normal-format stdout. Under machine formats, redirected document stdout is allowed when stdin/stderr own the terminal. An unknown or disabled `SELECT` default must never escape as a value through empty, timeout, busy or no-owner resolution: shared `prompt_answers` validates it once for all callers and fails closed before it reaches the job. The exact existing-compatible failure type and timing are an explicit Specify question (§12), not a surface-specific rule. Configuration, wire/HTTP formats, run records and generated files are not touched.

### Shared prompt architecture (reporter decision 1, binding)

The stdout collector must not acquire a second implementation of prompt intent handling, terminal input normalization, or typed answer conversion. Concretely:

- The value/source table lives only in `_primitives/prompt_answers.py`. The collector's raw result passes through `prompt_answers` before any response escapes.
- The plain terminal presentation lives only in `_primitives/plain_prompt.py` (`PlainPrompter`). `StdoutSurface` contributes only what is genuinely its own: the live-zone pause/resume around the ask, its console ownership, and the stderr binding under machine output formats. Everything it asks, it asks through the shared presentation or resolves through the shared answers table.
- Import boundaries are preserved: `_primitives` imports only `_types` and stdlib (no Rich, no `_engine`, no `ui`); `_engine` and `ui` may import `_primitives`. No reverse edge and no new `_primitives`-external copy of an intent handler.
- The `SingleFlight` busy rule (one prompt in flight per collector; a second is refused via `prompt_answers.no_owner` with `TERMINAL_BUSY`) is preserved, not re-implemented. The first owns the slot from before live-zone pause through presentation, answer/cancel/timeout/exception cleanup, echo restoration, live-zone resume and release. A second prompt never pauses, redraws, consumes input from, or releases the first.
- Live updates and competing scrollback writes during that window are serialized or buffered by this surface's presentation ownership; after resume every update/event renders once, in order, without loss. `finally` restores output and terminal state even if the presentation raises. `SingleFlight` alone is not a write lock; the architecture pass must name the narrow write coordination before file-level tasks.

### Automatic collection is not authorized here (reporter decision 2, binding)

This shape changes how an explicitly invoked in-job prompt is presented and answered. It does not authorize automatic collection. Explicit prompts and MCH-343's automatic missing-input collection share `PromptCollector` but have distinct authorization and validation policies: MCH-343 requires run-scoped permission, eligible shape, authorized submission, and its own submission-level validation (one invalid answer ends that submission). The plain presentation's retry of an invalid *choice selection in an explicit prompt* does not override MCH-343's submission contract. No automatic collection or new `RunRequest` contract is introduced here. Terminal ownership alone grants neither collection authority nor a validation exemption. MCH-343 remains independently executable.

## 6. Diagrams

```text
BEFORE: job -> Prompt.ask -> active collector -> StdoutSurface._ask
                                          -> one console.input -> raw string

AFTER:  job -> Prompt.ask -> active collector -> StdoutSurface.collect
                                          -> pause live zone
                                          -> shared presentation (PlainPrompter)
                                          -> shared answers (prompt_answers)
                                          -> typed PromptResponse
        off terminal -> no terminal collector -> default or refusal (MCH-333)
        --emit-format -> prompt on stderr, stdout document only (PR #159)
```

Structure and dependency direction (the carried seam):

```text
_types/interactivity  (PromptRequest/Response/Intent, InputNotAvailable)
        ^                ^
        |                |
_primitives/prompt_answers.py     _primitives/plain_prompt.py
        ^                ^                (imports prompt_answers, _types only)
        |                |
_engine/capabilities/{stdin_collector,prompt}.py     ui/stdout_surface.py (this issue)
        (each resolves raw results only through prompt_answers)
```

```text
live zone active -> pause -> present intent prompt -> collect/EOF
                                                -> typed response/cancelled
                 <- resume in finally <- prompt ends
```

## 7. Binding, provisional and illustrative

**Binding:** existing API/type names `PromptRequest`, `PromptResponse`, `PromptIntent`, `PromptChoice`, `Prompt.ask`, `rc.prompts.confirm`, `StdoutSurface`, `StdinCollector`, `PlainPrompter`, `InputNotAvailable`, and the `source` values `user`, `default`, `cancelled`, `timeout`; declared choice values; boolean/list/text result shapes; B4's normalized destructive `yes`; normal stdin/stdout and machine stdin/stderr ownership; no read off terminal; clean machine stdout; full-window live-zone ownership; `SingleFlight` busy rule; secret no-echo and fail-closed unsupported terminal; shared primitive semantics and import boundaries; MCH-343 authorization/validation independence; §9's measured integration and transitional classification. These preserve existing public vocabulary and accepted outcomes.

**Provisional:** terminal prompt punctuation, default hints, choice display formatting, invalid-choice wording, and exact CLI exit text/status where this shape does not quote an existing measured transcript. The spec must pin them against current behavior before implementation.

**Illustrative:** `release`, Region, Europe, US, `eu`, `us`, and the transcript's sample job output. They are examples, not new public commands or options.

## 8. Boundaries and non-goals

MCH-309 owns the active `StdoutSurface` intent correction and the smallest shared-consumer/routing slice needed for it to be coherent on master. MCH-333 owns off-terminal refusal; MCH-288 owns later CLI/inline/full-screen host routing and panel prompts. MCH-343 owns automatic collection authorization, submission validation and B′ grammar; this issue adds no automatic missing-input collection, command grammar, Click-specific semantic workaround, or `RunRequest` contract. MCH-343's design lane remains independently executable. MCH-346 retains its native dependency/wakeup; Hermes coordinates the final integration boundary without a new stacked dependency. Live-zone pause/resume and off-terminal valid-default behavior stay. No Execute, merge, tag, publication, approval, status or assignee action is authorized by this Shape.

| Surface | Owner | Boundary rule |
| --- | --- | --- |
| Active stdout and stdin fallback intent semantics | MCH-309 | one shared value table and plain presentation in `_primitives` |
| Off-terminal refusal | MCH-333 | preserved, not re-decided here |
| Legacy inline plugin and full-screen modal | MCH-288 / PR #159 | transitional 0.6.0 host work; must not be claimed as deduplicated by the 0.5.0 slice |
| Collection authorization and grammar | MCH-343 | run-scoped endpoint design untouched here |

## 9. Integration sequence and measured dependency closure

**Option A remains selected.** Prepare PR #159 integration early if helpful, but build MCH-309 from a verified target base containing the prerequisite files; do not stack this issue on the whole PR #159 or claim its later host/session architecture. The original four files from `523ecace` — `_primitives/{prompt_answers,plain_prompt}.py` and `tests/primitives/{test_prompt_answers,test_plain_prompt}.py` — are carried **verbatim**. Collector witnesses live in separate test files. The corrections below are separately identifiable changes to the shared primitives, not silent edits to those copied test files. After the MCH-309 slice is integrated, PR #159's owner deduplicates against that verified base, drops the now-common files/edits, and reruns its own gates; no stale green verdict transfers. Options B (stack on all of #159) and C (new parallel handlers) remain rejected for revision 3's reasons.

**Measured source closure against `master=dfc5823dcb2067ae5b4d77519bf6147ff95981df` and #159 `523ecaced25b4d445424d75f0c7c0ec337ce05ee`:** 4 prerequisite files plus 7 existing production files = **11 named files**, before separate MCH-309 witness tests. The seven are `_engine/capabilities/{stdin_collector,prompt}.py`, `_engine/surface_routing.py`, `ui/stdout_surface.py`, `app/adapters/{lazy_command,click_params}.py`, and `_cli/inline_tui.py`. `git diff --name-only dfc5823d 523ecace` confirms all eleven differ or are introduced. `rg` finds three `stdout_live_session` call sites (cold, warm, handoff), and `active_collector`/`get_stdin_collector` in the upstream route. `_types/interactivity.py` is byte-identical. This is the upper-bound file hit set for the design, not an instruction to copy whole #159 files; Specify/Plan may reduce it after proving a call site irrelevant. Tests, docs and native artifacts are additional gate outputs, not a reason to import #159's 106-file host change.

| Slice | Required integration on this branch | Why it is in the closure |
| --- | --- | --- |
| Shared semantics/presentation | Four original files above; shared corrections for choice-default validity and unsupported secret echo remain isolated | One value/source authority; no echoed secret on unsupported terminals |
| Existing engine consumers | `StdinCollector.collect` delegates to `PlainPrompter` and removes its per-intent handlers/cache; `Prompt.ask` no-owner path delegates to `prompt_answers.no_owner` | Master otherwise keeps independent meanings and diagnostic/provenance rules |
| Upstream ownership | `active_collector` admits a collector only when it is eligible for the run (authority, intent, actual stream compatibility, availability, terminal/input safety; amended for D2, see below), and still prefers eligible attached/registered collectors over stdin fallback; headless collectors remain eligible without a TTY | Master currently probes stdin+stdout globally, wrongly excluding authorized machine stderr ownership |
| Surface and doors | `stdout_live_session` binds Rich live-zone and plain prompt to stderr for JSON/NDJSON; cold `lazy_command`, warm `click_params`, and STDOUT handoff `inline_tui` pass the resolved format before the run starts | Every active surface, prompt and event writer stays off machine stdout; both direct dispatch paths and handoff agree |

**B5 trace.** The delivery adapter resolves the existing `output_format` (no new Click grammar) before host selection. Normal format selects stdin+stdout; JSON/NDJSON selects stdin+stderr, even with redirected stdout. That same decision flows through cold/warm/handoff into `stdout_live_session`, which binds Rich `Console(stderr=True)` and `PlainPrompter(stdout=sys.stderr)` for machine format; live-zone updates, scrollback and prompt presentation share that stream. `active_collector` applies the run's eligibility contract (D2 amendment below): in normal format a terminal-dependent collector needs stdin+stdout TTYs; under machine formats it needs stdin+stderr TTYs **and** verified machine-safe streams, so stdout stays clean even when it is a terminal. The run's surface and the fallback qualify by their actual streams; a collector that cannot show compatibility (the legacy inline plugin) is excluded before presentation. An explicitly headless collector may answer without either pair. If the selected pair is absent, `Prompt.ask` takes the shared no-owner default/refusal without consuming stdin. A surface may still render degraded final live output off terminal, but it does not gain prompt authority. Normal format keeps stdin/stdout ownership and output. PTY tests must capture stdout and stderr separately, including `--emit-format json > out.json`, both cold and warm, and compare the same answered value and source.

**Transitional duplicate, explicitly bounded.** Master also retains the old `plugins/adapters/functualize-inline/src/functualize_inline/plugin.py` widget/plain fallback and `ui/_prompt_modal.py` plus `ui/textual_app.py` modal result handling. They remain independent semantic implementations until MCH-288/PR #159's 0.6.0 host migration removes/replaces them. MCH-309's 0.5.0 invariant is restricted to the active direct STDOUT surface, stdin fallback, and shared no-owner boundary on the routes above; it must not claim global deduplication while these legacy consumers exist. MCH-288 owns removal, with a 0.6.0 gate: trace each remaining `PromptCollector` to `prompt_answers`, run B4/B5 cross-host witnesses and sabotage, and show no old inline/plugin/modal semantic handler remains. If the legacy plugin can pre-empt the named 0.5.0 route, Specify must either migrate that consumer inside this slice without importing host architecture or narrow the release claim to an independently proven route; it cannot call an unproven route single-authority. MCH-346 and Hermes receive this exact boundary through the native dependency/coordination lane, without blocking MCH-343 or creating a stacked dependency.

**D2 amendment (member decision recorded on the tracker, 2026-12-08; binding refinement of this revision, not a new shape revision).** This supersedes the earlier wording that registered terminal-dependent collectors use the run's pair. Eligibility derives from run-specific collection authority, supported intents, stream compatibility, availability and terminal/input safety. There is no permanent core-vs-plugin distinction, and machine-format stdout isolation is unconditional, including when stdout is a terminal. The legacy inline plugin keeps normal-format stdin+stdout eligibility and is excluded from machine-format collection. That is enforced by the shared routing mechanism only: no plugin-name checks, no Click policy, no app-global format state, no capability-negotiation framework, no plugin migration in this slice. The later retirement boundary is preserved.

### Second-review findings disposition

| Finding | Disposition in revision 4 | Evidence / gate |
| --- | --- | --- |
| Four-file carry misses master consumers | Corrected to the 11-file upper-bound closure; legacy modal/plugin named transitional | Master `stdin_collector.py:67-180`, `prompt.py:114-130`; §9 0.5.0/0.6.0 gates |
| Machine format loses ownership and stderr output | One format decision flows through cold/warm/handoff, upstream collector and Rich/plain output | Master `lazy_command.py:119`, `click_params.py:576`, `_cli/inline_tui.py:227`, `surface_routing.py:78-110`; separate-stream PTY gate |
| SELECT retry, value/source, destructive B4, timeout B5 | Shared behavior pinned in §4–§5 without reopening B4/B5 | `523ecace` `plain_prompt.py:_select`, `prompt_answers.py:answer/empty/timed_out`; intent witnesses |
| Unknown/disabled default, unsupported secret echo | Fail closed at shared boundary; exact compatible diagnostic remains Q-3/Q-5 | `523ecace` `prompt_answers.py:empty/timed_out/no_owner`, `plain_prompt.py:_LineReader`; no-read/no-echo witnesses |
| Prompt ownership and concurrent updates | First flight spans pause/read/restore/resume; second uses busy; writes/events preserved | Master `stdout_surface.py:204-217`; independent concurrency/failure witnesses |
| MCH-343 authorization and validation | Explicit prompts remain separate from automatic submission validation | F1RB v12 ch-03; MCH-343 approved CG decisions; §5 boundary |
| Integration order, tests, governance | Option A retained; dedup only on verified base; original tests verbatim; AC-7/9/12, B1–B6, Q1–Q3 and separate review/QA retained | §9 and §11; native gates |

## 10. Hypotheses and risks

The initial premise that `confirm("n")` is truthy is falsified by `prompt.py:170-176`. The spec must prove the live `StdoutSurface` actually wins direct CLI collector routing on both dispatch paths, including a registered legacy plugin. The original #159 `PlainPrompter._LineReader._echo_off` can return `None` and still read a secret, silently exposing it; the shared correction must refuse the read before any secret byte is consumed when echo cannot be disabled, then resolve through one documented failure/no-owner contract. Where echo was disabled, restoration is mandatory on answer, EOF, interrupt, timeout and exception. The original `prompt_answers.empty`, `timed_out` and `no_owner` can return an unknown/disabled `SELECT` default; shared validation must close every path, including a busy second prompt. Do not copy #159's checks as approval evidence for a changed head. Output coordination must serialize competing writes without dropping concurrent live updates. No `ui` to `_primitives` reverse import is allowed.

## 11. Next falsifiable experiment and acceptance outline

The spec will expand this outline into executable gates, with independent witnesses in four classes (reporter decision 4; CG-08 of the B′ grammar decision: expectations derived from F1RB, this shape and the contracts, never from the current implementation as the sole oracle). The following acceptance obligations survive into spec, plan and tasks verbatim in intent, and none may be waived, deferred to a later release, or satisfied by a comment:

- **AC-7** — typed STDOUT prompt answers.
- **AC-9** — independent sabotage verification: the typed answer replaced by the old raw string must redden the gate.
- **AC-12** — Textual floor/latest compatibility.
- **Authorship-aware independent cross-family review** — reviewed by a different agent family than the author.
- **Separate QA.**

Witness classes:

- **PTY witness (pexpect, independent).** Run a real direct `live: Live` job: a select with `value="us"` at number 2 entered as `2` asserts `"us", user`; invalid/disabled numbers re-prompt before a later valid answer under one deadline; `confirm("n")` declines; destructive `y` declines and `yes`/`YES`/`y e s` proceed; neutral empty with a declared default returns that boolean with `source=default`; secret input never echoes; multi-select is a list; acknowledge is `True`; valid default, EOF/interrupt, and bounded timeout assert value and source separately. Exercise low-level `Prompt.ask` so convenience coercion cannot hide a raw response. Run cold and warm (MCH-288 AC-4).
- **Headless and machine witness (independent).** Normal-format piped stdin or redirected stdout, and absent controlling TTY: no read, block or echo; valid default or `InputNotAvailable` per MCH-333. For JSON and NDJSON, stdin+stderr TTY with redirected document stdout must still ask; live-zone updates, scrollback and prompts stay on stderr while stdout parses as only machine documents. With stdin or stderr redirected, no terminal collector reads. Exercise attached/registered/fallback/headless routing and cold/warm parity.
- **Low-level collector witness (independent).** `StdoutSurface.collect`, `StdinCollector`, `Prompt.ask`, and shared `prompt_answers` assert value and source per intent without a terminal harness. Unknown/disabled SELECT defaults fail closed through empty/default, timeout and busy/no-owner paths. On a platform without a bounded terminal read, the approved visible limitation and documentation are tested; a fake unsupported echo-off terminal refuses secret input before read. Original prerequisite tests remain verbatim; new collector witnesses and shared corrections are separately identifiable.
- **Presentation ownership witness (independent).** While a first prompt holds `SingleFlight`, deliver a second prompt, concurrent live updates and competing scrollback writes. The second resolves by busy default/refusal without touching the first. Verify cancellation, timeout, raised presentation exception, echo restoration, resume, and all buffered events rendered exactly once and in order after the first completes. Test each failure separately, not as one happy-path pause/resume assertion.

Targeted red/restore mutations, each recorded as run, red, restored: (1) replacing the typed collector answer with raw text turns select/secret/multi-select/acknowledge red (AC-9); (2) removing cold or warm stderr routing turns a distinct stdout-cleanliness/ownership witness red; (3) reintroducing a stdin read while the selected terminal pair is absent turns a redirect witness red; (4) bypassing `StdinCollector` delegation or releasing `SingleFlight` before resume turns its independent witness red. Preserve applicable MCH-288 B1–B6 obligations, AC-7, AC-9, AC-12, Q1–Q3, authorship-aware cross-family review, separate QA and all native gates. No gate may be replaced by a comment or by #159's stale checks.

The smallest falsifier is the select PTY case: if `Prompt.ask` already returns the declared choice value on `origin/master`, this shape's central defect is disproved and the spec must return here for revision. A `confirm("n")`-only test cannot falsify it.

## 12. Open questions

The reviewer answered revision 3's Q-1/Q-2: prepare early if useful but deduplicate only against a verified target base; copy the original prerequisite tests verbatim, add collector witnesses separately, and identify any shared corrections separately. Remaining questions are narrow and must be answered in Specify/Plan before Execute:

- **Q-3 — Invalid SELECT default failure contract.** `523ecace` accepts unknown/disabled defaults through `empty`, `timed_out` and `no_owner`; approved B4 forbids returning a disabled choice. Recommend one shared fail-closed validation of the declared default before any of those results, with an `InputNotAvailable`-compatible refusal for an unanswerable required request; Specify must decide the exact error type/timing after checking existing callers. The observable rule — never emit the invalid value, never create a surface-specific validator — is fixed. MCH-343's separate submission validator proceeds regardless.
- **Q-4 — Legacy plugin reach on direct CLI.** Master `functualize_inline/plugin.py` registers a collector but `StdoutSurface` should win when pushed. Specify must prove that for cold/warm, and name the non-live path if the plugin wins there. Recommendation: keep MCH-309's release claim limited to proved STDOUT/fallback routes and let MCH-288 retire the plugin at the 0.6.0 host gate; migrate it here only if the route cannot otherwise meet the 0.5.0 claim. MCH-343 proceeds regardless.
- **Q-5 — Secret echo failure mapping.** The shared plain reader currently reads even when echo-off is unavailable. Recommend refuse before read using the shared no-owner/error contract, with no silent fallback to echoed input; Specify pins exact diagnostic and whether an explicitly valid default may resolve. The no-secret-leak rule is fixed.

Exact prompt punctuation, STATUS.md contract rows, and narrow write-lock mechanism belong to Specify/Plan. They cannot weaken the fixed response, routing, and event-loss rules.

## 13. Outcome

Revision 4 is the bounded second-review correction of revision 3, preserving all unaffected decisions. It remains proposed until the reporter sets the permalink, approves the state, and comments `Shape approved at <sha>.` against this exact revision. No spec, plan, task graph or implementation is authorized by this file alone.

**Reference-book impact: none.** The behavior this shape fixes is already recorded in F1RB v12 ch-10 (typed prompt intents; MCH-309's delivery row); this work closes an IMPLEMENTATION-GAP against that recorded intent and introduces no new capability, interaction or supersession. No book section is added, changed or re-classified; the preflight record in §3 is the retrieval evidence.
