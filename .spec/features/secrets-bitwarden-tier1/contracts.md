# Contracts — secrets-bitwarden-tier1

External interfaces this feature pins, consumes or adds. The plugin's public
API is frozen and proven, with one removal (`clear_client_cache`, C-1).

## C-1. Public API of `functualize_secrets_bitwarden` (pinned; one removal)

`__all__`, 25 names, snapshot-tested (AC-7). **One breaking change (AC-35):**
`clear_client_cache` is removed — it existed only to reset a module-level
client, which this feature deletes. Pre-1.0, so no shim (constitution: no
backward-compat shims).

```
ACCESS_TOKEN_VAR, CUSTOM_FIELD_PREFIX, HONOURED_KEYS, ORGANIZATION_VAR, PM_FIELDS,
AmbiguousFieldError, AmbiguousItemError, AmbiguousKeyError, BitwardenAuthError,
BitwardenRequestError, BwBinaryMissingError, BwCommandError, BwNotLoggedInError,
BwSessionLockedError, BwsReference, FieldNotFoundError, InvalidReferenceError,
ItemNotFoundError, MissingOrganizationError, PasswordManagerProvider, PmReference,
SecretNotFoundError, SecretsManagerProvider, parse_pm_reference, parse_reference
```

`SecretsManagerProvider()` keeps its no-argument constructor (the entry point
instantiates it with none); the client it builds is an instance attribute.

Provider protocol members (core's `RemoteProvider`), both classes:

```python
def identifier(self) -> str            # "bws" | "bwpm"
def is_ready(self) -> bool             # bws: token present; bwpm: always True
def fetch(self, reference: str) -> str # everything after "<scheme>://"
```

## C-2. Entry points (pinned, unchanged)

```toml
[project.entry-points."functualize.remote_providers"]
bws  = "functualize_secrets_bitwarden:SecretsManagerProvider"
bwpm = "functualize_secrets_bitwarden:PasswordManagerProvider"
```

## C-3. Distribution metadata

```toml
dependencies = [
    "functualize>=0.4.0,<0.5.0",   # DEC-2: the plugin's own minor; was >=0.1.0,<1.0.0
    "bitwarden-sdk>=2.0.0",
]
```

Invariant, tested (AC-4): for plugin version `X.Y.Z` the core requirement is
exactly `functualize>=X.Y.0,<X.(Y+1).0`. Classifiers: Python 3.11, 3.12, 3.13,
`Typing :: Typed`; SPDX `license = "Apache-2.0"`; no `License ::`.

## C-4. Reference grammars (pinned, unchanged)

```
bwpm://<item>/<field>
  <item>  := uuid | exact item name (no "/")
  <field> := password | username | totp | notes | uri | field:<name>
  no ?query, ever

bws://<uuid>
bws://<KEY>[?project=<uuid>][&organization=<uuid>]
  overrides apply to the KEY form only; unknown or inapplicable → InvalidReferenceError
```

## C-5. Environment the providers read (pinned, documented)

| Variable | Read by | Meaning |
|---|---|---|
| `BWS_ACCESS_TOKEN` | `bws` | machine-account token; absent → `is_ready()` false |
| `BWS_ORGANIZATION_ID` | `bws` | organization for key-name lookups |
| `BWS_API_URL`, `BWS_IDENTITY_URL` | `bws` | self-hosted Bitwarden endpoints |
| `BW_SESSION` | the `bw` child, via inherited env | never read into an argument |
| `PATH` | `bwpm` | where `bw` is found |

## C-6. What a user sees from `vault sync` (core surface, consumed)

The report lines this feature's tests assert, from `_cli/vault_cmd.py`:

```
  synced   <label>  (<provider>)
  FAILED   <label>  — <provider>: <ExceptionClass> during fetch        (stderr)
  FAILED   <label>  — bws: not ready — its credentials are not present in the environment
  MISSING  <label>  — no plugin registers <provider>                    (stderr)
<n> synced, <n> failed, <n> unresolvable → <vault path>
```

Exit code `ExitCode.REFUSED` whenever `failed` or `unresolved` is non-empty.
`--json` emits `{path, scanned, synced[], failed[{…, reason}], unresolved[], ok}`.

## C-7. README remedy table (new, test-guarded)

A table in the README, one row per exception class either provider can raise:

```
| Report says | It means | Do this |
| `BwSessionLockedError` | the `bw` vault is locked | `bw unlock`, then export `BW_SESSION` as it prints |
...
```

Contract: the set of class names in the table ⊇ the set of exception classes
reachable from `SecretsManagerProvider.fetch` and `PasswordManagerProvider.fetch`
(AC-17). The test derives the reachable set from the providers' `Raises:`
docstrings and the classes the unit tests observe, and fails on any class
absent from the table.

## C-8. CI matrix row (shared job, DEC-1)

```yaml
plugin-credentials:
  strategy:
    fail-fast: false
    matrix:
      python: ["3.11", "3.12", "3.13"]
      plugin: [functualize-secrets-bitwarden]          # aws adds its own name
      include:
        - plugin: functualize-secrets-bitwarden
          path: plugins/credentials/functualize-secrets-bitwarden
          emulator: vaultwarden                         # selects the row-gated start step
  env:
    FUNCTUALIZE_REQUIRE_EMULATOR: "1"
```

Row body, identical across rows: tests, examples, `mypy <path>/src`, build →
`twine check --strict` → fresh-venv install + entry-point load + `pip check`,
`ci` scenarios. The Vaultwarden start step is gated `if: matrix.emulator ==
'vaultwarden'` and exports, for the test process only: `BW_SESSION`,
`BITWARDENCLI_APPDATA_DIR`, `NODE_EXTRA_CA_CERTS`, and the pinned `bw` on
`PATH`. Pins: `vaultwarden/server:1.37.5`, `@bitwarden/cli@2026.10.1`.

## C-9. `FUNCTUALIZE_REQUIRE_EMULATOR`

Shared with the AWS row. When `"1"`, a credential plugin's emulator-backed test
module that would skip for lack of its backend **fails** instead, naming what
was missing. Unset: skip, as today.

## C-10. Examples (new)

```
plugins/credentials/functualize-secrets-bitwarden/examples/
├── README.md                 # names each example and its command (AC-30)
└── <journey example>/        # vault sync → job, through func (AC-31)
```

Each example's tests run under `uv run pytest <path>/examples` and are
collected on the CI row; each fails with the entry points removed (AC-26).

## C-12. `functualize.testing.FakeKeyring` (new public test API, DEC-6)

```python
from functualize.testing import FakeKeyring

FakeKeyringState = Literal["unlocked", "locked", "empty", "absent", "raises"]

class FakeKeyring:
    def __init__(
        self,
        root: Path,                         # scratch dir: shim package, state file, call log
        *,
        state: FakeKeyringState = "unlocked",
        key: str | None = None,             # the stored vault key (hex); required unless state is empty/absent/raises
        unlock: Literal["accept", "cancel"] = "accept",
    ) -> None: ...                          # raises RuntimeError off Linux (core uses another adapter there)

    def env(self) -> dict[str, str]:        # merge into a child's env: PYTHONPATH shim first,
        ...                                 # PYTHON_KEYRING_BACKEND, FUNCTUALIZE_FAKE_KEYRING_*
    def activate(self) -> ContextManager[None]:  # same, for the current process; restores
        ...                                       # os.environ and sys.modules["secretstorage"] on exit
    def calls(self) -> list[str]:           # "import" | "dbus_init" | "get_secret" | "unlock", in order
        ...
    @property
    def locked(self) -> bool: ...           # current state, after any unlock a run performed
```

Behaviour carried over unchanged from `tests/integration/_fake_keyring.py`:
`locked` refuses a secret read with `LockedException` and accepts an unlock
request (recorded as `"unlock"`); `cancel` dismisses it; `absent` fails
`dbus_init` with `SecretServiceNotAvailableException`; `raises` fails any touch
with `AssertionError` (for runs that must not touch the keyring); state persists
across processes through the scratch dir. The environment variables move from
`FAKE_KEYRING_*` to `FUNCTUALIZE_FAKE_KEYRING_*` (public names are namespaced).
It serves a key; it does not accept new items (`vault init` writing to it is out
of scope). Requires `functualize[keyring]`.

## C-11. Scenario manifest (new)

Same TOML format as `examples/docs/scenarios/*.toml`
(`.agents/skills/doc-verify/scripts/run-scenario`), kept beside the plugin so
the shared `doc-verify` job (which has no Vaultwarden) does not pick it up.
Each scenario names its tier: `ci` scenarios run on the CI row;
`credential-live` and `manual` ones are listed and never run in CI.
