# Plan

## Architecture before

```text
plugin entry point (plugin package) → FlowVizPlugin.__call__ (plugin package)
  → app.settings (public app facade → declared framework settings snapshot)
  → register_ambient_construct (public extensions facade → _engine ambient registry)
Boot composition root _app/boot: plugins → _config ResolutionChain (too late for __call__)
```

The existing switch has **feature envy**: the plugin asks the framework settings snapshot for a key it cannot declare. The broad exception handler also hides the resulting false default assumption. The registration path is at the wrong boot phase. A second observed defect is that `_renders_for` reads `uses_invoke` and `workflow_steps`, neither of which exists on a discovered `JobDescriptor`; its real `workflow.nodes` topology is used in the settled design.

## Architecture after

```text
plugin entry point (plugin package) → FlowVizPlugin.__call__ (plugin package)
  → app.hooks.on_ready (public app hook facade → _events hook registry)
_app/boot (composition root) → _config ResolutionChain → APP_READY (hook registry)
  → FlowVizPlugin._on_app_ready (plugin package)
  → app.configuration.resolve_model("flow-viz", FlowVizConfig) (public facade → _config)
  → app.extensions.register_ambient_construct (public facade → _engine ambient registry)
```

Only public plugin-host surfaces cross from the plugin package into the framework. No peer-layer imports or new framework settings are introduced. A plugin-local Pydantic model owns the one-field schema. The candidate introduces no new catalogued smell; keeping `_enabled` is an explicit small helper for the existing behavior and failure fallback.

## Surviving smells

None in this changed region: the model is one field, the ready hook performs one registration, and the fallback is logged. The existing ambient registry and boot remain unchanged. A direct `rc.invoke` call on an ordinary job is still not statically recorded in a `JobDescriptor`; that pre-existing limitation is outside this switch. No maintainer review is needed for a surviving smell.

## References consulted

Repository `python-design-patterns` and `design-patterns-refactoring` skills; codemaps `overview.md`, `modules.md`, `dependencies.md`, `data-flow.md`, `entry-points.md`; plugin development and wiring guides. The resolved approach follows the existing MCP plugin ready-hook pattern.

## Files and risks

Change `plugin.py`, add `_config.py`, replace fake switch tests in `test_flow_viz_plugin.py`, and update the README. A real boot test pins entry-point reachability and config precedence. Risk: a configuration resolution error enables the construct by design; warning logs make this visible.
