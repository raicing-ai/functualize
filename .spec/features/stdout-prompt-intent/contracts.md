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

### C5 — `functualize.ui.stdout_live_session` (changed: run-bound; S-3)

```python
@contextlib.contextmanager
def stdout_live_session(app, descriptor=None, *, request: RunRequest) -> Iterator[StdoutSurface]
```

- Exported from `functualize.ui`. `request` is the run's request with its interaction grant
  already resolved (C10). The surface takes its stream from `request.output_format` (stderr
  under `json`/`ndjson`, F3) and is pushed bound to `request`'s lineage (C11). One source for
  both, so a door cannot open the surface on one stream and run on another.
- **Changed from the earlier draft:** `523ecace`'s `*, stderr: bool = False` is replaced by
  `request`. The constitution forbids compatibility shims, so there is no `stderr` alias. PR
  #159's rebase passes its request instead of a boolean (plan §9).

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

### C7 — Collector eligibility (changed; D2, R1)

A collector answers a run only when every applicable dimension holds:

| Dimension | Enforced by | Applies to |
|---|---|---|
| Run authority | the run's interaction grant (C10): terminal-dependent collectors need terminal eligibility; pushed collectors need the run's lineage (C11) | all; headless collectors skip only the *terminal-eligibility* part, not the lineage part |
| Intent support | **protocol guarantee:** `PromptCollector.collect(PromptRequest) -> PromptResponse` takes every `PromptIntent` (`_types/interactivity.py`), so no per-intent declaration exists or is added. The shared table makes the core collectors total; a third-party collector that cannot handle an intent violates the protocol, which is not routing's concern | all |
| Stream compatibility | normal format: none beyond the TTY pair. `json`/`ndjson`: terminal-dependent collectors must expose `prompt_output` whose file descriptor is the process's stderr; otherwise excluded before presentation. Headless collectors by definition draw on no terminal | terminal-dependent |
| Availability | `isinstance(c, PromptCollector)`; the fallback exists only when the run's pair is TTYs | all |
| Terminal and input safety | both streams of the run's pair are TTYs; the terminal-input owner (the app `SingleFlight`, plus the POSIX terminal-device `flock`) is taken around the collection, busy otherwise; if the device lock cannot be taken at all, collection is refused; secret echo suppression (S5) | terminal-dependent |

| Run | Terminal-dependent collector is eligible when |
|---|---|
| normal format, grant terminal-eligible | stdin and stdout are TTYs (**unchanged**) |
| `json` / `ndjson`, grant terminal-eligible | stdin and stderr are TTYs **and** `prompt_output` is stderr (**changed**) |
| grant not terminal-eligible (wire door, a nested or re-entrant run under one, unresolvable) | never (**changed**) |

- In 0.5.0, the run's `StdoutSurface` and the fallback qualify under machine formats. The
  legacy inline plugin has no `prompt_output`, so it is excluded there and keeps
  normal-format eligibility. A future plugin with machine-safe streams qualifies under the
  same rule.
- Enforced only by the shared router: no name checks, no per-collector exceptions, no Click
  policy, no app-global format state, no negotiation API.
- Order is unchanged: pushed (top first, same lineage only), then registered, then the
  fallback. No eligible collector → the shared no-owner result (C3).

### C10 — Interaction grant (new, internal; P-1 + S-3)

`RunRequest.interaction: InteractionGrant | None`, an internal delivery input:

- `InteractionGrant(terminal: bool, lineage: object)`, frozen; the lineage is an opaque,
  unserializable identity;
- excluded from equality (`compare=False`), `__hash__`, `repr`, the run record and every wire
  schema; `request_from_envelope` never sets it;
- copied to children by `nested_request`;
- resolved by `resolve_interaction(request, *, ambient=None)` in `_types/run_request.py` (ambient context from `interaction_scope`, root doors only, lowering only):
  intersection with the door policy, fail closed. It is re-applied at `engine.run`, so a door
  that resolved early and the engine agree.
- Public reach for `_cli` doors, which may not import internals:
  `functualize.app.utils.with_interaction(request)`.

### C11 — Run-bound surface stack (changed)

`EngineHost.push_surface(surface, *, lineage)` and `FunctualizeApp.push_surface(surface, *,
lineage)`. Pushes are bound to a lineage, and `pop_surface` is unchanged. `collector(request)`
and `live_zone(request)` select pushed surfaces of the request's lineage only. There are
exactly three production push sites: `stdout_live_session`, `TTY.run` and the TUI panel live
zone (`rg -n "push_surface\(" src`). The terminal-input owner (S6) is two layers. The first
is the app's `SingleFlight`, an instance attribute. The second is a non-blocking exclusive
`flock` on a fresh open of the terminal device for the prompt window (POSIX), owned by the OS
on the resource, not by module state. On Windows the supported boundary is one application per
process prompting at a time (documented).

### C12 — `MULTI_SELECT` select-none (new; M-1)

Every presentation of a `MULTI_SELECT` offers an explicit select-none action that returns
`([], "user")` and overrides any default. The plain presentation spells it `-`. That spelling
is the plain presentation's convention, not product grammar, and widgets, panels and modals
provide their own equivalent. Enter means: a declared valid default → `(default,
"default")`; none → `([], "user")` (spec S4).

### C8 — Internal shared modules (not public API)

`functualize._primitives.prompt_answers` and `functualize._primitives.plain_prompt` are
internal. They import only `functualize._types` and the standard library, and keep no
module-level mutable state. `_engine` and `ui` may import them; nothing in `_primitives`
imports `_engine`, `ui` or Rich. Third-party plugins must not import them; the public surface
for collectors remains `PromptCollector` via `functualize.plugin`.

### C9 — Not changed by this feature

Every wire/HTTP/MCP schema and `request_from_envelope`; `RunRequest`'s caller-visible inputs
(its one new field, the engine-resolved interaction grant, is internal: C10);
command-line grammar (`--emit-format` stays a
global flag before the job name); configuration keys; run records; the `TextualApp` modal and
the legacy inline plugin's behavior (R6, R7); `functualize.plugin` exports.
