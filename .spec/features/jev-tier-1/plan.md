## Plan — jev-tier-1 (revision 3)

Inputs: `spec.md` revision 3 (the `api_key` amendment) and `contracts.md` revision 3. The
branch is merged up to `origin/master` @ `5651f228`. Since the shape's base, master moved only
in `CHANGELOG.md` and `plugins/PUBLISHING.md` (secrets `py.typed`), and neither change touches
the Jev rows. Revision 2 of this plan (`1db273fc`) carried a `credential_env` design and a
`_JevSection` adapter. Both are gone.

### 1. Architecture pass: how it was mapped

| Tool | Question | Answer |
|---|---|---|
| zvec-grep (index built for this checkout, 970 files) | What does the prose say the region is for? | ADR-030 (provider proposes, gate decides); ADR-008 and `docs/guides/configuration.md` § Credentials (a credential is an ordinary secret-marked field); ADR-042 (an unknown key is never fatal); `plugin-development.md` (Examples; Key Rules: public API only, 50 ms import budget) |
| serena (`get_symbols_overview`, `find_referencing_symbols`, activated by absolute path) | What is in the modules, and who references what the change touches? | `_plugin.py`: `JevPlugin.{__call__,_on_app_ready,_resolve_config}`, `_SECTION`. `JevConfig` is referenced in `_plugin._resolve_config` (5 sites) and `JevDecisionProvider.__init__`. `_from_environment` is referenced once, as the default supplier (`_provider.py:131`) |
| `rg` (tests are outside serena's view of the package) | Which tests and harnesses construct the provider or config? | `tests/plugins/test_jev_decision_provider.py` (6 sites), `tests/plugins/test_jev_live.py:54`, `tests/integration/test_decision_gate_e2e.py:216`, `tests/integration/test_decision_fallback_e2e.py:182` (both pass `credential=`), and `tests/hermetic_eval/comparators.py:138-142` (relies on the default supplier reading `OPENCODE_API_KEY`) |
| graphify | Which way do the dependencies point? | **Not usable.** `graphify-out/graph.json` was built at `2269b8d3`, which is not in this branch's history, and `get_neighbors("JevPlugin")` returns no node. The direction below comes from the import lines (`rg -n "^from\|^import" …/src`) and `codemaps/dependencies.md` |
| codemaps | Does the map agree with the repo's account? | `overview.md:73` calls decision-jev "the experimental provider behind the `decision` gate strategy". That is consistent, and the word becomes stale (task 4.2) |
| sibling configs | How do other plugins shape a section? | `functualize-ai/_config.py` `AIConfig(BaseModel)` and `functualize-mcp/_config.py` `MCPConfig(BaseModel)`, each resolved by `resolve_model(section, Model)`, with Pydantic ignoring extra keys |
| probes (this revision) | Can a plugin declare a secret field, and what does it cost? | `is_secret_field` is `False` for `Secret[str] \| None` and `True` with `json_schema_extra={"secret": True}` (spec P11). `str(ValidationError)` echoes `input_value` (P12). `import functualize_decision_jev` already imports `pydantic` (41 ms cumulative, through `functualize.plugin`) and neither `urllib.request` nor `http.client` (`-X importtime`) |

### 2. BEFORE

```text
 entry point functualize.plugins:jev
        │
 ┌─ plugins/domains/functualize-decision-jev/src/functualize_decision_jev ─────────────────┐
 │ __init__.py ──► _plugin.py ───────────────► functualize.plugin (PUBLIC core)            │
 │                  JevPlugin._resolve_config                                              │
 │                    app.configuration.resolve_model("jev", JevConfig) ──────────┐       │
 │                    ↳ JevConfig(**all keys)  ✗ any stray key → warn + defaults   │       │
 │                    ↳ rebuild JevConfig(model, endpoint, timeout) field by field │       │
 │                  ▼ lazy import at APP_READY                                     │       │
 │                _provider.py ──► _wire.py ──► functualize.plugin                 │       │
 │                  @dataclass JevConfig(model, endpoint=opencode, timeout)        │       │
 │                  _CREDENTIAL_VARIABLE = "OPENCODE_API_KEY"                      │       │
 │                  _from_environment() ── os.environ   ◄── bypasses the chain     │       │
 │                  JevDecisionProvider.choose ── UrllibTransport ── POST endpoint │       │
 └────────────────────────────────────────────────────────────────────────────────┼───────┘
 core (untouched): _types/host.ConfigurationView ◄─ _app/configuration_facade ─► _app/impl.resolve_model
                   ─► _config/chain.resolve_section("jev") ─► EnvSource.keys (every JEV_*), file, vault…
                   ─► cls(**every resolved key)
 tests: tests/plugins/test_jev_{decision_provider,wire,live}.py (root)
```

Layers: the plugin package sits outside core and imports **only** the public
`functualize.plugin`. Inside core, `ConfigurationView` is a `_types/` port that `_app/`
implements over the `_config/` peer. No import-linter contract covers `plugins/**`, and the
plugin rule "never import `functualize._*`" holds.

**Smells the BEFORE carries** (catalogue: `design-patterns-refactoring`, ch32–ch36):

- **Shotgun Surgery** on `JevConfig` (`_provider.py`) and `JevPlugin._resolve_config`
  (`_plugin.py:64-91`). The field list lives in two modules, so adding a field means editing
  both, and missing the second silently ignores the setting (spec P5).
- **A hard-coded external identity that bypasses configuration** (not a catalogue smell, so
  described plainly): `_CREDENTIAL_VARIABLE` (`_provider.py:51`) and the opencode default endpoint
  (`_provider.py:112`).
- **Duplicate Code (minor)**: `_PROVIDER = "jev"` in both `_provider.py` and `_wire.py`.
- **A policy defect, not a smell**: one unknown key discards the section, against ADR-042.

### 3. AFTER

```text
 ┌─ functualize_decision_jev ──────────────────────────────────────────────────────────────┐
 │ __init__.py   __all__ = [JevConfig, JevPlugin]                                          │
 │    ├──► _config.py  (NEW; imports pydantic + functualize.types.Secret: both already      │
 │    │                 loaded by today's package import; no HTTP stack)                   │
 │    │      class JevConfig(BaseModel, frozen=True)        # extra keys ignored (default) │
 │    │        endpoint = typesafe · model · timeout_seconds: float                       │
 │    │        api_key: Secret[str] | None = Field(None, json_schema_extra={"secret": True})│
 │    └──► _plugin.py ──► functualize.plugin (public)                                      │
 │           JevPlugin._resolve_config                                                     │
 │             resolve_model("jev", JevConfig) ──► core (unchanged) ─► JevConfig(**keys)   │
 │             except ValidationError: WARNING naming each error's loc (no input) → JevConfig()
 │           ▼ lazy import at APP_READY (unchanged)                                        │
 │         _provider.py ──► _config.py, _wire.py, functualize.plugin                       │
 │           JevDecisionProvider(config, *, transport, credential)                         │
 │             default credential: config.api_key.get_secret_value() if set              │
 │             not_configured detail: "JEV_API_KEY is not set"                             │
 └─────────────────────────────────────────────────────────────────────────────────────────┘
 core: no change.   catalog: one string in src/functualize/_cli/data/plugin_catalog.toml (data)
 tests:   plugins/domains/functualize-decision-jev/tests/    (moved; root copies deleted)
 example: plugins/domains/functualize-decision-jev/examples/parcel_route/
 CI:      .github/workflows/ci.yml  plugin-decision-jev   # TRANSITIONAL until the shared matrix
```

What crosses a boundary: nothing new. The plugin still reaches core only through
`app.configuration.resolve_model` and `app.gates.register_gate_strategy`, plus the public
`functualize.types.Secret`. No `src/functualize/**` import changes, so `lint-imports` is
unaffected.

#### Candidates considered, and the smells each would introduce

1. **Keep a frozen dataclass and adapt with `_JevSection`** (revision 2). This is now
   rejected. Pydantic already answers "ignore extras", validates `Secret[str]` from a string,
   and gives `is_secret_field` a `FieldInfo`. The adapter would be a **Middle Man** that
   duplicates what the sibling `[ai]` / `[mcp]` configs get for free.
2. **Keep `JevConfig` in `_provider.py`** and re-export it from the root. Rejected: it pulls
   `urllib.request` and `http.client` into every boot, against the 50 ms budget
   (`contributor/reference/performance.md`) and the import gate (AC-10).
3. **Read the key in `_provider` from the environment as `JEV_API_KEY` directly.** Rejected:
   it is the same bypass of the chain the BEFORE has, under a new name. The vault and file
   sources would never reach it.
4. **Selected: a Pydantic `JevConfig` in a stdlib-plus-pydantic `_config.py`, resolved
   directly by `resolve_model`.** It removes the Shotgun Surgery (the field list lives once,
   and `_resolve_config` returns what `resolve_model` built). It removes the bypass (the key
   is a chain field). It introduces no adapter, no new port and no new import at the root.
   `JevConfig` changes kind from dataclass to model, so `contracts.md` C1 records it.

Forbidden-pattern check (`.spec/CONSTITUTION.md`): no module-level mutable state, no ABC, no
class near 500 LOC (`_provider.py`, 233 lines, shrinks), no hard-coded config path, and no
`functualize._*` import in plugin source. Clean.

#### Spec revisions this pass caused

None to behaviour. Three facts the plan adds:

- `tests/hermetic_eval/comparators.py` relied on the old default supplier. It keeps its
  documented `OPENCODE_API_KEY` workflow (`contributor/reference/hermetic-evaluation.md`) by
  passing `credential=lambda: os.environ.get("OPENCODE_API_KEY")` beside its pinned opencode
  endpoint.
- `_config.py` imports `pydantic` directly, so `pydantic>=2.0.0` (core's floor) is declared in
  the package's dependencies. `functualize-ai` declares it the same way, and `functualize-mcp`
  does not.
- `api_key` needs both `Secret[str]` and the `secret` flag (spec P11).

### 4. Skills consulted

- `design-patterns-refactoring` (user-level; Refactoring.Guru catalogue): ch34 *Shotgun
  Surgery* (Move Method / Move Field), ch36 *Middle Man* (the reason candidate 1 is now
  rejected), ch35 *Duplicate Code*, and ch32 *Primitive Obsession* (checked; not claimed).
- `python-design-patterns` (repo, `.agents/skills/python-design-patterns`): single
  responsibility (`_config.py` owns the settings, `_provider.py` the round trip) and KISS (no
  adapter, no new port).

### 5. Technical approach, by spec behaviour

- **B1, B2, B3 (`_config.py`, `__init__.py`).** `JevConfig(BaseModel)` with
  `model_config = ConfigDict(frozen=True)`, so extras are ignored by Pydantic's default, plus the
  four fields above. `__init__.py` exports it. Pydantic coerces `JEV_TIMEOUT_SECONDS="45"` to a
  float.
- **B2, B4 (`_provider.py`).** Import `JevConfig` from `_config` and keep it in `__all__`, so the
  six test imports and the comparator keep working. Delete `_CREDENTIAL_VARIABLE`, the
  dataclass, and `_from_environment`. The default supplier becomes
  `lambda: key.get_secret_value() if (key := config.api_key) is not None else None`. The
  `not_configured` detail is the constant `"JEV_API_KEY is not set"`. The existing `_without`
  and `_scrubbed` redaction is unchanged, keyed on the resolved key.
- **B3, B5 (`_plugin.py`).** `resolved = app.configuration.resolve_model(_SECTION, JevConfig)`.
  The `isinstance` check stays, and the field-by-field rebuild is deleted. On
  `pydantic.ValidationError`, log
  `"JevPlugin: the [jev] config section could not be used (invalid: %s); using the defaults"`
  with `", ".join(".".join(map(str, e["loc"])) for e in exc.errors())`. On any other exception,
  log its *type name* only. Every exception is handled outside the `except` block (the same
  `failure = …; raise` shape `_provider.choose` uses), so no chained traceback carries an input.
- **B8 (example).** `parcel_route.py` declares the shape §5 workflow on a `FunctualizeApp` and
  prints C6's lines from `decision_record`. `test_parcel_route.py` serves recorded bodies from a
  `ThreadingHTTPServer(("127.0.0.1", 0), …)` thread, modelled on
  `tests/vault_remote/mock_vault.py:58`. It runs the scenario with `JEV_ENDPOINT` pointed at the
  stub and `JEV_API_KEY` set to a sentinel, with `cwd`, `HOME` and `XDG_*` in `tmp_path`. It
  covers three cases: an accepted decision, a fallback, and no key. The bodies have the shape
  measured at opencode's host on 2026-11-30.
- **B9 (tests).** `git mv` the root files, and add a package `tests/conftest.py` with an autouse
  fixture that strips `JEV_*` and `OPENCODE_API_KEY`. Add `test_jev_config.py` (defaults,
  `is_secret_field`, masked `repr`, ignored extras) and `test_jev_plugin.py` (the B9 boot cases
  on a real `FunctualizeApp`; for the header case the endpoint is a loopback stub that records the
  `Authorization` it received).
- **B11 (live test).** At import, capture `JEV_API_KEY`, `JEV_ENDPOINT` and `JEV_MODEL` from
  `os.environ` (before the conftest strips them), and build
  `JevConfig(**{k[4:].lower(): v for k, v in captured.items()})`. Skip the module with
  `"JEV_API_KEY is not set: …"` when there is no key.
- **B13 (CI).** Copy `plugin-substrate-sqlite` as `plugin-decision-jev` with a
  `# TRANSITIONAL(plugin-suites matrix): …` comment.
- **B10, B12 (docs).** README rewrite; `PUBLISHING.md` row 217 and :222-228;
  `plugin_catalog.toml:96`; `docs/guides/workflows.md:320-321`; `codemaps/overview.md:73`;
  `pyproject.toml` `description`; `CHANGELOG.md` `[Unreleased]`.

### 6. Surviving smells

1. **Duplicate Code (minor)**: `_PROVIDER = "jev"` in `_provider.py` and `_wire.py`. It is
   pre-existing and untouched, because folding it is a pure refactor and mixing it in would break
   "never mix feature and refactor". **Needs maintainer review: no.**
2. **Silent ignore of a mistyped key** (a policy consequence, not a catalogue smell): a typo
   like `[jev] endpiont` is ignored and reported nowhere until the inspection-surface backlog
   lands. The member decided this (2026-12-01; ADR-042 places reporting on `config path` /
   `info --json`). **Needs maintainer review: no, already decided.**

The revision-2 entry **Middle Man (`_JevSection`)** is gone. No adapter exists in this design.

### 7. Risks

- **Release PR #99** also edits the Jev row of `plugins/PUBLISHING.md:217`. Whichever lands
  second resolves one line.
- **The key now lives in process memory for the app's life**, inside `JevConfig` as a `Secret`.
  This is accepted by the member's amendment ("read once, at `APP_READY`"). `Secret` masks
  `str`, `repr` and JSON. A plain `model_dump()` returns the `Secret` object itself, which still
  masks (`docs/guides/configuration.md` § Credentials).
- **A fallback on an invalid `timeout_seconds` also drops a resolved key** (spec B5). The gate
  then reports `not_configured`, which could mislead. The boot warning names `timeout_seconds`,
  and the README's configuration section says so.
- **The default host is unverified with a key** (shape §10). AC-11 reports that leg as *not
  run* until a host-issued key exists.
