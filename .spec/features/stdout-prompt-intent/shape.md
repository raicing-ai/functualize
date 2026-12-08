| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed (revision 2 — reporter-directed revisions, MCH-309 comment 01a253df) |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | 2026-12-08 (revision 2, expedited revision of 6d315ca3) |
| Carried by | MCH-309 |
| Depends on | MCH-333's off-terminal refusal rule (merged, master `9fd7f14d`); no code dependency assumed |
| Built on | PR #159 (`sdd/core-terminal-prompt-routing`): `_primitives/plain_prompt.py` and `_primitives/prompt_answers.py` are the only prompt-intent implementations; MCH-288 approved Plan `e7b74dcc` |
| Related | MCH-308 phase 0; delivery-plan chapter 08 §3.2 (SD/30376045 v11); MCH-288 owns later host routing; MCH-343 owns collection authorization and B′ grammar (CG-01–CG-08); F1RB v12 (blob `d8350a15aa4f3340a410942b2e419d0c9157691a`) ch-03 "Explicit input collection" and "Agreed Specify refinements", ch-10 "Session versus host", "Operator model", "MCH-343 and terminal delivery" |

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

`StdoutSurface._ask` currently builds one free-text prompt and returns the raw input for every `PromptIntent` (`src/functualize/ui/stdout_surface.py:219-240`; unchanged on the PR #159 head). Thus a terminal user typing `2` for a select can give the job `"2"` instead of the selected choice value `"us"`; an arbitrary string can pass through `Prompt.ask` without belonging to the declared choices. A destructive confirmation accepts `y` through the convenience method even though the shared answers table requires the full word `yes`. Secret input echoes, multi-select is one string, and acknowledge returns typed text rather than `True`.

The issue title's example is wrong: `rc.prompts.confirm("…")` already coerces the raw string `"n"` to `False` (`src/functualize/_engine/capabilities/prompt.py:170-176`). The reachable defect is the collector's untyped response, especially `SELECT` and the low-level `rc.prompts.ask(PromptRequest(...))` door. A test that checks only `confirm("n")` would pass without this fix.

## 3. Current reality and integration base

At `origin/master`, `stdout_live_session` pushes `StdoutSurface` for eligible direct jobs. `collect` stops the live region before `_ask` and resumes it afterwards (`stdout_surface.py:204-217`). `_ask` checks `Console.is_terminal`, not the complete stdin-and-stdout terminal condition: when stdout is a terminal and stdin is piped, it can read the pipe; when stdout is redirected, it returns `default` even if the request is required.

PR #159 (MCH-288, approved Plan `e7b74dcc`) already supplies the shared seam this revision builds on:

- `_primitives/prompt_answers.py` — the one table of meanings per intent: `answer`, `empty`, `cancelled`, `timed_out`, `no_owner` (default or `InputNotAvailable`), `enabled_values`, and the `SingleFlight` busy rule. Every presentation hands its raw result here; layouts may differ, meanings may not.
- `_primitives/plain_prompt.py` — `PlainPrompter`, the plain terminal presentation: numbered choice lists, the bounded POSIX read that honours `request.timeout`, `termios` echo-off for `SECRET_INPUT`, and Ctrl-C/EOF as `cancelled`, never a guessed default.
- The already-correct consumers: `StdinCollector` delegates `collect` to `PlainPrompter` (`_engine/capabilities/stdin_collector.py:81`); the engine convenience door resolves nobody-owns through `prompt_answers.no_owner` (`_engine/capabilities/prompt.py:129`); the inline presentation under machine output formats binds `PlainPrompter(stdout=sys.stderr)` so the document on stdout stays clean (`ui/_inline_prompt.py:97`).
- What is still raw: on the PR #159 head, `StdoutSurface._ask` keeps its own `console.input` and raw-string return — this shape's defect, and the two strict xfails AC-7 pins on MCH-309.

## 4. Use cases

**UC-1 — Operator chooses a region on a terminal.** A live job declares `PromptChoice(value="us", label="US")` and asks to select. The operator sees `2. US (us)` and enters `2`. The job receives `"us"`, not `"2"`. Entering an undeclared number or a disabled choice never returns that choice's value; the existing default is used if present, otherwise the response is cancelled.

**UC-2 — Operator declines, cancels, or runs out of time.** A neutral `confirm` answered `n` yields `False` (already true at the convenience door). A destructive confirmation answered `y` yields `False`; `yes` yields `True`. Ctrl-D/Ctrl-C produces a `PromptResponse` with `source="cancelled"` and `value=None`, even if a default exists. An elapsed `request.timeout` yields the declared default with `source="timeout"`. The live zone resumes after the prompt finishes.

**UC-3 — CI redirects a stream.** `printf 'yes\n' | func release` has no human prompt. For a required request, the job receives the established `InputNotAvailable` refusal and stdin remains unread. For a defaulted request, the default is returned. The same applies to `func release | cat`. This is the off-terminal boundary owned by MCH-333; MCH-309 tests that the new intent behavior does not weaken it.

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

Off a terminal the collector must not read stdin. The request's default resolves with `source="default"`; a required request with no default raises `InputNotAvailable` through the existing no-collector path. This includes a job with redirected stdout and interactive stdin. Prompt text belongs on a terminal, not in redirected stdout. Configuration, wire/HTTP formats, run records and generated files are not touched.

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

```text
live zone active -> pause -> present intent prompt -> collect/EOF
                                                -> typed response/cancelled
                 <- resume in finally <- prompt ends
```

## 7. Binding, provisional and illustrative

**Binding:** existing API/type names `PromptRequest`, `PromptResponse`, `PromptIntent`, `PromptChoice`, `Prompt.ask`, `rc.prompts.confirm`, `StdoutSurface`, `StdinCollector`, `PlainPrompter`, `InputNotAvailable`, and the `source` values `user`, `default`, `cancelled`, `timeout`; declared choice values; boolean/list/text result shapes; `yes` for destructive confirmation; both-stream terminal guard; no stdin read off terminal; machine-format stderr prompting with clean stdout; live-zone pause/resume; the `SingleFlight` busy rule; secret no-echo; the shared single-implementation seam of §5 including its import boundaries; no automatic collection beyond existing authorization. These preserve existing public vocabulary and semantic outcomes.

**Provisional:** terminal prompt punctuation, default hints, choice display formatting, invalid-choice wording, and exact CLI exit text/status where this shape does not quote an existing measured transcript. The spec must pin them against current behavior before implementation.

**Illustrative:** `release`, Region, Europe, US, `eu`, `us`, and the transcript's sample job output. They are examples, not new public commands or options.

## 8. Boundaries and non-goals

MCH-309 owns the active `StdoutSurface` terminal collector's intent semantics. MCH-333 owns refusal of terminal collectors off terminal, including the redirect case; this work must preserve that boundary and may not reintroduce a pipe read. MCH-288 owns later CLI/inline/full-screen host routing and panel prompts. MCH-343 owns the authorization to collect missing input and the B′ command grammar; nothing here touches command parsing, Click adaptation, or the RunRequest endpoint design. This shape does not add a new public prompt API, a new collector to another host, or changes to configuration prompts outside the active stdout surface. The existing live-zone pause/resume and the off-terminal default stay unchanged. No merge or publication is authorized by this shape.

## 9. Integration sequence (reporter decision 3)

Three sequences were assessed for the smallest coherent, noncircular path, given that PR #159 depends on MCH-309 for AC-7 while already carrying the primitives MCH-309 must reuse:

**A — Selected: stacked implementation against PR #159.** MCH-309's only source change is the active stdout collector; implement it as a commit on `sdd/core-terminal-prompt-routing`, reusing `_primitives/plain_prompt.py` and `_primitives/prompt_answers.py` directly. The two AC-7 strict xfails that name MCH-309 turn green on the PR head and are removed in the same commit. Noncircular: no separate prerequisite PR, no master rebase of a DIRTY 100-file PR, no duplicated implementation. The `.spec/features/stdout-prompt-intent/` artifacts ride the same branch and merge inside PR #159, per the repository's native spec cleanup protocol. Merge order: MCH-309's collector commit lands on the PR head before review and merge of PR #159 (F1RB v12 ch-10 requires the plan to name exactly this overlap and merge order).

**B — Rejected: minimal prerequisite extraction.** Extract the two `_primitives` modules into a standalone merged PR first, then implement MCH-309 on master. This adds a second PR, splits one review of the same code into two, keeps AC-7's xfails red until two merges, and churns the open PR's base. It is only more PRs and waiting for the same code.

**C — Rejected: implement on master without the shared primitives.** A parallel handler; violates the shared-architecture decision and F1RB's "no competing implementations" row.

## 10. Hypotheses and risks

The initial premise that `confirm("n")` is truthy is falsified by `prompt.py:170-176`. The accepted direction assumes the `StdoutSurface` prompt really wins collector routing for a direct live job; the spec must prove that call path on a PTY. The stacked sequence's risk is review scope: PR #159's review must run at the current head including the collector commit (its review notes already require review at the current head), so the extra commit is one bounded addition, not a re-review. Sharing the presentation must not couple `ui` to a new `_primitives`-external copy of intent logic, and the live-zone pause must keep owning the cursor around the shared presentation's writes.

## 11. Next falsifiable experiment and acceptance outline

The spec will expand this outline into executable gates, with independent witnesses in three classes (reporter decision 4; CG-08 of the B′ grammar decision: expectations derived from F1RB, this shape and the contracts, never from the current implementation as the sole oracle):

- **PTY witness (pexpect, independent).** Run a real direct `live: Live` job: a select with `value="us"` at number 2 entered as `2` asserts the job sees `"us"`; `confirm("n")` declines; destructive `y` declines and `yes` proceeds; secret input is not echoed; multi-select is a list; acknowledge is `True`; empty text/select input uses a declared default; empty multi-select is `[]`; EOF/interrupt is cancelled; an elapsed `request.timeout` yields `source="timeout"`. Exercise the low-level `Prompt.ask` door so convenience coercion cannot hide a raw collector response. Cold and warm dispatch both witness it (MCH-288 AC-4 parity).
- **Headless witness (independent).** Piped stdin, redirected stdout, and no controlling TTY: no read, no block, no echo; default or `InputNotAvailable` per MCH-333. Under `--emit-format json` at a terminal: prompts on stderr, stdout carries only the document.
- **Low-level collector witness (independent).** Unit-level assertions on `StdoutSurface.collect` (and the shared `prompt_answers` functions) per intent — value and source — without a terminal harness, proving the collector seam itself, not only its end-to-end reach.
- **Targeted red/restore mutations.** (1) Reverting the collector's typed dispatch to the raw-string return turns the select/secret/multi-select/acknowledge assertions red; restoring turns them green. (2) Removing the machine-format stderr routing turns the stdout-cleanliness assertion red. (3) Reintroducing a stdin read while stdout is redirected turns the redirect assertion red. Each mutation is recorded as run, red, restored.

The smallest falsifier is the select PTY case: if `Prompt.ask` already returns the declared choice value on the PR #159 head, this shape's central defect is disproved and the spec must return here for revision. A `confirm("n")`-only test cannot falsify it.

## 12. Open questions

None blocks review of the observable shape. Exact prompt text, the collector's internal call into the shared presentation, and the STATUS.md contract rows belong to Specify and Plan. The terminal choice value, cancellation source, off-terminal no-read rule, machine-format stderr routing, and the single-implementation seam remain fixed regardless.

## 13. Outcome

Revision 2, submitted for the MCH-309 reporter's approval from the expedited revision authorized on MCH-309 (comment 01a253df, 2026-12-08T04:17Z). It supersedes revision 1 (`6d315ca3`). No implementation or spec is authorized by this file alone.
