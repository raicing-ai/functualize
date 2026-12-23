# Module Catalog

Detailed module catalog with responsibilities and dependencies. See `dependencies.md` for the import matrix and `overview.md` for the layer model.

## Public API Surface

### `app/` — Application Construction

| Symbol | Purpose |
|--------|---------|
| `FunctualizeApp` | Public facade, delegates to `_app/impl.py` |
| `FallbackCommand` | Fallback command hook |
| `DiscoveryConfig` | Discovery configuration dataclass |
| `JobSources` | Frozen dataclass: where jobs come from |
| `ConfigSources` | Frozen dataclass: where config comes from |
| `PluginSources` | Frozen dataclass: plugin discovery settings |
| `ExecutionConfig` | Frozen dataclass: execution params (max_invoke_depth) |
| `SessionOverlaySource` | Session-scoped config overlay source |
| `classic()` / `twelve_factor()` / `env_only()` / `remote_first()` | Preset factory functions |
| `get_perf_timeline()` | Access the active `PerfTimeline` |
| `CliAdapter` (`app/adapters/cli.py`) | Built-in CLI delivery (Click wiring) |
| `TuiAdapter` (`app/adapters/tui.py`) | Built-in TUI delivery |
| `make_lazy_command` (`app/adapters/lazy_command.py`) | Click command from cached metadata (warm boot, no job import) |
| `wants_stdout_surface` (`app/adapters/surface_gate.py`) | Direct-run StdoutSurface gate shared by both command paths |

### `job/` — Job Author API

`RunContext`, `Log`, `Invoke`, `Prompt`, `Perf`, `State`, `TTY`, `Live`, `JobContext`, `JobConfigView` (capabilities + facade), plus parameter-annotation helpers `Arg`, `Option`, `Stdin`, `JobMetadataAnnotation`, decorators `job_metadata`, `suppress_live`, `surface_hint`, and decorator factories `_make_global_only_decorator`, `_make_hook_decorator`, `_make_middleware_decorator`.

### `plugin/` — Plugin Author API

Core protocols: `EventBus`, `HookEvent`, `StructuredEvent`, `JobProvider`, `JobTransform`, `Job`, `AdapterPlugin`, `Surface`, `PromptCollector`, `LiveConstruct`, `PromptRequest`, `PluginMetadata`, `PluginWithShutdown`, `Source`, `FormatProvider`.
Runtime-store seam: `RuntimeStore`, `RuntimeStoreFactory`, `RuntimeStoreConfig`, `PreparedStore`, `StoreProfile`, `RuntimeStoreSelectionError`, `RuntimeStoreCapabilityError` — a plugin registers a factory under one URL scheme, and boot step 6.5 prepares the single selected store.
Domain/UI extension protocols: `discover_domains`, `scan_domain_providers`, `BarRenderer`, `DisplayProvider`, `HeaderItemProvider`, `InteractiveContent`, `PanelProvider`, `PostRunStampProvider`, `SessionState`, `SignatureProvider`, `StatusBarItemProvider`, `ThemeProvider`, `validate_extension_id`.

### `ui/` — Job-Owned / Display UI Building Blocks (`[cli]` extra)

`TextualApp` (base class for `tty: TTY` jobs), `StdoutSurface` + `stdout_live_session` (rich STDOUT rendering for direct runs), `PromptDock` + `inline_prompt_session` (host-owned prompts), `Display` (optional display-provider base; nests the `Display.DrillDown` message), `PromptModal`/`MODAL_CSS`, `FuncEvent`.

### `types/` — Shared Types

`JobResult`, `JobDescriptor`, `FieldDescriptor`, `RunStatus`, `RunType`, `JobPhase`, `CacheInfo`.

### `testing/` — Test Helpers

`TestRunContext` (builder), `CapturingLog`, `MockInvoke`, `AutoPrompt`, `NoopPerf` (doubles).

### `workflow/` — Declarative Workflow Graphs

`workflow` (the `@workflow(steps=..., edges=...)` decorator), `Step`, `Edge`, `ConditionalEdge`, `END`, `_EndSentinel`. Validates the step graph at decoration time (duplicate names, unknown refs, conditional-edge target maps).

---

## Internal Implementation

### `_types/` — Shared Vocabulary (No Logic)

Only frozen dataclasses, Enums, Protocol definitions. `descriptors.py` (`JobDescriptor` et al.) is the single highest-fan-in internal type module (21 importers).

### `_primitives/` — Foundation Utilities

| Module | Contains |
|--------|----------|
| `di.py` | `DIRegistry`, `ResolutionPlan`, `Provide` marker, `MissingProviderError` |
| `locator.py` | `ResourceLocator` (fluent path-discovery builder) |
| `project_root.py` | **The owner of where a project stops**: `PROJECT_CONFIG_CANDIDATES` (derived from `_types/settings.py`'s one file list), `is_root_config` (the one `root = true` predicate), `find_project_boundary`, `find_functualize_dir` (walk C, bounded), `project_identity_dir` (the key for state, cache and vault). Walk A (`_config/project_dirs.py`), walk B (`_app/boot.py`) and every identity reader ask it rather than walking themselves |
| `middleware.py` | `MiddlewareChain[TContext, TResult]` (generic yield-based) |
| `pre_filter.py` | **File level**: `ModulePreFilter` protocol + `AllOf`/`AnyOf`/`NoneOf` combinators + built-ins (incl. `DisplayClassPreFilter`, the display-only-module admission signal) + `extract_function_decorators()` (AST decorator names, feeds the job level) |
| `job_filter.py` | **Job level**: `JobFilter`/`JobCandidate` protocols, `RawJobCandidate`, `JobPrefixFilter`/`JobPostfixFilter`/`JobDecoratorFilter`, `AllJobFilters` — the `require_job_*` family, judged per function |
| `cache_format.py` | Discovery-cache format: `CACHE_VERSION`, `PreFilterDecision`, `DisplayCacheEntry`, `resolve_cache_path()` (stdlib-only; shared by writer + fast-path readers) |
| `display_detection.py` | `is_display_provider`/`find_display_providers` duck-type seam, shared by the job scan and the TUI (via `app.utils` re-exports) |
| `config_class_detection.py` | `detect_config_class()` — the **one** definition of "which parameter is this job's config class", after seven copies drifted apart (cold, warm, single-file, scan, sync, and both CLI adapters) |
| `capability_names.py` | `INJECTED_PARAM_TYPE_NAMES` — the **one** list of engine-injected parameter types, after five copies drifted (`Shell` missing from the scan's copy broke `sh: Shell` on warm boot) |
| `lazy.py` | `lazy_cached` descriptor |
| `resilient.py` | `resilient(iterable, on_error)` generator |
| `modules.py` | `iter_module_files(directory)` |

### `_events/` — Cross-Cutting

`bus.py` (`EventBus`, trie-based topic router), `hooks.py` (`HookRegistry`, lifecycle interceptors — 19 importers), `tracing.py` (`PropagationContext`), `perf.py` (`PerfTimeline`, `Phase`, `PerfReport`).

### `_discovery/` — Job Finding

`providers.py` (`DirectoryScanProvider`, `StaticProvider`, `EntryPointProvider`), `transforms.py` (`NamespaceTransform`, `GroupByModuleAttributeTransform`), `cached_provider.py` (`CachedDirectoryScanProvider` — the single persisted discovery cache; format shared via `_primitives/cache_format.py`), `sync.py` (`extract_module` — the import+extract pass the cached provider uses), `filter_factory.py` (`build_pre_filter_from_config` file level, `build_job_filter_from_config` job level), `hierarchy.py` (child-project composition), `pipeline.py` (`ResolutionPipeline`), `collisions.py` (`resolve_name_collisions` — one job name addresses one function; imported by both provider modules and the pipeline, because four registration paths previously carried four different answers to the same question).

`_primitives/parameter_types.py` (`CLI_VALUE_TYPE_NAMES`, `is_cli_value_type`, `has_explicit_cli_marker` — whether a job parameter is a value the caller supplies or a dependency to inject; beside `capability_names.py` and for the same reason, since four layers classified a signature and each kept its own answer).

### `_config/` — Configuration Resolution

`chain.py` (`ResolutionChain`), `sources.py` (`CliSource`, `EnvSource`, `FileSource`, `RemoteSource`, `DefaultSource`), `job_config.py` (`JobConfigView` + validation — 10 importers), `resolved_field.py` (`ResolvedField` / `resolve_job_fields` — the seam `builtin info --job` and `builtin env` both read, so a display cannot disagree with the run; needs a live model, which is why the TUI does *not* read it — ADR-008 A1), `errors.py` (10 importers), `providers/` (`TomlFormatProvider` — the only provider registered by default; `IniFormatProvider` is in-tree and plugin-registered only, ADR-007), `project_dirs.py` (walk A — the upward project-config walk, bounded by `project_config_layers` at the first `root = true` layer, the nearest-first layer merge, and the `CLI + ENV + File + Convention + Global` precedence chain for directory keys. `app/utils.py` re-exports `resolve_project_config`/`resolve_effective_directories` from here rather than owning them, so `_app/boot.py` can reach the same code — a public module cannot be imported by an internal layer, which is why the plugin loader previously grew a second, divergent resolver of its own).

### `_engine/` — Execution Lifecycle

`executor.py` (`JobExecutionEngine`), `middleware.py`, `context.py` (`ExecutionContext`), `resolution.py` (`ResolutionPlan`/DI binding), `result.py` (`RegisteredJob` internals), `capabilities/invoke.py` (`Invoke`, ~150 LOC), `capabilities/workflow.py` (`WorkflowTracker`, ~100 LOC), `capabilities/runcontext.py` (15 importers — the concrete `RunContext` capability wiring; only `TYPE_CHECKING`-time reference to `_config.job_config`), `capabilities/sources.py` (`Sources` — the resolved inputs a job's own `Fingerprint` declared; injected empty at DI time and bound from the `PreflightDecision` before the body runs, because DI resolves *before* the pre-flight — see ADR-012), `preflight.py` (`Preflight`/`PreflightDecision` — the guard+staleness seam; also carries the resolved source map that `Sources` reads), `guards.py` (`GuardState`/`GuardEvaluator`, incl. `GuardState.REFUSED`).

### `_plugins/` — Plugin Loading

`loader.py` (`PluginLoader`: entry-point discovery + topological sort + registration — 436 LOC, kept under the constitution's ~500 bar by the split below), `file_source.py` (`FilePluginSource`: the on-disk plugin format — which files are eligible, what makes one a plugin, how same-name collisions resolve. Takes **paths, never an app**: choosing directories is the composition root's job, which is what makes this testable without a mock application), `metadata.py` (`_validate_metadata`/`_validate_pep440` and the adapter-claim warning — shared by the two above, which is why it is not in either), `config.py` (`PluginConfigRegistry`), `domain_registry.py` (`boot_domain_registry` — reads `[<domain>] provider` from the merged config boot hands it, not from the resolution chain, which does not exist at step 4b).

### `_gate/` — Gated Workflow Step Resolution

Nine modules. `__init__.py` (re-exports `GateContext`, `GateRegistry`, `GateResolver`, `GateStrategy`, `ResolveResolver`, `RungEvidence`), `_strategy.py` (`GateStrategy` StrEnum: `RESOLVE`, `PROMPT`, `AI_INBOUND`; `STRATEGY_PROVIDERS`, the table naming the package that registers each strategy a `Gate` may declare, and `missing_strategy_hint`), `_resolver.py` (`GateResolver` Protocol, `ResolveResolver` default impl building a pydantic model from the config chain), `_context.py` (`GateContext` frozen dataclass, including the walk's results, the gate's declared `decision` and the rung's `evidence` sink; `RungEvidence`, the write-once collector one rung fills), `_registry.py` (`GateRegistry`: strategy/preset registry + the ladder — `evaluate` seeds and forces a declared fallback, hands each rung its own `RungEvidence`, and records one rung per strategy with its evidence; `resolve_gate` raises when none accepted; composed into `FunctualizeApp`), `_evaluation.py` (`blocked_reason_from`, the only writer of a blocked gate's reason, and `evaluate_submission`, one submitted payload's verdict), `prompt_strategy.py` (`PromptGateResolver`, the `prompt` strategy, collecting fields through the active surface), `decision_strategy.py` (`DecisionGateResolver`, the provider-neutral `decision` strategy: asks a `DecisionProvider` for a proposal and accepts it only past the gate's declared `accept_at`/`min_margin`, recording its evidence on the rung; `DecisionBelowThresholdError`), `decision_evidence.py` (`build_decision_evidence`, the `decision-evidence/1` mapping the decision rung records; kept apart so the rule module never names the provider's own scalar, and never consulted by the rule). Pairs with public `workflow/` — `workflow/` declares the step graph, `_gate/` resolves individual paused steps.

### `_app/` — Composition Root

`boot.py` (boot orchestration — drives the wiring of every peer layer), `impl.py` (`FunctualizeApp` internal methods — **highest fan-in module in the codebase, 30 importers**), `decorators.py` (13 importers), `state.py` (`AppState`), `event_wiring.py` (`install_config_event_sink` — installs `_events.EventBusAdapter` as `_config._emit`'s sink; lives here because it touches two peer layers at once, and `_app` is the only layer allowed to).

Cross-layer wiring belongs in this package and nowhere else. `event_wiring.py` exists because that rule was being broken: the sink install used to sit in `_events/adapter.py`, which made `_events` import `_config` at runtime. See `.spec/features/events-layer-independence/`.

### `_cli/` — CLI + TUI Delivery

`main.py` (entry point — arg routing → `JobSources` → adapter `.run()`; also the pre-boot intercepts and first-run registration), `builtins.py` (the `builtin` registry and every family's mount point), `scaffold/` (Click + Jinja2 project scaffolding), `dispatch.py` (`detect_mode` — `Mode.SINGLE_FILE|BUILTIN|JOB|GROUP|BARE|UNKNOWN`), `data/pending_execution.py` (10 importers).

##### Self-management (`app/packaging.py`, `manifest.py`, `package_ops.py`, `self_cmd.py`, `plugin_cmd.py`)

An installation that can report on and change itself. Note the first module is **not** in `_cli` — the split is the design, and five notes are not obvious from the file names:

- **Detection and command planning are public, in `app/packaging.py`.** A host built on functualize asks "how was this installed, and what would upgrade it?" for the same reasons `func` does, and `CliAdapter` mounts the whole `builtin` subtree into that host's CLI. Planning returns argv or raises — it never prints, prompts, or spawns — which is what keeps the module importable by a host with no terminal. Asserted, not assumed: `tests/app/test_packaging.py` parses its imports and runs a subprocess proving no `functualize._cli` module is pulled in.
- **`app/packaging.py` takes every input as a parameter** — `sys.prefix` cannot be set by an environment variable, so a version reading it directly could only ever be exercised in the one mode the test suite happens to run under. `detect_from_process()` is the no-argument door. `InstallMode` is named that and never `Mode`: `_cli.dispatch` already exports a live `Mode`, one import away.
- **`manifest.py` discovers nothing.** Installations appear in `install.json` because they ran and registered themselves. No `PATH` scan, no directory walk, no interrogating another binary — discovery was measured (~2.1 s for five installations) and rejected against a ~39 µs file read. Writes are serialised with an `os.mkdir` lock: atomic replacement prevents a torn file, not a lost update.
- **`package_ops.py` is the only module here that executes anything**, through `_call`. That is the seam that lets every mutating command be tested end to end without touching the developer's own installation. What stays in `_cli` is exactly what needs a terminal: `refuse`, `announce`, `plan_or_exit`, the pending-update file, and `_call`.
- **Neither `manifest` nor `package_ops` is imported at module scope by `self_cmd`/`plugin_cmd`.** `builtins._mount` imports both command modules while building the `builtin` group, so a module-level import would put the registry on every warm path.

`self_cmd.py`'s `doctor` is intercepted **pre-boot** in `main.py`, beside `--version`: `cli_app` boots a full `FunctualizeApp` before any builtin is reached, so a doctor mounted normally could only ever report success for anything boot-shaped — and would never be reached at all when boot fails.

#### `_cli/tui/` — Full-Screen TUI Subsystem (largest single subsystem)

Composition: `app.py` (composition root, wires state machines and delegates to plain modules), `panel_host.py` (BreadcrumbHeader + ContentSwitcher).

| Concern | Files |
|---|---|
| Command input | `bar.py` (SmartBar + `BarReadiness` FSM), `smart_bar_autocomplete.py`, `functualize_autocomplete.py`, `cli_arg_parser.py` |
| Job execution wiring | `job_execution.py` (token→kwargs, launches as Textual worker), `job_listing.py`, `missing_args.py` |
| Config inspection/editing | `chain_resolution.py`, `config_diff.py` (pure logic, no Textual dep), `config_target_discovery.py`, `diff_view_widget.py`, `editable_table.py`, `path_field_editor.py`, `path_suggestion_scanner.py` |
| Panels | `panels/job_browser.py`, `panels/config_table.py` (**10 importers — highest fan-in TUI leaf**), `panels/config_files.py`, `panels/ring.py` (zero-Textual panel-ID ordering) |
| Focus/keys | `focus.py` (pure-Python observer), `insert_mode.py`, `key_handler.py` (routes by `(FocusMode, FocusZone)`), `models/focus_state.py` (4-mode FSM) |
| Display chrome | `display_affinity.py`, `display_chrome.py`, `display_provider_discovery.py`, `display_slot.py` (mounted; hosts drill-down view stack + `current_interactive_widget`), `theme_manager.py`, `bar_items.py` (plugin header/status bar items — pure logic, no Textual dep) |
| Live surfaces | `panel_live_zone.py` (PANEL binding for `live: Live`; pushes per-run), `live_panel_widget.py` (`live.panel` construct as an interactive general-ring panel), `thread_marshal.py` |
| Modals | `shortcut_save_modal.py` (Ctrl+S, `ModalScreen[str \| None]`), `modals/` (empty package, reserved) |
| Misc widgets | `breadcrumb_header_widget.py`, `dynamic_footer.py`/`dynamic_footer_widget.py`, `preflight_summary.py`, `settings_panel.py`/`settings_validator.py`, `descriptor_fields.py`, `field_priority.py`, `type_hint_formatter.py`, `sync.py` (state↔SmartBar sync, no Textual dep) |
| Ring state | `models/panel_ring_controller.py`, `models/ring_models.py` — declared but unused; the live ring is a plain `_active_ring: str \| None` on `FunctualizeInlineTUI` (see `tui-architecture.md`) |

See `contributor/guides/tui-panels.md` for the hard rule every panel widget must follow (`min-height` in `DEFAULT_CSS`) and the deferred-population pattern.

---

## Official Plugins (`plugins/`)

| Package | Type | Purpose |
|---|---|---|
| `functualize-ai` | Domain SDK (protocols) | AI interaction capabilities |
| `functualize-ai-pydantic` | Implementation | PydanticAI-backed AI plugin |
| `functualize-inline` | Inactive tombstone | Compatibility distribution; no module or entry point |
| `functualize-flow-viz` | Implementation | Inline flow visualization during job execution |
| `functualize-substrate-sqlite` | Implementation | SQLite runtime store, selected by configuration |
| `functualize-tasks` | Domain SDK (protocols) | Task management capabilities |
| `functualize-tasks-local` | Implementation | Local state-backed task storage |
| `functualize-http` | Delivery adapter | HTTP server adapter (asyncio-based) |
| `functualize-lambda` | Delivery adapter | AWS Lambda adapter (fat/thin patterns) |
| `functualize-mcp` | Delivery adapter | Exposes jobs as MCP tools via FastMCP |

All 13 are `uv` workspace members (`plugins/*/*`); active packages are pinned
via `[tool.uv.sources]` in the root `pyproject.toml`. The inactive inline
distribution remains a workspace member until its release transition.
