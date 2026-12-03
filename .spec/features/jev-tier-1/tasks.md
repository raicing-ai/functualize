## Tasks — jev-tier-1 (revision 3)

`P` = `plugins/domains/functualize-decision-jev`. Every gate runs from the repo root with
`OPENCODE_API_KEY` and all `JEV_*` unset unless stated. Hit counts were measured at authoring
time on this branch (merged up to `origin/master` @ `5651f228`).

**Production call path** (the path every reachability check below names):
entry point `functualize.plugins: jev` → `JevPlugin.__call__` → `app.hooks.on_ready` →
`JevPlugin._on_app_ready` → `JevPlugin._resolve_config` →
`app.configuration.resolve_model("jev", JevConfig)` → `JevDecisionProvider(config)` →
`DecisionGateResolver` registered as `decision` → a walked `Gate(decide=ChoiceDecision(...))`
→ `JevDecisionProvider.choose` → `config.api_key.get_secret_value()` →
`UrllibTransport.post(config.endpoint, …, Authorization: Bearer …)`.

### Wave 0 — move, CI, licence (no behaviour change)

- [x] **1.1 Move the Jev suites into the package.** [F] `tests/plugins/test_jev_decision_provider.py`,
  `tests/plugins/test_jev_wire.py` and `tests/plugins/test_jev_live.py`, moved with `git mv` to
  `P/tests/`. New `P/tests/conftest.py` holds an autouse fixture that `monkeypatch.delenv`s every
  `JEV_*` variable and `OPENCODE_API_KEY`.
  Gate: `rg --files tests/plugins | rg 'test_jev_'` → empty (3 hits at authoring time).
  `uv run pytest P/tests/ -q` → `63 passed, 1 skipped` (spec P1).
  Reachability: n/a; this moves tests only.
- [x] **1.2 Transitional CI job.** [F] `.github/workflows/ci.yml`. Add `plugin-decision-jev`, a
  copy of `plugin-substrate-sqlite` (`ci.yml:312-334`) that runs `uv run pytest P/tests -q` and
  `uv run pytest P/examples -v`. Mark it `# TRANSITIONAL(plugin-suites matrix): replaced by the
  generated per-plugin leg; until then the only CI job that collects this package's suites.` The
  examples step runs only if `P/examples` exists; 3.1 removes that guard.
  Gate: `rg -n "plugin-decision-jev|TRANSITIONAL\(plugin-suites" .github/workflows/ci.yml` → 2 or
  more hits. `uv run python -c "import yaml; yaml.safe_load(open('.github/workflows/ci.yml'))"`
  exits 0.
- [x] **1.3 Licence copies.** [F] `P/LICENSE` and `P/NOTICE`, copied from
  `plugins/domains/functualize-ai/`.
  Gate: `cmp P/LICENSE plugins/domains/functualize-ai/LICENSE && cmp P/NOTICE
  plugins/domains/functualize-ai/NOTICE` exits 0.

### Wave 1 — the settings model

- [x] **2.1 `JevConfig` becomes a Pydantic model in `_config.py` with a secret `api_key`.**
  [F] `P/src/functualize_decision_jev/_config.py` (new), `P/src/functualize_decision_jev/__init__.py`
  (exports `JevConfig`; the docstring drops "Experimental" and `OPENCODE_API_KEY`),
  `P/pyproject.toml` (adds `pydantic>=2.0.0` to `dependencies`), and `P/tests/test_jev_config.py`
  (new).
  `_provider.py` changes in 2.2 only. Until then it keeps its own dataclass `JevConfig`, marked
  `# TRANSITIONAL(2.2): …`.
  Behaviour (spec B1, B2, B3; contracts C1):
  - `endpoint` defaults to `https://api.typesafe.ai/v1/systemone`; `model` to
    `jev-1.13-free`; `timeout_seconds` to `30.0`;
  - `api_key: Secret[str] | None = Field(default=None, json_schema_extra={"secret": True})`;
  - frozen, with extras ignored.

  Tests:
  - the defaults (AC-1);
  - `is_secret_field(JevConfig.model_fields["api_key"])`;
  - `repr(JevConfig(api_key=SENTINEL))` contains `•••` and not the sentinel;
  - `JevConfig(api_key=…, foo=1, endpiont="x")` keeps the declared fields and has no `foo`;
  - `JevConfig(timeout_seconds="45").timeout_seconds == 45.0`.

  Gates:
  - AC-1's command prints `https://api.typesafe.ai/v1/systemone None True`;
  - `uv run pytest P/tests/test_jev_config.py -q` is green;
  - `uv run python -X importtime -c "import functualize_decision_jev" 2>&1 | rg
    "urllib.request|http.client"` → empty (empty at authoring time).

  Reachability: none yet. The production caller is 2.3's `resolve_model("jev", JevConfig)`.
  Until then `JevConfig` in `_config` is **TESTS_ONLY**, owned by 2.3, and the dead-code delta
  reports it as KNOWN.

  Execution note: `_provider.py` received only the required `TRANSITIONAL(2.2)` comment on
  its still-active dataclass. Its behavior and constructor stay unchanged in this wave.
  `tests/integration/test_decision_fallback_e2e.py` also loses a historical source-identity
  assertion that forbade this approved change; its behavioral fallback tests remain.

### Wave 2 — the provider reads the key from the config

- [x] **2.2 The provider takes its key from `JevConfig.api_key`.** [F]
  `P/src/functualize_decision_jev/_provider.py` and `P/tests/test_jev_decision_provider.py`.
  `_provider` imports `JevConfig` from `_config` (and keeps it in `__all__`). The TRANSITIONAL
  dataclass, `_CREDENTIAL_VARIABLE` and `_from_environment` are deleted. The default supplier
  returns `config.api_key.get_secret_value()`, or `None` when unset. The `not_configured`
  detail is `"JEV_API_KEY is not set"`. The docstring is updated. The `credential=` seam is kept.

  Tests:
  - update `test_no_credential_is_not_configured_and_sends_nothing` (the expected text);
  - replace `test_the_default_supplier_reads_the_environment_at_call_time` with
    `test_the_default_supplier_reads_the_configured_key`: `JevConfig(api_key=SENTINEL)` sends
    `Bearer SENTINEL`, and `JevConfig()` raises `JEV_API_KEY is not set`;
  - update `test_the_defaults`;
  - an empty `api_key=""` is `not_configured`;
  - `repr(provider)` does not contain the sentinel.

  Gates:
  - `rg -n "OPENCODE_API_KEY|_CREDENTIAL_VARIABLE|_from_environment|TRANSITIONAL\(2.2\)" P/src` →
    empty (3 hits at authoring time: `__init__.py:5`, `_provider.py:14` and `_provider.py:51`;
    the first goes in 2.1);
  - `uv run pytest P/tests/ -q` is green.

  Reachability: `JevDecisionProvider.choose` → the default supplier → `config.api_key`.
  Sabotage, after committing: make the supplier return `None`. The `Bearer SENTINEL` test must
  fail. Restore.

  *Done (`8046ecda`):* the `rg` gate is empty (exit 1). `uv run pytest P/tests/ -q` → `72 passed,
  1 skipped`. Sabotage: the supplier returns `None` → `1 failed, 34 passed`
  (`test_the_default_supplier_reads_the_configured_key`). Restored → `35 passed`. The constant is
  renamed `_KEY_VARIABLE`, so the gate's `_CREDENTIAL_VARIABLE` pattern stays meaningful. The
  default-endpoint assertion in `test_it_sends_one_post_to_the_endpoint_with_the_built_body`
  follows the new default. Root decision tests: `16 passed`.
### Wave 3 — boot path, callers of the old default, live test

- [x] **2.3 The plugin resolves `JevConfig` directly; the failure warning carries no value.**
  [F] `P/src/functualize_decision_jev/_plugin.py` and `P/tests/test_jev_plugin.py` (new).
  `_resolve_config` returns `resolve_model(_SECTION, JevConfig)`, with the `isinstance` check
  kept and no rebuild. On `ValidationError` it warns with the error locations only; on any other
  exception, with its type name only. In both cases it falls back to `JevConfig()`, outside the
  `except` block. The `description` and docstring drop "Experimental".

  Tests run on a real `FunctualizeApp` booted in `tmp_path` (with `HOME`/`XDG_*` there and `cwd`
  set), reading the registered provider through
  `app._gate_registry.get_strategy("decision")._provider`, as
  `tests/integration/test_decision_gate_e2e.py:430-433` does:
  - (a) `JEV_API_KEY=SENTINEL` with `JEV_ENDPOINT` pointed at a loopback stub that records
    headers: the walked gate's request carries `Bearer SENTINEL`, the configured endpoint is
    used, and no `functualize_decision_jev` warning is logged;
  - (b) no key: the gate's recorded failure detail is `JEV_API_KEY is not set`;
  - (c) `JEV_FOO=x`, plus a project `.functualize.toml` with `[jev] endpoint = …` and
    `endpiont = "typo"`: the configured endpoint is kept, with no warning;
  - (d) `JEV_TIMEOUT_SECONDS=soon` with `JEV_API_KEY=SENTINEL`: one warning naming
    `timeout_seconds`, containing neither `soon` nor the sentinel, and the defaults are used;
  - (e) across (a)–(d), the sentinel is absent from `caplog.text`, from captured warnings, from
    exception text and from `repr` of the registered provider.

  Gate: `uv run pytest P/tests/test_jev_plugin.py -q` is green.
  Reachability: the production path above. Sabotage, after committing:
  - `_resolve_config` returns `JevConfig()` unconditionally: (a) and (c) must fail;
  - the warning formats `exc` instead of the locations: (d) must fail.

  Restore after each.
  *Done (`126c427b`):* `4 passed`. Sabotage 1 (return `JevConfig()` unconditionally) → (a), (c)
  and (d) fail. Sabotage 2 (`problem = str(error)`) → (d) fails. Restored → `4 passed`.
  **Finding:** plugin sections are read only from the job configuration files
  (`config.base.toml` / `config.<env>.toml`, walk B) and the environment, not from
  `.functualize.toml`, `.functualize/.functualize.toml`, the user config or `pyproject.toml`.
  Measured by booting an app with `[jev] endpoint` in each file in turn; only `config.base.toml`
  reached the provider. Test (c) therefore writes `config.base.toml`. The shape's
  `.functualize.toml` `[jev]` examples do not work today. 4.1 documents the file that does, and
  the core gap is raised with the member.
- [x] **2.4 Callers that relied on the old default.** [F] `tests/hermetic_eval/comparators.py`
  and `examples/standalone/hermetic_router/tests/test_router.py`.
  - In `comparators.py`, `hermetic()` passes `credential=lambda: os.environ.get("OPENCODE_API_KEY")`
    beside its pinned opencode endpoint, keeping `contributor/reference/hermetic-evaluation.md`
    true.
  - In `test_router.py`, line 388 also unsets `JEV_API_KEY`.

  Gates:
  - `rg -n 'OPENCODE_API_KEY' tests/hermetic_eval/comparators.py` → 1;
  - `rg -n 'delenv\("JEV_API_KEY"' examples/standalone/hermetic_router/tests/test_router.py` → 1;
  - `uv run pytest examples/standalone/hermetic_router tests/hermetic_eval -q` is green.
  *Done (`76270fdc`):* 1 hit, 1 hit; `100 passed`.
- [x] **2.5 The live test reads `JEV_*` the way the app does.** [F] `P/tests/test_jev_live.py`.
  At import, capture `JEV_API_KEY`, `JEV_ENDPOINT` and `JEV_MODEL`, and build `JevConfig` from
  them. Skip the module with a reason starting `JEV_API_KEY is not set` when there is no key.
  The `429` skip is unchanged, and the key is never printed (spec B11, contracts C7).
  Gate: `uv run pytest P/tests/test_jev_live.py -q -rs` → 1 skipped, and the reason contains
  `JEV_API_KEY is not set`.

  *Done (`98f69fc5`):* `1 skipped`, reason `JEV_API_KEY is not set: …`. A keyed run against a dead
  loopback port (`JEV_API_KEY=<sentinel> JEV_ENDPOINT=http://127.0.0.1:9/…`) runs the test and
  fails with `live decision failed: jev unreachable: …`. Without a traceback, the sentinel appears
  0 times in pytest's output, also under `-l --tb=long`. With the original `raise`, pytest's
  traceback printed the transport's request headers, and the sentinel appeared 4 times.
### Wave 4 — the example

- [x] **3.1 The runnable scenario and its test.** [F] `P/examples/README.md`,
  `P/examples/parcel_route/parcel_route.py`, `P/examples/parcel_route/test_parcel_route.py`, and
  `.github/workflows/ci.yml` (remove 1.2's guard).
  Spec B8, contracts C6, plan §5: a loopback stub modelled on `tests/vault_remote/mock_vault.py:58`,
  recorded bodies of the measured shape, and three cases (decision, fallback, no key). Public
  imports only: `rg -n "functualize\._|functualize_decision_jev\._" P/examples` → empty.
  Gate: `uv run pytest P/examples/ -v` is green offline.
  Reachability: the entry point. Sabotage, after committing: change the `jev` line in the
  installed `functualize_decision_jev-*.dist-info/entry_points.txt`. Then
  `uv run pytest P/examples/ -v` must fail. Restore with `uv sync --all-packages` and record the
  output for the PR (AC-3).

  *Done (`6afcd3e0`):* `3 passed` offline. With the installed `jev` entry point redirected
  to a missing module, all three example tests failed. Plain `uv sync --all-packages` left the
  edited metadata in place; `uv sync --all-packages --reinstall-package
  functualize-decision-jev` restored the entry point, then the suite passed again (`3 passed`).

### Wave 5 — the published words

- [x] **4.1 Tier 1 README and package description.** [F] `P/README.md` and `P/pyproject.toml`
  (`description` only; the version and classifiers are unchanged per spec P3).
  Spec B6, B8 and B10: the template headings; configuration (four keys, spellings, defaults, and
  that a bad `timeout_seconds` resets the section including the key; the `[jev]` section goes in
  `config.base.toml`, not `.functualize.toml`, per 2.3's finding); where the key comes from
  (environment, an uncommitted `.env`, or the vault; never commit it; no vault-provisioning
  promise); `Using opencode's System One service`; `Upgrading from 0.1.0`; and the example
  command.
  Gates:
  - `test $(wc -l < P/README.md) -ge 30`;
  - every fenced `python` block passes `ast.parse`;
  - `rg -n -i "tier 3|experimental|empty scaffold" P/README.md P/pyproject.toml` → empty (2 hits at
    authoring time: `README.md:3` and `pyproject.toml:4`);
  - `rg -n "OPENCODE_API_KEY" P/README.md` → hits only under the two named headings;
  - `rg -n "credential_env|JEV_CREDENTIAL_ENV|vault put" P/README.md` → empty.

  *Done:* the README has 136 lines and one parseable Python block. The three
  negative `rg` gates return no hits, and `OPENCODE_API_KEY` occurs only in
  the two required headings. The README locates `[jev]` in `config.base.toml`,
  documents per-environment overrides and all four environment spellings, and
  has no `.functualize.toml` or `FUNCTUALIZE_JEV` references. The package
  suite reports 76 passed, 1 skipped; the hermetic example reports 3 passed.
- [x] **4.2 Surfaces outside the package.** [F] `plugins/PUBLISHING.md` (row 217 and :222-228),
  `src/functualize/_cli/data/plugin_catalog.toml:96`, `docs/guides/workflows.md:320-321`,
  `contributor/architecture/codemaps/overview.md:73`, and `CHANGELOG.md` `[Unreleased]` (spec B10,
  B12).
  Gates:
  - `rg -n "OPENCODE_API_KEY" docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml`
    → empty (2 hits at authoring time);
  - `rg -n -i "experimental" docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml
    contributor/architecture/codemaps/overview.md | rg -i jev` → empty (3 hits at authoring time);
  - `rg -n "decision-jev \| 1 — Ready" plugins/PUBLISHING.md` → 1;
  - `uv run pytest tests/cli/test_plugin_catalog.py
    tests/cli/test_retired_distributions_are_not_uncurated.py tests/skills/ -q` is green (49 passed
    at authoring time for the two `tests/cli` files).

  *Done:* the two negative `rg` gates return no hits; the tier row has one hit; the
  targeted CLI and skill suite reports `129 passed, 4 skipped`. The package README
  remains task 4.1 and is not described as finished by this checkpoint.

### Wave 6 — checkpoint

- [ ] **5.1 Verify the feature.** [F] none (evidence only).
  - Run AC-1 to AC-10 of `spec.md` as written.
  - Walk the Tier 1 checklist (`plugins/PUBLISHING.md:13-21`) row by row with its command,
    including `uv build --package functualize-decision-jev`.
  - Run the five quality gates.
  - Run `uv run python .github/scripts/dead_code_delta.py origin/master HEAD`, classifying each
    finding KNOWN or UNMARKED.
  - Collect the evidence for the PR body.

  *Release-bound acceptance still open:* AC-5's PyPI row is pending the
  `0.5.0` release. Core and `functualize-decision-jev` ship in the same release
  with no guaranteed upload order; the plugin moves from `0.1.0` to `0.5.0`.
  The release branch sets its core dependency to `functualize>=0.5.0,<0.6.0`;
  no dependency-range change is needed on this feature branch. Keep the row
  open until a clean, PyPI-only install of
  `functualize-decision-jev==0.5.0` resolves core `functualize==0.5.0` and
  loads the Jev entry point. If only part of the release reaches PyPI, retry
  missing uploads from the same verified tag run. A partial upload is not a
  pass. Leave 5.1 unchecked until independent verification reports its rows.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["2.3", "2.4", "2.5"] },
    { "id": 4, "tasks": ["3.1"] },
    { "id": 5, "tasks": ["4.1", "4.2"] },
    { "id": 6, "tasks": ["5.1"] }
  ]
}
```
