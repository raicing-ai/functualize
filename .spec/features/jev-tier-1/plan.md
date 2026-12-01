## Plan — jev-tier-1

Inputs: `spec.md` (confirmed 2026-12-01) and `contracts.md`. The branch is merged up to
`origin/master` @ `5651f228`. Since the shape's base, master moved only in `CHANGELOG.md` and
`plugins/PUBLISHING.md` (the two secrets plugins gained `py.typed`), and neither change
touches the Jev rows (`git diff --stat 736375b0 origin/master -- <touched paths>`).

### 1. Architecture pass: how it was mapped

| Tool | Question | Answer |
|---|---|---|
| zvec-grep (index built for this checkout, 970 files) | What does the prose say the region is for? | ADR-030 (provider proposes, gate decides); ADR-008 and `configuration.md` (no config-side pointer to a secret); ADR-042 (an unknown key is never fatal); `plugin-development.md` (Examples, Key Rules: public API only, 50 ms import budget) |
| serena (`get_symbols_overview`, `find_referencing_symbols`, activated by absolute path) | What is in the modules, and who references the symbols the change touches? | `_plugin.py`: `JevPlugin.{__call__,_on_app_ready,_resolve_config}`, `_SECTION`. `JevConfig` is referenced in `_plugin._resolve_config` (5 sites) and `JevDecisionProvider.__init__`. `_from_environment` is referenced once, as the default supplier (`_provider.py:131`) |
| `rg` (tests are outside serena's view of the package) | Which tests and harnesses construct the provider or config? | `tests/plugins/test_jev_decision_provider.py` (6 sites), `tests/plugins/test_jev_live.py:54`, `tests/integration/test_decision_gate_e2e.py:216`, `tests/integration/test_decision_fallback_e2e.py:182`, `tests/hermetic_eval/comparators.py:138-142` |
| graphify | Which way do the dependencies point? | **Not usable here.** `graphify-out/graph.json` was built at `2269b8d3`, which is not in this branch's history (`git rev-list` fails), and `get_neighbors("JevPlugin")` returns *no node*. The dependency direction below therefore comes from the import lines (`rg -n "^from\|^import" plugins/domains/functualize-decision-jev/src`) and from `contributor/architecture/codemaps/dependencies.md` |
| codemaps | Does the map agree with the repo's own account? | `overview.md:73` calls decision-jev "the experimental provider behind the `decision` gate strategy, whose contract (`DecisionProvider`) lives in core". That agrees with the map, and its word "experimental" becomes stale with this feature (task 4.2). `dependencies.md` puts `_config`, `_gate` and `_plugins` as peers under `_app` |

### 2. BEFORE

```text
                         ┌──────────────── core: src/functualize ─────────────────────────────┐
 entry point             │ PUBLIC   functualize.plugin  (PluginHost, DecisionGateResolver,     │
 functualize.plugins:jev │          ChoiceRequest, DecisionUnavailableError, DecisionFailure)  │
        │                │             ▲                                                       │
        ▼                │ _types/host.py  ConfigurationView.resolve_model(section, cls)        │
 ┌─ plugin package: plugins/domains/functualize-decision-jev/src/functualize_decision_jev ─┐ │
 │ __init__.py ──► _plugin.py ───────► functualize.plugin (public)    │ _app/configuration_facade│
 │                  │  JevPlugin._on_app_ready                         │   └► _app/impl.resolve_model
 │                  │  JevPlugin._resolve_config ── app.configuration  ─┼──►     chain.resolve_section("jev")
 │                  │      resolve_model("jev", JevConfig)              │      ├ EnvSource.keys: EVERY JEV_* var
 │                  │      ↳ JevConfig(**all keys)  ✗ one stray key    │      └ FileSource keys
 │                  │      ↳ rebuild JevConfig field by field           │      cls(**resolved)  ← all keys
 │                  ▼  (lazy import at APP_READY)                       │
 │                _provider.py ──► _wire.py ──► functualize.plugin      │
 │                  JevConfig(model, endpoint=opencode, timeout)        │
 │                  _CREDENTIAL_VARIABLE = "OPENCODE_API_KEY"           │
 │                  _from_environment() ── os.environ ◄── bypasses chain│
 │                  JevDecisionProvider.choose ── UrllibTransport ── HTTP POST endpoint
 └─────────────────────────────────────────────────────────────────────────────────────────┘ │
                         └─────────────────────────────────────────────────────────────────────┘
 tests: tests/plugins/test_jev_{decision_provider,wire,live}.py  (root, collected by test-fast/test-full)
```

Layers: the plugin package sits outside core and imports **only** the public
`functualize.plugin`. Inside core, `ConfigurationView` is a `_types/` port, and
`_app/` (the composition root) implements it over the `_config/` peer layer. No import-linter
contract covers `plugins/**`. The plugin's own rule ("never import `functualize._*`",
`plugin-development.md` Key Rules 1) holds and keeps holding.

**Smells the BEFORE carries** (catalogue: `design-patterns-refactoring`, ch32–ch36):

- **Shotgun Surgery**, on `JevConfig` (`_provider.py`) and `JevPlugin._resolve_config`
  (`_plugin.py:64-91`). Knowledge of the config's fields lives in two modules. Adding a field
  means editing the dataclass *and* the field-by-field rebuild, and missing the second
  silently ignores the setting (shape §10, spec P5). The fix is *Move Method*: the value object
  learns to build itself from a section.
- **A hard-coded external identity that bypasses configuration** (not a catalogue smell, so
  described plainly): `_CREDENTIAL_VARIABLE` (`_provider.py:51`) and the opencode default
  endpoint (`_provider.py:112`). Two of the four service facts are module constants, read
  around the chain that resolves the other two.
- **Duplicate Code (minor)**: `_PROVIDER = "jev"` is defined in both `_provider.py` and
  `_wire.py`. Out of scope, and it survives (§6).
- **The policy defect, not a smell**: one unknown key discards the whole section, which
  contradicts ADR-042 (`spec.md` §3, `research.md` R1).

### 3. AFTER

```text
 ┌─ plugin package: functualize_decision_jev ──────────────────────────────────────────────┐
 │ __init__.py  __all__ = [JevConfig, JevPlugin]                                           │
 │    ├──► _config.py   (NEW; stdlib only: dataclasses, re, collections.abc)               │
 │    │      JevConfig(model, endpoint=typesafe, timeout_seconds, credential_env="JEV_API_KEY")
 │    │        __post_init__: credential_env must match ^[A-Za-z_][A-Za-z0-9_]*$ (no echo) │
 │    │        from_section(values) -> JevConfig   declared keys only; coerces; no echo   │
 │    └──► _plugin.py ──► functualize.plugin (public)                                      │
 │           JevPlugin._resolve_config                                                     │
 │             app.configuration.resolve_model("jev", _JevSection) ──► core (unchanged)    │
 │             _JevSection(**every key) ─► JevConfig.from_section(...)  (keeps no extras)  │
 │             on ValueError/TypeError: one WARNING (message only, no value) + JevConfig() │
 │           ▼ (lazy import at APP_READY, unchanged)                                       │
 │         _provider.py ──► _config.py, _wire.py, functualize.plugin                       │
 │           JevDecisionProvider(config, *, transport, credential)                         │
 │             default supplier: os.environ.get(config.credential_env) at call time        │
 │             not_configured detail: f"{config.credential_env} is not set"                │
 └─────────────────────────────────────────────────────────────────────────────────────────┘
 core: no change (resolve_model still hands every key to the class it is given)
 tests:    plugins/domains/functualize-decision-jev/tests/   (moved; root copies deleted)
 example:  plugins/domains/functualize-decision-jev/examples/parcel_route/  (loopback endpoint)
 CI:       .github/workflows/ci.yml  plugin-decision-jev  # TRANSITIONAL until the shared matrix
```

What changes across a boundary: nothing new. The plugin still calls only
`app.configuration.resolve_model` and `app.gates.register_gate_strategy`, through the public
`functualize.plugin` port. Core is untouched except one string in
`src/functualize/_cli/data/plugin_catalog.toml` (data, no import). `uv run lint-imports` is
unaffected, because no `src/functualize/**` import changes.

#### Candidates considered, and the smells each would have introduced

1. **Filter the extras inside `_plugin._resolve_config`** (keep `JevConfig` in `_provider`,
   drop unknown keys in the plugin). Rejected: it adds a third place that knows the field list,
   which deepens the Shotgun Surgery instead of removing it.
2. **Pass `JevConfig.from_section` (a function) to `resolve_model`.** Rejected: the port is
   typed `model_class: type[object]`, so passing a callable lies to it. The AFTER uses a
   one-method `_JevSection` class instead.
3. **Make `JevConfig` a Pydantic model with `extra="ignore"`** (what `[ai]` does). Rejected:
   it adds an undeclared direct dependency on `pydantic` and changes the frozen-dataclass type
   that `contracts.md` C1 publishes. Validation of four fields does not need it.
4. **Re-export `JevConfig` from `_provider` through the root `__init__`.** Rejected: importing
   `_provider` pulls `urllib.request` and `http.client` into every boot of every app with the
   package installed, which is the cost `_plugin._on_app_ready` defers today, against the 50 ms
   budget in `contributor/reference/performance.md`. A stdlib-only `_config.py` keeps the root
   import as light as now. `_provider` keeps `JevConfig` in its `__all__` as an import, so
   `from functualize_decision_jev._provider import JevConfig` (6 test sites, the comparator)
   keeps working.
5. **Selected: a value object that builds and validates itself (`_config.py`), plus a
   one-method adapter (`_JevSection`) in `_plugin.py`.** It removes the Shotgun Surgery: the field
   list lives in `JevConfig` alone. It introduces one small class whose only job is to
   satisfy `resolve_model`'s constructor convention. That class is declared in §6.

Forbidden-pattern check (`.spec/CONSTITUTION.md`): no module-level mutable state is added
(`_SECTION` and the name pattern are constants), no ABC is used, no class grows near 500 LOC
(`_provider.py` is 233 lines and shrinks), no hard-coded config path is added, and no
`_`-prefixed core import is added. Clean.

#### Spec revisions this pass caused

None to behaviour. Two premises are added to `spec.md` §2's account by this plan, not changed:
`tests/hermetic_eval/comparators.py` relies on the old default credential (it pins opencode's
endpoint and must now also pin `credential_env="OPENCODE_API_KEY"`, so its documented
`OPENCODE_API_KEY` workflow in `contributor/reference/hermetic-evaluation.md` stays true); and
the package's `pyproject.toml` `description` says "Experimental", which is a B11 surface that
`spec.md` did not list. Both are tasks below.

### 4. Skills consulted

- `design-patterns-refactoring` (user-level; Refactoring.Guru catalogue): ch34 *Shotgun
  Surgery* (fix: Move Method / Move Field), ch32 *Primitive Obsession* (checked and **not**
  claimed: `credential_env` is a name with one validation rule, not a type code), ch35
  *Duplicate Code*.
- `python-design-patterns` (repo, `.agents/skills/python-design-patterns`): the principles
  applied are single responsibility (`_config.py` owns the settings, `_provider.py` owns the
  round trip) and KISS (no Pydantic, no new port).

### 5. Technical approach, by spec behaviour

- **B1, B2, B4 (`_config.py`, `_provider.py`, `__init__.py`).** Add `credential_env`; change
  the `endpoint` default. `__post_init__` raises `ValueError("credential_env is not a legal
  environment variable name")`, a message that never contains the value. `from_section(values:
  Mapping[str, object])` picks the four declared keys, coerces `timeout_seconds` with `float()`
  (raising `ValueError("timeout_seconds is not a number")` from `None`, so no chained message
  echoes the value) and the strings with `str()`, then constructs. The provider's default supplier
  becomes a closure over `config.credential_env`. The `not_configured` detail uses the same name.
  `_CREDENTIAL_VARIABLE` and `_from_environment` are deleted.
- **B3, B5 (`_plugin.py`).** `_JevSection.__init__(self, **values)` sets
  `self.config = JevConfig.from_section(values)` and keeps nothing else, so the object the core's
  `AFTER_CONFIG_RESOLVE` hook receives never holds an undeclared value such as `JEV_API_KEY`'s.
  `_resolve_config` catches `(ValueError, TypeError)` and logs
  `"JevPlugin: the [jev] config section could not be used (%s); using the defaults"` with the
  exception's own message. With the messages above, that message contains no value.
- **B7 example (`examples/parcel_route/`).** `parcel_route.py` declares the workflow from shape
  §5 (`Gate(name="route", awaits=RouteChoice, decide=ChoiceDecision(...,
  fallback="human_review"))`), runs it on a `FunctualizeApp`, and prints C7's lines from
  `decision_record`. `test_parcel_route.py` serves recorded bodies from an `http.server` on
  `127.0.0.1:0` in a thread, then runs the scenario with `JEV_ENDPOINT` pointing at it,
  `JEV_CREDENTIAL_ENV` naming a sentinel variable, `cwd` and `HOME`/`XDG_*` in `tmp_path`, so it
  goes through the entry point, the chain, the real provider and `UrllibTransport`. Three cases:
  - a high-confidence `choice` body, giving `decided_by=decision`;
  - a low-margin body, giving `decided_by=fallback`;
  - no key under a non-default `credential_env`, giving the `not_configured` detail.

  The recorded body shape is the one measured on 2026-11-30 at opencode's host
  (`model`, `answers.decision.{type,choice,confidence,probabilities}`, `usage`).
- **B8 (tests).** `git mv` the three root files. Then add `tests/test_jev_config.py` (from_section,
  validation without echo, defaults: AC-1) and `tests/test_jev_plugin.py` (the boot-path cases
  in B8, using a real `FunctualizeApp` in `tmp_path`, `caplog`, and `monkeypatch` for env). A
  package-local `tests/conftest.py` autouse fixture strips `JEV_*` and `OPENCODE_API_KEY` from
  the environment, so the suite is hermetic on the operator host. The live test opts back in
  explicitly from `os.environ` captured before that fixture runs, at module import.
- **B10 (live test).** The module reads `JevConfig.from_section` over the `JEV_*` variables, using
  the chain's spelling (prefix stripped, lower-cased). It skips when
  `os.environ.get(config.credential_env)` is empty, with a reason naming that variable.
- **B12 (CI).** Copy `plugin-substrate-sqlite` (`ci.yml:312-334`) as `plugin-decision-jev`, with a
  `# TRANSITIONAL(plugin-suites matrix): …` comment.
- **B9, B11 (docs).** README rewrite on the Tier 1 template. Then `PUBLISHING.md` (row 217 →
  `1 — Ready`, the prose at :222-228, the Tier 1 count), `plugin_catalog.toml:96`,
  `docs/guides/workflows.md:320-321`, `codemaps/overview.md:73`, `pyproject.toml`
  `description`, and `CHANGELOG.md` `[Unreleased]`.

### 6. Surviving smells

1. **Middle Man (small, deliberate)**: `_JevSection` in `_plugin.py`. It exists only to turn
   `resolve_model`'s "call this class with every key" convention into
   `JevConfig.from_section(...)`. It survives because core's `resolve_model` hands every resolved
   key to the class it is given, and changing that is separate backlog work (core reading only
   declared fields). The site carries
   `# TRANSITIONAL(core resolve_model reads declared fields): …`, so it is visibly removable when
   that lands. **Needs maintainer review: no.** It is one private class and is not on the
   Forbidden Patterns list.
2. **Duplicate Code (minor)**: `_PROVIDER = "jev"` in `_provider.py` and `_wire.py`. It is
   pre-existing and untouched; folding it is a refactor with no behaviour, and mixing it in would
   break "never mix feature and refactor". **Needs maintainer review: no.**
3. **Silent ignore of a mistyped key** (a policy consequence, not a catalogue smell): after B3, a
   typo like `[jev] endpiont` is ignored and reported nowhere until the inspection-surface
   backlog work lands. The member accepted this explicitly (2026-12-01; ADR-042 puts reporting on
   `config path` / `info --json`). Recorded so a reviewer does not read it as an oversight.
   **Needs maintainer review: no, already decided.**

### 7. Risks

- **Release PR #99 conflict.** #99 also edits the Jev row of `plugins/PUBLISHING.md:217` (to say
  `0.5.0`). Whichever lands second resolves one line. Accepted, and the PR says so.
- **The example's loopback server on CI.** There is precedent: `tests/vault_remote/mock_vault.py:58`
  serves a `ThreadingHTTPServer(("127.0.0.1", 0), …)` from a thread, and
  `tests/substrate_probe/d1.py:487` does the same with `HTTPServer` (`rg -n "HTTPServer|ThreadingHTTPServer"
  tests plugins examples`). Task 3.1 models its stub on `mock_vault.py`: port 0, shutdown in a
  `finally`.
- **The hermetic eval comparator.** If the `credential_env` pin is missed, the hermetic eval silently
  reports "not configured" under an operator's `OPENCODE_API_KEY`. That is caught by task 2.3's
  gate.
- **The default host is unverified with a key** (shape §10). AC-11 records the leg as *not run*
  until a host-issued key exists. The opencode leg is the release-time live check.
