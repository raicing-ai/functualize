## Plan — one job identity through every door

**Workflow:** repository-native `/agentic-plan`, after confirmed Specify. **State:** architecture settled; execution awaits task review. No production change is authorized by this artifact alone.

## Alignment

The shape is `shape.md` revision 3 at `f2155c0010861ac7cfb9c80721e8bb9584f60b26`; reporter approval is issue comment `01a23947-3f08-7c04-9a64-efc3904ce217`. The reporter confirmed `spec.md`/`contracts.md` at `8a392379661dcaffc1639627aa39282275e2a5e0` in comment `01a23a6f-1ad3-7202-81c3-a390d99dbcb5`, and included AC-12 in comment `01a23a6f-ede9-78f2-9a0b-971849d3ca13`. The spec header records these gates without changing the confirmed behavior.

**In scope, in the shape's words:** “the script door's identity: target, peers, spelling”; “the `invoke(fn)` lazy fallback”; “the G8 parity matrix with its Wave 0”; “the G9 entry-point regression”; “correcting the four documents that describe the script door as bypassing the project” and the `invoke(fn)` sentence (spec §Alignment/AC-12). The Bitwarden journey on PR #154 loses its strict xfail in that PR after core passes. The `[Unreleased]` changelog names the renamed identities and grouped-job env-prefix change.

**Out of scope, in the shape's words:** “MCH-333 stays out”; “No plugin code changes”; “Discovery, the cache format, `FunctualizeApp`'s public API and the vault format are not changed”; “The CLI's project-door dispatch, aliases and group navigation are not changed”; class/subject-method jobs through the script door remain MCH-343's strict xfail; the two CLI refusals stay refusals; directory-unique qualification and migration of old vault keys stay out (shape §8). This plan does not reopen D1 or the `invoke(fn)` fallback rule.

## Architecture evidence and decision

The live code at this branch's confirmed base has `_cli/main.py::_handle_single_file` importing the target with `app/utils.py::import_job`, whose `getattr(module, function_name)` cannot resolve canonical/camel spelling. `_handle_single_file` then calls `auto_discover(cwd)`, builds `FunctualizeApp`, and compares `existing.function is target_fn` at `main.py:1883`; a warm descriptor may have no function. `_register_single_file_peers` at `main.py:1654` skips a peer whenever its name is occupied. `WiredInvoke._resolve_job_name` at `_engine/capabilities/invoke.py:706` falls back to module/qualname for every lazy entry, so two real files named `deploy.py` can be confused. `JobDescriptor` already carries `source_file`, `python_name`, `owner_class`, and canonical `name`; `_discovery/collisions.py::claim_order` proves the tuple of source and Python identity is a discovery concept. `_types/naming.py::resolve_name` is the established spelling rule. `app/core.py::get_jobs()` exposes descriptors to the CLI without crossing its import boundary.

Prose retrieval (`zg` over this exact checkout, 972 files) found `contributor/architecture/developer-modes.md` and `docs/cli/modes.md` describing the script door incorrectly, and `contributor/architecture/dependency-graph.md` explaining why shared naming sits below the peer layers. Serena found the callable and descriptor surfaces above; references to `import_job` are in `_cli/main.py`, `tests/test_import_job.py`, and `tests/cli/test_enum_parameter_roundtrip.py`. References to `WiredInvoke._resolve_job_name` include `__call__`, `schema`, parallel execution, `tests/execution/test_get_job_fallback.py`, and `test_lazy_materialization.py`. Graphify's directional neighbors showed `_run_cli → _handle_single_file → import_job/auto_discover/FunctualizeApp/_register_single_file_peers/click_params` and callers of `resolve_name` in discovery, engine and public utils. Its graph names commit `2269b8d3`, unavailable in this checkout, and its `_handle_single_file` line numbers are stale; paths and direction were checked against current code, not taken as line evidence. `uv run lint-imports` on the unmodified source reports **7 kept, 0 broken**.

**Decision:** one stateless foundation helper owns definition-site comparison, source-marker classification and the identity decision over descriptors. Put it in `src/functualize/_primitives/job_identity.py`, next to existing cross-layer utilities. It accepts a callable, canonical name, file path and descriptor sequence; it returns an existing descriptor's registered name on site equality, the canonical name if free, or `normalize_name(<stem>.<canonical>)` on a genuine collision. It must not import `_discovery`, `_engine`, `_app`, public folders or CLI. Resolve a path before comparing sites; obtain the target's defining file from the unwrapped code object and its qualname/owner, while a descriptor's side reads only `source_file/python_name/owner_class` (never `.function`). A marker or empty source is not a filesystem site. Move the one `_PROVENANCE_MARKERS` set from `_discovery/collisions.py` into this helper and have discovery import it; do not introduce a second literal list. Make `claim_order` use the shared descriptor-site projection while preserving its existing claimant order and collision tests. If the projection changes ordering in the existing tests, preserve the order with a separate sort projection over the same fields, not a second identity rule.

The script-door orchestration stays in `_cli/main.py`. `app/utils.py` exposes a narrow CLI-facing facade for canonical name and identity lookup using the shared helper and existing discovery naming policy. It is an internal convenience in a public package, not an added documented job-author API or a changed `FunctualizeApp` method. Resolve a typed or PEP 723 job against **only that imported file's public jobs** with the existing `resolve_name`, mapping back to the Python attribute; preserve the old listing and unknown-function text. Snapshot discovered descriptors before any dynamic registration. For target and each peer, decide identity from that snapshot; when the site already owns the registered descriptor, reuse its registered name/function rather than register a duplicate. For a different-site collision, register the named file's callable under the qualified canonical identity; do not skip a colliding peer. Keep the project's declared-directory discovery and the implicit-CWD filter as they are.

`WiredInvoke` keeps its live identity/`__wrapped__` checks first. Its lazy fallback then matches real-file entries by the shared descriptor-site predicate and raises the existing ambiguity error on multiple matches. Only if that pass has no match does module/qualname compare *source-less* lazy entries. A real-file miss cannot enter the legacy comparison. Read the descriptor through the engine host's existing `get_descriptor` seam (`WiredInvoke.schema` already does this); do not add `source_file` to `RegisteredJob` or materialize for lookup. The standalone `Invoke` resolver has no lazy fallback and remains unchanged.

This changes the minimum three decision points rather than adding an alias layer or changing vault/config storage. The existing run name then flows through `create_job_click_command` into engine, config, vault and observables without per-surface rewrites.

## BEFORE — paths, axes and dependency direction

```text
PUBLIC audience / facade:
  src/functualize/app/utils.py [public] → src/functualize/_config/project_dirs.py [peer config]
      import_job uses getattr(raw spelling); auto_discover finds the project
  src/functualize/app/core.py [public] → src/functualize/_app/impl.py [composition]
  src/functualize/app/adapters/click_params.py [public] → RunRequest
INTERNAL audience / delivery:
  src/functualize/_cli/main.py [delivery]
      → src/functualize/_cli/pep723.py [delivery]
      → src/functualize/_cli/config.py [delivery]
      → src/functualize/app/utils.py [public boundary]
      → src/functualize/app/core.py [public boundary]
      → src/functualize/app/adapters/click_params.py [public boundary]
      target compares existing.function is target_fn; peers skip occupied names
INTERNAL audience / composition and peer layers:
  src/functualize/_app/impl.py [composition] ↔ src/functualize/_app/boot.py [composition]
      impl.py → src/functualize/_engine/capabilities/invoke.py [peer engine]
      boot.py → src/functualize/_discovery/registry.py [peer discovery]
      boot.py → src/functualize/_engine/executor.py [peer engine]
  src/functualize/_discovery/registry.py [peer discovery]
      → src/functualize/_discovery/providers.py [same peer]
  src/functualize/_discovery/providers.py [peer discovery]
      → src/functualize/_discovery/sync.py [same peer]
      → src/functualize/_discovery/lazy_wrapper.py [same peer]
      → src/functualize/_discovery/collisions.py [same peer]
  src/functualize/_discovery/sync.py [peer discovery]
      → src/functualize/_discovery/naming.py [same peer]
      → src/functualize/_types/descriptors.py [foundation]
  src/functualize/_discovery/collisions.py [peer discovery]
      → src/functualize/_types/descriptors.py [foundation]
  src/functualize/_discovery/lazy_wrapper.py [peer discovery]
      → src/functualize/_types/descriptors.py [foundation]
  src/functualize/_engine/capabilities/invoke.py [peer engine]
      → src/functualize/_types/descriptors.py [foundation]
      lazy fallback compares module/qualname
INTERNAL audience / foundation:
  src/functualize/_types/naming.py [foundation] ← discovery, engine, app/utils
  src/functualize/_types/descriptors.py [foundation] ← discovery, engine, app/core
```

Arrows are imports/calls from left operand to right operand. `app/` is the *public-audience* facade and may reach internals; `_cli/` is internal by audience but a delivery layer, so its only crossing is **to public `app/`**. `_app/` composes peers; `_discovery` and `_engine` do not import each other. The defect is a duplicated decision inside delivery and engine, not a violating import.

## AFTER — paths, axes and dependency direction

```text
PUBLIC audience / facade:
  src/functualize/app/utils.py [public]
      → src/functualize/_primitives/job_identity.py [foundation]
      → src/functualize/_discovery/naming.py [peer discovery]
      → src/functualize/_types/naming.py [foundation]
  src/functualize/app/core.py [public] → src/functualize/_app/impl.py [composition]
  src/functualize/app/adapters/click_params.py [public] → RunRequest
INTERNAL audience / delivery:
  src/functualize/_cli/main.py [delivery]
      → src/functualize/_cli/pep723.py [delivery]
      → src/functualize/_cli/config.py [delivery]
      → src/functualize/app/utils.py [public boundary: shared name/site decision]
      → src/functualize/app/core.py [public boundary: descriptor snapshot]
      → src/functualize/app/adapters/click_params.py [public boundary]
INTERNAL audience / composition and peer layers:
  src/functualize/_app/impl.py [composition] ↔ src/functualize/_app/boot.py [composition]
      impl.py → src/functualize/_engine/capabilities/invoke.py [peer engine]
      boot.py → src/functualize/_discovery/registry.py [peer discovery]
      boot.py → src/functualize/_engine/executor.py [peer engine]
  src/functualize/_discovery/registry.py [peer discovery]
      → src/functualize/_discovery/providers.py [same peer]
  src/functualize/_discovery/providers.py [peer discovery]
      → src/functualize/_discovery/sync.py [same peer]
      → src/functualize/_discovery/lazy_wrapper.py [same peer]
      → src/functualize/_discovery/collisions.py [same peer]
  src/functualize/_discovery/sync.py [peer discovery]
      → src/functualize/_discovery/naming.py [same peer]
      → src/functualize/_types/descriptors.py [foundation]
  src/functualize/_discovery/collisions.py [peer discovery]
      → src/functualize/_primitives/job_identity.py [foundation: site, markers]
  src/functualize/_discovery/lazy_wrapper.py [peer discovery]
      → src/functualize/_types/descriptors.py [foundation]
  src/functualize/_engine/capabilities/invoke.py [peer engine]
      → src/functualize/_primitives/job_identity.py [foundation: lazy site]
      → src/functualize/_types/descriptors.py [foundation: host descriptor]
INTERNAL audience / foundation:
  src/functualize/_primitives/job_identity.py [foundation]
      → src/functualize/_types/naming.py [lower foundation]
      → src/functualize/_types/descriptors.py [lower foundation]
  src/functualize/_types/naming.py [foundation] → stdlib only
  src/functualize/_types/descriptors.py [foundation] → stdlib only
```

Boundary audit against **all seven** `pyproject.toml` import-linter contracts: (1) `_discovery` and `_engine` remain independent peers, each pointing down to `_primitives`; (2) `_events` receives no new edge; (3) `_primitives` imports only `_types`/stdlib; (4) `_types` remains stdlib-only; (5) internal packages never import public `app/`; (6) `_cli` reaches shared logic through public `app/utils.py`, never `_primitives` directly; (7) `app/adapters/click_params.py` still receives a run name and never imports `_engine`. Neither axis is collapsed. Re-run `uv run lint-imports` after implementation; the baseline is 7/7 kept.

## Surviving smells

- **Long Method** — `_cli/main.py::_handle_single_file` is already about 220 lines (`1698–1918`) and still coordinates PEP 723, loading, project discovery and Click execution. Extract only the name decision into the public facade; a broader CLI decomposition would widen this confirmed feature. Maintainer review: **no**, because the new branch is smaller and G8 exercises its paths.
- **Middle Man** — `app/utils.py` forwards a narrow identity operation to `_primitives/job_identity.py`. This is deliberate: the `_cli uses public API only` contract prohibits a direct import. Maintainer review: **yes**, confirm the small facade is preferable to a new documented public method. It adds no new `__all__` export or user-facing signature.
- **Shotgun Surgery** risk — one behavioral rule touches the script target, peer registration and `WiredInvoke`. The shared helper is specifically to keep the rule singular; only orchestration at those call sites differs. Maintainer review: **no** if sabotage S1–S7 all turn the prescribed rows red.

Consulted `.agents/skills/python-design-patterns/SKILL.md` (KISS, one reason to change, delete before abstracting) and the available `design-patterns-refactoring` skill (catalogue Long Method, Middle Man, Shotgun Surgery; Extract Method and Move Method). No god object, peer import, global mutable state, ABC port or compatibility shim is accepted in the AFTER shape. The only possible new smell is the facade's Middle Man, exposed for review above.

## Blast radius, gates and risks

Serena's reference hit sets identify `app/utils.py::import_job` and its `tests/test_import_job.py` callers; `_cli/main.py::_handle_single_file` and `_register_single_file_peers`; `_discovery/collisions.py::claim_order` and `tests/discovery/test_class_identity.py`; `WiredInvoke._resolve_job_name` and its `__call__`, `schema`, parallel caller plus `tests/execution/test_get_job_fallback.py` and `test_lazy_materialization.py`. Graphify confirms their directional shape but is stale for line numbers. The `tests/surfaces/_parity_project.py`, `_parity_probe.py`, `test_parameter_surface_parity.py`, `tests/integration/test_surface_feature_matrix.py`, `tests/config/test_env_name_rule_parity.py`, and `tests/plugins/test_three_doors_agree.py` examples define G8's test pattern. Existing collision regression: `tests/cli/test_single_file_name_collision.py` (four tests). Exact file scopes and waves are in `tasks.md`.

Risk 1: the source of a decorated callable and group metadata may be obscured; compare unwrapped code site and use discovery's declared-group precedence, with grouped/decorated G8 cells cold and warm. Risk 2: `app.get_jobs()` can contain lazy descriptors with `function=None`, so site must read descriptor fields and the name must come from the descriptor. Risk 3: a source-less entry point has no site; G9 preserves its lazy module/qualname path and ambiguity. Risk 4: a PEP 723 re-exec may fork before the name decision; Wave 0 records whether the child reaches the same path. Risk 5: `_PROVENANCE_MARKERS` is currently private to discovery; moving its one definition requires checking imports and `lint-imports`. Risk 6: no G8 code exists at Plan time, so its unfixed-base red output is an **Execution Wave 0 deliverable**, never falsely claimed here.

## Verification and transition

Wave 0 builds G8/G9 and runs them against the unfixed source first. Store complete red output as a native test artifact (under the feature tree) with base SHA and command; every red cell outside gaps 0–3/D1 gets a filed issue and strict xfail in Wave 0. No production fix starts before that record and classification. Later waves implement the helper, wire target/peers, fix lazy resolution, update AC-12 docs, and prove AC-1–AC-14 and S1–S7. Set each subprocess's `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`; keep each pytest call under the 600-second cap and at most two invocations per verification. Run Ruff check, Ruff format check, mypy, and `lint-imports` on the implementation head; run scoped tests and dispatch full CI without waiting. The post-fix Bitwarden journey on PR #154 is a separate handoff after this feature passes.

**Next authorized transition:** member review of this plan, its surviving smells and `tasks.md`; after approval, Board Driver may dispatch Execute Wave 0. No implementation or PR occurs in the Plan phase.
