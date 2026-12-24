| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Proposed (revision 1) |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Base | `85c5da47` (head of `master`; defect also observed at `07aa700`) |

## 1. Shape at a glance

A secret stored in the vault for a parent group must never reach a plain (non-`Secret`) field of the
same name in a group below it.

Today, storing `api_token` for group `par` (where `Parent` declares `api_token: Secret[str]`) lets a
descendant group `par.web` that declares a plain `api_token: str` inherit the stored secret value
during resolution. Because the child field is not marked `Secret`, the job receives an unmasked
`str`, and printing, logging, or inspecting that field exposes the secret in cleartext.

```text
Parent(GroupOptions, group="par")      api_token: Secret[str] = Field(default="")
Child(GroupOptions, group="par.web")   api_token: str = "unset"

  vault holds:  ("group", "par", "api_token", <env-or-base>) = "<secret>"

  func ops report  (accepts options: Child)
    now:    options.api_token == "<secret>"  (plain str, unmasked; printed in cleartext)
    after:  stored secret never reaches Child.api_token
```

This shape fixes the user-visible boundary across `vault put`, `vault sync`, and group-option
resolution while deliberately leaving the mechanism choices (refuse-at-store vs refuse/skip-at-inherit,
handling of existing projects, and exact `vault sync` behavior) open for `spec.md`.

## 2. Problem and current reality (at `85c5da47`)

### Minimal reproduction

```python
from pydantic import Field

from functualize.job import GroupOptions, job
from functualize.types import Secret


class Parent(GroupOptions, group="par"):
    api_token: Secret[str] = Field(default="")


class Child(GroupOptions, group="par.web"):
    api_token: str = "unset"


@job(group="ops")
def report(options: Child) -> None:
    print("PRINTED", options.api_token)


@job(group="par")
def other(options: Parent) -> None:
    print("ok")
```

1. `func builtin vault put --group par --field api_token --stdin` stores a value and exits `0`.
2. `func ops report` prints the stored secret value through `options.api_token`.

The reporting job is placed in another group (`ops`) on purpose: placing it inside `par.web` hits a
separate pre-existing CLI input-contract conflict at `src/functualize/_cli/main.py:1054` before
execution starts.

### Observed vs expected

| Surface / case | Now | Required end state |
| --- | --- | --- |
| `vault put --group par --field api_token` when `par.web` declares plain `api_token: str` | Accepted (exit `0`); `func ops report` prints the stored secret | Stored secret never reaches `Child.api_token` |
| `vault sync` with `[[vault_secret]]` targeting `group = "par"`, `field = "api_token"` under the same schema | Accepted (calls the same `resolve_vault_identity` path); `func ops report` prints the stored secret | Parity with `vault put`; stored secret never reaches `Child.api_token` |
| Secret already stored at `par` (or plain `par.web` field added later) | `Child.api_token` inherits the parent's vault entry and receives plaintext `str` | Stored secret never reaches `Child.api_token` |
| Multi-level nesting (`par` -> `par.web` -> `par.web.api`) and shared (`base`) vs active environment slot | `VaultIdentity.lookup_candidates` walks all ancestor groups in both active and shared slots | Same protection at any descendant depth and in both active and shared environment slots |
| Class job at `par.web` declaring plain `api_token: str` | Class config resolves with `scope="group"` at `par.web`, inheriting `par`'s vault entry | Same protection for any group-scoped plain field below `par` |
| `Child(GroupOptions, group="par.web")` declaring `api_token: Secret[str]` | Inherits `par`'s vault entry as `Secret[str]` (masked) | Unchanged — secret-to-secret inheritance continues to work |
| Explicit `Vault.read("par.web", "api_token")` inside a job | Returns `Secret[str]` (wrapped before crossing the boundary) | Unchanged — `Vault.read` always returns `Secret` |

### Code-level causes

- **Write-time validation (`src/functualize/app/vault.py`, `resolve_vault_identity`).** For
  `scope="group"`, validation checks only `app.get_group_options_spec(group)` at the stored address
  (`par`). Seeing `Parent.api_token` marked `secret=True`, it accepts the write without inspecting
  descendant groups (`par.web`, `par.web.api`, …) that inherit from `par`. `vault sync`
  (`src/functualize/app/utils.py`, `vault_sync`) delegates to the same `resolve_vault_identity`
  check, so both `put` and `sync` share this gap.
- **Read-time inheritance (`src/functualize/_primitives/vault_identity.py`, `src/functualize/_config/vault_source.py`, `src/functualize/_config/resolved_field.py`, `src/functualize/_config/job_config.py`).**
  When resolving `Child`'s `api_token: str` (`scope="group"`, section `"par.web"`), `resolve_job_fields`
  (used by `InputPreparationService._collect_model_section` and read-only config/inspection surfaces)
  and `resolve_job_config` query `JobConfigView` -> `ResolutionChain` -> `VaultSource.get`.
  `VaultSource.get` walks `VaultIdentity.lookup_candidates("group", "par.web", "api_token", env)`
  — trying `par.web` then `par` in the active environment, then `par.web` then `par` in the shared
  (`base`) slot — and returns the stored plaintext without knowing whether the requesting field is
  marked `Secret`. Because `Child.api_token` has `secret=False`, the plaintext is coerced to plain
  `str` and never masked by any downstream surface.

## 3. Normative behaviour

### 3.1 Core invariant (non-negotiable)

1. **No secret reaches a plain field through parent-group inheritance.** A value stored in the local
   vault for a group (whether in the active environment or in the shared `base` slot, and regardless
   of how or when it entered the vault) must never populate a field declared without the `Secret`
   marker on a group at or below that address — across execution (`func <job>`, `FunctualizeApp.execute`,
   adapters) and read-only resolution/inspection surfaces (`resolve_job_fields`, `func builtin env`,
   `func builtin info`, TUI config views).
2. **`vault put` and `vault sync` parity.** Whatever store-time rule `spec.md` adopts for
   `func builtin vault put` applies consistently to `[[vault_secret]]` / `func builtin vault sync`
   (and the underlying `functualize.app.vault` / `functualize.app.utils` public seams), unless
   `spec.md` explicitly records a justified difference for Decision 3.
3. **Late declarations and pre-existing vaults are covered.** Adding a plain field on a descendant
   group *after* a secret was already stored at a parent group — or upgrading an existing project
   whose vault already holds the parent secret — must still uphold Invariant 1. A store-time-only
   check cannot by itself close these two cases.
4. **No secret plaintext in diagnostics.** Any refusal, warning, or error raised for this condition
   names only the group path(s), field name, and action to take — never the stored secret value.

### 3.2 Unchanged surfaces

5. **Secret-to-secret group inheritance.** When both the parent group and a descendant group declare
   the field with `Secret[str]` (or only the parent declares it and the descendant consumes the
   parent's `GroupOptions` class directly), the descendant continues to inherit the secret as a
   masked `Secret[str]`.
6. **Explicit `Vault.read(group, field)`.** `Vault.read` always wraps the returned value in `Secret`
   and keeps its existing candidate order (active environment exact group to nearest ancestors, then
   shared `base` slot in the same order) and fail-closed unreadability semantics.
7. **Non-vault sources for plain fields.** CLI flags, environment variables, config files, and model
   defaults for a plain descendant field continue to resolve through the normal ladder when not
   blocked by a vault-secret conflict.
8. **Job-scoped vault entries.** Entries stored under `--job` / `--group <g> --job <j>` never walk
   parent groups and are unaffected.
9. **Spelling normalization and cache fidelity.** Underscore/hyphen group and field spellings, cold
   and warm discovery caches, and active vs `base` environment slots behave consistently.

## 4. Integration boundary

```text
WRITE PATHS (store time)
  func builtin vault put  ──┐
                            ├──► resolve_vault_identity (app/vault.py) ──► SecretsVault
  func builtin vault sync ──┘

READ / RESOLUTION PATHS (inherit time)
  GroupOptions / class-group field (secret=False)
    ──► InputPreparationService / resolve_job_fields / resolve_job_config
          ──► JobConfigView(scope="group")
                ──► ResolutionChain.resolve(..., scope="group")
                      ──► VaultSource.get(field, "par.web", scope="group")
                            ──► VaultIdentity.lookup_candidates("group", "par.web", ...)
                                  └─ walks ("par.web", "par") in active slot, then shared slot
```

- **Peer-layer constraint:** `_config` and `_discovery`/`_engine` are independent peer layers (enforced
  by `lint-imports`). Any write-time schema inspection stays in the public/app layer (`app/vault.py` /
  `_app/`), while any read-time secret-marker enforcement sits on the config/resolution seam where
  `is_secret_field(info)` is already known (`resolved_field.py` / `job_config.py` / `chain.py` /
  `vault_source.py`).
- Exact placement and whether both write-time and read-time gates act together are decided in
  `spec.md` and `plan.md`.

## 5. Non-goals

- **Nested-group CLI flag collision (`src/functualize/_cli/main.py:1054`).** When a job lives inside
  `par.web` and both `par` and `par.web` declare the same option name, an older CLI input-contract
  conflict fires before execution. That bug is separate and out of scope here.
- **Storing secrets at undeclared group addresses.** Adding an opt-in to store vault entries for
  addresses nothing declares is tracked separately and out of scope here; this shape's invariant
  must still hold whether the parent vault entry was stored via a declared group or an undeclared
  address.
- **Changing `print()` masking semantics for `Secret[str]` values explicitly unwrapped by a job.**
  This shape prevents a stored secret from reaching a *non-secret* field in the first place.
- **Changing vault file format, encryption, key management, or `Vault.read` candidate order.**

## 6. Acceptance and sabotage expectations

- **Public command proof (`vault put` and `vault sync`).** End-to-end tests exercise the real public
  CLI (`func builtin vault put`, `func builtin vault sync`, and running the job via `func`) using
  isolated `HOME` / `XDG_*` directories and synthetic secret values, proving the secret value never
  reaches the plain descendant field or appears in stdout/stderr.
- **Late-declaration and pre-existing-vault proof.** Tests cover both (a) storing the secret while
  the plain descendant field already exists and (b) storing the secret first and introducing the plain
  descendant field afterward (existing-project scenario).
- **Depth, environment, and preservation proof.** Tests cover multi-level descendant groups, both
  active and shared (`base`) environment slots, secret-to-secret inheritance continuing to work, and
  `Vault.read` continuing to return `Secret[str]`.
- **Sabotage proof.** Removing the fix turns the public-command tests red (the secret reaches the
  plain descendant field again).

## 7. Open decisions (for `spec.md`)

The following three decisions are **deliberately left open** for the Specify stage (`spec.md`).
Approving this shape approves the scope, problem framing, core invariant, and boundaries above
without pre-deciding these questions:

1. **OD-1 — Store-time refusal vs inherit-time refusal/skip (or both).**
   - *Options:*
     - (a) Refuse or skip at inherit/resolution time only;
     - (b) Refuse at store time *and* refuse or skip at inherit/resolution time.
   - *Key constraint:* A store-time check alone cannot catch a plain descendant field added after the
     secret was already stored, nor a secret already present in an existing project's vault. If
     inherit-time acts, `spec.md` must also decide **refuse** (fail closed with an actionable error)
     vs **skip** (do not read the vault for a plain field, falling through to env/file/default) — and
     how that interacts with ADR-023's fail-closed rule for stored vault entries.
2. **OD-2 — Existing projects that already hold such a pair.**
   - *Question:* When a project already has a secret stored at `par` and a plain field of the same
     name at `par.web`, what does a user experience on the next job run, `vault inspect`, or
     `vault sync` (hard error naming both groups and remediation steps, skip-to-default with or
     without a warning, etc.)?
3. **OD-3 — `vault sync` behavior.**
   - *Question:* Does `vault sync` behave identically to `vault put` (e.g., failing validation before
     contacting providers, or reporting a per-entry sync failure while syncing other entries), and
     how does it handle existing synced entries when a plain descendant field is introduced later?
