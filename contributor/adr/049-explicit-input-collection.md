# ADR-049: Explicit Input Collection, Single Effective Contract, and Grammar Authority

**Status**: accepted
**Date**: 2026-12-10
**Deciders**: Core team

## Context

Three structural gaps allowed entry surfaces, config layers, and jobs to disagree on
whether an input existed, how it was spelled, and who could ask for missing values:

1. **Ambient missing-config prompting (T45).** `JobExecutionEngine` carried an internal
   prompting fallback (`_resolve_with_prompt`) that queried whatever surface extension
   was registered globally on the app whenever a required scalar config or group
   field came up missing. Headless or wire adapters could accidentally inherit or
   conflict with process-wide prompt state, and unmarked missing fields on non-CLI
   surfaces behaved differently from CLI signature arguments.
2. **Duplicate spelling and placement rules.** `walk_group_path`, `_spellings`,
   `render_click_params`, and `flag_aliases` each derived flag names, underscore
   aliases, and boolean negation independently. Injected non-value parameters named
   `no_<flag>` suppressed `--no-<flag>` on cold parses while warm parses kept it, and
   `reduce()` smuggled bare-bool defaults into CLI kwargs ahead of config/env layers.
3. **Per-adapter differences on wire envelopes.** Wire adapters (`http`, `lambda`,
   `mcp`) execute non-interactively over explicit request envelopes and must never
   accept a caller-supplied prompt collector or unconsumed group option, nor invent a
   separate schema vocabulary outside `job_input_schema`.

## Decision

### 1. Explicit opt-in input collection (`PromptIfMissing` + `RunRequest.input_collector`)

Missing required direct parameters, config model fields, and `GroupOptions` fields
are never prompted implicitly from ambient surface registrations:

- Only parameters or Pydantic fields explicitly annotated with
  `functualize.job.PromptIfMissing` may request interactive collection during input
  preparation, and only when **every** missing required input on that submission is
  marked eligible and no structural finding exists.
- The caller surface explicitly supplies a `PromptCollector` on
  `RunRequest.input_collector` (`None` on headless and wire surfaces). Ambient app
  surface registrations no longer authorize prompting.
- All preparation runs once through `InputPreparationService` inside
  `JobExecutionEngine.run` → `run_prepared`, validating and binding inputs into a
  single-use, generation-bound `PreparedInputToken` before workflow walks, hooks,
  default factories, or job bodies run. Non-cancelled preparation refusals fire
  `HookEvent.AFTER_FAILURE` with `BindRefusal` and return `RunStatus.INVALID` with
  structured redacted `preparation_findings`; cancellations return
  `RunStatus.CANCELLED` (or abort workflow walks with `ScopeCancelledError`).

### 2. Wire and adapter non-interactive envelope contract (D13–D17 / D28)

Wire adapters (`functualize-http`, `functualize-lambda`, `functualize-mcp`) route
through `RunRequest` with `input_collector=None`:

- `request_from_envelope` accepts only declared control keys (`arguments`,
  `group_option_values`, `scope_id`, `force`) and never exposes `input_collector` or
  any new file-selector key on wire payloads.
- Missing required inputs — whether marked `PromptIfMissing` or unmarked — refuse
  immediately before execution (`RunStatus.INVALID` / HTTP `400` / Lambda `400` /
  MCP `isError: true`) with structured findings and zero prompts.
- Supplied `group_option_values` not consumed by the selected job's declared own,
  path, or off-path injected `GroupOptions` refuse with `unused_group_option`.

### 3. Single effective contract and canonical flag grammar (B13 / C9 / C10; supersedes ADR-009 §11)

- `_types/flag_grammar.py::accepted_spellings` is the sole authority for flag names,
  short flags, boolean negative spellings, and stdin grants. Canonical long flags use
  kebab-case (`--dry-run`); legacy underscore group flags (`--dry_run`) are retired
  with a diagnostic naming the canonical spelling.
- `_primitives/effective_inputs.py::build_effective_contract` is the sole ownership,
  collision, placement, and `job_input_schema` authority across `func builtin info
  schema`, CLI, TUI, MCP `JobToolTranslator`, AI tool scope, and
  `InputPreparationService`. Non-value parameters (injected services, `FromStep`,
  `Stdout`, etc.) neither contribute properties nor participate in `--no-<flag>`
  collision suppression.
- **Supersedes ADR-009 §11.** `CliAdapter`'s per-group mutable callback dict deposit and
  legacy `walk_group_path` parser are replaced by `scan()` + `reduce()`
  (`_primitives/command_scan.py`, `_primitives/occurrence_reduction.py`) driving
  `GrammarGroup` / `GrammarCommand`. `reduce()` emits no synthetic bare-bool
  transitional defaults, leaving omitted config/group/boolean resolution to config,
  environment, vault, and signature defaults during preparation.

## Consequences

- Every entry point (`cli`, `tui`, `app.execute`, `http`, `lambda`, `mcp`, workflow
  steps) shares one input preparation gate, one owner/collision contract, and one
  canonical flag grammar.
- Public `functualize.types` keeps `flag_aliases`, `negative_aliases`, and
  `match_group_flag` only as deprecated compatibility wrappers delegating to
  `accepted_spellings` until their scheduled removal window; no internal module
  imports them.
