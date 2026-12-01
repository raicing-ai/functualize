## Tasks — jev-tier-1

`P` = `plugins/domains/functualize-decision-jev`. Every gate runs from the repo root with
`OPENCODE_API_KEY`, `JEV_API_KEY` and all `JEV_*` unset unless stated. Hit counts were measured
at authoring time against `418a7a97` (branch merged up to `origin/master` @ `5651f228`).

**Production call path** (the path every reachability check below names):
entry point `functualize.plugins: jev` → `JevPlugin.__call__` → `app.hooks.on_ready` →
`JevPlugin._on_app_ready` → `JevPlugin._resolve_config` →
`app.configuration.resolve_model("jev", _JevSection)` → `JevConfig.from_section` →
`JevDecisionProvider(config)` → `DecisionGateResolver` registered as `decision` → a walked
`Gate(decide=ChoiceDecision(...))` → `JevDecisionProvider.choose` →
`os.environ.get(config.credential_env)` → `UrllibTransport.post(config.endpoint, …)`.

### Wave 0 — move, CI, licence (no behaviour change)

- [ ] **1.1 Move the Jev suites into the package.**
  [F] `tests/plugins/test_jev_decision_provider.py`, `tests/plugins/test_jev_wire.py` and
  `tests/plugins/test_jev_live.py`, moved with `git mv` to `P/tests/`. New `P/tests/conftest.py`
  holds an autouse fixture that `monkeypatch.delenv`s every `JEV_*` variable and
  `OPENCODE_API_KEY`.
  Gate: `rg --files tests/plugins | rg 'test_jev_'` → empty (3 hits at authoring time).
  `uv run pytest P/tests/ -q` → `63 passed, 1 skipped`, the count measured in isolation (spec P1).
  Reachability: n/a, since this moves tests and adds no production code.
- [ ] **1.2 Add the transitional CI job.** [F] `.github/workflows/ci.yml`. Add job
  `plugin-decision-jev`, a copy of `plugin-substrate-sqlite` (`ci.yml:312-334`), running
  `uv run pytest P/tests -q` and `uv run pytest P/examples -v`. It carries
  `# TRANSITIONAL(plugin-suites matrix): replaced by the generated per-plugin leg; until then
  this is the only CI job that collects this package's suites.` The examples step is guarded to
  run only when `P/examples` exists (it is added in 3.1), and the guard is removed in 3.1.
  Gate: `rg -n "plugin-decision-jev|TRANSITIONAL\(plugin-suites" .github/workflows/ci.yml` → 2 or
  more hits. `uv run python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"`
  exits 0.
- [ ] **1.3 Licence copies.** [F] `P/LICENSE` and `P/NOTICE`, copied from
  `plugins/domains/functualize-ai/`.
  Gate: `cmp P/LICENSE plugins/domains/functualize-ai/LICENSE && cmp P/NOTICE
  plugins/domains/functualize-ai/NOTICE` exits 0 (AC-4, first half).

### Wave 1 — the settings value object

- [ ] **2.1 `JevConfig` moves to `_config.py`, gains `credential_env`, builds itself from a
  section.** [F] `P/src/functualize_decision_jev/_config.py` (new),
  `P/src/functualize_decision_jev/__init__.py` (exports `JevConfig`; the docstring no longer says
  "Experimental" or `OPENCODE_API_KEY`), and `P/tests/test_jev_config.py` (new).
  `_provider.py` changes in 2.2 only. Until then it still defines its own `JevConfig`, marked
  `# TRANSITIONAL(2.2): …`. So 2.1 adds the new module beside the old class without rewiring.
  Behaviour (spec B1, B3, B4, B5; contracts C1, C2):
  - defaults `jev-1.13-free`, `https://api.typesafe.ai/v1/systemone`, `30.0`, `JEV_API_KEY`;
  - `credential_env` must match `^[A-Za-z_][A-Za-z0-9_]*$`, else
    `ValueError("credential_env is not a legal environment variable name")`;
  - `from_section` reads the four declared keys only and coerces;
    `ValueError("timeout_seconds is not a number")` is raised `from None`.

  Tests:
  - the defaults (AC-1);
  - `from_section` with `api_key`, `foo` and `endpiont` present returns only the declared values;
  - a pasted `sk-…` `credential_env` raises, and `sk-` appears in neither `str(err)` nor
    `repr(err)`;
  - a non-numeric timeout raises without echo, and the traceback's `__context__` is `None`.

  Gate: `uv run python -c "from functualize_decision_jev import JevConfig; c = JevConfig();
  print(c.credential_env, c.endpoint)"` → `JEV_API_KEY https://api.typesafe.ai/v1/systemone`.
  `uv run pytest P/tests/test_jev_config.py -q` is green.
  Import budget: `uv run python -X importtime -c "import functualize_decision_jev" 2>&1 | rg
  "urllib.request|http.client"` → empty.
  Reachability: none yet. `from_section` gets its production caller in 2.3. That caller is
  **TESTS_ONLY** until then, owned by 2.3, and it is disclosed in the dead-code delta as KNOWN.

### Wave 2 — the provider reads the configured variable

- [ ] **2.2 The provider takes its credential name from `JevConfig`.** [F]
  `P/src/functualize_decision_jev/_provider.py` and `P/tests/test_jev_decision_provider.py`.
  `_provider` imports `JevConfig` from `_config` (and keeps it in `__all__`); the TRANSITIONAL
  duplicate from 2.1 is deleted, as are `_CREDENTIAL_VARIABLE` and `_from_environment`. The default
  supplier reads `os.environ.get(self._config.credential_env)` at call time. The
  `not_configured` detail is `f"{self._config.credential_env} is not set"`. The module docstring
  is updated.

  Tests:
  - update `test_no_credential_is_not_configured_and_sends_nothing` (expects `JEV_API_KEY`);
  - update `test_the_default_supplier_reads_the_environment_at_call_time` (`JEV_API_KEY`);
  - update `test_the_defaults`;
  - add the two shape §11 tests (spec B8): `credential_env="ACME_DECISION_KEY"` with
    `ACME_DECISION_KEY` set asserts the `Authorization` header sent, and unset asserts the detail
    `ACME_DECISION_KEY is not set`; a default config with `JEV_API_KEY` set asserts the header.

  Gate: `rg -n "OPENCODE_API_KEY|_CREDENTIAL_VARIABLE|_from_environment" P/src` → empty
  (3 hits at authoring time: `__init__.py:5` is removed by 2.1, and `_provider.py:14,51`).
  `rg -n "TRANSITIONAL\(2.2\)" P/src` → empty. `uv run pytest P/tests/ -q` is green.
  Reachability: `JevDecisionProvider.choose` → `os.environ.get(self._config.credential_env)`.
  Sabotage, after committing: replace it with `os.environ.get("JEV_API_KEY")`. The ACME header
  test must fail. Restore.

### Wave 3 — boot path, consumers of the new default, live test

- [ ] **2.3 The plugin builds `[jev]` from declared fields only.** [F]
  `P/src/functualize_decision_jev/_plugin.py` and `P/tests/test_jev_plugin.py` (new).
  `_JevSection(**values)` keeps only `config = JevConfig.from_section(values)` and is marked
  `# TRANSITIONAL(core resolve_model reads declared fields): …`. `_resolve_config` calls
  `resolve_model(_SECTION, _JevSection)`, returns `section.config`, and on
  `(ValueError, TypeError)` logs one warning and returns `JevConfig()`. The `description` drops
  "Experimental", and the module docstring is updated.

  Tests, each on a real `FunctualizeApp` booted in `tmp_path` (with `HOME`/`XDG_*` there),
  reading `app._gate_registry.get_strategy("decision")._provider._config`, the same reach the
  existing e2e test uses at `tests/integration/test_decision_gate_e2e.py:432-435`:
  - (a) `JEV_ENDPOINT` and `JEV_CREDENTIAL_ENV` from the environment reach the config (B1);
  - (b) (a) plus `JEV_API_KEY=<sentinel>` gives the same config, no `functualize_decision_jev`
    warning, and the sentinel nowhere in `caplog.text` (AC-6);
  - (c) `JEV_FOO=x`, plus a project `.functualize.toml` with `[jev] endpoint = …` and
    `endpiont = "typo"`, keeps the configured endpoint, with no warning (AC-6);
  - (d) `JEV_CREDENTIAL_ENV="sk-sentinel-…"` gives defaults and one warning naming
    `credential_env` and not the sentinel (B4);
  - (e) `JEV_TIMEOUT_SECONDS=soon` gives defaults and one warning (B5).

  Gate: `uv run pytest P/tests/test_jev_plugin.py -q` is green.
  Reachability: the production path above, through `resolve_model`. Sabotage, after committing:
  make `_JevSection.__init__` pass `**values` straight to `JevConfig`. Then (b) and (c) must fail.
  Restore.
- [ ] **2.4 Callers that relied on the old default.** [F] `tests/hermetic_eval/comparators.py`
  (`hermetic()` adds `credential_env="OPENCODE_API_KEY"` beside its pinned opencode endpoint) and
  `examples/standalone/hermetic_router/tests/test_router.py` (line 388 also unsets
  `JEV_API_KEY`).
  Gate: `rg -n 'credential_env="OPENCODE_API_KEY"' tests/hermetic_eval/comparators.py` → 1.
  `rg -n 'delenv\("JEV_API_KEY"' examples/standalone/hermetic_router/tests/test_router.py` → 1.
  `uv run pytest examples/standalone/hermetic_router tests/hermetic_eval -q` is green.
- [ ] **2.5 The live test is configured the way the app is.** [F] `P/tests/test_jev_live.py`.
  At module import, build `JevConfig.from_section({k[4:].lower(): v for k, v in
  os.environ.items() if k.startswith("JEV_")})`. Skip the module, with a reason naming
  `config.credential_env`, when that variable is empty. The test re-sets that variable with
  `monkeypatch` (the conftest strips it) and calls `JevDecisionProvider(config).choose(...)`.
  The `429` skip is unchanged, and the key is never printed (spec B10, contracts C8).
  Gate: `uv run pytest P/tests/test_jev_live.py -q -rs` → 1 skipped, and the reason contains
  `JEV_API_KEY is not set`.
  `JEV_CREDENTIAL_ENV=ACME_X uv run pytest P/tests/test_jev_live.py -q -rs` → the reason contains
  `ACME_X`.

### Wave 4 — the example

- [ ] **3.1 The runnable scenario and its test.** [F] `P/examples/README.md`,
  `P/examples/parcel_route/parcel_route.py`, `P/examples/parcel_route/test_parcel_route.py`,
  and `.github/workflows/ci.yml` (remove 1.2's existence guard).
  It covers spec B7 and contracts C7, following plan §5: a loopback stub modelled on
  `tests/vault_remote/mock_vault.py:58`, recorded bodies of the measured shape, and three cases
  (decision, fallback, `not_configured` under a non-default `credential_env`). Public imports
  only: `rg -n "functualize\._|functualize_decision_jev\._" P/examples` → empty. The README holds
  the scenario table, the live command and its prerequisites, the hermetic command, and the
  opencode variant.
  Gate: `uv run pytest P/examples/ -v` is green offline.
  Reachability: the entry point. Sabotage, after committing: change the `jev` entry point line in
  the installed `functualize_decision_jev-*.dist-info/entry_points.txt` under `.venv`. Then
  `uv run pytest P/examples/ -v` must fail. Restore with `uv sync --all-packages`, and record the
  output for the PR (AC-3).

### Wave 5 — the published words

- [ ] **4.1 Tier 1 README and package metadata.** [F] `P/README.md` and `P/pyproject.toml` (the
  `description` only; the version and classifiers are unchanged per spec P3).
  The README covers spec B7 and B9: the template headings, configuration (the four keys,
  defaults and env spellings), `Using opencode's System One service`, `Upgrading from 0.1.0`, and
  the example command.
  Gate:
  - `test $(wc -l < P/README.md) -ge 30`;
  - every fenced `python` block passes `ast.parse`;
  - `rg -n -i "tier 3|experimental|empty scaffold" P/README.md P/pyproject.toml` → empty
    (2 hits at authoring time: `README.md:3` and `pyproject.toml:4`);
  - `rg -n "OPENCODE_API_KEY" P/README.md` → hits only under the two named headings.
- [ ] **4.2 Surfaces outside the package.** [F] `plugins/PUBLISHING.md` (row 217 and :222-228),
  `src/functualize/_cli/data/plugin_catalog.toml:96`, `docs/guides/workflows.md:320-321`,
  `contributor/architecture/codemaps/overview.md:73`, and `CHANGELOG.md` `[Unreleased]` (spec B9
  and B11, the upgrade note).
  Gate:
  - `rg -n "OPENCODE_API_KEY" docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml`
    → empty (2 hits at authoring time);
  - `rg -n -i "experimental" docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml
    contributor/architecture/codemaps/overview.md | rg -i jev` → empty (3 hits at authoring time);
  - `rg -n "decision-jev \| 1 — Ready" plugins/PUBLISHING.md` → 1;
  - `uv run pytest tests/cli/test_plugin_catalog.py tests/cli/test_retired_distributions_are_not_uncurated.py tests/skills/ -q` is green.

### Wave 6 — checkpoint

- [ ] **5.1 Verify the feature.** [F] none (evidence only).
  - Run AC-1 to AC-10 of `spec.md` as written.
  - Walk the Tier 1 checklist (`plugins/PUBLISHING.md:13-21`) row by row with its command,
    including `uv build --package functualize-decision-jev`.
  - Run the five quality gates.
  - Run `uv run pytest tests/integration/test_decision_gate_e2e.py
    tests/integration/test_decision_fallback_e2e.py -q`.
  - Run `uv run python .github/scripts/dead_code_delta.py origin/master HEAD`, classifying each
    finding KNOWN or UNMARKED.
  - Collect the evidence for the PR body.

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
