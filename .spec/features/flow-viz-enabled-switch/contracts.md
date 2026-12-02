# Configuration contract

| Surface | Contract |
|---|---|
| Section | `flow-viz` in project `config.base.toml` or `config.<env>.toml` |
| Field | `enabled: bool` |
| Default | `true` |
| Environment | `FLOW_VIZ_ENABLED` |
| Read phase | `APP_READY`, after `ResolutionChain` construction |
| Observable consequence | Ambient `FlowVizConstruct` registered for a child-invoking descriptor when enabled |

The model is plugin-local and resolved with `app.configuration.resolve_model("flow-viz", FlowVizConfig)`. Failure logs and falls back to default-on. No new public API or framework setting is added.
