## Spec — one job, one identity, through every door

**Phase:** Specify confirmed. The member confirmed revision 1 at `8a392379661dcaffc1639627aa39282275e2a5e0` in issue comment `01a23a6f-1ad3-7202-81c3-a390d99dbcb5` (2026-12-03T05:44:49Z) and included AC-12 in comment `01a23a6f-ede9-78f2-9a0b-971849d3ca13` (2026-12-03T05:45:43Z). This header records the gate; the confirmed behavior is unchanged.

**Shape:** `shape.md` at `f2155c0010861ac7cfb9c80721e8bb9584f60b26` (revision 3). The member approved it at that SHA on 2026-12-03. The issue's `Shape state` is `approved`, and the reporter's approval comment is the deciding record. This spec states behaviour and acceptance only. `plan.md` decides the mechanism.

### Alignment

Every shape §7 **binding** item is carried verbatim:

- `identity(fn)` steps 1–3 and `site(fn)` as written in shape §5;
- `site` reads descriptor fields only, and is correct for lazy and materialized descriptors;
- module name is not part of `site`; the resolved path is;
- the same rule for the target, the script door's peers, and the `invoke(fn)` lazy fallback (D1 accepted);
- the `invoke(fn)` lazy fallback:
  - a site pass first;
  - a module + qualname pass only for lazy entries with no filesystem source (`_PROVENANCE_MARKERS`);
  - the existing `AmbiguousJobError` in both passes;
  - no module-name fallback after a site miss;
- canonical name = discovery's name for the function in its own file (declared group + `normalize_name`);
- collision name = `normalize_name(<file stem>.<canonical>)`, and the collision env prefix stays file-qualified (`DEPLOY_DEPLOY_`);
- the script door accepts every spelling `resolve_name` accepts for the file's own jobs;
- unchanged: the listing output of `func <file.py>`, the unknown-function message, and the two CLI refusals in UC-7;
- no alias or migration for values stored under an old name (`deploy.deploy`, `ship_by_string`).

The shape's **provisional** items (where `identity` and `site` live, their names, the parity test's file name) are left to Plan.

**In scope** (shape §8, the per-cell table in §11):

- the script door's identity: target, peers, spelling;
- the `invoke(fn)` lazy fallback;
- the G8 parity matrix with its Wave 0;
- the G9 entry-point regression;
- removing PR #154's xfail on the Bitwarden journey (the PR's own change; this feature only makes it pass);
- correcting the four documents that describe the script door as bypassing the project (research R1), and the `invoke(fn)` sentence (research R8).

**Out of scope:**

- MCH-333 (missing secret in a non-TTY run);
- reaching a class job's method through the script door (MCH-343; G8 carries it as a strict xfail);
- the CLI refusals for a dotted name and a bare last segment;
- `<stem>` qualification being non-unique across directories;
- any plugin code;
- discovery, the cache format, `FunctualizeApp`'s public API and the vault format;
- project-door dispatch, aliases and group navigation.

### 1. Problem

One job function gets different names depending on how it is reached. The name decides the config section, the environment variables, the vault entry, the run record and what `rc.name` reports. Measured at `6699d442`, and the `src/` tree is unchanged at master `13e80ffc`:

- the script door file-qualifies every job the surrounding project already discovered (`deploy.deploy`, `deploy.ship_by_string`);
- outside a project it uses the raw Python spelling (`ship_by_string`, `make_thing`);
- it drops a declared group (`decorated.rotate_keys` for `ops.rotate-keys`, and `provision_db` for `infra.provision-db`);
- it refuses the canonical spelling (`Function 'ship-by-string' not found`);
- in a colliding file, `invoke(fn)` either fails (cold cache) or runs a **different file's** job (warm cache).

The full measured table is in shape §3.

### 2. Premises, verified

| # | Claim | Command | Result |
| --- | --- | --- | --- |
| P1 | `src/` is unchanged between the shape's measurement base and today's master | `git diff --stat 6699d442 13e80ffc -- src` | empty |
| P2 | Exactly one site produces a stem-qualified job name | `rg -n 'stem\}\.\{' src` | 1 hit: `src/functualize/_cli/main.py:1886` |
| P3 | The script door's only name resolution is `import_job` | `rg -n '\bimport_job\(' src plugins --glob '!**/tests/**'` | definition `app/utils.py:549`; callers `_cli/main.py:1756`, `:1760` |
| P4 | Peer registration has one caller | `rg -n '_register_single_file_peers' src` | definition `main.py:1654`; one call `main.py:1857` |
| P5 | The script door has one entry | `rg -n '_handle_single_file\(' src` | definition `main.py:1698`; one call `main.py:2278` |
| P6 | Two `_resolve_job_name` exist, and only `WiredInvoke`'s has the lazy fallback | `rg -n 'def _resolve_job_name' src`; read `invoke.py:262-288`, `:706-753` | `Invoke` (`:262`) has identity / `__wrapped__` only; `WiredInvoke` (`:706`) adds the fallback at `:733-753` |
| P7 | The no-filesystem-source markers are defined once, and repeated inline once | `rg -n '_PROVENANCE_MARKERS\|"<entry_point>"\|"<dynamic>"' src` | defined `_discovery/collisions.py:203`; inline `_discovery/lazy_wrapper.py:95` |
| P8 | G9 is green today | `WiredInvoke._resolve_job_name` driven with one, then two, `LazyJobFunction` entries at `source_file="<entry_point>"` (shape §11) | one entry → `ep-job`, not materialized; two → `AmbiguousJobError` |
| P9 | The existing collision test asserts no qualified name string | `rg -n 'hello\.greet' tests/cli/test_single_file_name_collision.py` (the only `hello.` hits are the file name `scripts/hello.py`) | empty; its tests remain valid |
| P10 | The reference parity harnesses exist | `ls tests/surfaces/_parity_project.py tests/surfaces/_parity_probe.py tests/surfaces/test_parameter_surface_parity.py tests/group_options/test_combination_matrix.py tests/plugins/test_three_doors_agree.py tests/integration/test_surface_feature_matrix.py tests/config/test_env_name_rule_parity.py` | all 7 present (195 / 191 / 844 / 545 / 225 / 676 / 98 lines) |

### 3. Prior art

- `docs/guides/jobs-discovery.md:30-55` already states the rule this feature enforces at one more door: "That is normalization, not aliasing: there is one name, and you cannot miss it by writing it the way Python spells it." The script door is the one consumer of names that does not use `resolve_name` (research R3). This spec contradicts no ADR or guide.
- `CHANGELOG.md:38` and `docs/guides/jobs-discovery.md:217-218` claim injection works the same through `func file.py job` and `func job`. This feature makes that claim true for identity too (research R2).
- Four documents describe single-file mode as bypassing the project (research R1). The code discovers the project deliberately (`main.py:1787-1834`). This spec **keeps** that behaviour and corrects the documents. It is the opposite of a silent contradiction: the prose is wrong, and it is fixed here.
- `claim_order` (`_discovery/collisions.py:58-78`) already orders claimants by source file and Python name (research R4). The definition site this spec relies on is not a new concept.
- `.spec/CONSTITUTION.md` → *Pre-Release Stance* ("No backward compatibility obligation") covers the decision not to migrate old names.

### 4. User stories

- **US-1** (shape UC-1). As a developer in a project, I run `func jobs/needs.py push_release` (or `push-release`), and get the same job, config and environment variables as `func push-release`.
- **US-2** (UC-2). As an operator who ran `func builtin vault sync` in the project, I run the job through the script door and the synced value is read.
- **US-3** (UC-3). As an author of a grouped job, I run its file directly and it keeps its group, inside a project or not.
- **US-4** (UC-4). As a developer with a scratch file that redefines a project job, I run it and it never receives the project job's secrets, and never runs the project job's code, including through `invoke(fn)`.
- **US-5** (UC-5). As a developer, I reach a job file through a symlink or a `..` path and it is the same job.
- **US-6** (UC-6). As CI, I run one parity matrix that proves every door agrees, cold and warm.
- **US-7** (G9). As a plugin author whose job is registered from an entry point, `invoke(my_function)` still finds it, as it does today.

### 5. Behaviour

Terms: *the script door* is `func <file.py> <job>` and `func <file.py>` with a PEP 723 `[tool.functualize] job`. *A project discovers a file* when the file lies in a jobs directory of the project found from the working directory.

- **B1 — One identity.** Every run of a job function takes the name `identity(fn)` from shape §5:
  1. the registered name of a job defined at the same site;
  2. else the function's canonical name;
  3. else, when the canonical name belongs to a different site, `normalize_name(<file stem>.<canonical>)`.

  It is independent of door, working directory, spelling typed, path form (relative, `..`, symlink) and discovery-cache state.
- **B2 — Every observable agrees.** These all carry the B1 name:
  - the registry key and `rc.name`;
  - the run record and the `--emit-format json` job name;
  - the validation panel title;
  - the environment hint, and the variable that actually resolves;
  - the config section read;
  - the vault entry read, and the key `vault sync` writes;
  - fingerprint, freshness and history keys;
  - hook and event `job_name`;
  - the `builtin info` name, and completion.
- **B3 — Canonical name.** The canonical name is the name discovery gives the function from its own file: the declared group (`@job(group=)`, `JOB_GROUP`, a class job's group) joined to the function or method name, normalized (`ship_by_string` → `ship-by-string`, `name_` → `name`, `provision_db` in a `JOB_GROUP = "infra"` file → `infra.provision-db`). A project's directory-derived groups apply only when the project discovers the file.
- **B4 — Spelling.** The script door accepts every spelling `resolve_name` accepts for the file's own jobs: the Python name, the canonical name, camel case. An unknown name keeps today's `Error: Function '<x>' not found in module '<path>'`. Typing a different spelling never changes the identity.
- **B5 — Collision.** A job whose canonical name is held by a job defined at a different site runs under its qualified name. It runs its own code. Its env prefix and config section are the qualified name's (`DEPLOY_DEPLOY_<FIELD>`). It never reads the other job's variables, section or vault entry.
- **B6 — Peers and `invoke(fn)`.** Within a script-door run, every public function of the file resolves by B1. So `invoke(<a function of this file>)` runs that function, under its B1 name, cold and warm. `invoke(fn)` against an unmaterialized registration matches by site. It falls back to module + qualname only for registrations with no filesystem source (entry-point and dynamic markers), never after a site miss on a registration that has a real file. More than one match in either pass is the existing `AmbiguousJobError`. No match is the existing `JobNotFoundError`.
- **B7 — Project discovery from the script door.** The script door keeps discovering the project from the working directory, exactly as today (config-declared directories kept, the implicit working directory dropped). That is how step 1 of B1 finds a registered job. The documents that say otherwise are corrected (AC-12).
- **B8 — Unchanged.** These are byte-for-byte as today:
  - the `func <file.py>` listing;
  - the unknown-function message;
  - `func infra.provision-db` → `'infra.provision-db' crosses a group; navigate groups with spaces: func infra provision-db`;
  - `func provision-db` → `Unknown command 'provision-db'.`;
  - every project-door spelling and alias;
  - the target's own code running in a collision (the four tests in `tests/cli/test_single_file_name_collision.py`).
- **B9 — No migration.** Values stored under a name that changes (`deploy.deploy`, `ship_by_string`, `provision_db`) are not read under the new name. The user re-syncs.

### 6. Acceptance criteria

Each criterion is a gate. Its **Today** column was observed at `6699d442` with the scratch harness in shape §3: the real `func` in a subprocess, a private `HOME` and all of `XDG_*`, the cache cleared, then each command run cold and warm. **Expected** is what the feature must produce on both runs. The matrix form of AC-1 to AC-10 is AC-11 (G8).

| AC | Gate (cwd · command) | Today | Expected |
| --- | --- | --- | --- |
| AC-1 | `p` · `func jobs/deploy.py deploy` / `func deploy` | `deploy.deploy` / `deploy` | `deploy` / `deploy` (G1) |
| AC-2 | `p` · `func jobs/deploy.py ship_by_string` | `deploy.ship_by_string` | `ship-by-string`, child `deploy` (G1) |
| AC-3 | `p` · `func jobs/deploy.py ship-by-string`, and `shipByString` | `Function 'ship-by-string' not found` | `ship-by-string` (B4) |
| AC-4 | parent · `func p/jobs/deploy.py ship_by_string`; `p/sub` · `func ../jobs/deploy.py ship_by_string`; `elsewhere` · `func linked.py ship_by_string`; `p` · `func ../elsewhere/linked.py ship_by_string` | `ship_by_string`, `deploy.ship_by_string`, `ship_by_string`, `deploy.ship_by_string` | `ship-by-string` in all four (G2, UC-5) |
| AC-5 | `p` · `func jobs/deploy.py name_`; `loose` · `func tool_kit.py make_thing`; `p` · `func scripts/entry.py` | `deploy.name_`, `make_thing`, `ship_it` | `name`, `make-thing`, `ship-it` |
| AC-6 | `p` · `func jobs/decorated.py rotate_keys`; parent · `func p/jobs/infra.py provision_db` | `decorated.rotate_keys`, `provision_db` | `ops.rotate-keys`, `infra.provision-db` (UC-3) |
| AC-7 | `p` · `PUSH_RELEASE_API_KEY=k1 func jobs/needs.py push_release` | panel `needs.push_release`, hint `NEEDS_PUSH_RELEASE_<FIELD>`, `k1` not read | runs as `push-release` with `k1` (UC-1) |
| AC-8 | `p` · `func scripts/deploy.py deploy`; `p` · `func scripts/copy_of_deploy.py ship_by_string` | `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`, the script's own code; `copy_of_deploy.ship_by_string` | `deploy.deploy` / `DEPLOY_DEPLOY_<FIELD>`, the script's own code; `copy-of-deploy.ship-by-string` (G3, B5) |
| AC-9 | `p` · `func scripts/deploy.py ship_by_ref`; `func scripts/copy_of_deploy.py ship_by_ref` | cold `JobNotFoundError`; warm runs the **project's** `deploy`; copy: `JobNotFoundError` | the file's own `deploy` runs, as `deploy.deploy` / `copy-of-deploy.deploy`, cold and warm (B6) |
| AC-10 | G9: a still-lazy entry-point registration, `invoke(imported_fn)`; then two such registrations | resolves, not materialized; `AmbiguousJobError` | unchanged (B6, US-7) |
| AC-11 | **G8**: the job-identity parity matrix, shape §11 (doors × conditions × observables), one comparison over the matrix, cold and warm | not built | every cell green, a refusal asserted by its text, unreachable with a reason, or a strict xfail naming a filed issue. Wave 0 builds it and runs it on the unfixed base first (shape §11 *Wave 0 rule*) |
| AC-12 | The documents: `docs/cli/modes.md:9`, `docs/guides/modes.md:11`, `contributor/architecture/developer-modes.md:16,36,173`, `docs/guides/configuration.md:140` | describe the script door as bypassing the project; describe the fallback as module/qualname only | describe B7 and B6. The `CHANGELOG.md` Unreleased section gains one entry, naming the renamed identities (B9) and the grouped-job env-prefix change |
| AC-13 | PR #154 · `uv run pytest plugins/credentials/functualize-secrets-bitwarden/tests/test_journey_pairs.py -k single_file_mode --runxfail -q`, on a branch carrying this fix | fails: `Missing required value 'token' … DEPLOY_DEPLOY_TOKEN` | passes (G4, UC-2) |
| AC-14 | B8 regressions: the `func jobs/deploy.py` listing; `func jobs/deploy.py no_such_job`; `func infra.provision-db`; `func provision-db`; `tests/cli/test_single_file_name_collision.py` | as listed in B8 | byte-identical |

**Sabotage** (shape §11, binding). Each must turn the named rows red:

| | Sabotage | Turns red |
| --- | --- | --- |
| S1 | object identity | AC-1, AC-2, and every in-project script-door row of AC-11 |
| S2 | function-to-function comparison | the warm runs of AC-1 / AC-2 |
| S3 | `run_name = function_name` | AC-2, AC-4, AC-5, AC-6 |
| S4 | no `resolve_name` at the script door | AC-3 |
| S5 | a real-file lazy entry falls through to module matching | `test_real_file_lazy_entry_never_falls_to_module_pass` (both execution suites): passes intact; red when the site-miss guard is removed |
| S6 | skip-if-taken peer registration | AC-9 cold |
| S7 | a site-only fallback | AC-10 |

### 7. Non-functional

- No pytest command may be expected to exceed the 600 s tool-call cap (test-tiers). The subprocess half of AC-11 is split across files, or marked for the full leg. No cell is dropped (shape R4).
- Every subprocess sets `HOME` and every `XDG_*` root (AGENTS.md).
- No new public API surface beyond what `contracts.md` names.


## Change-control addendum — file-scoped registered job paths (proposed, 2026-12-06)

The maintainer requires MCH-343 to integrate into this feature before master merge, and requested the shape account for grouped and nested module functions. The parent completed implementation at `c75009a5e644d44666f257e6e0cffce2ad7124bd` is a historical checkpoint, not final combined acceptance. The child shape at `.spec/features/script-class-job-door/shape.md` revision 2 defines the proposed additional behavior. This addendum records the proposed delta; it does not authorize production edits, reopen completed tasks or change the original baseline.

| Parent contract | Combined-branch disposition after child approval |
| --- | --- |
| B1–B3/B5–B7, site identity, canonical/qualified names, peers, cold/warm, CWD project context | Preserved. File scope restricts selection, not project registry or config. Apply owner_class site identity and normal class materialization. |
| B4 spelling | Replace inconsistent file-only shorthand/dotted/raw-Python aliases with the same canonical registered path grammar as project mode; root jobs, PEP fixed-entry argv and programmatic references remain. No project dotted-name acceptance change. |
| Scope exclusion: class method script route | Superseded only by approved child scope; grouped/nested module and class navigation are child-owned. |
| B8 and AC14 file listing byte-identical | Superseded for file listing/help/completion and retired selector behavior: canonical hierarchy, actionable refusal, no execution. Preserve unrelated project dotted/bare refusals, collision and PEP behavior. |
| AC11 G8 C-01 strict xfail | Keep historical baseline. Child must promote explicit file + pg + start-up to green, retain bare-method refusal as a named test, and extend grouped/nested paths; preserve old evidence but replace retired successful selector obligations with canonical success and refusal witnesses. |
| AC11 expanded oracle | Add sparse child-owned witnesses for mixed/class/nested cases, collision, argv precedence, group options, help/list/completion, actual config/env/vault values, cold/warm and source ownership. Baseline new cases separately against pinned parent checkpoint; combined results recorded separately. |
| AC13 Bitwarden | Re-run disposable integration with combined core and current plugin branch; plugin owner removes its strict xfail only after proof. |
| G9 and seven import contracts | Remain binding; no CLI-to-internal imports or accidental public API changes. |

The child native Specify/Plan must establish an authorized graph and precise affected file scopes, including any compatibility escape syntax, before Execute. No parent graph/checkbox edits are authorized by this draft. Previous parent sabotage evidence remains historical and affected sabotage/quality gates must be refreshed at the combined head. Independent review and QA, exact-head merge approval, full combined CI and the two-push durable migration/artifact cleanup sequence remain mandatory. Do not merge the parent or trigger downstream completion until this child is integrated and the combined gates pass.


### Cross-surface acceptance delta (proposed; child shape revision 3)

G8's existing axis witnesses establish marginal coverage, not grouped/class interactions across distinct resolver families. Preserve the c75009a5 checkpoint and existing evidence; combined acceptance requires the interaction obligations in child shape §11a (commit 115618306b591fc9b266ce55bd3e9d6ddb714793). In particular, the parent D-01–13 controls predominantly execute the ungrouped deploy job, and C-01/C-02 cover only class CLI access. Probe grouped callable serialization via _ref_name (Deps/call, Step, FromJob, FromStep), live/wrapped/lazy Invoke, class materialization, adapters and project/file composition on exact combined head. Distinguish actual execution from registry metadata and SmartBar candidate visibility; verify child lineage, all parallel results and terminal adapter statuses. Map existing feature-specific tests to the obligations when they suffice. Add only missing sparse witnesses, with isolated retrospective baseline, concrete unsupported reasons and reporter review for genuine out-of-scope defects. No new file selector in non-CLI APIs and no claim of unsupported JobStep syntax. Native child Specify/Plan must define exact task scope and graph before execution. No changes to parent historical tasks, baseline or production code are authorized by this draft.


### Revision 4 alignment — canonical-only and grouping precedence (proposed combined change control)

Member decision MCH-343 comment 01a24c20-6c4f-75ac-859b-d42738fd98af removes inconsistent legacy file selectors by 0.5.0. See [child shape revision 4](https://github.com/raicing-ai/functualize/blob/21cd992f74dca1df50b2c08f560696900b6dee11/.spec/features/script-class-job-door/shape.md), §1 and §11b. The module JOB_GROUP is a default namespace; explicit decorator group is an absolute override, bare class contributes its normalized class segment, conflicting method group refuses. All 18 function/class grouping combinations require project/file × cold/warm (72 actual execution observations) with independent identity/path/source/owner/result/config/status expectations, plus representative env/vault evidence and negative tests. Preserve custom providers/transforms, class-config and GroupOptions address semantics and §11a sparse composition/adapter obligations. No legacy fallback or escape syntax. Preserve historical parent evidence and approval until formal combined change control; no production or task execution authorized.


### Revision 5 alignment — nested group/job duality

[Child shape §11c](https://github.com/raicing-ai/functualize/blob/b77f51ad400e08631020d1fe4c7dbbea207e82f2/.spec/features/script-class-job-door/shape.md) adds the deploy / deploy.app / deploy.app.web full surface fixture and N01–N08 obligations. Valid dual nodes are not duplicate-job collisions: preserve existing project group-navigation priority; file-scoped navigation uses file-owned tree, exact registered-name execution APIs retain all payloads. Job and group may share the textual TOML section but env and vault scopes distinguish them; separate group/leaf options and no implicit propagation. Preserve historic evidence and unrelated behavior. Record current embedded/TUI divergence rather than inventing support. Formal revised child approval does not approve Specify/Plan or Execute.


### Revision 6 alignment — readiness and effective input contract

[Child shape §11d](https://github.com/raicing-ai/functualize/blob/8667e8312d5df5c6561e9a912288ff42c737f95b/.spec/features/script-class-job-door/shape.md) supersedes revision 5's group-first UX and flag shadowing. Canonical selected path, unique owners including aliases, consumed group flags anywhere after declaration through end, terminal dual job executes when ready, incomplete dual reports error+combined help, explicit help never runs, children independent of ancestor payload inputs. Preserve explicit exact-name adapters and request semantics, additive shared preparation findings separate from runtime preflight. D01–D19 obligations and changelog/migration apply; §11d remaining narrow decisions require resolution before affected implementation. Historical evidence retained; no Execute/merge approval.


### Revision 7 alignment — approved refinements

[Child shape revision 7](https://github.com/raicing-ai/functualize/blob/18f384a21c0bdc70f3584487c311802ff872b1d5/.spec/features/script-class-job-door/shape.md) binds R7-A positional child precedence and literal -- boundary, R7-B identical typed scalar repeats accepted/conflicting repeats refused, R7-C consumed off-path GroupOptions accepted after the selected job, unique input ownership and original scope preserved. D20–D22 mandatory. Interactive missing-input prompting alone remains open; do not infer approval. Non-interactive failures and side-effect-free help/readiness remain binding. Historical evidence retained; no Execute/merge approval.


### Revision 8 alignment — approved input collection policy

[Child shape revision 8, §11e](https://github.com/raicing-ai/functualize/blob/21e570c4f37d91585ac871334f38a5683bc6c47e/.spec/features/script-class-job-door/shape.md) binds explicit PromptIfMissing opt-in, orthogonal metadata, typed codecs, complete compatibility/type/site/source/surface/workflow tables, preparation before graph/effect-attempt, authorized context propagation, no implicit Gate, replay and redaction. D23–D32 mandatory. The prior open prompting decision is settled; old T45 implicit behavior is retrospective evidence, not a target. Preserve all approved revision 7 decisions and scope. Native Specify/Plan pins details; no Execute/merge approval.
