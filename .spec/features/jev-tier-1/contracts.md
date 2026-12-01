## Contracts — jev-tier-1

These are the external interfaces only: what a user, an operator, the gate, or the Jev
endpoint can observe. The behaviour behind each is in `spec.md` §5. Names marked
*provisional* follow shape §7 and may be renamed in Plan without reopening the spec.

### C1 — Public Python surface (`functualize_decision_jev`)

```python
__all__ = ["JevConfig", "JevPlugin"]          # was ["JevPlugin"]

@dataclass(frozen=True)
class JevConfig:
    """The provider's settings, resolved from config section ``[jev]``."""
    model: str = "jev-1.13-free"
    endpoint: str = "https://api.typesafe.ai/v1/systemone"
    timeout_seconds: float = 30.0
    credential_env: str = "JEV_API_KEY"       # the NAME of the variable, never its value

class JevPlugin:
    name: str = "jev"
    version: str                              # unchanged by this feature
    description: str                          # no "Experimental" (spec B11)
    def __call__(self, app: PluginHost) -> None: ...   # registers on APP_READY
```

- `JevConfig` becomes public because the README's API Reference and shape §11 import it from
  the package root. Its four fields are the four `[jev]` keys (C2), and `repr(JevConfig())`
  contains no credential value, because the dataclass holds none.
- `JevDecisionProvider`, `JevTransport`, `UrllibTransport` and `WireResponse` stay in the
  private `_provider` module. They are not part of this contract. Tests may import them, as
  they do today.

### C2 — Configuration: section `[jev]`

| Key | Type | Default | Chain env spelling |
|---|---|---|---|
| `endpoint` | URL string | `https://api.typesafe.ai/v1/systemone` | `JEV_ENDPOINT` |
| `credential_env` | env-var name, `^[A-Za-z_][A-Za-z0-9_]*$` | `JEV_API_KEY` | `JEV_CREDENTIAL_ENV` |
| `model` | string | `jev-1.13-free` | `JEV_MODEL` |
| `timeout_seconds` | number | `30.0` | `JEV_TIMEOUT_SECONDS` |

- **Declared keys only (spec B3):** the section is built from the four keys above. Every
  other key the chain resolves for `jev` (from a file, or from any `JEV_*` variable, including
  `JEV_API_KEY` as `api_key`) is ignored. It is never warned about, never logged, and never
  causes a fallback.
- **Unusable value (spec B4, B5):** a non-numeric `timeout_seconds`, or an illegal
  `credential_env`, triggers one `WARNING` on logger `functualize_decision_jev._plugin` at boot,
  and the defaults are used. The message names the section and the offending key, and never a
  value of `credential_env`.

### C3 — Credential source

At every `choose`, the provider reads `os.environ[<credential_env>]`. Unset or empty means
not configured (C4). The value is used only as the bearer token (C5) and is redacted from every
error detail (unchanged).

### C4 — Refusal when no key is available

```python
DecisionUnavailableError(
    kind=DecisionFailure.NOT_CONFIGURED,
    provider="jev",
    detail=f"{credential_env} is not set",     # e.g. "JEV_API_KEY is not set"
    status=None,
)
str(error) == "jev not_configured: JEV_API_KEY is not set"
```

The gate records this as the failed rung's detail and takes the declared fallback (core,
unchanged). Nothing is sent.

### C5 — Request to the endpoint (wire unchanged)

```text
POST <endpoint>
Authorization: Bearer <value of $credential_env>
Content-Type: application/json
User-Agent: functualize-decision-jev/<installed version>

{"model": <request.model or [jev] model>, "state": <text>,
 "questions": {"decision": {"type": "choice", "instructions": <str>, "criteria": {<option>: <meaning>}}}}
```

The response mapping (`200` choice union to a candidate; `429` to `rate_limited` with
`Retry-After`; other statuses to `refused`; a non-JSON or off-shape `200` to `malformed`;
no response to `unreachable`) is unchanged. One request per `choose`.

### C6 — Package layout (the published distribution and its source directory)

```text
plugins/domains/functualize-decision-jev/
├── LICENSE            byte-identical to plugins/domains/functualize-ai/LICENSE
├── NOTICE             byte-identical to plugins/domains/functualize-ai/NOTICE
├── README.md          Tier 1 template; adds Configuration, "Using opencode's System One
│                      service", "Upgrading from 0.1.0"
├── examples/
│   ├── README.md      scenario table, live command + prerequisites, hermetic command
│   └── <scenario>/    provisional name (shape: parcel_route)
│       ├── <scenario>.py
│       └── test_<scenario>.py
├── src/functualize_decision_jev/   (unchanged layout; py.typed kept)
└── tests/             provider, wire, plugin-boot and live tests
```

Entry point `functualize.plugins: jev = "functualize_decision_jev:JevPlugin"` is unchanged.
So is membership in core's `[all]` extra.

### C7 — Example output (provisional wording, fixed shape)

One line per run on stdout, then exit 0 whichever route was taken:

```text
route=<declared option>  decided_by=<decision|fallback>
detail=jev not_configured: <credential_env> is not set     # only when no key was available
```

The values are the ones `functualize.app.utils.decision_record(...)` reports for the gate
(`route`, `decided_by`); the example prints them and does not compute them.

### C8 — Live test interface (release-time, operator host)

| Variable | Meaning | Default when unset |
|---|---|---|
| `JEV_CREDENTIAL_ENV` | name of the variable holding the key | `JEV_API_KEY` |
| `<that variable>` | the key; absent means the module is skipped, and the reason names the variable | — |
| `JEV_ENDPOINT` | host to call | `https://api.typesafe.ai/v1/systemone` |
| `JEV_MODEL` | model identifier sent | `jev-1.13-free` |

A run never prints the key. A `429` skips with the service's `Retry-After`.

### C9 — Documentation surfaces that state the contract

`plugins/PUBLISHING.md` (Jev row `1 — Ready`), `src/functualize/_cli/data/plugin_catalog.toml`
(the `jev` description), `docs/guides/workflows.md` (the decision-gate paragraph), and
`CHANGELOG.md` `[Unreleased]` (the 0.1.0 upgrade note, spec B9).
