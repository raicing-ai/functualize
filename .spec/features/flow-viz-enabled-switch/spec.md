# Flow visualization enabled switch

## Behavior

An installed flow visualization plugin registers its ambient construct for a branched workflow unless `[flow-viz] enabled = false` is set in `config.base.toml` (or its environment overlay), or `FLOW_VIZ_ENABLED=false` is set in the process environment. The default is enabled. A file value of `true` enables it explicitly. Environment values take precedence over the file. The plugin resolves this configuration after the resolution chain is built.

Configuration resolution failure retains the default-on behavior and emits a diagnostic. Job-level `@job(suppress_live=...)` and run-level `live.suppress(...)` remain available.

## Acceptance criteria

1. A standard boot with installed entry-point discovery loads flow-viz without passing a plugin object explicitly.
2. The real booted app's `resolve_ambient_constructs` returns no flow-viz construct for a branched workflow when the file or env switch is false, and returns it by default or when true.
3. The module docstring and README name the project file, section, key, and env spelling accurately.
4. The plugin test suite, Ruff, mypy, and import-linter pass. Three deliberate regressions make the acceptance test fail.

## Scope

Plugin source, plugin tests, plugin README, and this feature record. Core configuration and `[live] suppress` are outside this change.
