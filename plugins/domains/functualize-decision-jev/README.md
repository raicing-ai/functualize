# functualize-decision-jev

> **Status: Published** — Ships only with core `functualize 0.5.0` in the same
> release train, so it is not separately installable from PyPI until that
> release lands.

Jev proposes a declared option for a functualize `ChoiceDecision` gate. The
workflow gate applies its own probability threshold, margin and fallback; Jev
does not decide whether a proposal is acted on. The package ships the provider,
wire mapping, plugin registration, package tests and a runnable example.

## Installation

```bash
pip install functualize-decision-jev
```

The installed `jev` entry point registers the `decision` gate strategy when
the app starts. The package is also included in `functualize[all]` and the
standalone binary.

## Quick Start

Declare the choice on a workflow gate. The complete runnable workflow is in
[`examples/parcel_route/`](examples/parcel_route/).

```python
from typing import Literal
from pydantic import BaseModel
from functualize_decision_jev import JevConfig
from functualize.workflow import ChoiceDecision, FromStep, Gate

class Route(BaseModel):
    route: Literal["shipping", "human_review"]

settings = JevConfig()
gate = Gate(name="route", awaits=Route, decide=ChoiceDecision(
    field="route", instructions="Route a parcel request.",
    options={"shipping": "parcel journey", "human_review": "needs a person"},
    state=FromStep("intake"), accept_at=0.70, min_margin=0.10,
    fallback="human_review",
))
```

With `JEV_API_KEY` available, run the full example from the repository root:

```bash
uv run python plugins/domains/functualize-decision-jev/examples/parcel_route/parcel_route.py
```

The output reports `route=<declared option>  decided_by=<decision|fallback>`.
Without a key, the declared fallback runs and the example also reports
`detail=jev not_configured: JEV_API_KEY is not set`. A live service may propose
either option; the gate decides whether it passes the thresholds.

## Configuration

Put non-secret plugin settings in the project's `config.base.toml`:

```toml
[jev]
endpoint = "https://api.typesafe.ai/v1/systemone"
model = "jev-1.13-free"
timeout_seconds = 30.0
```

For an environment, override them in `config.<env>.toml`. The resolution chain
layers `config.base.toml` < `config.<env>.toml` < environment < vault < CLI.
The four declared settings are:

| Setting | Environment spelling | Default |
| --- | --- | --- |
| `endpoint` | `JEV_ENDPOINT` | `https://api.typesafe.ai/v1/systemone` |
| `model` | `JEV_MODEL` | `jev-1.13-free` |
| `timeout_seconds` | `JEV_TIMEOUT_SECONDS` | `30.0` |
| `api_key` (secret) | `JEV_API_KEY` | none |

Supply the key through the environment or an uncommitted `.env`; never commit
it. A configured vault can supply the secret field through the same chain when
available. This package does not provision vault entries. Unknown `[jev]` keys
are ignored. If a declared value such as `timeout_seconds` is invalid, the
entire section resets to its defaults, including the key; a boot warning names
the invalid field without printing its value.

## Using opencode's System One service

To use an opencode account, set its endpoint in `config.base.toml` (or an
environment-specific `config.<env>.toml`):

```toml
[jev]
endpoint = "https://opencode.ai/zen/v1/systemone"
```

Export the account's key under the plugin setting's environment spelling:

```bash
export JEV_API_KEY="$OPENCODE_API_KEY"
```

The opencode endpoint is an example of a host speaking the Jev wire shape;
the package default is the System One service shown above.

## Upgrading from 0.1.0

Version `0.1.0` read `OPENCODE_API_KEY` directly and targeted opencode's
endpoint by default. This version reads `JEV_API_KEY` through the configuration
chain and defaults to the System One endpoint. Existing opencode users should
export `JEV_API_KEY="$OPENCODE_API_KEY"` and set `JEV_ENDPOINT` to the
opencode endpoint shown above. There is no implicit fallback to the old key
name or host.

## Features

- Proposes a choice without overriding the gate's thresholds or fallback.
- Sends one request through the configured Jev-compatible endpoint; provider
  failures are recorded as a failed decision rung.
- Resolves a secret-marked key through the standard configuration chain.

## API Reference

Public classes exported by `functualize_decision_jev`:

- `JevConfig` — frozen settings model for the four declared `[jev]` fields.
- `JevPlugin` — installed entry-point plugin that registers the decision gate
  strategy at app readiness.

## Development

Run the package suite and the hermetic example from the repository root:

```bash
uv run pytest plugins/domains/functualize-decision-jev/tests/ -v
uv run pytest plugins/domains/functualize-decision-jev/examples/ -v
```

The live test in the package suite skips without `JEV_API_KEY`; the example
suite uses a loopback response server and needs no account or external host.
