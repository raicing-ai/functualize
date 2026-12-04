| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | 2026-12-04 (proposal for review) |
| Carried by | MCH-309 |
| Depends on | MCH-333's off-terminal refusal rule; no code dependency assumed |
| Related | MCH-308 phase 0; delivery-plan chapter 08 §3.2 (SD/30376045 v11); MCH-288 owns later host routing |

## 1. The shape at a glance

A direct `func` job with a `live: Live` parameter asks through its stdout surface. On a real terminal, a numbered selection returns the declared choice **value**; a confirmation returns a boolean. With either standard stream redirected, the job does not interpret piped bytes as a human answer. A required prompt without a default is refused; a prompt with a default uses that default without consuming stdin. MCH-333 owns the off-terminal routing rule; this shape preserves it while fixing the terminal collector.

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

`StdoutSurface._ask` currently builds one free-text prompt and returns the raw input for every `PromptIntent` (`src/functualize/ui/stdout_surface.py:219-240`). Thus a terminal user typing `2` for a select can give the job `"2"` instead of the selected choice value `"us"`; an arbitrary string can pass through `Prompt.ask` without belonging to the declared choices. A destructive confirmation accepts `y` through the convenience method even though `StdinCollector` requires the full word `yes`. Secret input echoes, multi-select is one string, and acknowledge returns typed text rather than `True`.

The issue title's example is wrong: `rc.prompts.confirm("…")` already coerces the raw string `"n"` to `False` (`src/functualize/_engine/capabilities/prompt.py:170-176`). The reachable defect is the collector's untyped response, especially `SELECT` and the low-level `rc.prompts.ask(PromptRequest(...))` door. A test that checks only `confirm("n")` would pass without this fix.

## 3. Current reality

At `origin/master` `8fd530a38912e1f436601c9ab9605d4a46ebcdd3`, `stdout_live_session` pushes `StdoutSurface` for eligible direct jobs. `collect` stops the live region before `_ask` and resumes it afterwards (`stdout_surface.py:204-217`). `_ask` checks `Console.is_terminal`, not the complete stdin-and-stdout terminal condition: when stdout is a terminal and stdin is piped, it can read the pipe; when stdout is redirected, it returns `default` even if the request is required (`:222-240`). `StdinCollector.is_available()` requires both streams to be TTYs (`_engine/capabilities/stdin_collector.py:49-62`), and its per-intent handlers are the current semantic comparator (`:63-180`). MCH-333's shape documents the separate off-terminal routing correction; this proposal does not claim that change is already on master.

## 4. Use cases

**UC-1 — Operator chooses a region on a terminal.** A live job declares `PromptChoice(value="us", label="US")` and asks to select. The operator sees `2. US (us)` and enters `2`. The job receives `"us"`, not `"2"`. Entering an undeclared number or a disabled choice never returns that choice's value; the existing default is used if present, otherwise the response is cancelled.

**UC-2 — Operator declines or cancels.** A neutral `confirm` answered `n` yields `False` (already true at the convenience door). A destructive confirmation answered `y` yields `False`; `yes` yields `True`. Ctrl-D/Ctrl-C produces a `PromptResponse` with `source="cancelled"` and `value=None`, even if a default exists. The live zone resumes after the prompt finishes.

**UC-3 — CI redirects a stream.** `printf 'yes\n' | func release` has no human prompt. For a required request, the job receives the established `InputNotAvailable` refusal and stdin remains unread. For a defaulted request, the default is returned. The same applies to `func release | cat`. This is the off-terminal boundary owned by MCH-333; MCH-309 tests that the new intent behavior does not weaken it.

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

`Prompt.ask` must receive those typed responses directly; convenience methods may preserve their existing outward return types. Context messages, choice labels/descriptions and disabled markers are presented where supplied. The spec will settle exact visual wording; it must not weaken the value/source rules above.

Off a terminal the collector must not read stdin. The request's default resolves with `source="default"`; a required request with no default raises `InputNotAvailable` through the existing no-collector path. This includes a job with redirected stdout and interactive stdin. Prompt text belongs on a terminal, not in redirected stdout. Configuration, wire/HTTP formats, run records and generated files are not touched.

## 6. Diagrams

```text
BEFORE: job -> Prompt.ask -> active collector -> StdoutSurface._ask
                                          -> one console.input -> raw string

AFTER:  job -> Prompt.ask -> active collector -> StdoutSurface.collect
                                          -> intent-specific terminal response
                                          -> typed PromptResponse
        off terminal -> no terminal collector -> default or refusal (MCH-333)
```

```text
live zone active -> pause -> present intent prompt -> collect/EOF
                                                -> typed response/cancelled
                 <- resume in finally <- prompt ends
```

## 7. Binding, provisional and illustrative

**Binding:** existing API/type names `PromptRequest`, `PromptResponse`, `PromptIntent`, `PromptChoice`, `Prompt.ask`, `rc.prompts.confirm`, `StdoutSurface`, `StdinCollector`, `InputNotAvailable`, and the `source` values `user`, `default`, `cancelled`; declared choice values; boolean/list/text result shapes; `yes` for destructive confirmation; both-stream terminal guard; no stdin read off terminal; live-zone pause/resume. These preserve existing public vocabulary and semantic outcomes.

**Provisional:** terminal prompt punctuation, default hints, choice display formatting, invalid-choice wording, and exact CLI exit text/status where this shape does not quote an existing measured transcript. The spec must pin them against current behavior before implementation.

**Illustrative:** `release`, Region, Europe, US, `eu`, `us`, and the transcript's sample job output. They are examples, not new public commands or options.

## 8. Boundaries and non-goals

MCH-309 owns the active `StdoutSurface` terminal collector's intent semantics. MCH-333 owns refusal of terminal collectors off terminal, including the redirect case; this work must preserve that boundary and may not reintroduce a pipe read. MCH-288 owns later CLI/inline/full-screen host routing and panel prompts. This shape does not add a new public prompt API, a new collector to another host, or changes to configuration prompts outside the active stdout surface. The existing live-zone pause/resume and the off-terminal default stay unchanged.

## 9. Candidate models

**A — Selected: intent dispatch at the active collector boundary.** A select presents numbered enabled choices and maps `2` to `"us"` before returning `PromptResponse`. Each intent returns its semantic type. A shared implementation with `StdinCollector` is possible if it respects the layer rules; the later architecture pass decides that structure.

**B — raw strings with conversion only in convenience methods.** `choice()` could map `2` to `"us"`, but `Prompt.ask(PromptRequest(intent=SELECT))` would still return raw `"2"` and other doors would diverge. Rejected because the collector boundary stays defective.

**C — no change.** `confirm("n")` keeps working, but an undeclared select value and secret echo remain. Rejected because UC-1 and secret input still fail.

## 10. Hypotheses and risks

The initial premise that `confirm("n")` is truthy is falsified by `prompt.py:170-176`. The accepted direction assumes the `StdoutSurface` prompt really wins collector routing for a direct live job; the later spec must prove that call path on a PTY. Sharing prompt logic must respect `_engine` versus `ui` dependencies and retain one terminal writer. MCH-333's off-terminal fix may land before this work; if it does not, the spec must explicitly sequence its redirect invariant rather than treating current master as already safe.

## 11. Next falsifiable experiment and acceptance outline

The spec will expand this outline into executable gates: run a real direct `live: Live` job on a pexpect PTY, ask for a select with `value="us"` at number 2, enter `2`, and assert the job sees `"us"`. In the same job, assert `confirm("n")` declines, destructive `y` declines, secret input is not echoed, multi-select is a list, acknowledge is `True`, empty text/select input uses a declared default, empty multi-select is `[]`, and EOF/interrupt is cancelled. Exercise the low-level `Prompt.ask` door so convenience coercion cannot hide a raw collector response. Run headless/redirected-stream cases under the MCH-333 gate: no read or block, default or refusal as appropriate. Replacing the collector's typed response with the old raw string must turn the select/low-level gate red.

The smallest falsifier is the select PTY case: if `Prompt.ask` already returns the declared choice value on `origin/master`, this shape's central defect is disproved and the spec must return here for revision. A `confirm("n")`-only test cannot falsify it.

## 12. Open questions

None blocks review of the observable shape. Exact prompt text and internal sharing belong to Specify and Plan. The terminal choice value, cancellation source and off-terminal no-read rule remain fixed regardless.

## 13. Outcome

Proposed for the MCH-309 reporter's review at this commit. No implementation or spec is authorized by this file alone.
