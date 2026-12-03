# functualize-flow-viz

> **Status: Published** — Independently installable from PyPI.

This plugin shows a live execution tree for functualize jobs with branched workflows. It is discovered automatically through the `functualize.plugins` entry point after installation. The active live zone owns rendering; the plugin supplies an ambient `FlowVizConstruct` with job status, duration, nested invocations, and custom events.

## Installation

```bash
pip install functualize-flow-viz
```

## Configuration

The tree is enabled by default. To turn it off for a project, add this to its `config.base.toml`:

```toml
[flow-viz]
enabled = false
```

Set `FLOW_VIZ_ENABLED=false` to turn it off through the environment. This unprefixed environment variable overrides the file value. `enabled = true` explicitly enables it. The plugin reads the resolution chain when the app is ready, after plugin loading.

For one job, use `@job(suppress_live=["flow-viz"])`. For one run, use `live.suppress("flow-viz")`.

## Development

```bash
uv run pytest plugins/adapters/functualize-flow-viz/tests/ -v
```
