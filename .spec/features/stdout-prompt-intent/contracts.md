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
- **Changed (pending D1):** `ask`/`choice` raise `ValueError` for a `SELECT` (and
  `MULTI_SELECT`) whose default is not an enabled declared choice.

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

### C4 — Invalid choice default (new, pending D1)

```text
ValueError: Job '<job>' asks '<question>' with default <default!r>, which is not an
enabled choice (enabled: <values>).
```

Raised before any presentation, read or live-zone pause, on every route (spec S4).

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
ambient value), decided before any surface opens. No new flag, setting or environment
variable is introduced.

### C7 — Collector eligibility (changed for core collectors; D2)

| Collector | Eligible when |
|---|---|
| headless (`needs_terminal = False`) | always (unchanged) |
| the run's `StdoutSurface`; the `StdinCollector` fallback | both streams of the run's terminal pair are TTYs (**changed**: the pair follows C6) |
| any other terminal-dependent collector, pushed or registered | stdin and stdout are TTYs (**unchanged**, D2 recommendation) |

Resolution order is unchanged: a pushed surface (top first), then a registered collector, then
the fallback (ADR-001, B1).

### C8 — Internal shared modules (not public API)

`functualize._primitives.prompt_answers` and `functualize._primitives.plain_prompt` are
internal. They import only `functualize._types` and the standard library, and keep no
module-level mutable state. `_engine` and `ui` may import them; nothing in `_primitives`
imports `_engine`, `ui` or Rich. Third-party plugins must not import them; the public surface
for collectors remains `PromptCollector` via `functualize.plugin`.

### C9 — Not changed by this feature

`RunRequest` and every wire/HTTP/MCP schema; command-line grammar (`--emit-format` stays a
global flag before the job name); configuration keys; run records; the `TextualApp` modal and
the legacy inline plugin's behavior (R6, R7); `functualize.plugin` exports.
