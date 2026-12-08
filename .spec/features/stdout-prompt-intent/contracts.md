## Contracts — typed prompt answers on the stdout surface and the stdin fallback

External interfaces only. Each row is **unchanged**, **changed** (with the observable
difference), or **new**. Internal module layout is Plan's.

### C1 — Job-facing prompt API (unchanged signatures)

```python
rc.prompts.ask(request: PromptRequest) -> PromptResponse
rc.prompts.confirm(question, *, destructive=False, default=None, context_message=None, context_data=None) -> bool
rc.prompts.choice(question, choices, *, default=None, context_message=None) -> str
rc.prompts.text(question, *, default=None, secret=False, placeholder=None, validator=None, context_message=None) -> str
```

- Signatures, return types and convenience coercions are **unchanged** (`prompt.py:114-226`).
- **Changed:** on R1–R4 the `PromptResponse` that `ask` returns follows spec S1/S3: a select
  returns a declared value, not typed text; multi-select returns a list; acknowledge returns
  `True`; cancel returns `value=None`.
- **Changed (D1):** `ask`/`choice` raise `ValueError` for a `SELECT` whose default, or a
  `MULTI_SELECT` any of whose default items, is not an effective enabled choice (C4).

### C2 — Prompt types (unchanged)

`PromptRequest`, `PromptResponse`, `PromptIntent`, `PromptChoice`, `PromptSeverity`,
`InputNotAvailable`, `PromptCollector`, `Surface`, `needs_terminal` in
`functualize._types.interactivity`: no field, default or signature changes. `PromptResponse.source`
stays one of `"user" | "default" | "timeout" | "cancelled"`.

### C3 — Refusal diagnostic (changed wording, same type and exit)

```text
Job '<job>' cannot ask '<question>': <reason>. Pass default= to answer it without a
terminal, or run the job at an interactive terminal (see docs/guides/interactivity.md).
```

- Type `InputNotAvailable`; direct CLI exit status `2` (**unchanged**, P12).
- `<reason>` is one of: `no terminal owner`, `terminal busy with another prompt`, and **new**
  for S5: a reason stating the terminal cannot hide secret input. Plan fixes the exact text;
  it must name the cause and the remedy.
- The text never contains the request's default, so a secret default cannot leak.
- Replaces `Prompt.ask`'s "No InputProvider registered …" text. No test pins the old text
  (P13).

### C4 — Invalid choice default (new, D1)

```text
ValueError: Job '<job>' asks '<question>' with default <default!r>, which is not an
enabled choice (enabled: <values>).
```

Raised at the shared prompt-request validation boundary, before presentation, collection,
fallback resolution or cancellation handling, with the same outcome on every surface and
route (spec S4). It is not `InputNotAvailable`. `default=None` (absent) is valid, and a
`MULTI_SELECT` `default=[]` (explicitly empty) is valid and distinct from absent. Validation
uses runtime values at the call, never static analysis.

### C5 — `functualize.ui.stdout_live_session` (changed: keyword added)

```python
@contextlib.contextmanager
def stdout_live_session(app, descriptor=None, *, stderr: bool = False) -> Iterator[StdoutSurface]
```

- Exported from `functualize.ui` (unchanged). The keyword-only `stderr` defaults to today's
  behavior, so existing callers are unaffected.
- `stderr=True` draws the live zone, scrollback and prompts on stderr. The signature is
  identical to `523ecace`'s, so the later host-routing branch deduplicates without a
  signature conflict.

### C6 — Stream contract under `--emit-format`

| Run's format | Terminal pair | stdout | stderr |
|---|---|---|---|
| `json`, `ndjson` | stdin + stderr | machine document(s) only | live zone, scrollback event lines, prompts (stdout surface and fallback) |
| `auto`, `raw`, `none` | stdin + stdout | as today | as today |

The format is the run's resolved `RunRequest.output_format` (flag, else the embedding root's
ambient value through the existing app-identity guard), resolved once by the request builder
and fixed before any surface opens. It is per run: no process- or app-wide stream state.
Diagnostics stay on stderr whenever `--emit-format` is set (unchanged). No new flag, setting or environment
variable is introduced.

### C7 — Collector eligibility (changed; D2)

A collector answers a run only when all five hold for **that run**: collection authority,
support for the request's intent, compatible actual streams, availability, and terminal/input
safety. There is no core-vs-plugin rule.

| Run | Terminal-dependent collector is eligible when |
|---|---|
| normal format (`auto`, `raw`, `none`), terminal door | stdin and stdout are TTYs (**unchanged**) |
| `json` / `ndjson`, terminal door | stdin and stderr are TTYs **and** the router verifies the collector's declared prompt output stream is the process's stderr (same file descriptor); otherwise excluded before presentation (**changed**) |
| wire door (`http`, `mcp.*`, `lambda`, `event.job-submit`), or a nested run of one | never: no terminal pair, whatever the process TTY (**changed**) |

- Headless collectors (`needs_terminal = False`) keep their eligibility (unchanged).
- **How each condition is established (Plan):** authority comes from the run's `RunRequest`
  (resolved door authority plus `output_format`). Intent support comes from the
  `PromptCollector` protocol itself: every collector answers every `PromptIntent`, and no
  per-intent declaration is added. Availability is `isinstance(c, PromptCollector)` plus, for
  the fallback, the run's pair being TTYs. Stream compatibility uses one optional collector
  attribute, `prompt_output` (the text stream the collector writes its questions to), read by
  duck typing exactly as `needs_terminal` already is. A collector without it cannot show
  machine-safe output and is excluded under machine formats.
- In 0.5.0, the run's `StdoutSurface` (on stderr) and the fallback (bound to stdin+stderr)
  qualify under machine formats. The legacy inline plugin cannot show machine-safe streams and
  is excluded there; it keeps normal-format eligibility. A future plugin collector that shows
  machine-safe streams qualifies under the same rule.
- Enforced only by the shared router: no name checks, no per-collector exceptions, no Click
  policy, no app-global format state. No capability-negotiation API is added.
- Resolution order is unchanged: a pushed surface (top first), then a registered collector,
  then the fallback (ADR-001, B1). No eligible collector → the shared no-owner result (C3).

### C8 — Internal shared modules (not public API)

`functualize._primitives.prompt_answers` and `functualize._primitives.plain_prompt` are
internal. They import only `functualize._types` and the standard library, and keep no
module-level mutable state. `_engine` and `ui` may import them; nothing in `_primitives`
imports `_engine`, `ui` or Rich. Third-party plugins must not import them; the public surface
for collectors remains `PromptCollector` via `functualize.plugin`.

### C9 — Not changed by this feature

Every wire/HTTP/MCP schema and `request_from_envelope`; `RunRequest`'s caller-visible inputs
(its one new field, the engine-resolved prompt authority, is internal: see plan.md P-1);
command-line grammar (`--emit-format` stays a
global flag before the job name); configuration keys; run records; the `TextualApp` modal and
the legacy inline plugin's behavior (R6, R7); `functualize.plugin` exports.
