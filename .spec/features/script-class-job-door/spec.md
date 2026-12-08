## Spec — registered job paths through a file selector

**Phase:** Specify, revision 4 (command grammar consolidation; CG-01–CG-08 and the reporter's consistency clarifications applied). Revision 3a (G-1 retire invented underscore aliases, G-2 native scan B′, G-3 usage wording may change) was confirmed by the reporter at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` together with shape revision 9 (§14); this revision changes no approved product behavior and adds no product decision — it records the approved architecture in Specify terms, corrects the grammar clauses, and fixes statements that the code at `8a304f48` contradicts. **Revision 4 is proposed, not confirmed; it authorizes no Execute work.** Shape authority for B13 is shape §14. Revision 2 was confirmed at `10613cf75acc935044e06595d63b543a563dbd46`; this revision adds B13/A13–A14 and sharpens B1, B5, B7 and B8 so that one Functualize-owned, catalog-derived command grammar is the semantic authority and Click is a delivery adapter. Behavior approved in revision 2 is unchanged except where a decision below is marked open. **Shape authority:** `shape.md` revision 9 at `62d15088c9c981b4ffc3317f0704b6b2e2855db0` (revisions 1–8 approved at `21e570c4f37d91585ac871334f38a5683bc6c47e`), with the matching reporter approval and issue shape state. **Integration base:** `c75009a5e644d44666f257e6e0cffce2ad7124bd`; target branch `sdd/single-file-job-identity`. Wave 0 and Wave 1 work on this branch (through `6c7c45637bed8f17fa81e9585df4b125350f8903`) is preserved; this revision neither reopens nor accepts it. This document states intended behavior, not an Execute authorization. The private alignment worksheet pins the live reference edition, delivery decisions and related issue states. The architecture assessment behind this revision is `research.md` (findings; not a gate).

### Problem and evidence

The project door can run a registered class method while the file door currently selects one module-level function. The file door also accepts raw or alternate spellings that differ from project command paths. A job name governs configuration, environment, vault, runs and history, so a second selector must not create a second identity. The approved shape expands the change to every file-owned registered job kind, including nested groups, dual job/group nodes and input collection.

Repository checks at the integration base: `rg -n 'def import_job|def _handle_single_file|def _dispatch_group|def walk_group_path|def _resolve_with_prompt|class RunRequest|class ClassJobMethod' src/functualize` finds the existing file selector, group dispatcher, prompt path, request and class wrapper; `rg -n 'PromptIfMissing' src/functualize` has no hit. The latter is a proposed API, not existing behavior. The parent G8 C-01 strict xfail and its historical verification are retained as baseline evidence, not proof of the new route. `docs/api/discovery.md` still calls prompting an open decision; approved shape §11e and reporter comment supersede that prose.

Prior art: ADR-039 and `docs/guides/job-classes.md` define class configuration/group ownership; ADR-004 and ADR-009 document the older group-navigation and GroupOptions shell behavior. The approved shape §11d deliberately changes dual-node readiness and flag ownership for 0.5.0. ADR-010 requires one job-input schema across delivery surfaces. Existing `Prompt` and workflow `Gate` remain separate from the new missing-input policy.

### Users and boundaries

- Job authors declare ordinary functions, decorated functions, class jobs, config models and GroupOptions once. The project and file CLI doors select the same definition with the same registered identity and resolved values.
- Operators may supply a file to restrict CLI selection to jobs defined there. The project around that file still supplies configuration, dependencies and registry peers according to the parent context rule.
- Programmatic and adapter callers use registered names and existing envelopes; they do not receive a file-path argument.
- This feature changes no Bitwarden plugin implementation, vault storage format, PEP 723 fixed-entry argument boundary, source-less provider contract or unrelated project normalization policy. Headless missing-secret no-read behavior remains binding.

### Behavior

**B1 — Canonical file route.** `func <file.py> <group> ... <job> [arguments]` navigates the file-owned registered command tree with the same canonical tokens as the project CLI. Root jobs use one token. A file selector admits neither jobs from another file nor an invented filename group. The route can be arbitrarily nested. The literal `--` stops route and option parsing and sends subsequent tokens to the selected payload as positional arguments. A child token selects a registered child before it could be read as a positional value; option arity protects option values that resemble child names. A group-only node cannot become executable by `--`. The route, every option occurrence and the `--` boundary are read by the one command grammar of B13; no delivery surface applies a different reading.

**B2 — Grouping.** `JOB_GROUP` supplies the module default to an undecorated or bare-decorated function, or `@job(group=None)`. A non-None decorator group replaces that default in full, including when nested. A class requires `@job` on a BaseModel subclass; without an explicit class group its normalized class name is nested under the module default, while an explicit class group replaces both. A method cannot override the owning class group. Empty/invalid groups and conflicting method group declarations are discovery refusals. Explicit providers/transforms retain their declared identities.

**B3 — Selector migration and refusal.** The file CLI retires bare grouped selectors such as `func jobs/infra.py provision_db`, dotted grouped selectors such as `func jobs/infra.py infra.provision-db`, and raw Python/camel/underscore alternatives when they are not the registered command tokens. Such invocations refuse with the canonical file command and execute nothing; they are never reinterpreted as a different job. Canonical root jobs remain valid. A literal dot in an ungrouped descriptor leaf is a leaf, not a group separator. The public `import_job(path, function_name)` function and PEP 723 metadata-selected entry points keep their own contracts.

**B4 — Identity and collision.** Selection yields the registered descriptor and its real source/owner. Same-site project and file routes, including symlink or `..`, use the same registered identity, class configuration, environment address, vault scope, run record and `rc.name`. A genuinely different-file collision follows the parent feature's qualified identity and strict class-collision refusal; it cannot execute or read secrets for the other file. Multiple claimants must remain visible through collision resolution. Unknown, incomplete, obsolete and ambiguous routes refuse without executing or silently falling back.

**B5 — File tree projection.** File listing, `--help` and completion show the file-owned registered tree, canonical tokens, applicable inputs and child routes. They neither execute nor collect inputs. The project tree remains project-wide. A node may be a leaf in the file projection even when project peers add children elsewhere. Warm discovery must materialize the same owner and command as cold discovery. These projections are computed from grammar metadata (B13). Cold discovery may import job modules to build that metadata; once it exists, projection and preview neither materialize a job nor construct a delivery-framework command object.

**B6 — Effective input ownership.** For a selected job, each accepted wire key and normalized long, short and boolean flag spelling has one owner among its own parameters, class fields, applicable path GroupOptions and explicitly injected off-path GroupOptions. A collision on the effective path refuses that executable contract with all independently detectable findings; unrelated siblings may reuse keys. A GroupOptions declaration contributes values only when the selected job injects it. A supplied but unconsumed group option refuses. Config, env and vault addresses remain those of the declaring job/class/group; shared TOML text does not merge job and group vault scopes. Same-field collisions cannot be admitted merely by precedence.

**B7 — Placement and repetition.** A group option may appear after its declaring group, at a deeper path node, or after the selected job, if that job consumes it. An off-path injected group's option appears only after the selected job. A job's own option appears only after its job token. Flags before their owner or on a wrong sibling refuse. Repeated scalar overrides across aliases/placements are accepted only when validated typed values agree; conflicting or invalid repeats refuse before execution, with redacted owner/field diagnostics. Repeatable collection values accumulate in order. A CLI override of lower-priority config/env/vault is not a repeated explicit value. Every occurrence survives parsing with its spelling, owner and placement until this check runs; no surface keeps only the last occurrence.

**B8 — Dual job/group readiness.** Explicit child navigation wins regardless of ancestor job readiness. A group-only node lists children. A dual node or leaf executes its own selected job when inputs are ready; defaults, file/env/vault and explicit values can make a bare dual node ready. Readiness is evaluated through one catalog-derived Effective Input Contract and shared preparation, including own, class and consumed GroupOptions fields. Preparation aggregates every independently evaluable finding before collection or execution and uses the existing binder and field resolver. Metadata-only preview and cache may inspect declarations, owners and default metadata; they never invoke a default factory, instantiate a model, resolve live values or trigger effects. Submission resolves values once and rejects stale prepared data after a catalog change. If incomplete, invalid or unavailable, it reports structured findings and combined help, except that wholly eligible missing fields may be collected under B9. Explicit `--help`, listing, completion and TUI preview never run or prompt. Omitting an input reaches preparation as *absent*; no parser substitutes a default, refuses an eligible omission or turns a required boolean into an optional `False` before preparation decides. An exact-name API selects a job, never a namespace listing. Runtime guards, freshness, dependencies and workflow Gates retain their later lifecycle meanings.

**B9 — Explicit missing-input collection.** `PromptIfMissing()` marks one admitted caller-input field as eligible for collection only when absent and the current run carries an explicitly authorized `PromptCollector` capability. Unmarked missing fields never auto-prompt. A valid explicit/config/env/vault/default value suppresses collection; an invalid or unavailable source, a nonpromptable missing sibling, declaration error or lack of authorized collector prevents all collection and yields structured findings. Collect all independent findings before prompting; collect once, validate once and stop on invalid answer or cancellation without execution or secret exposure. Presence is distinct from explicit `None`, `False`, `0`, `""`, `[]` and `{}`; explicit null is accepted only when the field admits null. An unmarked bare direct `bool` keeps its existing implicit `False`; a marked `bool` with no default is required and eligible, while explicitly supplied `False` is ready. A declared default of `None` is a present default when admitted by the type. The marker does not create a default, data source, workflow Gate or authorization.

**B10 — Sites, types and representation.** The shape §11e 16 constructive combinations of implicit/Arg/Option/nonstreaming Stdin × optional Field metadata × optional `PromptIfMissing` are admitted for supported direct parameters. Config, class and consumed GroupOptions fields permit implicit or Option, Field and the prompt marker; they do not become positional/stdin. Secret[str] remains model-field only and masked. At most one CLI representation marker is allowed; incompatible pairwise combinations refuse at declaration, including an invalid `FromStep` pairing on a step that a walk would otherwise skip. Direct values use current admitted scalars, boolean and enum choices, plus list and variadic tuple. Prompt-enabled invocation-only fixed tuple and dict[str,T] use a JSON array/object collector form without granting new CLI spelling, Arg/Option/Stdin admission or config admission. Nested containers and arbitrary nested caller models remain refused. Streaming Stdin never auto-prompts. The exact site/type tables and 16 declarations in shape §11e are acceptance obligations.

**B11 — Surface authorization.** Real interactive CLI/TUI submission attaches a run-scoped `PromptCollector` capability through the terminal host that owns the current interaction. The capability is a host-neutral stable endpoint for that run; it is not an ambient TTY lookup, process-global collector or serialized request field. Piped/CI CLI, HTTP, MCP and Lambda never infer consent from process TTY, and headless missing-secret paths do not read stdin, call `getpass` or warn. `app.execute` receives an explicit capability; child Invoke/Deps/Step must receive separately authorized propagation at the reached child, with no inheritance through a generic request copy. Parallel jobs refuse automatic collection without a collector coordinated for those runs. AgentStep/tool dispatch has no inherited human authority. The existing terminal host chooses Direct CLI, STDOUT zone, TUI PANEL, handoff and Textual presentation; this feature adds no competing routing. Machine `json`/`ndjson` stdout stays clean and any interactive prompt uses stderr. The proposed typed-choice stdout intent correction is tracked as a separate fix, not presumed shipped. Future in-process host switching and simultaneous prompt handling remain separate work; a pending prompt remains bound to its run and session. Every supported surface uses the selected job's Effective Input Contract and maps findings into its existing result/status envelope. Job-facing schema, per-job MCP flat arguments and generic MCP/HTTP/Lambda/Invoke group-option maps have the same ownership.

**B12 — Workflow and effects.** Resolve graph-independent workflow entry inputs before the walk. A reached Step prepares only its own unresolved inputs before any attempt; skipped and completed steps do not prompt on replay. A failed/retried or newly reached step may prepare under the new caller context. Nested workflow scopes follow the same rule. Missing or cancelled input for an effecting Step creates no attempting record or false in-doubt Gate. Cancellation is a preparation outcome and must not accidentally traverse a step's `OnFailure` route; interruption after an actual attempt keeps the current recovery Gate. A headless missing Step fails under existing workflow semantics, not BLOCKED. Gate answer/resume, explicit Prompt, AgentStep authority and raw-secret persistence rules remain separate.

**B13 — One command grammar, owned by Functualize.** A single command grammar, derived from the admitted catalog (registered command paths, the Effective Input Contract of each selected job and the flag vocabulary), decides for every Functualize-owned command:

- which token is a route segment, a child, an option, an option value, a positional value or the `--` boundary, using each option's declared arity;
- the complete accepted spelling set of each input: its long form, declared short form and boolean negative form, with no spelling that the declaration did not grant (no invented underscore, invocation-only or contractless spellings);
- where each spelling may appear (B7) and which owner it selects (B6);
- whether a boolean negative exists, computed from the admitted value inputs of the same declaration only; non-value parameters (capabilities, injected receivers, dataflow references, e.g. an injected parameter named `no_cache`) never suppress or create a spelling, and another owner's input never suppresses one (equal spellings across owners refuse under B6);
- every approved `Arg`, `Option` and `Stdin` representation unchanged, with a stdin-only input (no spelling) distinct from a granted stdin flag spelling.

The grammar produces a lossless parse: for each input, the ordered list of occurrences with spelling, owner, raw value, node and placement; explicit `None`/`False`/zero/empty values distinct from absence; collection occurrences in order; literal positional values after `--`. Validation, typed repeat comparison, readiness and collection then run once in shared preparation (B8/B9); presence, source precedence, collection, workflow and effect semantics of B8–B12 are unchanged. The project door, the file door, an embedded application's CLI and the TUI command bar parse the same argv to the same parse; help, listing, completion, TUI hints and the published job schema list the same spellings and placements. A delivery framework may render help, report usage errors and carry exit codes, but it neither adds, removes nor reinterprets a spelling, a default, a requirement or an occurrence. Commands authored directly as framework commands (builtins, plugin commands, externally owned groups) keep their own grammar and are composed beside, not through, this grammar.

### Acceptance and evidence required

| ID | Observable pass condition |
| --- | --- |
| A1 | Eighteen grouping cells F01–F09/C01–C09 from shape §11b each execute through project/file on independently cold and valid warm cache: 72 observations of command tokens, definition/owner, identity, result, values and status. Bare/None decorator equivalence, invalid groups and class method conflict are additional negative witnesses. |
| A2 | Canonical file routes for root, nested function, class, mixed file and external file agree with project routes; same-site symlink/`..` parity and distinct-file collision/refusal are proven by actual output and secret/env values. Historical G8 C-01 becomes green for `func jobs/db.py pg start-up`; bare `start_up` is a named refusal. |
| A3 | Retired selectors listed in B3 refuse without side effects and with canonical guidance; PEP 723 entry-point argv and public `import_job` remain compatible. Parent project-door dotted/bare refusals and unrelated G8/G9 oracles remain meaningful. |
| A4 | File help/listing/completion and actual execution share one command projection. Dual nodes, file-owned leaf projection, child navigation, `--`, option arity and positional surplus produce B1/B5/B8 outcomes cold and warm. |
| A5 | Effective input keys, owners, placement, consumed/off-path GroupOptions, typed repetitions, aliases, boolean negation, collections, config/env/vault scopes and class instance fields obey B6/B7. Duplicate/unused/invalid cases execute nothing; secret values remain masked. |
| A6 | Readiness uses all independently evaluable findings across own/group/class fields; ready nodes run, incomplete nodes report combined help, previews do not execute or prompt, and stale cache invalidates. Guards/freshness/Gates retain their distinct outcomes. |
| A7 | All §11e marker/site/type combinations D23–D29 are covered, including omission vs falsey/default/null, bare versus marked boolean, scalar/secret/collection codecs, interactive and headless contexts, cancellation and no repeated reads or effects. Invalid `FromStep` declarations fail even if their step would be skipped. |
| A8 | §11a cross-surface obligations cover actual nested/grouped/class execution and status for CLI, app, Invoke, parallel, Deps, FromJob, Step/FromStep, MCP, HTTP, Lambda, TUI and provider/mount controls. Unsupported public forms are evidenced refusals; registry metadata alone is insufficient. |
| A9 | Workflow and AgentStep interactions D30–D31 obey B12 across entry, reached/skipped/replayed/retried/nested steps, cancellation versus `OnFailure`, Gate answer/resume and effect recovery. |
| A10 | An obligation-to-test/evidence map records baseline on `c75009a5`, exact combined-head results, cold/warm commands and red/restore mutation proofs for wrong site/owner/route, dropped input, stale cache, wrong graph key, swapped adapter target, falsey-as-missing, premature effect and grammar bypass (A14). Pre-existing unrelated failures require a filed issue and reporter disposition before an xfail; a new promised success cannot be xfailed. |
| A11 | Parent acceptance is reconciled without rewriting historical evidence: C-01 promotion, retired selector rows, revised listing/AC14, G9 and the disposable Bitwarden journey are rerun on the combined head. Independent review/QA and exact-head member approval precede any merge; native spec cleanup remains the final deletion-only push. |
| A12 | The shared host/collector regression matrix below passes on the eventual combined head, including no ambient collection, no accidental child inheritance, machine-format stderr, and serial interactive-session safety; the related terminal-host work is not a version prerequisite. |

| A13 | Grammar conformance: for an independently authored fixture set (root, nested, class, dual node with positional, path/off-path/consumed GroupOptions, renamed long, declared short, suppressed negative, underscore field names, invocation-only collection, marked bool without default, injected non-value parameter named like a negative flag), expected parses are written from B1/B6–B10/B13 and the approved shape, not from current output. Project door, file door, embedded application CLI (eager and lazy/warm) and TUI parse produce exactly those occurrences, cold and warm; help, completion, TUI hints and published schema list exactly the expected spellings. |
| A14 | Delivery-boundary proof: once catalog metadata exists (after cold discovery, or warm), projections and preview materialize no job and construct no delivery-framework command for Functualize-owned commands; independent expected outcomes cover the injected non-value `no_cache` parameter, renamed longs, own-field `cache`/`no_cache` siblings and a cross-owner equal spelling, cold and warm; red/restore mutations show each surface fails when the grammar is bypassed (spelling added at one surface, last-wins repeat, default injected before preparation, required bool rendered optional, child token consumed as positional, framework usage refusal of an eligible omission). Public framework compatibility (application command object, externally owned group composition, builtins, plugin commands, exit codes, `Error:` framing, stdout/stderr split) is witnessed by actual invocation. |

### Shared host and collection regression matrix

| Context | Host and authorization oracle | Refusal or output oracle |
| --- | --- | --- |
| Direct interactive CLI, no STDOUT zone | Existing terminal host supplies the inline collector to only the submitted run | Marked missing may collect; no second routing path or ambient fallback |
| Direct CLI with STDOUT zone | Existing stdout surface owns collection | Job stdout remains data; typed-choice presentation follows the separate intent correction when integrated |
| Machine `json`/`ndjson` CLI | Existing host routes any authorized interaction to stderr | Stdout stays parseable; headless mode reads neither stdin nor secret input |
| TUI PANEL, handoff and Textual app | Existing dock/session or modal supplies the active run's collector | Help, completion and preview never collect; cancellation returns the correct refusal |
| Piped/CI, HTTP, MCP and Lambda | No collector inferred from host/process state | Missing marked input is reported without terminal reads |
| Programmatic, nested and parallel runs | Explicit request capability, then explicit authorization at each reached child; coordination for parallel runs | A copied request, AgentStep and an unrelated run cannot steal a collector or answer |
| Workflow reached, skipped and replayed steps | Reach-specific preparation only; no new host routing | No prompt/attempt on skip or replay; cancellation bypasses accidental `OnFailure`; Gate/recovery remains intact |

The host-routing integration can land before or after this child. If it lands first, the child rebases and uses its `terminal_host`, `PromptDock`, `inline_prompt_session` and `prompt_answers` contracts. If this child lands first, the host-routing branch rebases and retains these same behaviors. Either merge order requires the combined matrix and conflict review. A future host switch or concurrent prompts may extend the host while preserving the run capability; neither is an implementation prerequisite or a 0.6.0 dependency for this 0.5.0 behavior.

### Migration and exclusions

0.5.0 documentation and changelog show canonical file command paths, dual-node execution/readiness, unique flag ownership, and explicit `PromptIfMissing` opt-in. Former bare-group listing scripts use `--help`. No silent selector alias, vault key migration, broad container admission, new wire field for file selection, generic rules engine or implicit Gate is promised. No delivery-framework removal, replacement front end or manifest is part of this feature; B13 only moves semantic authority to Functualize and narrows the framework to the delivery boundary.

### Member decisions applied in this revision

- **G-1 (approved):** canonical hyphenated spellings by default; explicitly declared valid spellings kept; no invented underscore alias. `func deploy --dry_run web run` refuses with guidance naming `--dry-run`; migration documented. Recorded in shape §14.
- **G-2 (approved):** B′ — Functualize-owned commands use the Functualize grammar and native scanner built by extending and consolidating the existing route walker and spelling rules, not a new general-purpose parser; Click is a thin delivery and compatibility shell.
- **G-3 (approved):** usage-refusal message bodies may change; exit codes, finding semantics, `Error:` framing, usage guidance, stream separation, machine-output integrity, redaction and no-execution are preserved; migration documented.

Shape revision 9 and this Specify revision were approved and confirmed at `62d15088c9c981b4ffc3317f0704b6b2e2855db0`; the next native phase is the Plan revision.

## Revision 4 — consolidation requirements and verified corrections

Proposed 2026-12-08. No product behavior changes; every clause below either restates an approved
product decision in implementable terms or corrects a statement the code contradicts.

### CG mapping (reporter's architectural requirements → this specification)

| Requirement | Where it is bound here |
| --- | --- |
| CG-01 one Functualize-owned, catalog-derived grammar; Click consumes it | B13; C9; A13/A14 |
| CG-02 lossless input representation (omission vs null/false/zero/empty, repeated scalars, collection order, arity, `--`, child navigation, dual readiness) | B1, B6–B8; C9 "Lossless parse"; A13 |
| CG-03 one resolution path across native, file and embedded CLI; reuse `GroupTrie`, `ParameterContract`, Effective Input Contract, `FieldDescriptor`, `CommandNode`, `RunRequest`, binder, resolver | B5, B13; C9; C10; A13/A14 |
| CG-04 metadata-driven projections (help, completion, TUI/SmartBar, schema, manifest consumers) with no live config/secrets/defaults/collection | B5, B8; C9 "Projections"; C10; A14 |
| CG-05 no new framework-specific semantic models; consolidate or delete; isolate adaptation at the delivery boundary | C9, C10; Plan Requirements 1–6 |
| CG-06 reassess the task graph | Plan Requirement 7; `tasks.md` Waves 2–6 |
| CG-07 preserve public embedded Click integration, external groups, builtins/plugins, exit codes, streams, host behaviour; no wholesale removal | C10; Plan Requirement 1 |
| CG-08 independent conformance authority; expected outcomes from F1RB, shape and contracts, not current output | A13/A14; Plan Requirement 3's independent tables |

### Consistency clarifications applied (reporter, 2026-12-08)

1. **Complete grammar.** C9 now states the whole approved syntax: interleaved route tokens, group and
   job options, option values, positional values, repeated occurrences and the literal `--` boundary —
   as a production, not prose.
2. **Representations preserved.** `Arg`, `Option` and `Stdin` keep their approved meanings; a
   **stdin-only** input has no spelling, a **granted stdin flag** is a value spelling that names the
   source. Neither is a boolean negative and neither is an invented alias.
3. **Non-value parameters cannot affect negation.** Only admitted **value** inputs of the same
   declaration participate in the negative rule. An injected non-value parameter named `no_cache`
   neither suppresses `--no-cache` on `cache` nor creates `--no-no-cache`. The proof set is fixed:
   injected `no_cache`, renamed long, own-field `cache`/`no_cache` siblings, and a cross-owner equal
   spelling (which refuses under B6).
4. **Metadata versus discovery.** Cold discovery may import job modules to build catalog metadata; the
   requirement begins **once that metadata exists**: projection, preview, help, completion and schema
   must then materialize no job, evaluate no default factory, read no configuration or secret, collect
   no input, and construct no delivery-framework command object for Functualize-owned commands.
5. **Presence and lifecycle unchanged.** Omission, explicit `None`, `False`, `0`, `""`, `[]` and `{}`
   remain distinct through parsing into shared preparation; readiness, collection, source precedence,
   workflow and effect semantics are exactly those approved in B8–B12.

### Verified corrections at `8a304f48` (source read; probes executed)

- **G-1 is not yet implemented.** `_types/flag_grammar.py:128` `flag_aliases` still returns both
  `--dry-run` and `--dry_run` (`:132-133`), and `negative_aliases:167-169` does the same for the
  negative. `render_click_params:223` renders only the declared long, and the effective contract
  (`_primitives/effective_inputs.py:286`) mirrors the renderer. Two tests pin opposite rules:
  `tests/group_options/test_group_options_dispatch.py:127` accepts `--dry_run`; 
  `tests/primitives/test_effective_inputs.py:722` asserts no owner for it. B13 and G-1 already forbid
  this; the code has not caught up.
- **R1's described mechanism is stale.** `_primitives` may not import `app.adapters`
  (`tests/primitives/test_effective_inputs.py:505`), which is why `_spellings` is a hand copy of
  `render_click_params`, not an import of it. The duplication is real; the stated enforcement is not.
- **Cold/warm parity loss beyond the known divergence.** With an injected non-value parameter named
  `no_cache`, cold rendering suppresses `--no-cache` on `cache` while warm rendering emits it (the
  effective contract agrees with warm). Separately, warm
  `build_click_params_from_descriptor:124` drops class-method parameters when the class has a config
  model. No test compares cold against warm rendering. A13 therefore gains a cold/warm equality
  obligation for these two fixtures, and the warm defect is a named repair, not an accepted gap.
- **The Click reflection seam is the sharpest surface risk.**
  `app/commands.py::ClickCommandNode.params` (`:348`) and the plugin node build
  `FieldDescriptor`/`ParameterContract` from live Click objects; TUI preflight, builtin completion and
  the builtin info schema all read it. Deleting that bridge without a metadata substitute would remove
  builtin and plugin metadata from schema and TUI at once.

### Added acceptance rows

| ID | Observable pass condition |
| --- | --- |
| A15 | Cold and warm grammar projections are **equal** for the same declaration: an injected non-value `no_cache` parameter, a renamed long, own-field `cache`/`no_cache` siblings and a cross-owner equal spelling produce the same accepted spellings, the same owner map and the same refusals, read from an independent expectation table — and the warm class-method-plus-config-model fixture lists the class parameters. |
| A16 | For every supported delivery surface, `--dry_run`, `--no_dry_run` and any other undeclared underscore spelling refuse with guidance naming the declared spelling, while the declared hyphenated form still runs; the two tests that currently disagree are reconciled to one rule (red/restore: re-add the alias, a named test turns red). |
| A17 | A baseline invocation with no repeated option, no `--` and no group option produces byte-identical stdout, exit code and status before and after grammar consolidation; only usage-refusal wording differs (G-3), evidenced by before/after transcripts. |

### Alignment

F1RB is pinned at `book_revision 12`, `reference-v12.html`, blob
`d8350a15aa4f3340a410942b2e419d0c9157691a`, reading-edition commit `d4239f9c3cae95ea08d30d0eef04457171920d85`.
The change is classified **DERIVED**: the book already makes the catalog/grammar the owner and Click a
delivery mechanism (`:4530-4532`, `:3069`, `:2116`, `:2429`), so this is a consequence, not new
policy. Two documentation drifts are reported for the book maintainer, not edited here: the Chapter 10
surface row still reads "Token parsing" as Click's own activity, and native Specify/Plan for the
canonical grammar is still listed as pending. Neither is a behavior conflict.
