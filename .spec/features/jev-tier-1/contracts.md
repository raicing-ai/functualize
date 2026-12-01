## Contracts — jev-tier-1 (revision 3)

These are the external interfaces only: what a user, an operator, the gate, or the Jev
endpoint can observe. The behaviour behind each is in `spec.md` §5. Names marked
*provisional* may be renamed in Plan without reopening the spec.

### C1 — Public Python surface (`functualize_decision_jev`)

```python
__all__ = ["JevConfig", "JevPlugin"]          # was ["JevPlugin"]

class JevConfig(pydantic.BaseModel):           # frozen; unknown keys ignored
    """The provider's settings, resolved from config section ``[jev]``."""
    endpoint: str = "https://api.typesafe.ai/v1/systemone"
    model: str = "jev-1.13-free"
    timeout_seconds: float = 30.0
    api_key: Secret[str] | None = Field(default=None, json_schema_extra={"secret": True})

class JevPlugin:
    name: str = "jev"
    version: str                              # unchanged by this feature
    description: str                          # no "Experimental" (spec B12)
    def __call__(self, app: PluginHost) -> None: ...   # registers on APP_READY
```

- `Secret` is `functualize.types.Secret`. `functualize.app.utils.is_secret_field(
  JevConfig.model_fields["api_key"])` is `True` (spec P11: the flag is what makes an optional
  secret field answer `True`).
- `repr(JevConfig(api_key="…"))` shows `api_key=Secret('•••')`, and
  `JevConfig(...).model_dump_json()` masks it.
- `JevConfig` was a frozen dataclass and becomes a Pydantic model, like its siblings
  `AIConfig` (`plugins/domains/functualize-ai/src/functualize_ai/_config.py`) and `MCPConfig`.
  Construction by keyword is unchanged, and attribute access is unchanged except that `api_key`
  is new.
- `JevDecisionProvider`, `JevTransport`, `UrllibTransport` and `WireResponse` stay private in
  `_provider`. `JevDecisionProvider` keeps its keyword-only `credential` supplier as a test seam.
  Its default reads `config.api_key`.

### C2 — Configuration: section `[jev]`

| Key | Type | Default | Chain env spelling |
|---|---|---|---|
| `endpoint` | URL string | `https://api.typesafe.ai/v1/systemone` | `JEV_ENDPOINT` |
| `model` | string | `jev-1.13-free` | `JEV_MODEL` |
| `timeout_seconds` | number | `30.0` | `JEV_TIMEOUT_SECONDS` |
| `api_key` | secret string | none | `JEV_API_KEY` |

- **Declared keys only (spec B3):** every other key the chain resolves for `jev` is ignored. It
  is never warned about, never logged, and never causes a fallback.
- **Unusable value (spec B5):** a non-numeric `timeout_seconds` triggers one `WARNING` on logger
  `functualize_decision_jev._plugin` at boot, and the defaults are used. The message names the
  section and the offending field names (each error's `loc`), and never an input value.
- **Read time:** once, at `APP_READY`.

### C3 — Refusal when no key is available

```python
DecisionUnavailableError(
    kind=DecisionFailure.NOT_CONFIGURED,
    provider="jev",
    detail="JEV_API_KEY is not set",
    status=None,
)
str(error) == "jev not_configured: JEV_API_KEY is not set"
```

The gate records this as the failed rung's detail and takes the declared fallback (core,
unchanged). Nothing is sent.

### C4 — Request to the endpoint (wire unchanged)

```text
POST <endpoint>
Authorization: Bearer <api_key>
Content-Type: application/json
User-Agent: functualize-decision-jev/<installed version>

{"model": <request.model or [jev] model>, "state": <text>,
 "questions": {"decision": {"type": "choice", "instructions": <str>, "criteria": {<option>: <meaning>}}}}
```

The response mapping is unchanged: a `200` choice union becomes a candidate; `429` becomes
`rate_limited` with `Retry-After`; other statuses become `refused`; a non-JSON or off-shape `200`
becomes `malformed`; no response becomes `unreachable`. There is one request per `choose`, and the
key is redacted from every response-derived detail.

### C5 — Package layout

```text
plugins/domains/functualize-decision-jev/
├── LICENSE            byte-identical to plugins/domains/functualize-ai/LICENSE
├── NOTICE             byte-identical to plugins/domains/functualize-ai/NOTICE
├── README.md          Tier 1 template; adds Configuration (and where the key comes from),
│                      "Using opencode's System One service", "Upgrading from 0.1.0"
├── examples/
│   ├── README.md
│   └── parcel_route/  (provisional name)
│       ├── parcel_route.py
│       └── test_parcel_route.py
├── src/functualize_decision_jev/   (+ _config.py; py.typed kept)
└── tests/             config, provider, wire, plugin-boot and live tests (+ conftest.py)
```

The entry point `functualize.plugins: jev = "functualize_decision_jev:JevPlugin"` is unchanged,
and so is membership in core's `[all]` extra.

### C6 — Example output (provisional wording, fixed shape)

```text
route=<declared option>  decided_by=<decision|fallback>
detail=jev not_configured: JEV_API_KEY is not set     # only when no key was available
```

The values are the ones `functualize.app.utils.decision_record(...)` reports for the gate.

### C7 — Live test interface (release-time, operator host)

| Variable | Meaning | When unset |
|---|---|---|
| `JEV_API_KEY` | the key | the module is skipped, and the reason names `JEV_API_KEY` |
| `JEV_ENDPOINT` | host to call | `https://api.typesafe.ai/v1/systemone` |
| `JEV_MODEL` | model identifier sent | `jev-1.13-free` |

The opencode form is `JEV_API_KEY=<opencode key> JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone`.
The key is never printed, and a `429` skips.

### C8 — Documentation surfaces that state the contract

`plugins/PUBLISHING.md` (the Jev row reads `1 — Ready`), `src/functualize/_cli/data/plugin_catalog.toml`,
`docs/guides/workflows.md`, `contributor/architecture/codemaps/overview.md`, and
`CHANGELOG.md` `[Unreleased]` (the 0.1.0 upgrade note).
