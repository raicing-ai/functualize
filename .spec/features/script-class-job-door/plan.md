## Plan — one registered file door and one input preparation lifecycle

**Phase:** native Plan revision 3 (command grammar, B′), proposed for member review. Built from approved shape revision 9 and confirmed Specify revision 3a at `62d15088c9c981b4ffc3317f0704b6b2e2855db0`. Supersedes Plan `4d6ca7b64805f4225256324e9588ed23e82c7dc2` for every task re-scoped below; tasks 0.1–1.3 and their evidence are unchanged. **Base:** `c75009a5e644d44666f257e6e0cffce2ad7124bd` on `sdd/single-file-job-identity`; this branch is the child head, not the merge target. No Execute approval is inferred. The private alignment worksheet pins the current product reference and accepted delivery evidence; this public file contains no private tracker URL or identifier.

## Alignment

Revision 3: shape revision 9 at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` (§14 command grammar clarification) and Specify revision 3a at the same SHA, both approved by the reporter; in scope in the shape's words: "one Functualize-owned grammar", "Click remains the delivery and compatibility shell", "No underscore alias is invented". Out of scope: framework removal, a replacement front end, a project manifest. Earlier approvals below remain the authority for everything this revision does not change.

Approved `shape.md` at `21e570c4f37d91585ac871334f38a5683bc6c47e` and reporter approval comment `01a24e54-7dbf-77c2-9ffe-99ec0581ec3f`; confirmed `spec.md` and `contracts.md` at `10613cf75acc935044e06595d63b543a563dbd46`, reporter confirmation comment `01a24ec2-3b1d-7d7e-9b8b-a7902d7d673b`. In scope, using the shape's terms: “file-scoped registered job paths,” “File/group listing, help, completion and ancestor GroupOptions,” “Class configuration and vault,” and “Approved input collection policy” including reached workflow Steps and cross-surface coverage. Out of scope in the shape's terms: “No file argument in HTTP/MCP/Lambda/TUI/programmatic APIs,” “no new wire protocol,” no “--job-path escape,” and no unrelated project routing changes. The Plan keeps those boundaries.

## Revision 3 — command grammar architecture (B′)

Approved inputs: shape revision 9 (§14) and Specify revision 3a (B13, A13–A14, C9–C10) at `62d15088c9c981b4ffc3317f0704b6b2e2855db0`; member decisions G-1 (no invented underscore aliases), G-2 (B′: Functualize-owned grammar and native scanner, Click as a thin shell) and G-3 (usage wording may change). This section governs every grammar-related task; the input-preparation architecture above is unchanged except where this section re-scopes a task. Waves 0–1, their repair commits, the historical baselines and the outstanding G1 independent review/QA are preserved; nothing here reopens them.

### G-BEFORE — measured at `62d15088` (source unchanged since `6c7c4563`)

```text
_cli/main.py ──► _cli/dispatch.py::walk_group_path ──► app/utils (re-export) ──► _types/flag_grammar.py
   │               (route + group flags; flat dict;          flag_aliases (+ --under_score)
   │                last occurrence wins)                    negative_aliases / match_group_flag
   └──► app/adapters/click_params.py::create_job_click_command ──► Click parser (job flags: defaults,
            render_click_params (sibling set = all contract names)     required checks, last wins)
app/adapters/cli.py::CliAdapter ──► nested click.Group + group-param callback (ADR-009 §11) ──► Click parser
app/adapters/lazy_command.py ──► build_click_params_from_descriptor (sibling set = config_fields)
_cli/tui/cli_arg_parser.py::parse_job_args ──► new click.Command per parse (strict / raw retry loop)
_cli/completions/data.py, _cli/tui/{bar,smart_bar_autocomplete}.py, _cli/main.py:903,
_cli/dispatch.py:731, app/adapters/cli.py:445 ──► build_click_params_from_fields (Click objects for metadata)
_primitives/effective_inputs.py::_spellings ── mirrors render_click_params (no production caller)
```

Smells in G-BEFORE, by catalogue name: **Duplicated Code / Divergent Change** (three spelling derivations: `flag_aliases`+`negative_aliases`, `render_click_params`, `_spellings`); **Shotgun Surgery** (a spelling rule change touches seven framework-rendering call sites); **Alternative Classes with Different Interfaces** (four argv readers for one command tree: walker, Click job parse, Click nested groups, TUI Click parse); **Inappropriate Intimacy** (`effective_inputs` must mirror framework rendering, policed by the R1 tripwire); **Temporary Field / Primitive Obsession** (`GroupWalk.options` flat dict loses owner, order and repetition).

### G-AFTER — modules, layers and directions

```text
FOUNDATION _types (no internal imports)
  _types/flag_grammar.py      accepted_spellings(): the ONE spelling rule (declared long/short,
                              granted negative from same-declaration VALUE inputs, stdin flag)
  _types/invocation.py  NEW   Occurrence, ParsedInvocation (frozen records only)
  _types/naming.py            GroupTrie / TrieNode (unchanged)
  _types/effective_inputs.py  EffectiveContract / EffectiveInput / InputFinding (unchanged)
        ▲
FOUNDATION _primitives (imports _types only)
  _primitives/effective_inputs.py    spellings via accepted_spellings (mirror deleted)
  _primitives/command_scan.py  NEW   scan(trie, contracts_for, argv, *, start, partial) -> ParsedInvocation
  _primitives/occurrence_reduction.py NEW  reduce(parsed, contract) -> (kwargs, group_option_values,
                                     literal_tail, findings); typed repeat compare via ParameterContract
        ▲                                   ▲
PUBLIC app (may use internals)              │
  app/utils.py              exports scan/reduce/grammar_help_rows for _cli (replaces the
                            flag_aliases/negative_aliases/match_group_flag exports it carries today)
  app/adapters/_request_builder.py  build_request(... from reduced occurrences) — the one request seam
  app/adapters/click_params.py      GrammarCommand / GrammarGroup: thin click.Command/Group shells
  app/adapters/{cli,lazy_command}.py mount shells; Click-authored builtins/plugins composed beside
        ▲
PUBLIC _cli (public API only)
  _cli/{main,dispatch}.py  pre-boot global flags (unchanged) → app.utils.scan → build_request
  _cli/tui/*, _cli/completions/*   scan(partial=True) + grammar metadata; no Click objects
```

Every arrow above points to a layer the seven import-linter contracts already allow: `_types` imports stdlib only; `_primitives` imports `_types` (and pydantic, as `parameter_contract.py` already does); `app` may use internals; `_cli` reaches the scanner only through the existing `app/utils.py` export surface. No contract changes. The scanner is pure: it reads metadata, never imports a job module, resolves configuration, evaluates a default factory or collects input.

### Requirement 1 — embedded Click boundary

- **Shell classes** (in `app/adapters/click_params.py`, replacing `create_job_click_command`'s parameter rendering and `make_duality_group`): `GrammarCommand(click.Command)` and `GrammarGroup(click.Group)` carry `params=[]` and `context_settings={"ignore_unknown_options": True, "allow_extra_args": True, "allow_interspersed_args": False, "help_option_names": []}`. Their `parse_args(ctx, args)` stores the untouched argv in `ctx.args` and returns it, so Click applies no default, required check, `multiple` accumulation, type conversion or option consumption. `invoke(ctx)` calls one shared run step: `scan(trie, ..., argv, start=<this node>)` → `reduce` → `build_request` → engine. `get_help`/`format_help` render `grammar_help_rows` through `click.HelpFormatter`; `shell_complete` answers from the scanner's partial mode.
- **Externally owned groups.** A caller's `click.Group` parses its own options and runs its own callback before Click resolves the mounted Functualize subtree name, exactly as today (Click's `Group.invoke` order). From that token onward the shell holds the remaining argv verbatim. Ownership is the trie's: a token naming a Functualize child is a route, never re-resolved by Click. The caller's group, callbacks and `app.cli_command`/`CliAdapter(..., cli_group=...)` signatures are unchanged.
- **Builtins and plugin commands.** At a node whose child is a Click-authored command (the reserved `builtin` subtree, plugin commands, `ClickCommandProvider`), `GrammarGroup.resolve_command` returns that Click command and Click parses it as today. Their grammar is theirs.
- **ADR-009 §11 group-param deposit** (group options as real Click params plus a callback writing into a shared dict) is retired: group options are occurrences from the scan. The ADR planned in task 7.1 records the supersession.
- **Witness (task 5.3):** an external `click.Group` with its own `--profile` option and callback mounts the app; `ext --profile p lab deploy --target prod app web --target prod v1` runs once with the external callback observed, `target` from one owner, both occurrences seen by reduction, and an independent expectation table; the same argv with `--target staging` refuses with `input_repeat_conflict` and the external callback still ran, matching current Click ordering.

### Requirement 2 — one occurrence representation

```python
# _types/invocation.py (frozen, slots; no behavior)
class OccurrenceKind(Enum): ROUTE, OPTION, POSITIONAL, LITERAL
@dataclass(frozen=True, slots=True)
class Occurrence:
    kind: OccurrenceKind
    index: int                     # argv position
    token: str                     # as typed
    node: tuple[str, ...]          # command path where it occurred
    key: str | None = None         # EffectiveInput.key (OPTION / POSITIONAL)
    owner: InputOwner | None = None
    value: str | None = None       # raw value; None for a presence flag
    negated: bool = False
@dataclass(frozen=True, slots=True)
class ParsedInvocation:
    path: tuple[str, ...]          # selected node
    payload: str | None            # selected job name, None at a group-only node
    occurrences: tuple[Occurrence, ...]
    findings: tuple[InputFinding, ...]   # C6/C9 codes, existing type
    help_requested: bool
    pending: PendingToken | None   # partial mode only: what the last token still needs
```

`InputOwner`, `InputFinding` and `EffectiveInput` are reused; no parallel owner or finding type. `RunRequest` is not duplicated: `reduce` turns occurrences into the existing `kwargs` and `group_option_values` maps at the one request seam, keeping **presence** (an omitted input is an absent key; `False`/`0`/`""` are present values) and refusing unequal typed repeats before the request exists. Order is kept for collections. Grammar findings and declaration findings travel in the one `InputFinding` list and are rendered by the existing C6 envelope (decision PD-1 below on live-source findings).

### Requirement 3 — existing syntax compatibility (measured BEFORE, `func` door, probe project)

| Form | Example | BEFORE outcome | AFTER |
| --- | --- | --- | --- |
| Short presence cluster | `-vq` | both true | preserve |
| Short with attached value | `-nfoo` | `name="foo"` | preserve |
| Short with `=` | `-n=foo` | `name="=foo"` (POSIX) | preserve |
| Long inline value | `--label=foo` | `foo` | preserve |
| Value-required consumes next token, even a negative number or flag-shaped token | `--count -5`, `--label --verbose` | `-5`; `"--verbose"` | preserve |
| Negative number as positional without `--` | `ship -5` | `No such option '-5'` | preserve (use `--`) |
| Options after positionals | `ship z --count 4` | accepted | preserve (job-own options after the job token) |
| `--` literal tail | `ship -v z -- -q` | items `["z","-q"]` | preserve |
| Collection repeat | `--tags a --tags b` | `["a","b"]` | preserve, order kept |
| Scalar repeat, equal typed | `--count 2 --count 02` | `2` | preserve (equal typed values collapse) |
| Scalar repeat, unequal | `--count 2 --count 3`; group `--target prod --target staging` | last wins (`3`; `staging`) | **change, approved R7-B**: `input_repeat_conflict` |
| Group flag after the job token | `deploy ship --target prod` | `No such option '--target'` | **change, approved R7-C/B7**: accepted |
| Underscore group flag | `deploy --dry_run ship` | accepted | **change, approved G-1**: refused, names `--dry-run` |
| Presence flag with inline value | `--dry-run=false` | refused with `--no-dry-run` hint | preserve |
| Stdin-only input, piped | `echo hello \| func calc` | `data="hello\n"` | preserve |
| Variadic `Arg` tuple **with a declared default** | `items: Annotated[tuple[str, ...], Arg()] = ()`, `func deploy ship` | `Missing argument 'ITEMS...'` (renderer forces `required` for every variadic, `click_params.py` `_make_argument` call) | **material — decision PD-3** |

Not changed without a decision: long-option abbreviation is not supported today and is not added; option clusters mixing a value-taking short in the middle (`-vnfoo`) follow POSIX (value consumes the rest), as Click does today — to be witnessed in 5.2 before relying on it.

### Requirement 4 — TUI partial parsing

`scan(..., partial=True)` is the same function with one switch: it never raises, stops at the first token it cannot place and reports `pending` (`expects_value_for=<key>`, `expects_child_or_option`, `in_literal_tail`, `unknown_prefix=<text>`). It performs no readiness, source resolution, default evaluation or collection — those live only in preparation. `parse_job_args(raw=True)` (today: strip trailing tokens until Click stops refusing) and its Click construction are replaced by mapping partial occurrences to the bar's provided-value view; completion candidates are the spellings/children the scanner reports as legal at `pending`. Strict TUI submission uses `partial=False` and the same `reduce`/`build_request` as the CLI. There is one parser; partial mode is a parameter, not a second implementation.

### Requirement 5 — boundaries and size limits

- Scanner core ≤ 250 lines in `_primitives/command_scan.py`, structured as a token loop delegating to small functions (`_read_option`, `_read_route`, `_read_positional`, `_finish`); no function over 40 lines; no class beyond the frozen records. `occurrence_reduction.py` ≤ 150 lines. A review gate rejects growth beyond these bounds (God Object / Long Method guard).
- `app/utils.py` exports three names (`scan`, `reduce`, `grammar_help_rows`) and removes three grammar exports; net zero corridor growth (see surviving smell).
- No general-purpose parsing framework: no grammar DSL, no pluggable token rules, no user-extensible option types beyond the existing `ParameterContract` shapes.

### Requirement 6 — retirement checkpoints

| Checkpoint | After | Retired (must be absent: `rg` count 0 in `src/`) | Transitional allowed until |
| --- | --- | --- | --- |
| K1 spelling | 2.0 | `_spellings`; underscore alias generation in `flag_aliases`; `effective_inputs` import of `click_params` rule | — |
| K2 func doors | 5.2 | job-own Click parsing on `func` doors (`invoke_command_capturing` for Functualize jobs); `GroupWalk.options` flat dict | `walk_group_path` kept as a `TRANSITIONAL(5.6)` projection **over `scan`** for TUI/embedded callers (no independent parsing) |
| K3 embedded | 5.3 | `make_duality_group`, `_explicit_multiple`, group-param deposit callback, `build_click_params_from_descriptor` | — |
| K4 TUI | 5.4 | `parse_job_args` Click construction, `_raw_param`, `_renderable`; `bar.py`/`smart_bar_autocomplete.py` Click rendering | — |
| K5 completion | 5.5 | `completions/data.py` Click rendering | — |
| K6 sweep | 5.6 | `walk_group_path` shim, `GroupWalk`, `render_click_params`, `build_click_params*`, `_make_argument`, `_shape_click_type` (if no remaining consumer), legacy grammar exports per decision PD-2; dead-code delta `NEW_DEAD: 0` | default-fill step in `reduce` marked `TRANSITIONAL(6.4)` |
| K7 cutover | 6.4 | `reduce` default-fill (shared preparation owns defaults/requiredness) | — |

Between K2 and K3 the embedded app still parses with Click; that is the one bounded overlap, inside one wave, marked `TRANSITIONAL(5.3)`, and both readers are measured against the same A13 expectation table.

### Requirement 7 — dependency graph (verified dependencies, not only disjoint files)

| Edge kept or removed | Evidence |
| --- | --- |
| **2.0 → 2.3, 2.4, 5.2** kept | 2.3 schema/2.4 cache rows and the scanner all read `accepted_spellings` (API dependency). |
| **6.1 moved to Wave 2** (deps 1.1, G1) | Its `[F]` (`_engine/workflow_validation.py`, `_primitives/parameter_contract.py`) and data (marker classification from 1.1) need neither grammar nor preparation; its witness drives workflow admission only. Shares `parameter_contract.py` with no Wave-2 task. |
| **5.3, 5.4, 5.5 depend on 5.2 only** (chain 5.3→5.4→5.5 removed) | Each consumes the frozen `scan`/`reduce`/`grammar_help_rows` API fixed at checkpoint K2; `[F]` sets pairwise disjoint (`cli.py`/`click_params.py`/`lazy_command.py` vs `tui/{bar,smart_bar_autocomplete,cli_arg_parser,app}.py` vs `completions/{data,flag_filtering}.py`); no one reads another's output. Integration risk: all three remove `walk_group_path` callers, so the shim is deleted only in 5.6 after all three. |
| **6.2 → 6.3 run beside Wave 5** (deps 3.3, 4.4; 6.3 dep 6.2) | Engine-only `[F]`; they consume the preparation service (3.2/3.3) and child authorization (4.4), not CLI grammar. The CLI→engine contract (`RunRequest`) is unchanged by Wave 5. `executor.py` is shared with 3.3 (earlier wave) and 6.4 (later), never concurrently. |
| **5.2 → 4.2/4.6** kept | 5.2 edits `_request_builder.py` and `_cli/main.py`, both edited by 4.2; serial. 4.2 is re-scoped to attach the collector in `build_request` and the host call, not inside the Click callback that 5.3 replaces (avoids building then discarding). |
| **6.4 cutover deps: 4.6, 5.6, 6.3** | Single production preparation switch after host, grammar-consumer and workflow/effect checkpoints; removes `reduce` default-fill (K7). |
| PR159 | No edge. See merge-order comparison. |

Concurrency practice: parallel tasks run in separate worktrees on the same branch, each pushes after rebase, each with its own test files; a push conflict returns the task to its checkpoint, never resolved by editing another task's file.

### Requirement 8 — measurable simplification (BEFORE measured, AFTER targets)

| Measure | BEFORE (measured at `62d15088`) | AFTER target / gate |
| --- | --- | --- |
| Independent spelling derivations | 3 (`flag_grammar.flag_aliases/negative_aliases`, `render_click_params`, `effective_inputs._spellings`) | 1 (`accepted_spellings`) — K1 |
| Argv readers for Functualize-owned commands | 4 (walker, Click job parse, Click nested groups, TUI Click parse) | 1 scanner — K6 |
| Call sites building Click objects only to read metadata | 7 (`completions/data.py:77,102`, `tui/bar.py:227`, `tui/smart_bar_autocomplete.py:318,783`, `_cli/main.py:903`, `_cli/dispatch.py:731`) + `app/adapters/cli.py:445` group params | 0 — K5/K6 |
| Production lines in the retirement set (AST spans of 19 functions/classes listed in K1–K6) | 644 | removed; introduced ≤ 250 scan + ≤ 150 reduce + ≤ 80 records + ≤ 150 Click shell = ≤ 630, net ≤ 0 with four argv readers collapsed to one |
| Cold `func deploy ship --help` / warm | 1836 ms / 2018 ms median (n=7; all plugins installed; boot-dominated) | no regression beyond noise (≤ +5 % median, same host, same plugin set) |
| Warm `func deploy ship z` / with group flag | 1907 ms / 2044 ms | ≤ +5 % |
| `func --version` | 577 ms | unchanged (pre-boot path untouched) |
| TUI strict parse `['-v','--count','2','z']` | 363 µs median (p95 762) | ≤ 363 µs |
| TUI raw/partial parse `['-v','--cou']` | 462 µs median (p95 851) | ≤ 462 µs |
| Completion/hint metadata rendering (6 fields) | 92 µs median | ≤ 92 µs, and zero Click objects |
| In-process `app.execute` overhead | not measured in this run (does not pass through the grammar) | measured before and after in 5.2 preflight and 8.1; gate: no change beyond noise |
| Remaining task count / reviews | 21 unchecked tasks, 5→ chain-serialized grammar consumers, 6.1–6.3 behind Wave 5 | 23 unchecked tasks (adds 2.0, 5.6); longest chain shortened by four task slots (5.3/5.4/5.5 parallel; 6.1 to Wave 2; 6.2/6.3 beside Wave 5) |

Measurement commands (reproducible; scripts are kept with the private worksheet, not in the repository): process timings by `subprocess` median of 7 runs with isolated `HOME`/`XDG_CACHE_HOME` cleared for cold; in-process timings by `time.perf_counter_ns` median of 2000 calls after 50 warm-ups. Effort estimate: 5.2 is the one large task (scanner + reduce + two doors); 5.3–5.5 each smaller than their current Click-based scope because they delete rendering instead of adding callbacks.

### Merge order with the terminal-host branch (planning input)

Measured: the terminal-host branch head `523ecaced25b4d445424d75f0c7c0ec337ce05ee` changes 27 `src/` files (+1645/−492). Its overlap with this Plan's edit set is: `app/adapters/click_params.py` (14 changed lines, one expression: the callback's host choice becomes `terminal_host(app_ref, descriptor, uses_live=..., output_format=...)`), `app/adapters/lazy_command.py` (30 changed lines, same expression on the warm path) and `_cli/tui/job_execution.py` (83 changed lines; task 4.3 file). It does not touch the scanner, the request builder or any `_types`/`_primitives` file this Plan adds.

| Order | Cost and risk | Decision rule |
| --- | --- | --- |
| Terminal-host first (preferred if it closes economically) | Its `terminal_host` call moves with the callback body into the shell's shared run step in 5.3 (one expression); 4.2/4.3 attach the collector through its `PromptDock`/`inline_prompt_session`/`prompt_answers` seam directly, avoiding a host adapter built and discarded. Needs its bounded rebase, conflict review, fresh CI, independent QA and exact-head approval. | Take this order if that branch reaches exact-head approval before task 4.2 starts. |
| This child first (fallback, always valid) | 4.2/4.3 bind the collector to today's host; the terminal-host branch then rebases onto the shell's run step and keeps the explicit `RunRequest` capability. | Default when the condition above is not met. No hard dependency; no 0.5.0 scope added. |

Per-task overlap with that head (measured; base `17e9e61a`, 5 commits behind current `origin/master` `dfc5823d`):

| Task | Files shared with the terminal-host head | Consequence |
| --- | --- | --- |
| 4.2 | none in `[F]`; reads `surface_gate.py` (+86 there) | binds the collector at `build_request`; with that branch first it uses `terminal_host` directly |
| 4.3 | `_cli/tui/job_execution.py` (83 lines), `_cli/inline_tui.py` (22) | the PANEL/handoff and inline routes come from that branch when it is first; otherwise 4.3 binds to today's worker and that branch rebases |
| 5.2 | none (`_cli/main.py`, `_cli/dispatch.py`, `_request_builder.py`, new `_types`/`_primitives` files untouched by it) | independent of order |
| 5.3 | `click_params.py` (14), `lazy_command.py` (30): the one `terminal_host(...)` expression | moved unchanged into the shell's shared run step |
| 6.4 | none in `[F]`; semantic coupling through `_engine/capabilities/prompt.py` (12) and `capabilities/stdin_collector.py` (−158 net), which `_engine/surface_routing.py:93` returns as the process-TTY collector | the cutover removes only *automatic* missing-input collection from that path; explicit `Prompt`/Gate keep whichever routing is merged; the combined PTY matrix re-runs after the second integration |

Typed-choice stdout xfails remain separate work in either order.

Either order: collection is never inferred from an ambient `active_collector` or a non-`None` STDOUT host off-TTY; host windows stay tied to the actual submission; explicit `Prompt`/Gate behavior is preserved; the combined host/collector PTY matrix runs on whichever integration lands second; typed-choice stdout xfails remain separate work.

### Plan decisions for the member (PD-1 … PD-3)

- **PD-1 — live-source findings after a grammar refusal.** Recommended: a grammar refusal (unknown/misplaced option, repeat conflict, surplus argument) ends the invocation with all grammar and declaration findings in one C6 list, without resolving configuration, env or vault; source findings (missing/invalid/unavailable) are reported once the grammar accepts. Alternative: also resolve sources and merge, which adds an internal request attachment to carry ingress findings into the engine.
- **PD-2 — the public `functualize.types` grammar helpers** (`flag_aliases`, `negative_aliases`, `match_group_flag`, `negative_flag_for`; documented at `docs/api/types.md:185`). Recommended: keep `negative_flag_for`; keep the other three as thin public functions over `accepted_spellings` for 0.5.0 (behavior follows G-1: no underscore form), deprecate in the changelog. Alternative: remove them in 0.5.0 as a documented breaking change.
- **PD-3 — variadic `Arg` with a declared default.** Measured: `func deploy ship` refuses `Missing argument 'ITEMS...'` although the declaration has `= ()`. Recommended: follow the declaration (omitted → absent → default `()`), as B13 and "omitted input is absent" imply; this makes such commands runnable without arguments. Alternative: keep the forced requirement as a compatibility rule.

### Architecture decision before file allocation (input preparation, unchanged)

Keep the current layer graph. A metadata contract is a frozen projection of an admitted descriptor and its consumed group declarations. One engine-owned input preparation service uses that contract, the existing `ArgumentBinder`, the configured model resolver and a field-provenance callback supplied at boot. It returns independently accumulated findings and an ephemeral prepared value set. Delivery chooses a registered target and renders the contract or result; it never implements its own readiness rules. This is a bounded vertical slice, not a new catalog/runtime package migration or a generic rule-plugin framework.

The service lives in the engine peer layer because every real execution, including nested work, enters `JobExecutionEngine.run`. It receives configuration operations as callbacks from `_app/boot.py`; the engine does not import `_config`. The pure metadata builder lives in `_primitives` and depends only on `_types`. The public `app/utils.py` corridor exposes the query used by `_cli` while the composition root wires the same query into adapters. Neither CLI nor discovery imports the engine. A direct, hostless engine uses the same service with its existing config callback or a model-only fallback; it does not gain a separate binder. No application-wide mutable prepared-value cache is added. **Build order:** add the `RunRequest` collector field and its closed wire/child policy before the service. Prepare the host and workflow seams behind explicit internal test entry points; switch normal submissions to the service only after those seams and their legacy regression checkpoints are green.

#### BEFORE — current dependencies and divided decisions

```text
PUBLIC delivery: _cli/main.py, _cli/dispatch.py, _cli/tui/{bar,job_execution,smart_bar_autocomplete}.py
  -> app/{commands,utils,core}.py and app/adapters/{cli,click_params,lazy_command,_request_builder,surface_gate}.py
  -> _app/{boot,impl}.py [composition root]
       -> _discovery/{schema_extractor,group_options_extractor,cached_provider}.py [peer]
       -> _config/{job_config,resolved_field}.py [peer]
       -> _engine/{executor,workflow_orchestrator,workflow_walker,effect_recovery,
                   dependency_runner,surface_routing}.py [peer]
            -> _primitives/{argument_binding,parameter_contract,job_schema}.py [foundation]
            -> _types/{run_request,descriptors,parameter_contract,naming}.py [foundation]
PLUGIN delivery: http/lambda/mcp -> public app/core.py or _types.run_request envelope
  -> same _app / _engine; MCP translator -> public app/utils.py -> _primitives/job_schema.py
```

`_cli/main.py::_handle_single_file` calls public `import_job`, whose module-function lookup cannot select a class method; `_cli/main.py::_dispatch_group` and `_cli/dispatch.py::walk_group_path` make separate group/option decisions. `app/adapters/click_params.py` and `_cli/tui/bar.py` interpret readiness independently. `_primitives/job_schema.py::job_input_schema` silently lets an own field win over a group field. `_primitives/argument_binding.py::ArgumentBinder.bind` returns the first refusal. `_primitives/parameter_contract.py::build_field_contract` evaluates a default factory while building metadata. `_config/resolved_field.py::resolve_job_fields` uses `cli_values.get(name)` and thus loses explicit null. `_engine/executor.py::_resolve_with_prompt` implicitly prompts scalar config/group fields using an ambient Prompt capability; `_engine/effect_recovery.py::service` records `ATTEMPTING` before `_run_step`. These are measured source facts at the base, not observed new-feature outcomes.

#### AFTER — exact modules, ownership and legal directions

```text
PUBLIC authoring: job/{__init__,markers}.py -> _types/parameter_contract.py (re-export only)
PUBLIC delivery:
  _cli/{main,dispatch}.py + _cli/completions/{data,flag_filtering}.py
    + _cli/tui/{bar,cli_arg_parser,job_execution,smart_bar_autocomplete}.py
    -> app/{commands,utils,core}.py and app/adapters/{cli,click_params,lazy_command,
       _request_builder,surface_gate}.py [supported public corridor]
  http/lambda/mcp plugins -> public app/core.py / app/utils.py / RunRequest wire parser
  AI tool-scope plugin -> public app/utils.py schema query
  app/utils.py -> _primitives/{effective_inputs,job_schema}.py [metadata query]
INTERNAL composition: _app/{boot,impl}.py
  -> _discovery/{schema_extractor,group_options_extractor,cached_provider}.py [metadata producer]
  -> _config/{job_config,resolved_field}.py [resolver callbacks]
  -> _engine/{executor,input_preparation,workflow_orchestrator,workflow_walker,
              effect_recovery,dependency_runner}.py [single execution/preparation path]
INTERNAL engine peer: _engine/input_preparation.py
  -> _primitives/{effective_inputs,argument_binding,parameter_contract}.py
  -> _types/{effective_inputs,run_request,descriptors,parameter_contract}.py
INTERNAL discovery peer: _discovery/{schema_extractor,group_options_extractor,cached_provider}.py
  -> _primitives/{effective_inputs,parameter_contract,cache_format}.py -> _types/**
INTERNAL foundation: _primitives/effective_inputs.py -> _types/{effective_inputs,descriptors,
  parameter_contract,naming}.py -> stdlib; _primitives/job_schema.py -> same contract projection
```

Arrows are import/call directions, not permission for `_discovery`, `_config` and `_engine` to import one another. The public `app` facade may use internal helpers as existing code does; `_cli` uses public modules only. The new data type module has frozen records and no I/O or resolver logic. `ui` and terminal-host files are integration seams, not new owners of the input decision. Existing runtime `Prompt` and Gate routing remain in their current modules. `uv run lint-imports` on the approved base kept all seven contracts; implementation must keep seven of seven.

### Semantic owners and lifetime

| Concern | Sole owner after the change | Contract |
| --- | --- | --- |
| Definition, site, group/class owner, command path | existing admitted `JobDescriptor`, group declarations and site index | File selector filters candidates by resolved source; never invents a file-stem identity. Keep all claimants until collision resolution. |
| Effective field namespace | `_primitives/effective_inputs.py` over `_types/effective_inputs.py` | One canonical key and normalized long/short/boolean spellings per executable path; distinguish class storage group from job-facing field and include only consumed path/off-path GroupOptions. A collision refuses the affected executable, not unrelated siblings. |
| Metadata projection | same contract through `_primitives/job_schema.py` and public `app/utils.py` | Help, completion, TUI typing, MCP schema and cached descriptors read declared type/default presence, owner, aliases and secret intent. No factory call, model instantiation, live source read or effect. |
| Invocation preparation | `_engine/input_preparation.py` called by `JobExecutionEngine` | Presence-aware source resolution, binder conversion, model validation, collection plan, typed/redacted findings and ephemeral prepared values. Reuse existing resolver callbacks; run each independent source/model read once where feasible. |
| Execution and workflow | `_engine/executor.py`, `_engine/workflow_orchestrator.py`, `_engine/workflow_walker.py`, `_engine/effect_recovery.py` | Enter existing lifecycle only after preparation; replay and recovery retain their existing semantics. Guards/freshness, dependency effects and Gates are later, distinct decisions. |
| Host presentation | `app/adapters/surface_gate.py`, `ui` host/dock/session when present | Existing terminal host selects where an authorized question is shown. No terminal policy in preparation. |

**Advisory preview versus submission.** A preview may say `declared-required`, `declared-default`, or `possibly-ready`; it cannot assert a live env/vault value or a user authorization. A bare dual node is selected by command grammar, then a submission prepares its selected job and either executes, collects eligible omissions, or returns findings plus combined help. A green TUI typing indicator means the command is syntactically selectable, not that live resolution has succeeded. Explicit `--help`, listing, completion and schema queries stay metadata-only. This distinction prevents a preview from consuming a secret or running a default factory merely to decide whether a node is ready.

**Cache and prepared values.** Discovery cache persists descriptor/contract metadata only, including prompt marker, default *presence* and factory-present flag, never factory result, secret, collector or prepared object. A cache-version bump is required if descriptor encoding changes; provider/discovery fingerprint, source/declaration signature, GroupOptions declarations, aliases, filters and catalog generation invalidate the affected projection. `app/utils.py` cache readers, `_cli/completions/data.py` and the command trie must reject the same stale generation. Completion and schema consumers may use only immutable metadata. No memo of live readiness exists.

**Private ownership and one-use lifecycle.** `_engine/input_preparation.py` owns a non-public, non-serializable `PreparedValues` object (name illustrative). It stores resolved models, converted direct values, source provenance and a snapshot token containing request/run identity, selected descriptor/site, contract/catalog generation and source-resolution context. The single preparation call owns every env/vault/config read and default-factory evaluation for that invocation; the object is handed directly to the same engine path and consumed exactly once, without a second binder/resolver pass. It must not be copied by `RunRequest.replace`, `nested_request`, scope stores, events, tracing, result records or cache; its repr/logging exposes no values. `consume` checks token ownership and generation before first use. A mismatch disposes references and returns a stale-preparation refusal **for this submission**; it never re-reads in the same submission. Once a source has been resolved, its observed value is the invocation snapshot; avoid a second secret read solely to test freshness. If an external source changes after that snapshot, the next invocation sees it. On success, refusal, cancellation, invalid answer, exception, skipped work or completed replay, the owner clears all references in `finally`; an unconsumed token cannot be reused. A workflow retry/resume is a *new invocation context* with a new request and fresh preparation, while replay of a completed record prepares nothing. This distinguishes a legitimate new attempt from a second interrogation within one submission.

### Ingress and child authorization inventory

`RunRequest.input_collector` is the proposed live `PromptCollector` protocol field: `compare=False`, omitted by hash and `repr`, excluded from `request_from_envelope`, JSON/MCP/Lambda/HTTP payloads, result metadata, tracing and durable records. `RunRequest.replace` may preserve it only for the *same* run; `nested_request` resets it. Explicit child propagation is a caller policy decision, not a dataclass copy. `active_collector` may continue serving existing explicit `Prompt`/Gate behavior but is forbidden as a fallback for new automatic input collection.

| Ingress / producer at base | Collector policy and owner |
| --- | --- |
| `_cli/main.py` project/group/file; `app/adapters/{cli,click_params,lazy_command,_request_builder}.py` embedded Click | On actual interactive submission, the selected host attaches its run-scoped endpoint. No host construction for help/list/completion. Piped/CI and headless missing secrets never read. Current stdout-live path remains until host work integrates. |
| `_cli/inline_tui.py` handoff; `_cli/tui/job_execution.py` worker | Attach the submitting TUI's run endpoint; contention stays single-flight. Preview never attaches or collects. Preserve thread-safe host delivery. |
| `app/core.py::request_for`, `app.execute`, `_app/impl.py` event submit | Only explicitly supplied capability on a programmatic request; event translation has none unless authorized by its own API. No incidental process TTY. |
| HTTP and Lambda envelope parsers; MCP per-job, generic and async producers | No collector in wire envelope; structured missing/invalid/unavailable outcome. Per-job flat arguments split by contract owner; generic arguments and group-option maps retain their existing shape. |
| `_engine/capabilities/invoke.py` sequential child | `nested_request` resets; caller explicitly grants collector only when the child shares the authorized interaction and scope. No implicit group-option override. |
| `_engine/dependency_runner.py` Deps/FromJob child | Same explicit child grant, independent child input set and result; no grant merely because it was reachable. |
| `_engine/workflow_orchestrator.py` reached Step / nested workflow | Grant only to a reached child in the same authorized interaction; new-process resume is headless unless newly authorized. Step graph key is not a CLI alias. |
| `_engine/capabilities/invoke.py` parallel batch | No automatic collection without a coordinated run-aware collector; refusal is deterministic, while child lineage and noninteractive parallel execution remain. |
| `_engine/agent_step.py` registered executor/tool | No inherited human collector. Existing tool/Gate/sudo authority is separate; explicit future policy would need its own decision. |
| `_app/impl.py` workflow-control request | Answer/resume controls do not smuggle a live collector; a resumed new invocation needs fresh authorization. |

All currently constructed `RunRequest(` sites and all four `nested_request(` production sites were enumerated before this table (`rg -n 'RunRequest\(|nested_request\(|request_from_envelope\(' src/functualize plugins/adapters/*/src`). The first batch includes `_types/run_request.py`, `_app/impl.py`, `_cli/inline_tui.py`, `_cli/tui/{app,cli_arg_parser,job_execution,smart_bar_autocomplete}.py`, `app/_workflow_control.py`, `app/adapters/_request_builder.py`, `app/core.py` and the HTTP/Lambda/MCP producer files. This inventory is the audit set; each must have an explicit supported/no-collector test row. New producers must be added to the inventory before Execute closes.

### Workflow preparation and effect state

```text
DECLARED / admitted ──invalid FromStep+marker──> REFUSED (before graph skip)
       │
       v
ENTRY PREPARE (graph-independent only) ──hard finding/cancel──> STOP, no walk
       │ ready / eligible collection answered
       v
WALK → node skipped ──> no preparation
     → completed record ──> REPLAY value, no preparation or prompt
     → Gate ──> existing durable resolve / block / answer / resume
     → reached Step ──> PREPARE its unresolved inputs
                           ├─ missing/invalid/unavailable ──> failure semantics, attempt=0
                           ├─ cancellation ──> CANCELLED, bypass OnFailure, attempt=0
                           └─ ready ──> validate preconditions ──> record ATTEMPTING
                                                                    └─ execute existing lifecycle
                                                                         ├─ success → complete
                                                                         ├─ failure → existing OnFailure
                                                                         └─ interrupted after attempt
                                                                            → existing IN_DOUBT Gate
```

`EffectRecovery.service` currently replays/reconciles a prior attempt and then calls `begin` before `_run_step`; move only new-attempt preparation before `begin`, and pass its single-use token to the engine so `_run_step` does not bind or prompt twice. Do not prepare when a completed record replays, when recovery asks whether a prior attempt ran, or for a skipped branch. Graph-derived `FromStep`/`FromJob` binds after its predecessor exists; graph-independent workflow entry inputs prepare before the prelude; the epilogue prepares still-unresolved graph-dependent inputs at completion in its own new preparation context. Preserve `_service_step`'s cancellation-before-broad-exception ordering and apply it to effecting preparation. A headless missing Step fails under existing workflow semantics, never turns into an implicit Gate. An invalid collector answer ends the submitted invocation with a typed finding; there is no within-submission question loop. The caller may submit a new invocation to retry. Existing `Gate(awaits=...)`, explicit Prompt, AgentStep and interrupted-effect recovery are unchanged.

### Retrieval hit sets and retirement inventory

The architecture pass used repository prose search, symbol references and the committed graph for directional hints. The graph's `built_at_commit` is not present in this checkout, so its line numbers were discarded; source and symbol reads below determine file scope. Exact `rg -l` hit sets at the base: `build_field_contract(` → `_primitives/parameter_contract.py`, `_discovery/{schema_extractor,group_options_extractor}.py`; `nested_request(` → `_types/run_request.py`, `_engine/{dependency_runner,workflow_orchestrator}.py`, `_engine/capabilities/invoke.py`; `resolve_job_fields(` → `_config/resolved_field.py`, `app/utils.py`; `walk_group_path(` → `_cli/{main,dispatch}.py`; `job_input_schema(` → `_primitives/job_schema.py`, `app/{utils,_workflow_view}.py`, `_cli/info.py`, MCP translator and AI tool-scope plugin. The query also found corresponding tests; task scopes include the concrete regression files named there. These are hits, not permission to change every file: unchanged callers must be proven compatible.

| Existing behavior / file | Retirement or preservation decision |
| --- | --- |
| `_cli/main.py::_handle_single_file` + `app/utils.py::import_job` | Retire module-function-only selector *for CLI*. Keep public `import_job` signature/list/result/accepted spelling compatibility. Reuse admitted descriptor/site and existing command tree. |
| `_cli/main.py::_dispatch_group`, `_cli/dispatch.py::walk_group_path`, `app/adapters/cli.py` | Replace group-first dual/listing and position-restricted option decisions with one contract-backed command projection and owner-aware parsing; keep plugin/builtin priority and global flags. |
| `_primitives/job_schema.py` silent field shadow | Remove silent own-field win on an effective path; reuse the one admitted contract for schema/help/MCP. |
| `_primitives/argument_binding.py` first refusal | Keep conversion and TypeAdapter cache; aggregate independent validation findings through preparation, without swallowing dependent errors. |
| `_primitives/parameter_contract.py` eager default factory | Store default metadata without evaluating factory in discovery/preview; evaluate only in accepted invocation preparation. |
| `_config/resolved_field.py` null/absence conflation | Use key presence, then type validation; preserve config precedence and provenance. |
| `_engine/executor.py::_resolve_with_prompt` ambient scalar T45 | Replace only automatic missing-input path with explicit marker/collector preparation; preserve explicit `Prompt`, Gate and sudo fallback. Update old T45 tests and docs as migration evidence. |
| `_engine/effect_recovery.py` early attempt | Move preparation before attempt; keep replay/in-doubt recovery and durable store commands. |
| `_cli/tui/bar.py` and completion's separate readiness hints | Use contract metadata as advisory projection; never resolve live values during typing. |
| `app/adapters/surface_gate.py` and `ui` host seam | Retain current 0.5.0 host decisions, adapt only the collector window; later terminal-host integration reuses its approved seam. |

### Reconciled consumer hit sets and cutover checkpoints

The earlier Plan named `_cli/completions/engine.py` as the completion owner, but source inspection shows it handles filesystem/PATH candidates; the job command tree and flags are in `_cli/completions/data.py`, used-flag filtering in `_cli/completions/flag_filtering.py`, and TUI context/rendering in `_cli/tui/{cli_arg_parser,smart_bar_autocomplete,bar}.py`. The exact `job_input_schema(` hit set is `_primitives/job_schema.py`, `app/{utils,_workflow_view}.py`, `_cli/info.py`, `plugins/adapters/functualize-mcp/src/functualize_mcp/_translator.py`, and `plugins/domains/functualize-ai/src/functualize_ai/_tool_scope.py`. HTTP/Lambda `request_from_envelope` producers are `plugins/adapters/functualize-{http,lambda}/src/*/__init__.py`; MCP request producers are `_server.py` and `_tools.py`. These plugin and AI consumers are read/compatibility targets, with specific tests in the DAG; a proven needed edit is a reviewed scope amendment, not an unlisted production edit. `_cli/completions/engine.py` stays unchanged unless its filesystem-only assumption is disproved.

`_primitives/cache_format.py`, `_discovery/cached_provider.py`, `app/utils.py::{read_routing_rows_from_cache,read_group_options_from_cache,build_group_trie}`, and `_cli/completions/data.py` are the cache-to-command projection path. Existing `tests/pipeline/test_completions_data.py`, `tests/group_options/test_surface_parity.py`, `tests/config/test_descriptor_cache_fidelity.py` and plugin schema tests supply cold/warm, stale-generation and owner checks. Read-only consumer hit sets and allowed edit sets are distinguished in each task.

Green checkpoints are explicit: (G0) approved base/legacy tests; (G1) marker, request capability and pure contract unit tests, with no production preparation switch; (G2) cache/schema/preview proof while legacy submission remains in force; (G3) preparation unit and private-token tests with no new live route; (G4) host endpoint/child policy and independent Wave-4 review, preserving legacy CLI/TUI/headless behavior; (G5) staged workflow/effect callbacks with default legacy behavior and replay/recovery suite green; (G6) **single production cutover** in engine/boot after G4 and G5, with all new input/host/workflow end-to-end gates green. No normal request may pass through two competing preparation implementations. A checkpoint that cannot remain green returns to Plan review before the next wave. The narrow public metadata corridor and two Long Methods are conditionally accepted by the reporter only while the extraction and one-query gates hold.

### Parent acceptance ledger on the combined head

The parent `single-file-job-identity/spec.md` AC table at `c75009a5` remains historical. This child records separate exact-head outcomes; it does not edit the parent's baseline or promote an xfail by changing the old test. Existing parent tests are reused only where their assertion observes the selected file command and actual result.

| Parent gate | Combined-head obligation and witness |
| --- | --- |
| AC-1 | Same-site file/project `deploy` identity; parent parity test plus child route test. |
| AC-2 | `ship-by-string` identity and child `deploy` lineage; parent parity and child actual-run test. |
| AC-3 | Canonical/camel spelling and public `import_job` compatibility; `tests/test_import_job.py` plus retired-file-spelling refusal test. |
| **AC-4** | Parent/subdir/unrelated CWD and symlink/`..` select the same site, cold and warm; `tests/surfaces/test_job_identity_parity.py` plus child route source/value sentinel. |
| AC-5 | Normalized root, loose-file and PEP entry routes; parent parity and child route matrix. |
| AC-6 | Decorator override and inherited module group under canonical file grammar; child grouping matrix plus parent G8 S-05/S-06/S-21/S-22. |
| **AC-7** | `PUSH_RELEASE_API_KEY` resolves into the *executed* `push-release` under project and file doors, with actual value and config section; child route/value test and parent G8 env row. |
| AC-8 | Different-site copy keeps qualified identity and the file's own code/secret scope; parent identity and child collision tests. |
| AC-9 | The file's own callable/peer wins cold and warm, never a project peer at the same name; parent identity and child collision tests. |
| AC-10 / G9 | One source-less lazy entry-point callable resolves without materialization; two remain ambiguous; `tests/execution/test_lazy_materialization.py`. |
| **AC-11 / G8** | Preserve original marginal matrix and strict C-01 xfail as historical evidence; child 72 grouping observations and sparse cross-surface interactions supply new independent oracles. On exact combined head canonical `func jobs/db.py pg start-up` is green, bare `start_up` is a named refusal. |
| AC-12 | Existing parent identity docs remain valid; child canonical/marker migration docs add only the changed surface. |
| AC-13 | Disposable Bitwarden PR154 journey runs on an isolated combined core+plugin checkout with `--runxfail`; plugin owner alone retires its xfail after proof. |
| AC-14 | Parent project dotted/bare refusals and collision tests stay; file listing/help/completion and retired selectors use approved child replacement oracles without rewriting parent evidence. |

After the parent Wave-4 identity/peer wiring checkpoint, an independent reviewer verifies the parent G8/G9/AC-4/7/11 evidence and this child's replacement rows before final combined-head acceptance. This is a separate review gate, not self-approval. The combined proof records exact parent base, child tip, plugin tip and tested integration SHA.

### Smells, alternatives and boundary audit

Consulted `.agents/skills/python-design-patterns/SKILL.md` (single responsibility, delete before abstracting) and `design-patterns-refactoring/SKILL.md` (Long Method → Extract Method; Divergent Change/Shotgun Surgery → Move Method; Middle Man → remove or justify). A generic rules engine was rejected: the ordered small rule functions have one real consumer and no third-party extension contract. A new peer-layer `_catalog` or `_binding` package was rejected for this 0.5.0 slice because it would require changing the constitution's seven import contracts before the behavior can be proven. A CLI-only readiness resolver was rejected because it reproduces the defect across adapters. The AFTER shape contains no peer cross-import, global mutable cache, ABC port or new engine path.

**Removed smells:** Divergent Change in separate CLI/TUI/MCP schemas and implicit config prompt policy; Feature Envy in the file selector reading Python module attributes instead of selected descriptor owner; Primitive Obsession in bare string keys/flags without owner/site; Shotgun Surgery caused by changing one input rule in several renderers. **Introduced risk:** the public `app/utils.py` corridor can become a Middle Man if it forwards many metadata methods; keep one narrow query and remove obsolete wrappers rather than stacking them.

## Surviving smells

- **Middle Man risk (revised)**, `app/utils.py`: the corridor gains three grammar names (`scan`, `reduce`, `grammar_help_rows`) and loses three (`flag_aliases`, `negative_aliases`, `match_group_flag` move to thin public wrappers only if PD-2 keeps them). Maintainer review **required**: net corridor growth must be zero.
- **Temporary parallel reader**, `app/adapters/cli.py` between K2 and K3: the embedded app keeps Click parsing until task 5.3, inside one wave, measured against the same A13 table. Maintainer review **not required**; it is removed at K3, and K6 proves absence.
- **Transitional default fill**, `_primitives/occurrence_reduction.py`: reproduces today's framework defaults for the legacy engine path until the 6.4 cutover (K7). Maintainer review **not required**; marked `TRANSITIONAL(6.4)`.
- **Middle Man risk**, `app/utils.py`: one public metadata query forwards to the pure contract builder because `_cli` cannot import internal modules. Maintainer review **required** before Execute; if the corridor grows beyond one query, revise the architecture instead of accepting forwarding wrappers.
- **Long Method**, `_cli/main.py::_handle_single_file`: selector extraction removes the new decision, while existing boot and legacy compatibility orchestration remain. Maintainer review **not required** if the route tests prove the extracted path and no new branch is added to the old method.
- **Long Method**, `_engine/executor.py::_execute_lifecycle`: preparation extraction leaves existing lifecycle orchestration in place. Maintainer review **not required** if the new path is reached by actual submissions and old lifecycle tests remain green.

No forbidden smell is accepted. An engine peer importing `_config` returns to architecture review.

### Integration order, verification and transition

The terminal-host branch is open and independent of the 0.5.0 feature. If it lands first, rebase this child and attach its run endpoint through `terminal_host`, `PromptDock`, `inline_prompt_session` and `prompt_answers`, retaining machine stderr and headless no-read. If this child lands first, rebase the terminal-host branch on it and preserve the explicit run collector contract. Neither order requires a 0.6.0 release before this feature. PR159 is a compatibility target, never a prerequisite for the 0.5.0 cutover.

| Host/input combination | Mandatory on this 0.5.0 child at current base | Later combined 0.6.0 proof when integrated |
| --- | --- | --- |
| Direct interactive CLI PTY | Marked omitted scalar/secret/choice collects once on stderr; invalid answer ends submission; explicit false is ready; unmarked missing refuses; existing stdout behavior preserved. | Repeat through `terminal_host` inline and STDOUT-zone routes, including the separate typed-choice intent correction if it has landed. |
| Piped/CI/machine JSON and NDJSON | No stdin/getpass/TTY inference, structured unavailable/missing result, machine stdout parseable and any authorized prompt on stderr. | Same through host selection, without machine-output contamination. |
| Inline TUI, PANEL and handoff | Current inline TUI and worker bind endpoint to submitting run; previews never collect; cancellation and single-flight contention preserve results. PANEL/handoff rows are mandatory only where present at this base. | `PromptDock`, `inline_prompt_session`, PANEL/handoff/Textual routes and host-switch pending prompt (future host switch work) after that code exists. |
| App/API, HTTP/Lambda/MCP, sequential/parallel children | Explicit programmatic capability only; wire has none; same-authorized sequential child grant, parallel collection refusal without coordinator; independent HTTP concurrency. | Repeat with concurrent terminals/session host ownership (session concurrency work) once implemented; no cross-run answer. |
| Workflow Step and effect recovery | Reached Step only, replay/skip none, cancellation before attempt, document+SQLite recovery Gate unchanged. | Repeat with host switch during pending Step and concurrent run isolation where supported. |

The user independently checked the ChatGPT Library copy of F1RB v11 pp. 51–55, which reinforces the single-use ownership and invalid-answer stop rules above. That copy is **v11**, and the user could not find v12 in the Library; it is not evidence that v12 lacks these rules. The repository manifest pins **v12** (`reference-v12.html` blob `d8350a15aa4f3340a410942b2e419d0c9157691a`), whose ch03 effective contract/F1–F8, ch05 preparation seam, ch08 workflow/child constraints and ch10 host overlap were read for this Plan. The version difference is an availability difference between the Library copy and the repository's newer edition; no conflicting behavior was identified. The private worksheet records both provenances separately and does not substitute one for the other.

The parent branch's historical G8 C-01 strict xfail and AC14 listing/refusal evidence remain historical. On the combined exact head, promote canonical `func jobs/db.py pg start-up` to green; retain bare `start_up` as an explicit refusal; replace only superseded file-listing/retired-selector expectations; preserve unrelated dotted/bare project refusals, G9 source-less lazy ambiguity and the parent G8 baseline. The disposable vault journey from the plugin branch is run on a temporary combined checkout carrying both core changes and that plugin; the plugin owner removes its xfail only after proof. Do not edit the parent's historical matrix to manufacture a green baseline.

Each task names its own file set, gate and production path. Test subprocesses set `HOME` and all three XDG roots; run bounded Step/Wave tests and never launch a local pytest command expected to exceed 600 seconds. Full tip CI is dispatched and reported, not polled. Execute must run Ruff check, Ruff format check, mypy, lint-imports, relevant tests, dead-code delta and the repository's two-push artifact cleanup gate before a future merge. A public marker/request field needs a durable ADR and example caller. Every wire or route change gets a red/restore sabotage after a committed implementation, with the exact failing test and restored green test recorded. `tasks.md` maps D01–D32 and A1–A12 to those witnesses.

**Next gate:** member reviews this Plan revision, PD-1 to PD-3, the task graph and surviving smells. No Execute, production edit or merge is authorized by this document.

## Revision 4 — F1RB pin, verified defects and task-graph confirmation

Proposed 2026-12-08. Built on Specify revision 4 (proposed) and the confirmed Specify revision 3a at
`62d15088`. Product behavior and release scope are unchanged; this section records the aligned
reference edition, the defects proven in code at `8a304f48`, and the consequential task scopes so the
Plan is executable without re-deriving them.

### Alignment pin

- F1RB `book_revision 12`, `docs/reference/functualize-1.0/reference-v12.html`, blob
  `d8350a15aa4f3340a410942b2e419d0c9157691a`, reading-edition commit
  `d4239f9c3cae95ea08d30d0eef04457171920d85`, resolved from `raicing-ai/funccloud` `origin/main`
  `74d6fd13` (`manifest.toml`).
- Classification **DERIVED**: the book makes the catalog the owner of identity/grammar/projection
  (`:3046`, `:3059`, `:3069`), assigns Click only token parsing/help/exit formatting
  (`:4530-4532`), forbids adapters from creating alternate identity or config rules (`:2116`) and
  requires required inputs to reach shared preparation rather than be rejected by Click (`:2429`).
- Two book deltas are reported, not edited: the Chapter 10 "Owns" cell still reads "Token parsing"
  without saying it consumes the catalog projection, and native Specify/Plan for the canonical
  grammar is listed as pending (`:6383-6388`). Book maintainer's call; no behavior conflict.

### Defects proven at `8a304f48` (each becomes a named repair)

| # | Defect | Evidence | Task |
| --- | --- | --- | --- |
| D-R4 | Undeclared underscore spellings still accepted for mid-path group flags | `flag_grammar.py:128,132-133,167-169`; `tests/group_options/test_group_options_dispatch.py:127` accepts `--dry_run` while `tests/primitives/test_effective_inputs.py:722` denies ownership | 2.0 (K1), acceptance A16 |
| D-WARM | Warm `build_click_params_from_descriptor:124` drops class-method parameters when the class has a config model | probe at `8a304f48`; no test compares cold and warm | new 5.7, acceptance A15 |
| D-NEG | Injected non-value `no_cache` suppresses `--no-cache` cold but not warm | probe; effective contract agrees with warm | 2.0 gate fixture, acceptance A15 |
| D-R1TXT | R1's stated mechanism (internal reader imports the rule) is false at this SHA | `tests/primitives/test_effective_inputs.py:505` forbids the import, so `_spellings:286-315` hand-copies `render_click_params:223-243` | 2.0 deletes the copy; the finding text is corrected in `research.md`, not "repaired" |
| D-REFLECT | `app/commands.py::ClickCommandNode.params:348` builds contracts from live Click objects; TUI preflight, builtin completion and info schema read it | source read | 5.3 must substitute catalog metadata before the bridge is deleted; otherwise builtin/plugin metadata disappears at once |

R6 (required prompt-enabled bool rendered optional with `False`) is confirmed and stays a
delivery-boundary defect owned by 5.3/6.4: the scanner must not apply a default, and the Click shell
must not render one. It is not a spelling duplication.

### Task-graph confirmation (CG-06)

`tasks.md` already encodes the revised graph; this revision confirms the edges are data dependencies,
not merely disjoint files:

- **2.0 → 2.3, 2.4, 5.2** kept: all three read `accepted_spellings`.
- **6.1 moved to Wave 2** (deps 1.1, 1.3): workflow admission needs neither grammar nor preparation.
- **5.3, 5.4, 5.5 depend on 5.2 only** — removed chain. Each consumes the frozen
  `scan`/`reduce`/`grammar_help_rows` API at checkpoint K2; their `[F]` sets are pairwise disjoint and
  none reads another's output. The shared integration risk is that all three remove
  `walk_group_path` callers, so the shim is deleted once in 5.6.
- **5.7 (new) depends on 5.3**: the warm class-method loss is in the warm adapter path that 5.3
  rewrites; proving cold/warm parity after the shell exists is cheaper than patching the old builder.
- **6.2/6.3 run beside Wave 5** (deps 3.3, 4.4): engine-only files, and `RunRequest` is unchanged by
  the grammar work. `executor.py` is shared with 3.3 and 6.4, never concurrently.
- **5.2 → 4.2/4.6** kept: both edit `_request_builder.py`/`_cli/main.py`.
- **6.4** stays the single production cutover, gated by 4.6, 5.6 and 6.3 plus the combined
  conformance evidence. No second live preparation path at any checkpoint.

### Measurable simplification (baseline confirmed, one addition)

The Requirement 8 numbers were re-read against the inventory: 14 grammar components spread over five
layers, three live spelling derivations, four argv readers for one command tree, seven call sites that
build Click objects only to read metadata, 644 production lines in the retirement set. One correction:
the inventory finds **eleven** token-reading surfaces once pre-boot global scans, walker, Click job
parse, nested groups, TUI parse, completion cursor parse and introspection are counted separately —
the Plan's "four argv readers" counts only readers of job argv. Both numbers are recorded; the K6
gate uses the argv-reader count (four → one), and the wider eleven is reported as context, not as a
target.

### Scopes added by this revision

- **5.7 (new) Cold/warm parity repair.** [F] `app/adapters/lazy_command.py`,
  `app/adapters/click_params.py` (warm builder only), `tests/config/test_descriptor_cache_fidelity.py`,
  `tests/adapters/test_cold_warm_parity.py` (new). Gate: A15 fixtures equal cold/warm; the
  class-method-plus-config-model fixture lists class parameters; red/restore restores the dropped
  parameter.
- **7.3** additionally migrates the underscore refusal (A16) and records the unchanged-baseline
  transcript obligation (A17).
- **8.1** additionally records A15–A17 with their red/restore mutations.

All other scopes, gates, checkpoints and the single cutover stand as written in Revision 3. This
document claims no passing implementation result and authorizes no Execute work.

### Alternative assessment required by the reporter (A / B / C)

| Dimension | A — continue the rev-3 plan untouched | B — surgical consolidation with a thin Click shell (approved) | C — narrow Functualize-native parser, Click only where public compatibility needs it |
| --- | --- | --- | --- |
| Necessary complexity | Keeps three spelling derivations and four argv readers | One spelling rule + one scanner + one reduction; Click shell stays | Same scanner, but also replaces Click command objects for projections |
| Accidental complexity | Highest: every new spelling rule touches seven render sites | Low: shell carries argv verbatim | Medium: rewriting projections duplicates what the shell already does |
| Code reused | Existing, diverging | `GroupTrie`, `ParameterContract`, effective contract, binder, resolver, `RunRequest` | Same plus more Click replacement |
| Removed | Nothing | `_spellings`, underscore aliases, `walk_group_path`, `render_click_params`, `build_click_params*`, duality group | As B plus `GrammarCommand.get_help` rewriting |
| New components | None | `invocation.py`, `command_scan.py`, `occurrence_reduction.py`, `GrammarCommand`/`GrammarGroup` | Same, plus replacement help/completion renderers |
| Remaining workarounds | All current ones | Two bounded: `walk_group_path` shim until 5.6, default fill until 6.4 | Fewer shims, one more renderer |
| Cold/warm/in-process perf | Unchanged (and carries the warm defects) | One extra pure scan (~µs) before boot; no regression gate +5 % | Same scan plus rendering cost in help paths |
| Migration risk | Low today, rises with each added workaround | Medium: public helpers change per PD-2; external groups preserved | Higher: help/completion formatting is user-visible |
| Effort | Lowest now, highest later | Plan's 23 tasks, 5.2 the one large task | B plus ~2 tasks and a rewrite of help/completion |
| 0.5.0 critical path | Unchanged, with defects shipping | Shortest of the three: 5.3/5.4/5.5 parallel, 6.1–6.3 beside Wave 5 | Longer than B, no release benefit |
| Future (graph queries, Funcish, manifest, Rust frontend) | Grammar stays scattered | One grammar to extend | Same as B, but a second renderer to keep in step |

C is rejected on evidence: it strictly contains B's new components and adds a user-visible renderer
rewrite for no behavioral gain, while B already removes all three duplications. C's only advantage — a
single code path for help — is achieved in B by rendering grammar rows through the existing Click
formatter.
