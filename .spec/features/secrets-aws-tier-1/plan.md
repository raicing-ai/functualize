## Plan — secrets-aws-tier-1 (confirmed-spec closure)

## Alignment

- Binding shape: `shape.md` at `9f74b81df432ea3dd552dc73e6803c3247a8838e`; issue approval names that SHA.
- Confirmed `spec.md` and `contracts.md`: `4a856a35f7d123a8a1b2ba5869e85791bc6ce852`; reporter confirmation names that SHA. This plan changes neither.
- In scope, in the shape's words: the optional `?` is present **only when at least one complete entry follows it**; `vault status`, `vault list` and `vault inspect` omit synced values and credentials in both plain and `--json` output; `clear_credential_cache()` drops only that provider object's role assumptions.
- Boundary: local vault only after sync; emulator and fixtures in PR CI, no real AWS credentials; no `[all]` or standalone binary expansion. At DEBUG, `vault sync` may expose botocore request headers and response bodies. This is the approved exception, not a clean DEBUG guarantee.
- Current code on this branch implements most of the feature. These artifacts plan closure against the confirmed spec; no source or test change occurs in Plan. Earlier execution evidence in `research.md` is historical, not proof that the new gates pass.

### Architecture gate: current branch → confirmed contract

Retrieval: `zg query` found the local-vault boundary in `docs/guides/configuration.md` and the plugin README; Serena found `parse_reference` called by `_AwsProvider.fetch` and `vault_surfaces` called by `tests/test_journey.py`; graphify found `vault_sync → _fetch_first` and its CLI caller. Graphify's plugin paths predate this branch, so they are not current file evidence. The codemaps (`overview`, `modules`, `dependencies`, `data-flow`, `entry-points`) place remote-provider discovery at boot step 5 and job reads in the local vault. The seven import-linter contracts in `pyproject.toml` govern core; this plan adds no core import edge.

BEFORE — current branch, `4a856a35f7d123a8a1b2ba5869e85791bc6ce852`:

```text
PUBLIC app/utils.py vault_sync ──protocol──▶ PLUGIN __init__.py _AwsProvider.fetch
INTERNAL _app/boot.py ──▶ _config/registry.py ──entry-point string──▶ PLUGIN __init__.py
INTERNAL _config/vault.py ◀──local write── app/utils.py; _config/vault_source.py ──local read──▶ vault.py
PLUGIN __init__.py ──▶ _reference.py parse_reference ──▶ _errors.py
                   └──▶ _session.py SessionResolver ──▶ boto3/botocore (fetch only)
TEST tests/test_journey.py ──▶ tests/_journey.py vault_surfaces ──▶ status, list
```

`_reference.py` partitions on `?` but validates only when `query` is nonempty, so `prod/db?` succeeds. `vault_surfaces` loops over `status` and `list` only. These are missing required behaviors, not catalogue smells. Fixing only one of the two helper callers would introduce **Shotgun Surgery**: the journey and example would disagree.

AFTER — one parser guard and one shared test seam, without moving a layer:

```text
PUBLIC app/utils.py vault_sync ──protocol──▶ PLUGIN __init__.py _AwsProvider.fetch
INTERNAL _app/boot.py ──▶ _config/registry.py ──entry-point string──▶ PLUGIN __init__.py
INTERNAL _config/vault.py ◀──local write── app/utils.py; _config/vault_source.py ──local read──▶ vault.py
PLUGIN __init__.py ──▶ _reference.py parse_reference ──▶ _errors.py
                   └──▶ _session.py SessionResolver ──▶ boto3/botocore (fetch only)
TEST tests/test_journey.py ──▶ tests/_journey.py vault_surfaces ──▶ status, list, inspect
EXAMPLE examples/vault_sync_journey/test_vault_sync_journey.py ──▶ same helper
```

The parser rejects a present but empty query before client creation. The helper uses the project's declared job and field for `inspect`, capturing plain and JSON output. Both callers continue to scan known sentinel values. The P0–P6 closure waves introduce no additional public API, package cache, source dependency, or core layer edge. Earlier shared commits on this branch already add public `FakeKeyring` and `FakeKeyringState` test support, accepted by ADR-047 and disclosed in `spec.md`; this branch owns that API under the current merge order. Six independent assertions in each test were rejected because they duplicate command assembly (**Duplicate Code**) and can drift. Masking DEBUG botocore output was rejected because it contradicts the approved shape. The settled AFTER obeys the constitution's forbidden-pattern list. `uv run lint-imports` remains an Execute verification gate.

Skills consulted: in-repository `python-design-patterns` (KISS, single responsibility, composition), and user-level `design-patterns-refactoring` (Refactoring.Guru catalogue: Duplicate Code, Shotgun Surgery). The existing per-provider resolver and single error translator remain the composition chosen in the earlier plan.

### Blast radius and file scopes

Serena `find_referencing_symbols` found `parse_reference` consumed by `_AwsProvider.fetch` and re-exported in `__init__.py`; `rg -n 'parse_reference\('` additionally found the reference/property tests, provider tests, README checker and examples. The signature does not change, so the sole production edit is `_reference.py`. Serena found `vault_surfaces` used in `tests/test_journey.py`; `rg -n 'vault_surfaces\('` additionally found the example test. Graphify has no current helper node; those exact hits define its file scope. The DEBUG claim is in the PR body, while `tests/test_debug_logging.py` and README already document the exception.

| Work | Allowed files or surface | Contract |
|---|---|---|
| Parser refusal | plugin `src/functualize_secrets_aws/_reference.py`, `tests/test_reference.py`, `tests/test_reference_properties.py`, `tests/test_providers.py` | B1/B8, C1/C2; before any AWS call |
| Leak harness | plugin `tests/_journey.py`, `tests/test_harness.py`, `tests/test_journey.py`, `examples/vault_sync_journey/test_vault_sync_journey.py` | B5/B9, C4; six read-only renderings |
| DEBUG claim | PR #155 body only | B9, C4; preserve README and botocore behavior |
| Final evidence | Test/CI results and release-operator handoff in PR body | B10–B16, C3–C8; no source expansion |

### Executable gates and measurements at authoring

| Gate | Command or check run | Current result | Required in Execute |
|---|---|---|---|
| G1 | `uv run python -c 'from functualize_secrets_aws import parse_reference; print(parse_reference("prod/db?"))'` | prints `AwsReference`; wrong | public parser and provider raise `InvalidReferenceError`, no client call |
| G2 | AST inspection of `tests/_journey.py:vault_surfaces` for `inspect` | false; wrong | helper captures status/list/inspect, plain and JSON; planted sentinels detected |
| G3 | `rg -n 'vault_surfaces\(' plugins/credentials/functualize-secrets-aws/{tests,examples}` | journey and example callers | both use expanded helper |
| G4 | `git diff origin/master...HEAD -- pyproject.toml .github/scripts/bake.sh` | empty | remains empty: no `[all]` or binary expansion |

The full executable acceptance remains `spec.md` AC-1–AC-13. `tasks.md` selects relevant gates by wave. AC-1/AC-4/AC-6 require the pinned emulator and zero skips. The red `spec-artifacts-cleared` check is expected until the pre-merge cleanup phase and does not block Plan.

### Order, risks and open decisions

Wave 0 adds red tests for the two defects and corrects the PR body. Wave 1 makes the one parser change and extends the shared helper. Wave 2 runs emulator, package, quality and CI gates; it records limitations and the 0.5.0 release-operator dependency. No Execute wave starts until the member confirms this plan's commit SHA.

The `inspect` command needs a concrete declared job and field; the helper must use its `Project` identity and assert exit 0 before scanning. A parser-only unit check could pass while `fetch` creates an AWS client first, so the provider test must use a fail-on-call client sentinel. DEBUG sync can leak botocore responses under the approved decision; correcting the review claim does not change logging. The core version floor remains transitional on this branch (`functualize>=0.1.0,<1.0.0`); the release PR owns `>=0.5.0,<0.6.0` beside its version bump. The developer-run live AWS leg is optional and cannot become a PR gate.

## Surviving smells

None introduced or accepted by the settled AFTER: one guard in the existing parser, six vault surfaces in one helper, and no new cache, layer crossing or duplicated command assembler. The existing per-provider role assumption cost is approved behavior, not a code smell requiring renewed approval.
