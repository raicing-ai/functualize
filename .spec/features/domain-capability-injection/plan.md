# Plan — domain capability injection

## Alignment

Approved shape: `.spec/features/domain-capability-injection/shape.md` at `d7d230709e884f5617a4e3c1db145d932751fe50`; reporter approval: comment `01a2263e-d568-7dfb-93c5-38e1ea0b6690`. In scope, in the shape's words: “job parameter declarations `ai: AI` and `tasks: Tasks`; one-provider auto-selection; configured selection when two exist; actionable refusal when none exists; cold and warm discovery; parity across `func` single-file, `func` project discovery, and `FunctualizeApp`; the two existing examples exercising injection; and the documentation of the boundary in `5 — split the jobs-guide bullet that merges a built-in capability with a plugin-provided class, and link it to the selection section.” Out of scope, in its words: “a new provider API, new CLI flags, new HTTP or UI surface, new cache file format, new declaration syntax for selecting a provider (`@job(...)` kwargs or an `Annotated` wrapper, both shown and rejected in `9), credentials and live external model calls, the broader post-release plugin test standard, and release or tag work.”

## Architecture gate — BEFORE

```text
functualize.domains -> DomainRegistry -> selected name (reporting only)
                                              X no activation edge
functualize.plugins -> PluginLoader -> app hooks -> APP_READY -> DI
AI provider entry point -------------- X
Tasks provider entry point ----------- X
job declaration -> descriptor cache -> post-ready admit -> missing DI -> refusal
```

Existing smells: **dead end** between domain selection and activation; **parallel registries** (DomainRegistry says active while DI has no object); **type mismatch** for Tasks (TaskProvider registered, Tasks requested). This is not an early-classification defect: `build_contracts` classifies from the declaration, the descriptor cache holds that classification, and `report_unsupported_parameters` runs after `APP_READY` in both boot paths. The baseline `FunctualizeApp` probe on `d58500f` printed `domains {'ai': (['pydantic'], 'pydantic'), 'tasks': (['local'], 'local')}`, a general-plugin list with neither provider, `DI ['functualize_mcp._plugin.MCPAdapterPlugin']`, and refusals for both AI and Tasks. A separate explicit-plugin diagnostic registered AI, PydanticAI, and TaskProvider; only Tasks still refused. That second probe ended with an unrelated misuse of `app.execute('ask')` and is evidence only of DI state, not execution.

## Architecture gate — AFTER

```text
functualize.domains -> DomainRegistry -> selected provider entry point
                                             |
                                             v
                                   plugin activation at boot
                                             |
                                             v
                                         APP_READY -> DI(AI / Tasks)
job declaration -> descriptor cache -> post-ready admit -> execution DI lookup
```

The application composition root connects selection to plugin activation. DomainRegistry keeps describing installed and selected providers; it does not reclassify job parameters. The selected provider registers a job-facing capability type at APP_READY. For Tasks, the local plugin wraps its TaskProvider in `Tasks(_provider=...)` and registers Tasks; it may retain its existing TaskProvider binding. The normal loader lifecycle owns activated instances so shutdown and diagnostics see them. The cache format stays unchanged.

## Retrieval and constraints

- `zg` prose retrieval found the existing selection promise in `docs/guides/domain-sdks.md` and the group contract in `contributor/architecture/codemaps/entry-points.md`. `rg` established the shipped entry points and boot call sites. Serena found `boot_domain_registry`'s production caller in `boot_standard` and both `report_unsupported_parameters` callers. Graphify confirms the registry-to-scan edge; its graph is older than this checkout, so current source and the live run decide behavior.
- Existing decisions consulted: `.spec/CONSTITUTION.md` layer rules, ADR-021 capability duality, `contributor/architecture/surface-boundary.md`, and `contributor/guides/wiring-discipline.md`. No design-pattern skill is needed for this repair to the established loader and DI seam.
- `_plugins/` cannot import `_app/`. Composition wiring belongs in `_app/boot.py`. `parameter_contract.py` remains pure and receives a predicate. APP_READY remains the last DI registration window.

## Approach and blast radius

1. Keep `DomainMetadata.entry_point_group` as the discovery source. Expose selected entry points to standard boot and activate selected provider objects through the existing plugin lifecycle before job registration and APP_READY. Respect disabled plugins and do not silently activate a second implementation. Keep reporting all installed implementations.
2. Bind Tasks in the local provider ready hook by wrapping the selected LocalTaskProvider. AI's existing ready hook already binds AI once activated. Admission follows actual DI bindings. Enrich zero-provider refusals for AI/Tasks with the installable package names; retain generic refusal for unrelated classes.
3. Use real entry-point integration tests with `installed_plugins` through app and CLI, with a small test distribution for a second provider per domain. CLI tests isolate HOME and all three XDG roots. Prove cache hits, not only repeated launches. Sabotage activation, Tasks binding, selection and diagnostic paths after committing.
4. Exercise `travel_plan` under PydanticAI TestModel, update `todo` to take `tasks: Tasks`, split the jobs-guide explanation, add the changelog and durable `.spec/STATUS.md` note, and run native verification gates.

Likely production files: `src/functualize/_app/boot.py`, `src/functualize/_plugins/domain_registry.py`, `src/functualize/_plugins/loader.py`, and `plugins/domains/functualize-tasks-local/src/functualize_tasks_local/_plugin.py`. Tests in `tests/plugins/`, `tests/integration/` and the two example trees; documentation in `docs/guides/jobs-discovery.md`, `CHANGELOG.md`, `.spec/STATUS.md`. Each task narrows its exact edit set through its gate.

## Surviving smells

`functualize_ai._provider_discovery` remains a second, independently callable selector; this feature does not delete its public functions. The general loader's `load_all` is already broad and should be extended through its existing registration path rather than cloned. Existing mocked registry tests check selection math but do not prove DI reachability; new real-entry-point tests own that proof.

## Risks and verification

- A ready hook can fail and leave the registry saying selected while DI is empty. Admission follows DI and reports a refusal.
- A warm descriptor cache can retain stale availability unless post-ready admission repeats on every boot; test present and absent providers across boots.
- A second provider without config must not be chosen by iteration order. Test AI and Tasks and assert which implementation reached the job.
- Static boot deliberately skips entry-point discovery. Its explicit-plugin contract remains; the acceptance app path uses ordinary installed entry points. Run static-boot regression tests.
