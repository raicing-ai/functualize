# Boot Sequence

## FunctualizeApp Initialization Order

Steps execute in this fixed order. Do not reorder.

| Step | Phase | What Happens |
|------|-------|-------------|
| 0 | `dotenv` | `.env` loaded when `ConfigSources.dotenv`/`dotenv_path` requests it (`override=False`; before EnvSource can be consulted) |
| 1 | `core_infra` | HookRegistry, DIRegistry, and host registries instantiated. **Not** `JobExecutionEngine` — engine construction moves after config and store selection (ADR-027) |
| 2 | `provider_registry` | Built-in TOML format provider registered. `IniFormatProvider` is in-tree but must be registered by a plugin (ADR-007) |
| 3 | `observability` | EventBus, MiddlewareStack created (before plugins so they can subscribe; `init_observability` is idempotent) |
| 3.5 | `project_dirs` | The project read **once** — anchor, merged config, project root, plugin directories (`_config/project_dirs.resolve_project_directories`). Steps 4a and 4 both need configuration before the chain exists at step 6 |
| 4a | `domains` | `functualize.domains` entry points discovered and one provider selected per domain via `boot_domain_registry()` (before step 4 so the loader activates the selected providers) |
| 4 | `plugins` | Built-in documents store factory registered, then entry-point + file-based + selected domain-provider plugins loaded via `PluginLoader.load_all()` (topological sort) using step 3.5 directories |
| 5 | `config_entry_points` | Format/remote provider entry points discovered |
| 6 | `config_resolution` | Environment detected (`detect_environment`), config path discovered (`discover_config_path`), and `ResolutionChain` built via `_build_resolution_chain(app)` (which slots any vault-backed `remote_source` between CLI and Env; see [`configuration-and-vault.md`](configuration-and-vault.md)) |
| 7 | — | `AFTER_CONFIG_INIT` hook fires; `max_invoke_depth` resolved; child projects wired via `wire_children_to_pipeline` (step 7c) |
| 6.5 | `runtime_store` | `_select_runtime_store(app)` selects and prepares the single `RuntimeStore` + `StoreSubstrate` (uncaught — a store that cannot prepare aborts boot; numbered 6.5 in `_app/boot.py` between 7c and 8 per ADR-027) |
| 6.6 | `build_engine` | `build_engine(app, runtime_store=store, substrate=substrate)` constructs `JobExecutionEngine` against the narrow `EngineHost` protocol, wiring `agent_step_registry` and `LocalVaultReaderFactory(app)` |
| 8 | `job_registration` | `resolve_and_register_jobs(app)` discovers and registers jobs, followed by conflict, extension-metadata, `deps`, `@workflow`, reserved `builtin`, and shadowed-command validations (8a–8f) |
| 9 | `app_ready` | `APP_READY` hooks fire; then DI binding checks (`report_unsupported_parameters`, `report_unsatisfiable_jobs` — step 9b) |
| 10 | `registry_frozen` | DI registry frozen and `lifecycle.registry.frozen` event emitted |
| 11 | `drain_outbox` | `_drain_outbox(app, store)` delivers committed outbox items from earlier processes against the frozen app |
| 12 | `adapter.run()` | Active adapter (CLI/HTTP/Lambda/MCP) takes over delivery |

## Static Wiring Fast Path

When all sources are explicit (no filesystem discovery needed):

```python
app = FunctualizeApp(
    "lambda-fn",
    job_sources=JobSources(functions=[deploy]),
    config_sources=ConfigSources(config_resolution_chain=explicit_chain),
    plugin_sources=PluginSources(explicit_plugins=[], entry_point_group=""),
)
```

Entry-point scanning, child wiring, and filesystem discovery are skipped → boot in <5ms.
`boot_static` still runs steps 6.5 (`_select_runtime_store`) and 6.6 (`build_engine`),
registers static descriptors, fires `APP_READY`, validates DI, freezes the registry,
and calls `_drain_outbox`. Step 0 (dotenv) still runs when `ConfigSources.dotenv`
requests it; pass `dotenv=False` (or `twelve_factor()`) for strictly zero I/O.

## Plugin Loading Detail

Within step 4, plugins load in three sub-phases:

1. **Discovery**: `entry_points(group="functualize.plugins")` scan, then
   file-based discovery — `FilePluginSource.discover(directories)` over the list
   step 3.5 resolved (declared first, then the project root's
   `.functualize/plugins/`)
2. **Ordering**: Topological sort via `depends_on` (Kahn's algorithm)
3. **Registration**: Each plugin's `__call__(app)` invoked in sorted order

**Why step 3.5 exists.** Plugins load before the resolution chain so they can
register config *format providers* (ADR-007), which means the loader cannot ask
the chain where its directories are — it has no chain. It used to try anyway,
behind a `hasattr` guard that was always False, and fall back to an exact match
on `Path.cwd()`. Resolution is a decision about the project, so it belongs to
the composition root; step 3.5 is where it is made.

Plugins may call `app.di.provide()`, `app.extensions.register_plugin_command()`, subscribe to EventBus, register middleware — all during their `__call__`.

## DI Registry Lifecycle

```
UNFROZEN (during boot)                    FROZEN (after APP_READY)
─────────────────────────                 ────────────────────────
app.di.provide(Type, inst)  ← allowed     RegistryFrozenError
app.di.provide_factory(...) ← allowed     RegistryFrozenError
app.di.provide_named(...)   ← allowed     RegistryFrozenError

resolve(Type)               ← works       resolve(Type) ← still works
```

The freeze happens in step 10 (after `APP_READY` hooks and step 9b DI validation, before `_drain_outbox`). `APP_READY` hooks are the last chance to register DI providers.

## Performance Budget

Each boot phase has a CI-enforced time budget. See `contributor/reference/performance.md` for the complete budget table and measurement methodology.

The total boot budget is 500ms. If any phase exceeds its budget in CI, the test fails — this is a regression gate.
