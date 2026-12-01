## Spec — `functualize-decision-jev` becomes a Tier 1 provider whose target is configuration

**Phase:** Specify, revision 3, awaiting the member's confirmation. Revision 2 (`1db273fc`,
confirmed 2026-12-01) is superseded in its credential design by the member amendment recorded
below. **Shape:** `shape.md` at `13d13bf529240f2b91bf9fefaf464cf615103f29` (revision 4),
approved by the member at that SHA on 2026-11-30, as amended below. This spec states
behaviour and acceptance only. `plan.md` decides the mechanism.

### Alignment

**Member amendment to shape §7 (2026-12-01; the deciding record is the member's comment on
the issue thread of 2026-12-01, "Decision: the key is a secret `[jev]` setting, `api_key`").**
One binding item is replaced. `credential_env = "JEV_API_KEY"`, and with it "the credential
is a variable *name* resolved at call time and never held by the provider", is **dropped**. In
its place `[jev]` declares `api_key`, a secret-marked setting with no default, whose chain
spelling is `JEV_API_KEY`. The error shape becomes the fixed `jev not_configured: JEV_API_KEY is
not set`. The README's opencode section sets `endpoint` to opencode's address and exports
`JEV_API_KEY="$OPENCODE_API_KEY"`, with no variable-name setting.

Every other §7 **binding** item still binds and is carried verbatim:

- distribution `functualize-decision-jev`;
- Tier 1 — Published;
- README headings Installation, Quick Start, Features, API Reference and Development;
- package-local `LICENSE`, `NOTICE`, `examples/`, `examples/README.md` and `tests/`;
- the `plugins/PUBLISHING.md` Tier 1 row;
- the default `endpoint = "https://api.typesafe.ai/v1/systemone"`;
- the README section `Using opencode's System One service`;
- the existing `decision` gate strategy, and the wire;
- inclusion in `[all]` and the standalone binary;
- gate-owned threshold and fallback behaviour;
- no secret required by hermetic tests.

The §7 **provisional** items are settled in §5 or left to Plan.

**In scope** (shape §8): the Jev package's docs, example, tests and metadata; the `[jev]`
configuration surface; the upgrade note for 0.1.0 installs.

**Out of scope:**

- the generated plugin-suite matrix;
- the live credential's value;
- core gate semantics and the Jev wire;
- a second decision provider for a different wire;
- the same gap in `functualize-ai*`;
- writing a vault entry for a plugin section (`func builtin vault put` accepts only a
  registered job's secret config field today; separate backlog);
- core's `resolve_model` reading only declared fields, and reporting unknown keys in plugin
  sections (separate backlog);
- the rest of the plugin test standard (recorded-wire fixtures for every response class,
  scenario manifest, uninstall sabotage of every example), which stays this ticket's
  post-release work.

### 1. Problem

The package ships a working provider (550 LOC; `wc -l src/functualize_decision_jev/*.py`)
under a README that calls it an empty Tier 3 scaffold. It has no licence copies, no example
and no package-local tests. The vendor is fixed in code: `_CREDENTIAL_VARIABLE =
"OPENCODE_API_KEY"` (`_provider.py:51`) is read straight from `os.environ`
(`_provider.py:222-223`), around the configuration chain that resolves every other Jev setting.
The default endpoint is opencode's (`_provider.py:112`).

### 2. Premises, verified

| # | Claim | Command | Result |
|---|---|---|---|
| P1 | The Jev suites pass when collected at the package path in isolation | the three root files copied to `plugins/domains/functualize-decision-jev/tests/`, then `env -u OPENCODE_API_KEY -u JEV_API_KEY uv run pytest plugins/domains/functualize-decision-jev/tests/ -q -p no:randomly` (copies removed afterwards) | `63 passed, 1 skipped`, the same as at the root. Nothing they need comes from `tests/conftest.py` |
| P2 | Only `JevPlugin` is importable from the package root | `sed -n 10p src/functualize_decision_jev/__init__.py` | `__all__ = ["JevPlugin"]` |
| P3 | Version and classifier do not block Tier 1 | `grep -o 'Development Status :: [^"]*' plugins/*/*/pyproject.toml`; `git show origin/chore/release-0-5-0:plugins/domains/functualize-decision-jev/pyproject.toml` | All 13 packages carry `3 - Alpha`, and the Tier 1 check greps `:: 3` (`plugins/PUBLISHING.md:84`). The release branch sets `0.5.0`. **This feature changes neither** |
| P4 | 0.1.0 is published | `curl -sS https://pypi.org/pypi/functualize-decision-jev/json` | One release, `0.1.0`, 2026-10-09 |
| P5 | `_resolve_config` rebuilds `JevConfig` field by field | `sed -n 64-91p src/functualize_decision_jev/_plugin.py` | Confirmed |
| P6 | `JEV_API_KEY` is the chain's spelling of `[jev] api_key` | `research.md` R1 probe; `EnvSource.keys` (`src/functualize/_config/sources.py:259-275`) | Today the undeclared key discards the section. With `api_key` declared, it is the intended path |
| P7 | No CI job would collect a package-local suite | `git grep -n "plugin-suites\|test_every_plugin_has_a_ci_leg" origin/master` | None; hand-written jobs exist only for `functualize-mcp` and `functualize-substrate-sqlite` |
| P8 | Surfaces outside the package that name the old credential | `rg -c "OPENCODE_API_KEY" src plugins docs skills examples tests --glob '!tests/jev_probe/**'` | `docs/guides/workflows.md` 1, `examples/standalone/hermetic_router/tests/test_router.py` 1, `src/functualize/_cli/data/plugin_catalog.toml` 1, `tests/types/test_decision_values.py` 2 (sample data in a core value test; unaffected) |
| P9 | Licence files are one shared text | `md5sum plugins/*/*/NOTICE`; `cmp` of two `LICENSE` files | All 12 sibling `NOTICE` files and the sampled `LICENSE` files are identical |
| P10 | The framework's secret type exists publicly, and the one answer to "is this secret" is `is_secret_field` | `rg -n '"Secret"' src/functualize/types/__init__.py`; `rg -n "is_secret_field" src/functualize/app/utils.py` | `functualize.types.Secret` and `functualize.app.utils.is_secret_field` are both public (ADR-008) |
| P11 | `is_secret_field` does **not** recognise an optional `Secret[str] \| None` by annotation | probe: a Pydantic field `api_key: Secret[str] \| None = None` | `is_secret_field(...)` → `False`; with `json_schema_extra={"secret": True}` → `True` (`is_secret_annotation` does not unwrap a union, `src/functualize/_types/redaction.py:277-287`). An optional secret field must carry the flag |
| P12 | Pydantic validation errors echo input values | probe: `ValidationError` for `timeout_seconds="soon"` | Its `str()` includes `input_value='soon'`. A warning built from `str(error)` would echo inputs; one built from each error's `loc` does not |

`tests/jev_probe/**` (the capability-matrix harness) reads `OPENCODE_API_KEY` against
opencode's host by design. It is not the package, and it is not changed.

### 3. Prior art

The credential is now an ordinary config field marked secret. That is exactly what the
configuration guide prescribes: "A credential is an ordinary config field that you mark as
secret. Nothing else about it changes: it resolves through the same ladder, in the same section,
under the same environment variable name" (`docs/guides/configuration.md:450-452`). The spec
therefore **no longer contradicts** ADR-008 or the guide's rejection of `${env:VAR}`. There is no
config-side pointer to a secret, and ADR-008's "unanswerable precedence question when a
conventionally-named variable and a redirected one are both set"
(`contributor/adr/008-secret-discoverability.md:189-195`) cannot arise: `JEV_API_KEY` has one
meaning, the `api_key` setting.

The unknown-key rule (B3) brings `[jev]` in line with ADR-042. An unknown key "is a finding,
never an error", and never "drops a key that would otherwise apply". Today one stray key
discards the section. Jobs (`resolve_job_config` iterates declared fields) and the `[ai]` /
`[mcp]` plugins (Pydantic ignores extra keys) already behave this way, as the member measured on
`origin/master` @ `dfa0e683`.

ADR-030 is unaffected: the provider proposes, and the gate's declared rule decides.

### 4. User stories

- **US-1 (shape UC-1).** As a workflow author, I install the package, export `JEV_API_KEY`,
  and run the documented example. It prints the route, and whether a decision or the fallback
  chose it.
- **US-2 (UC-2).** As an author without a key, I run the package tests and the example
  test. They pass offline, and the live test reports a skip that names `JEV_API_KEY`.
- **US-3 (UC-3).** As CI, I run the package's `tests/` and `examples/` at its path, with no
  secret.
- **US-4 (UC-4).** As an operator, I point Jev at my own gateway with `[jev] endpoint` and give
  its key as `JEV_API_KEY`. Nothing in the package changes.
- **US-5 (opencode).** As an opencode user, I set `endpoint` to opencode's address and export
  `JEV_API_KEY="$OPENCODE_API_KEY"`.
- **US-6 (upgrade).** As an upgrader from 0.1.0 who exported only `OPENCODE_API_KEY`, I am told
  `JEV_API_KEY is not set`, and the README and `CHANGELOG.md` give the fix.

### 5. Behaviour

**B1 — The `[jev]` surface.** Four keys, each resolved through the app's configuration
chain, so each also has its chain spelling:

| Key | Environment spelling | Default |
|---|---|---|
| `endpoint` | `JEV_ENDPOINT` | `https://api.typesafe.ai/v1/systemone` |
| `model` | `JEV_MODEL` | `jev-1.13-free` |
| `timeout_seconds` | `JEV_TIMEOUT_SECONDS` | `30.0` |
| `api_key` | `JEV_API_KEY` | none; secret |

`credential_env` and `JEV_CREDENTIAL_ENV` do not exist. A configured value of any key reaches
the request the provider sends, through the plugin's boot-time resolution and not only through
direct construction.

**B2 — `api_key` is a secret setting, read once at `APP_READY`.** `api_key` is declared secret
the framework's way: `Secret[str]` and the `secret` marker, so that `is_secret_field` answers
`True` for it (P10, P11). It is resolved with the rest of `[jev]` once, at `APP_READY`, and
changing it needs a new process, like every other setting. Its value appears in no `repr`
(`repr(JevConfig(...))` shows the mask), log, warning, error, `not_configured` detail or
recorded state. Redaction of a response body, headers and error details that echo the key is
unchanged.

**B3 — `[jev]` is its four declared fields; every other key is ignored, silently.** The
section is built from `endpoint`, `model`, `timeout_seconds` and `api_key` only. Every other
key the chain resolves for it, from a file or from any `JEV_*` variable (`JEV_FOO=x`, a typo
such as `endpiont`), is ignored: no warning, no fallback, and its value appears nowhere. The
declared keys still apply. Reporting typos belongs to ADR-042's inspection surfaces (backlog).

**B4 — Not configured.** When `api_key` is unresolved or empty, `choose` sends nothing and
raises `DecisionUnavailableError` with kind `not_configured`, provider `jev` and detail
`JEV_API_KEY is not set`. Its text is `jev not_configured: JEV_API_KEY is not set`. The gate
takes its declared fallback, or blocks for a person when it declares none (unchanged). With a
key, the request carries `Authorization: Bearer <key>` to `endpoint`, one request per `choose`
(unchanged).

**B5 — An unusable value degrades loudly, without echo.** A `timeout_seconds` that is not a
number makes the plugin log one warning at boot and use the defaults for the whole section, a
fallback that also drops a resolved `api_key`. The app still boots, and the `decision` strategy
is still registered. The warning names the offending field and never any input value: not the
bad timeout, and not the key. An unknown key never triggers this (B3).

**B6 — A literal key in a config file is used.** `api_key = "…"` in a config file resolves like
any other source, the same as a job credential. The README says to use the environment, an
uncommitted `.env`, or the vault, and never to commit a key. It does **not** promise vault
provisioning for `[jev]` until the backlog item that lets `vault put` write a plugin section
lands. Refusing file-sourced values is out of scope.

**B7 — Unchanged behaviour.** These stay as they are:

- the wire (the request body, and the `choice` / `noul` / `score` response union);
- the failure mapping (`rate_limited` with `Retry-After`, `refused`, `malformed`,
  `unreachable`);
- the response redaction;
- the `User-Agent`;
- the gate's thresholds and fallback.

**B8 — Package contents.** In `plugins/domains/functualize-decision-jev/`:

- a `README.md` that passes the Tier 1 README rules (`plugins/PUBLISHING.md:141-192`). That
  means: at least 30 lines; distinct Installation, Quick Start, Features (at least 3 items), API
  Reference and Development headings; Python blocks that `ast.parse`; `pip install
  functualize-decision-jev`; and imports only from public APIs. It also carries:
  - a configuration section with the four keys, their environment spellings and defaults;
  - the B6 guidance on where the key comes from;
  - `Using opencode's System One service` (`endpoint` set to opencode's address, plus
    `export JEV_API_KEY="$OPENCODE_API_KEY"`);
  - `Upgrading from 0.1.0` (B10);
  - no "Tier 3", "experimental" or "empty scaffold" claim;
- `LICENSE` and `NOTICE`, byte-identical to a sibling's;
- `examples/README.md`: the scenario table, the live command with its prerequisites, and the
  hermetic command;
- one scenario: a workflow with `Gate(decide=ChoiceDecision(…, fallback=…))`, using public
  imports only and runnable as a documented command. It prints the route and `decided_by`
  (`decision` or `fallback`), and with no key it prints the `not_configured` detail;
- the scenario's test, which drives the scenario through the **installed entry point** and the
  **real provider, wire and transport**, against a local endpoint serving recorded Jev bodies on
  the loopback interface. It needs no real key and reaches no external host. It covers one
  accepted proposal, one fallback and one `not_configured`. With the `jev` entry point removed,
  it fails;
- package-local `tests/` (B9).

**B9 — Package-local tests.** `uv run pytest plugins/domains/functualize-decision-jev/tests/`
collects the provider, wire, config, plugin and live tests, and passes with no key in the
environment. The live test is skipped, and its reason names `JEV_API_KEY`. The tests include,
on a real booted app:

- with `JEV_API_KEY` exported, `Authorization: Bearer` carries it, and a configured `endpoint`
  stays in force with no warning;
- with no key, the `not_configured` detail names `JEV_API_KEY`;
- a sentinel key never appears in captured logs, warnings, exception text or
  `repr(JevConfig)`, including when `timeout_seconds` is invalid;
- `JEV_FOO=x` plus a file typo still leave a configured `endpoint` in force with no warning;
- `is_secret_field` is `True` for `api_key`.

No hermetic test is affected by an operator's exported `JEV_*` or `OPENCODE_API_KEY`. Every
Jev test is defined in exactly one place: the root copies `tests/plugins/test_jev_*.py` are
deleted, not mirrored.

**B10 — Upgrading from 0.1.0.** `OPENCODE_API_KEY` is no longer read, and there is no silent
fallback. An install that exported only that variable reaches a gate with `jev not_configured:
JEV_API_KEY is not set` and takes its fallback. The README's `Upgrading from 0.1.0` and a root
`CHANGELOG.md` `[Unreleased]` entry say so, and give the fix: export the key as `JEV_API_KEY`,
and set `endpoint` to opencode's address to keep the old host.

**B11 — The live test is release-time.** It runs only when `JEV_API_KEY` resolves, and it reads
`JEV_ENDPOINT` / `JEV_MODEL` the way the app does. The operator form is `JEV_API_KEY=<opencode
key> JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone`. It asserts the answer's shape and never
which option wins. A `429` skips (unchanged). It never prints the key.

**B12 — Surfaces that name the plugin's status or credential agree.**

- `plugins/PUBLISHING.md`: the Jev row reads `1 — Ready`, and the prose that counts Tier 1
  entries and explains why Jev was Tier 3 matches.
- `src/functualize/_cli/data/plugin_catalog.toml`: the Jev description drops "Experimental"
  and names `JEV_API_KEY`.
- `docs/guides/workflows.md:320-321`: no longer says "experimental; it needs
  `OPENCODE_API_KEY`".
- `contributor/architecture/codemaps/overview.md:73`: no longer calls Jev experimental.
- The package's `pyproject.toml` `description`, its module docstrings and
  `JevPlugin.description` drop "Experimental" and `OPENCODE_API_KEY`.
- `examples/standalone/hermetic_router/tests/test_router.py:388`: also unsets `JEV_API_KEY`.

The package stays in core's `[all]` extra and the standalone binary.

**B13 — CI runs the package suite until the shared matrix replaces it.** One hand-written
job, modelled on `plugin-substrate-sqlite` (`.github/workflows/ci.yml:312-334`), runs the
package's `tests/` and `examples/` on every pull request that changes code. It is marked
`TRANSITIONAL` and names the shared generated plugin-suite matrix as its replacement (member
decision, 2026-12-01).

### 6. Acceptance criteria

Each criterion is a command run at the implementation head, from a clean checkout after
`uv sync --all-packages`, with `OPENCODE_API_KEY` and every `JEV_*` variable unset unless
stated.

- **AC-1 (B1, B2).** `uv run python -c "from functualize_decision_jev import JevConfig; from functualize.app.utils import is_secret_field; c = JevConfig(); print(c.endpoint, c.api_key, is_secret_field(JevConfig.model_fields['api_key']))"` prints `https://api.typesafe.ai/v1/systemone None True`. Run with `JEV_API_KEY` absent; the exact accessor follows Plan.
- **AC-2 (B2–B5, B9).** `uv run pytest plugins/domains/functualize-decision-jev/tests/ -q` exits 0 with exactly one skip, the live test. The suite contains the tests listed in B9. Each one fails when the behaviour it covers is removed (sabotage recorded per `contributor/guides/wiring-discipline.md` §3).
- **AC-3 (B8).** `uv run pytest plugins/domains/functualize-decision-jev/examples/ -v` exits 0 offline. With the `jev` entry point removed from the installed metadata (sabotage, then restore), it fails. The evidence goes in the PR.
- **AC-4 (B8).** `cmp` of the package's `LICENSE` and `NOTICE` against `plugins/domains/functualize-ai/` reports no difference, and `examples/README.md` exists.
- **AC-5 (B8).** The Tier 1 checklist (`plugins/PUBLISHING.md:13-21`) is walked row by row in the PR, each row with its command. That includes `wc -l` of the README (≥ 30), `uv build --package functualize-decision-jev` (exit 0, a `.whl`), and `ast.parse` of the README's Python blocks.
- **AC-6 (B2, B3, B5).** On a booted `FunctualizeApp`:
  - with `JEV_API_KEY=<sentinel>` and `JEV_ENDPOINT=http://127.0.0.1:<port>/v1/systemone`, the `decision` provider targets that endpoint, and the request it sends carries `Bearer <sentinel>`;
  - no warning is logged by `functualize_decision_jev`, and the same holds with `JEV_FOO=x` exported and `endpiont = "…"` in the project's `[jev]` file section beside a configured `endpoint`;
  - with `JEV_TIMEOUT_SECONDS=soon`, there is one warning naming `timeout_seconds`, containing neither `soon` nor the sentinel;
  - no captured log, warning, exception text or `repr` contains the sentinel in any of these cases.
- **AC-7 (B9, B13).** `rg --files tests/plugins | rg 'test_jev_'` returns nothing. `rg -n "TRANSITIONAL" .github/workflows/ci.yml` returns the new job's marker. On the PR, that job's run executes AC-2's and AC-3's commands green.
- **AC-8 (B10, B12).** `rg -n "OPENCODE_API_KEY|credential_env|JEV_CREDENTIAL_ENV" plugins/domains/functualize-decision-jev/src docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml` returns nothing. In the package README, `OPENCODE_API_KEY` appears only under the opencode and upgrade headings. `CHANGELOG.md` `[Unreleased]` has the entry. `rg -n -i "tier 3|experimental|empty scaffold" plugins/domains/functualize-decision-jev/README.md plugins/domains/functualize-decision-jev/pyproject.toml` returns nothing. `rg -n "decision-jev \| 1 — Ready" plugins/PUBLISHING.md` returns the row.
- **AC-9 (B7).** `uv run pytest tests/integration/test_decision_gate_e2e.py tests/integration/test_decision_fallback_e2e.py examples/standalone/hermetic_router tests/hermetic_eval -q` exits 0.
- **AC-10 (quality gates).** `ruff check`, `ruff format --check`, `mypy src/` and `lint-imports` pass, and so does the step-tier selection for the diff. `uv run python -X importtime -c "import functualize_decision_jev" 2>&1 | rg "urllib.request|http.client"` returns nothing, as it does today.
- **AC-11 (B11, release-time; not a PR gate).** On the operator host, `JEV_API_KEY=<opencode key> JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone uv run pytest plugins/domains/functualize-decision-jev/tests/ -k live -q` passes, or skips on `429`. A run against the default host needs a host-issued key; until one exists, that leg is reported as not run.

### 7. Member decisions

- **2026-12-01, Q1:** `[jev]` is built from its declared fields only, and every other key is
  ignored silently (B3).
- **2026-12-01, Q2:** one hand-written transitional CI job (B13); the root test copies are
  deleted (B9).
- **2026-12-01, credential amendment:** the key is the secret `[jev]` setting `api_key`
  (Alignment). This supersedes `credential_env`. The earlier B4 (validating `credential_env`) is
  removed.
