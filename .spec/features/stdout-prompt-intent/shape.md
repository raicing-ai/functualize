| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed (revision 3 — reporter routing decision, MCH-309 comment 01a25400, 2026-12-08) |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | 2026-12-08 (revision 3) |
| Carried by | MCH-309 |
| Depends on | MCH-333's off-terminal refusal rule (merged, master `9fd7f14d`); no code dependency assumed |
| Built on | PR #159 `523ecace` prompt semantics adopted verbatim: `_primitives/prompt_answers.py`, `_primitives/plain_prompt.py` and their two test files are carried into this issue's own branch off current `master`; MCH-288 approved Plan `e7b74dcc` |
| Related | MCH-308 phase 0; delivery-plan chapter 08 §3.2 (SD/30376045 v11); MCH-288 owns later host routing; MCH-343 owns collection authorization and B′ grammar (CG-01–CG-08); F1RB v12 (manifest blob `d8350a15aa4f3340a410942b2e419d0c9157691a`) ch-03 "Explicit input collection" and "Agreed Specify refinements", ch-10 "Session versus host", "Operator model", "MCH-343 and terminal delivery"; Alignment Hub (SD/9863169 v27), Shape Intent template (SD/3080295 v6), authority policy (SD/3080274 v3) |

**Review orientation.** Decided: typed intent answers at the active stdout collector, one shared semantics/presentation seam, machine-format stderr prompting, prerequisite-carried integration, off-terminal no-read refusal. Change from revision 2 (`73f438da`, proposed, never approved — superseded by this revision per the reporter's routing): the integration sequence (§9) and the acceptance obligations named verbatim (§11). Kept: the observable shape of revision 2 — the collector's per-intent table, the shared-architecture clause, the machine-format and authorization boundaries, live-zone pause/resume. Open: question IDs Q-1/Q-2 in §12.

## 1. The shape at a glance

A direct `func` job with a `live: Live` parameter asks through its stdout surface. On a real terminal, a numbered selection returns the declared choice **value**; a confirmation returns a boolean; a secret is not echoed. With either standard stream redirected, the job does not interpret piped bytes as a human answer. A required prompt without a default is refused; a prompt with a default uses that default without consuming stdin. MCH-333 owns the off-terminal routing rule; this shape preserves it while fixing the terminal collector.

Under `--emit-format json` / `ndjson` at a terminal, prompting still works and is drawn on **stderr**: stdout carries only the machine document, with no prompt text or box-drawing glyphs. Ownership under those formats is judged on stdin and stderr. This is PR #159's shipped behavior; the revision preserves it unchanged.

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
- Already-correct consumers on that head: `StdinCollector` delegates `collect` to `PlainPrompter` (`stdin_collector.py:81`); the engine convenience door resolves nobody-owns through `prompt_answers.no_owner` (`prompt.py:129`); the inline presentation under machine output formats binds `PlainPrompter(stdout=sys.stderr)` so the document on stdout stays clean (`ui/_inline_prompt.py:97`).
- What is still raw: on that head, `StdoutSurface._ask` keeps its own `console.input` and raw-string return — this shape's defect, and the two strict xfails AC-7 pins on MCH-309 (spec.md at `d198702b^`, AC-7). Measured: the master↔#159 diff on `stdout_surface.py` touches only `stdout_live_session`'s `stderr` parameter and the non-terminal branch; the interactive raw-string return is unchanged by #159. The two shared primitives and `src/functualize/_types/interactivity.py` are byte-identical where both sides have them (the type module: empty diff).

### Product Alignment (preflight record)

Preflight run per Alignment Hub SD/9863169 v27 before drafting. Book: **F1RB revision 12**, manifest blob `d8350a15aa4f3340a410942b2e419d0c9157691a` (funccloud `docs/reference/functualize-1.0/manifest.toml`, resolved at funccloud main `5eed2024`); actual sections read from `reference-v12.html`: ch-03 "Explicit input collection" (lines 2119+) and "Agreed Specify refinements — presence, typed collection and request authority" (lines 2918+), ch-05 "The semantic architecture and module boundaries" (2991+), ch-10 lines 4475–4568. Accepted Confluence read live this session: SD/9863169 v27, SD/3080295 v6, SD/3080274 v3 (all updated 2026-12-07); accepted repo authorities: MCH-288 approved shape `f0d7526f` and Plan `e7b74dcc`, MCH-333 merged contract, MCH-343 B′ decision (CG-01–CG-08, Multica comment 01a2534e 01:40Z). Evidence freshness: all source and measurements re-verified at `dfc5823d` / `523ecace` this session.

| Behavior / surface | Book section | Accepted authority | Current evidence | Classification | Invariant / delta |
| --- | --- | --- | --- | --- | --- |
| Typed intent answers at the stdout collector (select → declared value; confirm → bool; destructive typed `yes`; cancel/EOF never an approval; secret not echoed) | F1RB v12 ch-10 ("Prompt intents are typed…", MCH-309 row: "shared typed intent semantics, not raw text") | MCH-288 spec AC-7; reporter decisions 01a253df/01a25400 | master `_ask` raw string (`stdout_surface.py:219-240`) | IMPLEMENTATION-GAP | This issue's work closes the gap against the recorded intent; no policy change |
| One meaning per intent through the shared `prompt_answers` seam; no second implementation | F1RB v12 ch-10 delivery row for PR 159 ("Reuse its … shared prompt_answers seam… Do not create competing host policy or widget implementations") | MCH-288 Plan `e7b74dcc`; reporter decision 1 | seam exists only on `523ecace`; its `ui`/`_engine` consumers verified | ALIGNED | Cite and preserve; verbatim four-file carry (§9) |
| Off-terminal: no stdin read; default, or `InputNotAvailable` when required | F1RB v12 ch-03 ("requiredness does not authorize an interruption"); ch-10 | MCH-333 merged contract | master `_ask` non-terminal branch returns default even when required | IMPLEMENTATION-GAP | The wiring carried in §9 routes it through `prompt_answers.no_owner` |
| Machine-format stderr prompting, stdout document-only | F1RB v12 ch-10 delivery row for PR 159 ("Preserve machine-format stdout and authorized stderr prompt routing") | MCH-288 spec AC-10 | `PlainPrompter(stdout=sys.stderr)` route verified on `523ecace` | ALIGNED | Cite and preserve |
| Automatic missing-input collection authorization | F1RB v12 ch-03 five-condition gate; "Agreed Specify refinements" (run-scoped `input_collector`; headless wire cannot supply it) | MCH-343 ownership; B′ CG | not touched by this shape | OUT-OF-SCOPE | MCH-309 owns how an authorized collector answers, never who may collect |
| Cancel/EOF/timeout responses and `SingleFlight` busy rule | F1RB v12 ch-10 ("an EOF/cancel is not an approval") | MCH-288 spec AC-8/AC-11 | `prompt_answers.cancelled`/`timed_out`, `SingleFlight` on `523ecace` | ALIGNED | Cite and preserve |
| Command grammar, Click adaptation, wire/HTTP/config surfaces | F1RB v12 ch-10 delivery table | B′ CG-05/CG-07 | not touched | OUT-OF-SCOPE | reasoned exclusion: no grammar or delivery-adapter change here |

No DESIGN-CONFLICT, INTENT-GAP or UNVERIFIED row was found; nothing is escalated and nothing is held. Reference-book impact is recorded in §13.

## 4. Use cases

**UC-1 — Operator chooses a region on a terminal.** A live job declares `PromptChoice(value="us", label="US")` and asks to select. The operator sees `2. US (us)` and enters `2`. The job receives `"us"`, not `"2"`. Entering an undeclared number or a disabled choice never returns that choice's value; the existing default is used if present, otherwise the response is cancelled.

**UC-2 — Operator declines, cancels, or runs out of time.** A neutral `confirm` answered `n` yields `False` (already true at the convenience door). A destructive confirmation answered `y` yields `False`; `yes` yields `True`. Ctrl-D/Ctrl-C produces a `PromptResponse` with `source="cancelled"` and `value=None`, even if a default exists. An elapsed `request.timeout` yields the declared default with `source="timeout"`. The live zone resumes after the prompt finishes.

**UC-3 — CI redirects a stream (the non-human actor).** `printf 'yes\n' | func release` has no human prompt. For a required request, the job receives the established `InputNotAvailable` refusal and stdin remains unread. For a defaulted request, the default is returned. The same applies to `func release | cat`. This is the off-terminal boundary owned by MCH-333; MCH-309 tests that the new intent behavior does not weaken it.

**UC-4 — Machine format at a terminal.** `func release --emit-format json` run at a real terminal still asks; the prompt is drawn on stderr and stdout carries only the JSON document. With stdin or stderr not a TTY under those formats, rung 3 (MCH-333) applies as usual.

## 5. The shape, surface by surface

The existing authoring API and request/response types stay in place. The proposed collector-level behavior on a terminal is:

| Intent | Operator input | `PromptResponse` value and source |
| --- | --- | --- |
| `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED` | `y` / `yes`, `n`, or empty | `True` / `False` / declared default (or `True` when absent); typed boolean, `source="user"` for a terminal answer |
| `CONFIRM_DESTRUCTIVE` | `yes`; any other word including `y` or empty | `True`; otherwise `False`, `source="user"` |
| `SELECT` | displayed number for an enabled choice | that choice's declared `value`, `source="user"`; invalid or disabled input yields default with `source="default"`, or `value=None, source="cancelled"` if none |
| `MULTI_SELECT` | comma-separated displayed numbers, or empty | list of enabled declared values; empty gives `[]`, never one raw string; unusable entries cannot create undeclared values |
| `TEXT_INPUT` | free text or empty | entered text with `source="user"`; empty uses a declared default with `source="default"` |
| `SECRET_INPUT` | secret text | text without terminal echo; default behavior follows text input |
| `ACKNOWLEDGE` | Enter | `True`, `source="user"` |
| Any intent | EOF or interrupt | `None`, `source="cancelled"`, not the default |
| Any intent | elapsed `request.timeout` | declared default, `source="timeout"` (the shared bounded read) |

`Prompt.ask` must receive those typed responses directly; convenience methods may preserve their existing outward return types. Context messages, choice labels/descriptions and disabled markers are presented where supplied. The spec will settle exact visual wording; it must not weaken the value/source rules above.

Off a terminal the collector must not read stdin. The request's default resolves with `source="default"`; a required request with no default raises `InputNotAvailable` through the shared `no_owner` route. This includes a job with redirected stdout and interactive stdin. Prompt text belongs on a terminal, not in redirected stdout. Configuration, wire/HTTP formats, run records and generated files are not touched.

### Shared prompt architecture (reporter decision 1, binding)

The stdout collector must not acquire a second implementation of prompt intent handling, terminal input normalization, or typed answer conversion. Concretely:

- The value/source table lives only in `_primitives/prompt_answers.py`. The collector's raw result passes through `prompt_answers` before any response escapes.
- The plain terminal presentation lives only in `_primitives/plain_prompt.py` (`PlainPrompter`). `StdoutSurface` contributes only what is genuinely its own: the live-zone pause/resume around the ask, its console ownership, and the stderr binding under machine output formats. Everything it asks, it asks through the shared presentation or resolves through the shared answers table.
- Import boundaries are preserved: `_primitives` imports only `_types` and stdlib (no Rich, no `_engine`, no `ui`); `_engine` and `ui` may import `_primitives`. No reverse edge and no new `_primitives`-external copy of an intent handler.
- The `SingleFlight` busy rule (one prompt in flight per collector; a second is refused via `prompt_answers.no_owner` with `TERMINAL_BUSY`) is preserved, not re-implemented.

### Automatic collection is not authorized here (reporter decision 2, binding)

This shape changes how an authorized collector answers. It does not authorize collection. Automatic missing-input collection requires MCH-343's explicit run-scoped authorization (the eligible-shape + authorized-endpoint conditions of F1RB ch-03 "Explicit input collection": requiredness alone never authorizes an interruption). Terminal ownership of the collector — even a TTY on both streams — does not grant that authority. The default/refusal behavior MCH-333 shipped stays as the ordinary noninteractive contract.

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

**Binding:** existing API/type names `PromptRequest`, `PromptResponse`, `PromptIntent`, `PromptChoice`, `Prompt.ask`, `rc.prompts.confirm`, `StdoutSurface`, `StdinCollector`, `PlainPrompter`, `InputNotAvailable`, and the `source` values `user`, `default`, `cancelled`, `timeout`; declared choice values; boolean/list/text result shapes; `yes` for destructive confirmation; both-stream terminal guard; no stdin read off terminal; machine-format stderr prompting with clean stdout; live-zone pause/resume; the `SingleFlight` busy rule; secret no-echo; the shared single-implementation seam of §5 including its import boundaries; no automatic collection beyond existing authorization; the integration decision of §9 (the four files carried verbatim from `523ecace` on this issue's own branch off current `master`, one commit, and PR #159 rebase-and-drop as the follow-up owner's step). These preserve existing public vocabulary and semantic outcomes.

**Provisional:** terminal prompt punctuation, default hints, choice display formatting, invalid-choice wording, and exact CLI exit text/status where this shape does not quote an existing measured transcript. The spec must pin them against current behavior before implementation.

**Illustrative:** `release`, Region, Europe, US, `eu`, `us`, and the transcript's sample job output. They are examples, not new public commands or options.

## 8. Boundaries and non-goals

MCH-309 owns the active `StdoutSurface` terminal collector's intent semantics. MCH-333 owns refusal of terminal collectors off terminal, including the redirect case; this work must preserve that boundary and may not reintroduce a pipe read. MCH-288 owns later CLI/inline/full-screen host routing and panel prompts. MCH-343 owns the authorization to collect missing input and the B′ command grammar; nothing here touches command parsing, Click adaptation, or the RunRequest endpoint design, and MCH-343's design lane keeps running untouched with no dependency on this issue; MCH-346's existing dependency wakeup is left exactly as it is. This shape does not add a new public prompt API, a new collector to another host, or changes to configuration prompts outside the active stdout surface. The existing live-zone pause/resume and the off-terminal default stay unchanged. No merge, tag, publication, force-push, status change, assignee change or `Shape state` write is authorized by this shape; no merge or publication authorization is granted anywhere in it.

| Surface | Owner | Boundary rule |
| --- | --- | --- |
| Active stdout collector intent semantics | MCH-309 | one implementation, in `_primitives` |
| Off-terminal refusal | MCH-333 | preserved, not re-decided here |
| Host routing and panel prompts | MCH-288 | later work; this shape only fixes the stdout collector |
| Collection authorization and grammar | MCH-343 | run-scoped endpoint design untouched here |

## 9. Integration sequence (reporter decision 3, as measured and routed)

Three sequences were assessed for the smallest coherent, noncircular path, given that PR #159 owns the semantics but not this issue's wiring (measured at `origin/master` `dfc5823d`, 2026-12-08: #159 is 106 files, `CONFLICTING`/`DIRTY`; `git merge-tree --write-tree --name-only origin/master 523ecace` exits 1 on `.spec/STATUS.md` and `tests/execution/test_surface_routing.py`; `stdout_surface.py` differs from master only in the non-terminal branch; `interactivity.py` is byte-identical; the primitives and their two test files exist only on #159, and those tests import only stdlib, pytest, hypothesis, the two primitives and `_types.interactivity`; #159's checks are 20/20 pass at `523ecace`):

**A — Selected: carry the minimal prerequisite inside this issue's own branch.** Branch off current `master` (not off PR #159's branch); take `_primitives/prompt_answers.py`, `_primitives/plain_prompt.py` and their two test files verbatim from `523ecace`; wire `StdoutSurface._ask` (and the machine-format stderr path) onto them in the same head. The wiring is the carried modules' production caller, so nothing lands dead. PR #159 then rebases onto that landing and simply drops the four files from its diff. No third PR, one owner for the semantics, and MCH-309 stops waiting on #159's rebase and full re-gate. The cost is honest and already owed: #159's head moves, so its 20 green checks and any verdict bound to `523ecace` go stale and it needs fresh CI on the new head — which it needs anyway, since it conflicts with current master today.

**B — Rejected: stacked implementation against PR #159.** Rebase this issue's work on top of `523ecace`. Either this issue's implementation is duplicated inside a 106-file PR, or #159 lands while AC-7 is still open; and #159 must be re-gated against master regardless of order, because of the measured conflicts. Strictly worse on both counts.

**C — Rejected: implement on master without the shared primitives.** A parallel handler; violates the shared-architecture decision and F1RB's "no competing implementations" row.

## 10. Hypotheses and risks

The initial premise that `confirm("n")` is truthy is falsified by `prompt.py:170-176`. The accepted direction assumes the `StdoutSurface` prompt really wins collector routing for a direct live job; the spec must prove that call path on a PTY. Sequence A's risk is coordination: the follow-up owner of PR #159 must rebase and drop the four files; until that rebase lands, the two heads both carry the modules, and the verbatim carry is what makes the drop a no-op deletion rather than a divergence. The verdicts and check evidence bound to `523ecace` are stale for any later head and are not carried as approval evidence. Sharing the presentation must not couple `ui` to a new `_primitives`-external copy of intent logic, and the live-zone pause must keep owning the cursor around the shared presentation's writes.

## 11. Next falsifiable experiment and acceptance outline

The spec will expand this outline into executable gates, with independent witnesses in three classes (reporter decision 4; CG-08 of the B′ grammar decision: expectations derived from F1RB, this shape and the contracts, never from the current implementation as the sole oracle). The following acceptance obligations survive into spec, plan and tasks verbatim in intent, and none may be waived, deferred to a later release, or satisfied by a comment:

- **AC-7** — typed STDOUT prompt answers.
- **AC-9** — independent sabotage verification: the typed answer replaced by the old raw string must redden the gate.
- **AC-12** — Textual floor/latest compatibility.
- **Authorship-aware independent cross-family review** — reviewed by a different agent family than the author.
- **Separate QA.**

Witness classes:

- **PTY witness (pexpect, independent).** Run a real direct `live: Live` job: a select with `value="us"` at number 2 entered as `2` asserts the job sees `"us"`; `confirm("n")` declines; destructive `y` declines and `yes` proceeds; secret input is not echoed; multi-select is a list; acknowledge is `True`; empty text/select input uses a declared default; empty multi-select is `[]`; EOF/interrupt is cancelled; an elapsed `request.timeout` yields `source="timeout"`. Exercise the low-level `Prompt.ask` door so convenience coercion cannot hide a raw collector response. Cold and warm dispatch both witness it (MCH-288 AC-4 parity).
- **Headless witness (independent).** Piped stdin, redirected stdout, and no controlling TTY: no read, no block, no echo; default or `InputNotAvailable` per MCH-333. Under `--emit-format json` at a terminal: prompts on stderr, stdout carries only the document.
- **Low-level collector witness (independent).** Unit-level assertions on `StdoutSurface.collect` (and the shared `prompt_answers` functions) per intent — value and source — without a terminal harness, proving the collector seam itself, not only its end-to-end reach.

Targeted red/restore mutations, each recorded as run, red, restored: (1) replacing the collector's typed answer with the old raw string return turns the select/secret/multi-select/acknowledge assertions red, restoring turns them green (AC-9); (2) removing the machine-format stderr routing turns the stdout-cleanliness assertion red; (3) reintroducing a stdin read while stdout is redirected turns the redirect assertion red.

The smallest falsifier is the select PTY case: if `Prompt.ask` already returns the declared choice value on `origin/master`, this shape's central defect is disproved and the spec must return here for revision. A `confirm("n")`-only test cannot falsify it.

## 12. Open questions

None blocks review of the observable shape. Exact prompt text, the collector's internal call into the shared presentation, and the STATUS.md contract rows belong to Specify and Plan. The terminal choice value, cancellation source, off-terminal no-read rule, machine-format stderr routing, the single-implementation seam and the integration sequence remain fixed regardless.

- **Q-1 — When does PR #159 rebase and drop the four files?** Alternatives: (a) immediately after this issue's head lands on its branch, before #159's next review round; (b) at #159's merge-preparation step. Recommendation: (a) — it keeps one owner for the semantics and avoids two heads carrying the modules across a review cycle; consequence of choosing (b) is only a longer overlap window, not a divergence, because the carry is verbatim. Independent progress: this issue does not wait for the answer. Owner disposition: the PR #159 follow-up owner, decided in its Plan.
- **Q-2 — Do the carried two test files land unchanged or gain stdout-collector cases?** Alternatives: (a) verbatim as carried; (b) extended with collector-level cases. Recommendation: (a) at the implementation commit, with the collector's own cases in its separate witness files — keeps the verbatim-carry property checkable by diff; consequence of (b) is a review of one mixed file. Independent progress: the low-level collector witness proceeds either way. Owner disposition: Specify, bound by the §11 witness classes.

## 13. Outcome

Revision 3, authored per the reporter's routing decision (comment 01a25400) on one branch off current `master`, one commit, submitted for the reporter's approval; it supersedes revision 2 (`73f438da`, proposed, never approved) and revision 1 (`6d315ca3`). No implementation or spec is authorized by this file alone.

**Reference-book impact: none.** The behavior this shape fixes is already recorded in F1RB v12 ch-10 (typed prompt intents; MCH-309's delivery row); this work closes an IMPLEMENTATION-GAP against that recorded intent and introduces no new capability, interaction or supersession. No book section is added, changed or re-classified; the preflight record in §3 is the retrieval evidence.
