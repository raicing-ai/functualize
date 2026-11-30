## Spec — `functualize-decision-jev` becomes a Tier 1 provider whose target is configuration

**Phase:** Specify. **Shape:** `shape.md` at `13d13bf529240f2b91bf9fefaf464cf615103f29`
(revision 4), approved by the member at that SHA on 2026-11-30. This spec states behaviour
and acceptance only. `plan.md` decides the mechanism.

### Alignment

The shape's §7 **binding** items are carried verbatim and are not reopened here:
distribution `functualize-decision-jev`; Tier 1 — Published; README headings Installation,
Quick Start, Features, API Reference, Development; package-local `LICENSE`, `NOTICE`,
`examples/`, `examples/README.md` and `tests/`; the `plugins/PUBLISHING.md` Tier 1 row;
the `[jev]` keys `endpoint`, `credential_env`, `model`, `timeout_seconds`; the defaults
`endpoint = "https://api.typesafe.ai/v1/systemone"` and `credential_env = "JEV_API_KEY"`;
the README section `Using opencode's System One service` with opencode's endpoint and
`credential_env = "OPENCODE_API_KEY"`; the credential is a variable *name* resolved at call
time and never held by the provider; the error shape `jev not_configured: <credential_env> is
not set`; the existing `decision` gate strategy; inclusion in `[all]` and the standalone
binary; gate-owned threshold and fallback behaviour; no secret required by hermetic tests.

The shape's §7 **provisional** items are settled in §4 below or left to Plan, as noted.

**In scope** (shape §8): the Jev package's docs, example, tests and metadata; the `[jev]`
configuration surface; the upgrade note for 0.1.0 installs.
**Out of scope** (shape §8): the generated plugin-suite matrix; the live credential's value;
core gate semantics and the Jev wire; a second decision provider for a different wire; a
vault-resolved credential (core port); the same gap in `functualize-ai*`; and the rest of the
plugin test standard (recorded-wire fixtures for every response class, scenario manifest,
uninstall sabotage of every example), which stays this ticket's post-release work.

### 1. Problem

The package ships a working provider (550 LOC; `wc -l src/functualize_decision_jev/*.py`)
under a README that calls it an empty Tier 3 scaffold. It has no licence copies, no example
and no package-local tests. The vendor is fixed in code: `_CREDENTIAL_VARIABLE =
"OPENCODE_API_KEY"` (`_provider.py:51`) is read straight from `os.environ`
(`_provider.py:222-223`), and the default endpoint is opencode's
(`_provider.py:112`). Every other Jev setting already resolves through the configuration chain.

### 2. Premises, verified at `13d13bf5`

| # | Claim | Command | Result |
|---|---|---|---|
| P1 | The Jev suites pass when collected at the package path in isolation | `cp tests/plugins/test_jev_{decision_provider,wire,live}.py plugins/domains/functualize-decision-jev/tests/` then `env -u OPENCODE_API_KEY -u JEV_API_KEY uv run pytest plugins/domains/functualize-decision-jev/tests/ -q -p no:randomly` (copies removed afterwards) | `63 passed, 1 skipped`, exit 0. The same three files at the root give `63 passed, 1 skipped`. Nothing they need comes from `tests/conftest.py` |
| P2 | Only `JevPlugin` is importable from the package root | `sed -n 10p src/functualize_decision_jev/__init__.py` | `__all__ = ["JevPlugin"]`. `JevConfig` (named in shape §11) is not public |
| P3 | The version and classifier do not block Tier 1 | `grep -o 'Development Status :: [^"]*' plugins/*/*/pyproject.toml`; `git show origin/chore/release-0-5-0:plugins/domains/functualize-decision-jev/pyproject.toml` | All 13 packages carry `3 - Alpha`, including the ten Tier 1 ones; the Tier 1 verification itself greps `Development Status :: 3` (`plugins/PUBLISHING.md:84`). The release branch already sets `version = "0.5.0"` for this package. **This feature changes neither.** |
| P4 | 0.1.0 is published | `curl -sS https://pypi.org/pypi/functualize-decision-jev/json` | One release, `0.1.0`, two files uploaded 2026-10-09 |
| P5 | `_resolve_config` rebuilds `JevConfig` field by field | `sed -n 64-91p src/functualize_decision_jev/_plugin.py` | Confirmed: `model`, `endpoint` and `timeout_seconds` only. A new field is dropped unless that call site passes it |
| P6 | The default key name collides with the section's environment namespace | probe in `research.md` R1 | An exported `JEV_API_KEY` discards the whole `[jev]` section with a warning |
| P7 | No CI job would collect a package-local suite | `git grep -n "plugin-suites\|test_every_plugin_has_a_ci_leg" origin/master`; `.github/workflows/ci.yml:248-334` | No generated matrix; hand-written jobs exist only for `functualize-mcp` and `functualize-substrate-sqlite` (`research.md` R2) |
| P8 | Surfaces outside the package that name the old credential | `rg -c "OPENCODE_API_KEY" src plugins docs skills examples tests --glob '!tests/jev_probe/**'` | `docs/guides/workflows.md` 1, `examples/standalone/hermetic_router/tests/test_router.py` 1, `src/functualize/_cli/data/plugin_catalog.toml` 1, `tests/types/test_decision_values.py` 2. The last one is a core value-type test that uses the string as sample data, so it is unaffected |
| P9 | Licence files are one shared text | `md5sum plugins/*/*/NOTICE`; `cmp` of two `LICENSE` files | All 12 sibling `NOTICE` files are byte-identical; the sampled `LICENSE` files are identical |

`tests/jev_probe/**` (the capability-matrix harness) reads `OPENCODE_API_KEY` against
opencode's host by design. It measures that host, it is not the package, and it is not
changed.

### 3. Prior art this spec contradicts, and why

`docs/guides/configuration.md:529-543` and ADR-008 record that a config file never names
where a secret lives, and they reject `${env:VAR}`. `[jev] credential_env` names an
environment variable, so it contradicts that record. It is accepted for three reasons
(`research.md` R3):

- the plugin's credential is outside the chain;
- the setting changes *which* variable is read, which the rejected syntax never did;
- B4 closes the rejection's stated danger, a value pasted where a reference belongs.

ADR-030 is unaffected.

### 4. User stories

- **US-1 (shape UC-1).** As a workflow author, I install the package, set `[jev]`, export
  the key under the configured name, and run the documented example. It prints the route
  and whether a decision or the fallback chose it.
- **US-2 (UC-2).** As an author without a key, I run the package tests and the example
  test. They pass offline, and the live test reports a skip that names the variable it wanted.
- **US-3 (UC-3).** As CI, I run `uv run pytest plugins/domains/functualize-decision-jev/tests/`
  and `…/examples/` at the package path, with no secret.
- **US-4 (UC-4).** As an operator, I point Jev at my own gateway and key name in `[jev]`
  alone. A missing key is reported under *my* variable's name.
- **US-5 (shape §10).** As an upgrader from 0.1.0 who exported only `OPENCODE_API_KEY`, I
  am told the exact variable now expected, and the README and `CHANGELOG.md` give me the
  one-line fix.

### 5. Behaviour

**B1 — The `[jev]` surface.** Four keys, each resolved through the app's configuration
chain, so each also has its chain spelling: `endpoint` (`JEV_ENDPOINT`), `credential_env`
(`JEV_CREDENTIAL_ENV`), `model` (`JEV_MODEL`), `timeout_seconds` (`JEV_TIMEOUT_SECONDS`).
Defaults: `https://api.typesafe.ai/v1/systemone`, `JEV_API_KEY`, `jev-1.13-free`, `30.0`.
A configured value reaches the request the provider sends. This holds for `credential_env`
as for the other three, through the plugin's boot-time resolution and not only through
direct construction.

**B2 — The credential is a name, read at call time.** On every `choose`, the provider reads
the environment variable named by `credential_env`. It holds neither the value nor a copy
of it, and no `repr` shows it. When that variable is unset or empty, `choose` sends nothing
and raises `DecisionUnavailableError` with kind `not_configured`, provider `jev`, and detail
`<credential_env> is not set`; its text is `jev not_configured: <credential_env> is not set`.
When it is set, the request carries `Authorization: Bearer <value>` and goes to `endpoint`.
Each `choose` makes exactly one request (unchanged).

**B3 — The credential's own spelling is not configuration.** Under the chain's environment
convention, a variable named `JEV_<X>` also appears as `[jev]` key `<x>`. The plugin
therefore ignores two `[jev]` keys:

- the key spelled by the configured `credential_env`, when that name starts with `JEV_`;
- `api_key`, the spelling of the default name, in every case.

Ignoring them is silent: no warning, no fallback to defaults, and their values appear in no
log, warning, error or recorded state. The other keys of the section still apply. This makes
the approved default work: exporting `JEV_API_KEY` alongside any `[jev]` setting leaves that
setting in force. A literal `api_key = "…"` written into a config file is ignored the same
way, so a secret pasted into a file is never used (consistent with ADR-008).

**B4 — A `credential_env` that is not a variable name is refused, without echo.** A value
must be a legal environment-variable name: ASCII letters, digits and underscores, not
starting with a digit. Any other value makes the `[jev]` section unusable. The existing
unusable-section behaviour applies (B5), and the warning names the key `credential_env`
but never its value. So a key pasted into `credential_env` by mistake is not printed, not
sent, and not recorded as a `not_configured` detail.

**B5 — An unusable section degrades loudly, as today.** An unknown key (other than those B3
ignores), a non-numeric timeout, or a B4 refusal makes the plugin log one warning at boot
and use the defaults. The app still boots, and the `decision` strategy is still registered.
No warning text contains a credential value.

**B6 — Unchanged behaviour.** The wire (request body, the `choice` / `noul` / `score`
response union), the failure mapping (`rate_limited` with `Retry-After`, `refused`,
`malformed`, `unreachable`), the credential redaction of response bodies, headers and
error details, the `User-Agent`, and the gate's thresholds and fallback stay as they are.
A gate whose provider raises `not_configured` takes its declared fallback, or blocks for a
person when it declares none.

**B7 — Package contents.** In `plugins/domains/functualize-decision-jev/`:

- a `README.md` that passes the Tier 1 README rules (`plugins/PUBLISHING.md:141-192`):
  at least 30 lines; distinct Installation, Quick Start, Features (at least 3 items), API
  Reference and Development headings; Python blocks that `ast.parse`; `pip install
  functualize-decision-jev`; imports only from the plugin's public API or `functualize`'s
  public folders. It also carries a configuration section showing the four keys and their
  defaults, `Using opencode's System One service` (shape UC-1's second block, verbatim in
  substance), `Upgrading from 0.1.0` (B9), and no "Tier 3", "experimental" or "empty
  scaffold" claim;
- `LICENSE` and `NOTICE`, byte-identical to a sibling's;
- `examples/README.md`, holding a table of scenarios, the live command with its
  prerequisites, and the hermetic command;
- one scenario: a workflow with `Gate(decide=ChoiceDecision(…, fallback=…))`, using only
  public imports and runnable as a documented command. It prints the route and `decided_by`
  (`decision` or `fallback`), and with no key it prints the `not_configured` detail naming
  the configured variable (shape UC-4's transcript shape);
- the scenario's test, which drives the scenario through the **installed entry point** and the
  **real provider, wire and transport**, against a local endpoint that serves recorded Jev
  bodies over HTTP on the loopback interface. It needs no key and reaches no external host.
  It covers one accepted proposal, one fallback, and one `not_configured` under a non-default
  `credential_env`. With the `jev` entry point removed, the test fails;
- package-local `tests/` (B8).

**B8 — Package-local tests.** `uv run pytest plugins/domains/functualize-decision-jev/tests/`
collects the provider, wire and plugin tests and passes with no key in the environment.
The live test is skipped, and its reason names the variable it looked for. The suite
includes the two tests shape §11 names:

- `credential_env` set to another name, asserting both the `Authorization` header sent and
  the `not_configured` detail naming that name;
- `[jev]` absent, asserting the header is read from `JEV_API_KEY`.

It also covers the boot path: a booted app's registered `decision` provider uses a configured
`endpoint` and `credential_env` (B1), keeps them when `JEV_API_KEY` is exported (B3), and
falls back with a warning that does not echo the value when `credential_env` is not a name (B4).
No hermetic test is affected by an operator's exported `JEV_API_KEY`, `OPENCODE_API_KEY` or
`JEV_*` settings. Every Jev test is defined in exactly one place: no mirror copies are
maintained by hand.

**B9 — Upgrading from 0.1.0.** An install that exported only `OPENCODE_API_KEY` and set no
`credential_env` reaches a gate with the detail `jev not_configured: JEV_API_KEY is not set`
and takes its fallback. The README's `Upgrading from 0.1.0` section and a root `CHANGELOG.md`
`[Unreleased]` entry state this, and give both fixes: `credential_env = "OPENCODE_API_KEY"`
with `endpoint` set to opencode's address, or exporting the key as `JEV_API_KEY`. Both name
the endpoint change too: 0.1.0's default host was opencode's. There is no silent fallback from
one variable name to the other (shape §10).

**B10 — The live test is release-time and configurable.** The live test runs only when the
configured credential variable is set. It reads its endpoint, credential name and model the
way the app does (`JEV_ENDPOINT`, `JEV_CREDENTIAL_ENV`, `JEV_MODEL`, else the defaults). So
the operator can run it against opencode's service with
`JEV_CREDENTIAL_ENV=OPENCODE_API_KEY JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone`,
or against the default host with a host-issued key. It asserts the answer's shape, never
which option wins, and a `429` skips (unchanged). It never prints the key.

**B11 — Surfaces that name the plugin's status or credential agree.**

- `plugins/PUBLISHING.md`: the Jev row reads `1 — Ready`, like its siblings, and its notes
  describe the published state. The prose that counts Tier 1 entries and explains why Jev was
  Tier 3 is updated to match.
- `src/functualize/_cli/data/plugin_catalog.toml`: the Jev description drops "Experimental"
  and names the configurable key (default `JEV_API_KEY`).
- `docs/guides/workflows.md:320-321`: no longer says "experimental; it needs
  `OPENCODE_API_KEY`".
- The package docstrings (`__init__.py`, `_provider.py`, `_plugin.py`) and the
  `JevPlugin.description` say neither "Experimental" nor `OPENCODE_API_KEY` as the
  requirement.
- `examples/standalone/hermetic_router/tests/test_router.py:388`: the "no provider
  configured" test also unsets `JEV_API_KEY`, so it stays hermetic on a host that exports it.

The package stays in core's `[all]` extra and the standalone binary (`pyproject.toml:110-122`
unchanged).

### 6. Acceptance criteria

Each criterion is a command run at the implementation head, from a clean checkout after
`uv sync --all-packages`, with `OPENCODE_API_KEY`, `JEV_API_KEY` and every `JEV_*` variable
unset unless stated.

- **AC-1 (B1, B2; shape §11).** `uv run python -c "from functualize_decision_jev import JevConfig; c = JevConfig(); print(c.credential_env, c.endpoint)"` prints `JEV_API_KEY https://api.typesafe.ai/v1/systemone`.
- **AC-2 (B2–B5, B8).** `uv run pytest plugins/domains/functualize-decision-jev/tests/ -q` exits 0 with exactly one skip, the live test. The suite contains the tests named in B8, and each fails when the behaviour it covers is removed. That sabotage is recorded in `tasks.md` evidence per `contributor/guides/wiring-discipline.md` §3.
- **AC-3 (B7).** `uv run pytest plugins/domains/functualize-decision-jev/examples/ -v` exits 0 offline. With the `jev` entry point removed from the installed metadata (sabotage, then restore), it fails. The evidence goes in the PR.
- **AC-4 (B7).** `ls plugins/domains/functualize-decision-jev/{LICENSE,NOTICE,examples/README.md}` succeeds, and `cmp` against `plugins/domains/functualize-ai/{LICENSE,NOTICE}` reports no difference.
- **AC-5 (B7).** The Tier 1 checklist in `plugins/PUBLISHING.md:11-21` (rows 13-21) is walked row by row in the PR, each row with the command that proves it. That includes `wc -l` of the README (≥ 30), `uv build --package functualize-decision-jev` (exit 0, a `.whl`), and the README's Python blocks through `ast.parse`.
- **AC-6 (B3).** With `JEV_API_KEY=<sentinel>` and `JEV_ENDPOINT=http://127.0.0.1:<port>/v1/systemone` exported, a booted `FunctualizeApp`'s `decision` provider targets that endpoint, and no warning is logged by `functualize_decision_jev`. No captured log, warning or exception text contains the sentinel.
- **AC-7 (R2 — CI collection; answer to Question 2).** Either the generated plugin leg (if landed) or the mechanism the member chose runs AC-2 and AC-3 on the PR. If the member chose to accept a gap until the matrix lands, the PR says so in a `TRANSITIONAL` note naming the matrix as the owning step, and `rg -n "test_jev_" tests/plugins` shows the root copies are gone.
- **AC-8 (B9, B11).** `rg -n "OPENCODE_API_KEY" plugins/domains/functualize-decision-jev/src docs/guides/workflows.md src/functualize/_cli/data/plugin_catalog.toml` returns nothing. `rg -n "OPENCODE_API_KEY" plugins/domains/functualize-decision-jev/README.md` returns hits only inside the opencode and upgrade sections. `CHANGELOG.md` `[Unreleased]` has the entry. `rg -n "Tier 3|experimental|empty scaffold" -i plugins/domains/functualize-decision-jev/README.md` returns nothing. `rg -n "decision-jev \| 1 — Ready" plugins/PUBLISHING.md` returns the row.
- **AC-9 (B6).** `uv run pytest tests/integration/test_decision_gate_e2e.py tests/integration/test_decision_fallback_e2e.py examples/standalone/hermetic_router -q` exits 0. The gate's semantics are unchanged.
- **AC-10 (quality gates).** `uv run ruff check src/ tests/ plugins/ examples/`, `uv run ruff format --check src/ tests/ plugins/ examples/`, `uv run mypy src/` and `uv run lint-imports` pass; the step-tier selection for the diff passes.
- **AC-11 (B10, release-time; not a PR gate).** On the operator host, `JEV_CREDENTIAL_ENV=OPENCODE_API_KEY JEV_ENDPOINT=https://opencode.ai/zen/v1/systemone OPENCODE_API_KEY=<key> uv run pytest plugins/domains/functualize-decision-jev/tests/ -k live -q` passes or skips on `429`. A run against the default host needs a host-issued key; until one exists, that leg is reported as not run, never as passed.

### 7. Open questions for the member

**Q1 — B3 (recommended: accept).** The approved default `JEV_API_KEY` is also, to the
chain, a `[jev]` setting named `api_key`. Exporting it makes the plugin throw away every
`[jev]` setting (`research.md` R1). B3 makes the plugin ignore that one key, so the
default works as the shape describes. The alternative is a default name outside the
`JEV_` prefix, which would reopen the shape.

**Q2 — Where the moved tests run in CI before the shared matrix lands (no recommendation
forced; the plan follows the answer).**

- (a) Move them and accept a gap: 63 tests and the example run in no CI job until the matrix
  lands. The gap is disclosed as `TRANSITIONAL`.
- (b) Move them and add one small hand-written job, like `plugin-substrate-sqlite`'s, that
  the matrix later replaces. This contradicts the dispatch's "no hand-written job".
- (c) Keep root copies as well. CI stays covered, but two copies drift.
