## Research — command grammar authority and the delivery-framework boundary

Findings behind Specify revision 3 (spec B13/A13–A14, contracts C9/C10). Not a gate. Measured by source reading at `6c7c45637bed8f17fa81e9585df4b125350f8903`; line numbers are at that commit. Where a statement was not executed it says so. Plan-level proposals at the end are inputs to the later Plan revision, not an approved Plan.

### 1. Who decides the grammar today

Five places derive flag spellings or parse argv for Functualize-owned commands. Each was written to agree with the others, and the Wave 1 repair findings are where they did not.

| # | Decider | Location | What it decides | Reads |
| --- | --- | --- | --- | --- |
| D1 | Framework renderer | `app/adapters/click_params.py:188` `render_click_params` | accepted long/short/negative, `required`, `default`, `multiple`, `is_flag` per command | `ParameterContract.cli`/`.shape`, sibling set = **every contract name** passed in (`:196`) |
| D2 | Framework parser | Click, via `create_job_click_command` (`click_params.py:896`) and `invoke_command_capturing` (`_cli/main.py:855,1131,1623`) | job-own option values, positional binding, last-wins for scalar repeats, default injection, required refusal | D1 output |
| D3 | Pre-boot walker | `_cli/dispatch.py:679` `walk_group_path` + `_types/flag_grammar.py:128,144,172` | route tokens, mid-path group flags, arity, nearest-wins merge into one flat dict | `flag_aliases` (adds `--<field_name>` underscore form, `:128`), `negative_aliases` |
| D4 | Effective contract | `_primitives/effective_inputs.py:286` `_spellings` ("Mirrors `render_click_params`", `:289`) | ownership, collisions, placement (`may_appear_at`) | value inputs only; sibling set = own value inputs |
| D5 | TUI / completion | `_cli/tui/cli_arg_parser.py:18` `parse_job_args` builds a `click.Command` per parse; `_cli/completions/data.py:77,102`, `_cli/tui/bar.py:227`, `_cli/tui/smart_bar_autocomplete.py:318,783`, `_cli/main.py:903`, `_cli/dispatch.py:731` render framework params to read spellings | bar parsing, hints, completion candidates, group-option help rows | D1 via `build_click_params_from_fields` |

The embedded application CLI uses a sixth reading: `CliAdapter` builds nested framework groups whose group parameters are rendered by D1 and deposited through a callback (`app/adapters/cli.py:432–453`; ADR-009 §11), so `walk_group_path` (D3) is never reached there.

Cold and warm commands compute D1's sibling set differently: cold `build_click_params` (`click_params.py:339`) passes every contract of the live signature plus config fields; warm `build_click_params_from_descriptor` (`:117`) passes `descriptor.config_fields`; D4 uses value inputs. A non-value parameter named `no_<x>` beside a bool `<x>` can therefore suppress `--no-<x>` on one path and not the others. Not executed here; the conformance gate (spec A13) must measure it cold and warm.

### 2. The Wave 1 findings are symptoms of the duplication

| Finding | Mechanism | Classification |
| --- | --- | --- |
| R1 grammar consumer / import boundary | D4 had to import D1's rule privately to stay in step; the anti-re-export test polices a mirror | Symptom. Disappears when the spelling rule has one owner both consume |
| R4 spelling divergence | D3 adds underscore forms, D1 renders only declared long, D4 re-derived both | Symptom of three spellers |
| R5 invented invocation-only flags | D3/D4 derive a spelling from the field name regardless of verdict | Symptom: spelling not taken from the declaration |
| R6 required marked bool rendered optional `False` | D1 encodes requiredness as framework attributes (`click_params.py:242`): a framework presence flag cannot be "required and absent" | Framework-induced: the framework resolves omission before preparation |
| Injected `no_cache` / cold–warm parity | three sibling sets (§1) | Symptom; needs measured witness |
| R2/R3 (identity, class field vs parameter) | ownership, not grammar | Isolated; repaired, and task 2.1 keeps the durable identity obligation |

The approved shape demands behavior D2 does not provide natively: R7-B "Preserve duplicate occurrences through parsing until checked; do not lose them by flattening early" (D2 keeps the last occurrence of a scalar), R7-A child-before-positional at dual nodes (`make_duality_group`, `click_params.py:969`, documents that a positional-bearing dual job shadows its subtree), and D27/D32 "parser does not short-circuit eligible missing" (D2 refuses a missing required option before preparation).

### 3. BEFORE and AFTER

BEFORE (semantic decisions in several places):

```text
argv ─► _cli/main.py ─► dispatch.walk_group_path ──(group flags, flat dict, last wins)──┐
          │                 └─ flag_grammar.flag_aliases (+underscore)                    │
          └─► create_job_click_command ─► Click parse (job flags: defaults, required, ◄──┘
                  └─ render_click_params ◄─ ParameterContract.cli     last wins) ─► RunRequest
app.run() ─► CliAdapter ─► nested click.Group (group params via callback) ─► same Click parse
TUI bar ─► parse_job_args ─► new click.Command per parse
completion / hints / help rows ─► build_click_params_from_fields ─► click.Parameter objects
effective_inputs._spellings ── mirrors render_click_params (no production caller yet)
```

AFTER (one grammar; the framework at the edge):

```text
catalog ─► GroupTrie + EffectiveContract + flag vocabulary ══ command grammar (C9) ══╗
                                                                                       ║
argv (func project/file door) ─► grammar scan ─► lossless parse ─► shared preparation ─► RunRequest
argv (embedded app) ─► framework group/command (C10 shell) ─► same grammar scan ─┘
TUI bar ─► same grammar scan (raw mode)          help / listing / completion / TUI hints / schema
builtins, plugin commands, caller-owned groups ─► framework parse (their own grammar)   ◄═ grammar metadata
```

Dependency direction after: `_types` (grammar vocabulary, parse record) ← `_primitives` (effective contract) ← `_cli`/`app.adapters` (scanner use, framework shell). The framework is imported only by `app/adapters/*` and `_cli` modules that host framework-authored commands.

### 4. Inventory — retain, consolidate, replace, retire

| Item | Disposition | Reason |
| --- | --- | --- |
| `GroupTrie`, `TrieNode`, `CommandNode` providers (`app/commands.py`) | Retain | Already the route authority for both doors |
| `ParameterContract`/`CliSpelling`, `FieldDescriptor`, `GroupOptionsSpec` | Retain | Declared spelling, arity and shape metadata |
| `EffectiveContract`, `may_appear_at`, `owner_of_spelling` (`_primitives/effective_inputs.py`) | Retain; becomes the production spelling/placement source | Ownership and placement already modelled |
| `flag_grammar` global tables, `negative_flag_for`, `value_required_takes_next` | Retain; host the one spelling rule | Already stdlib-only and importable by every layer |
| `walk_group_path` (`_cli/dispatch.py:679`) | Consolidate into the grammar scanner (continue past the leaf for job-own options; record occurrences instead of a flat dict) | Already a native arity-aware scanner |
| `flag_aliases`, `negative_aliases`, `match_group_flag` | Consolidate into one spelling function | Removes the underscore invention (decision G-1) |
| `_spellings` mirror | Retire | Replaced by the shared spelling function |
| `render_click_params` / `build_click_params*` | Replace for Functualize-owned commands by grammar help rows and a framework shell; retire if no consumer remains | Removes R6 and the three sibling sets |
| `_explicit_multiple` (`:175`), `make_duality_group` (`:969`) | Retire | Repeat and dual-node semantics move to the grammar |
| `parse_job_args` framework construction | Replace by grammar scan in raw mode | No per-keystroke framework objects |
| Completion/TUI/help-row framework rendering (§1 D5 list) | Replace by grammar metadata | CG-04: inspection without framework objects |
| `_request_builder.build_request` | Retain as the one request seam | Collector attachment (task 4.2) lands here |
| `NormalizingGroup`/`FallbackGroup`, `CliAdapter`, `app.cli_command` | Retain as framework shell | Public compatibility (C10) |
| Builtins, plugin framework commands | Retain unchanged | Externally authored grammar |

New pieces genuinely required: a frozen occurrence/parse record in `_types`; the scanner (an extension of `walk_group_path`, not a second parser); a framework command/group subclass that forwards argv to the scanner and renders help from grammar rows. Nothing else.

### 5. Approaches compared

| | A: continue approved Plan | B with framework parsing (callbacks emulate B7/B8/B13) | **B′ (recommended): B with the scan of C9 for Functualize-owned commands** | C: replace the framework wholesale |
| --- | --- | --- | --- | --- |
| Accidental complexity | Highest: every surface keeps its own renderer, D4 keeps mirroring D1 | High: render every scalar `multiple`, add typed-repeat callbacks, absent-sentinel defaults, a dual-node group subclass that defers positionals | Low: one scanner, one spelling rule; the framework only frames output | Out of scope for 0.5.0 |
| Reuse | All existing | All existing plus new callbacks | Trie, contracts, effective contract, walker, request builder, binder, resolver | — |
| Removed | Nothing | Little | §4 retire rows | — |
| Remaining framework workarounds | All of §2 | New ones added | Help formatting and usage framing only | — |
| Performance | Unchanged | Extra callbacks per option | Metadata paths stop building framework objects; must be measured, cold, warm and in-process | — |
| Compatibility risk | Low for code, high for semantics (R4–R6 recur) | Medium | Medium: usage-error wording (G-3), underscore group flags (G-1); mitigated by C10 witnesses | Unacceptable |
| Effort (estimate) | 5.2–5.5 as planned plus repeated R-class repairs | Similar to B′ plus callback test surface | About the same task count as Wave 5 today; review load drops because 5.3–5.5 become consumers | — |
| Future (graph queries, grammar validation, shell front ends, manifest, Rust front end) | Grammar lives in framework objects, not serializable | Same | Grammar is data that can be serialized later; nothing beyond 0.5.0 is built | — |

Option C is not recommended for 0.5.0 (public framework compatibility, release scope). B′ is C's mechanism confined to Functualize-owned commands inside B's direction, which is why it needs the reporter's choice (decision G-2).

### 6. Proposed consequences for the Plan (to be authored after Specify confirmation)

Verified from `tasks.md` `[F]` sets at `6c7c4563`: tasks 5.1–5.5 share no file with 6.1–6.3; 5.3 (`app/adapters/cli.py`, `click_params.py`, `lazy_command.py`), 5.4 (`_cli/tui/bar.py`, `smart_bar_autocomplete.py`, read-only `cli_arg_parser.py`) and 5.5 (`_cli/completions/data.py`, `flag_filtering.py`) are pairwise disjoint; today each depends on its predecessor only by chain (5.3→5.2, 5.4→5.3, 5.5→5.4, 6.1→5.5).

- **1.3** stays accepted-or-not on its own gates; the spelling rule moves to `flag_grammar` in a new early task, so `_spellings` and the R1 tripwire target change without reopening 1.3's repairs.
- **2.3/2.4** consume grammar metadata rather than rendering framework parameters; 2.4 drops its `click_params` read.
- **4.2** attaches the collector in `build_request` and the host call, not inside the framework callback that 5.x replaces (avoids rework).
- **5.1** file selection unchanged. **5.2** becomes the grammar task: shared spelling rule, scanner, lossless parse, both `func` doors switched. **5.3/5.4/5.5** depend only on 5.2 and can run as siblings (separate worktrees, rebase on push; each owns its tests).
- **6.1–6.3** depend on Wave 3 preparation and the Wave 4 checkpoint, not on grammar; they can run alongside Wave 5. **6.4** stays the single production cutover after 5.x, 6.3 and the Wave 4 checkpoint. The combined conformance gates and the final combined-head proof are unchanged.
- Repository rule: a later wave never starts while an earlier one has unchecked tasks, so this needs a re-cut wave list (for example one wave holding the 5.2→{5.3,5.4,5.5} chain and the 6.1→6.2→6.3 chain, with 6.4 alone after it) in the Plan revision.

### 7. Conformance obligations added

- Expected parses written from spec and shape (A13), never from current output; the current framework behavior is a compatibility oracle only for C10 rows.
- Per surface: `func` project door, file door, embedded application eager and warm, TUI bar raw/strict, completion, help, published schema.
- Red/restore (A14): add a spelling at one surface; restore last-wins; inject a default before preparation; render a marked bool optional; let a positional consume a child; let the framework refuse an eligible omission; build a framework object during completion.
- Performance: cold `func --version`, warm `func <group> <job> --help`, completion latency and an in-process `app.execute` measured before and after the grammar task; a regression needs a disclosed number and a decision.
