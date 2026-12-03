## Contracts — secrets-aws-tier-1 (revision 2)

External interfaces only: what a user, core, CI or an operator can observe. The
behaviour behind each is in `spec.md` §5.
The binding surface is the approved `shape.md` at
`9f74b81df432ea3dd552dc73e6803c3247a8838e`.

### C1 — Public Python surface (`functualize_secrets_aws`)

Kept names (member decision D4), every one with a caller under `examples/`:

```python
__all__ = [
    "HONOURED_KEYS",            # tuple[str, ...] == ("account", "profile", "region", "role")
    "AccountMismatchError",     # RuntimeError subclass
    "AwsReference",             # frozen dataclass: name, profile, region, role, account; .identity_key
    "InvalidReferenceError",    # ValueError subclass
    "ParameterStoreProvider",   # RemoteProvider, identifier() == "aws-ssm"
    "SecretNotFoundError",      # KeyError subclass
    "SecretsManagerProvider",   # RemoteProvider, identifier() == "aws-sm"
    "parse_reference",          # (reference: str) -> AwsReference
    # + the 7 exception classes below
]
```

**Removed (D4b):** the module function `clear_credential_cache()`. It emptied a
module-level cache, which is a forbidden pattern; nothing outside the package
called it.

Provider members:

```python
class SecretsManagerProvider / ParameterStoreProvider:
    def __init__(self) -> None: ...          # no arguments: core instantiates the entry point
    def identifier(self) -> str: ...
    def is_ready(self) -> bool: ...          # meaning tightened by spec B4
    def fetch(self, reference: str) -> str: ...
    def clear_credential_cache(self) -> None: ...   # drops this provider's
                                                    # cached role assumptions only
```

Reaching a provider from an app, for a long-lived process:
`app.config_registry.list_remote_providers()["aws-sm"].clear_credential_cache()`.
The same method exists on the `aws-ssm` provider. It does not erase the local
vault, change a profile, revoke AWS credentials, or clear another provider's or
app's cache. The cache key is `(profile, role, region)`.

- Importing the package and instantiating either provider does **not** import
  `boto3` or `botocore` (spec B10). `boto3` is imported on the first `fetch`.
Added by this feature; these names are binding under the approved shape:

```python
class UnknownOverrideError(InvalidReferenceError): ...   # unknown override key
class BinarySecretError(ValueError): ...                  # SM secret holds SecretBinary
class CredentialsNotFoundError(...): ...                  # no credentials in any chain
class SsoSessionExpiredError(...): ...                    # SSO token expired / not refreshable
class RegionNotSetError(...): ...                         # no region from reference, profile or env
class EndpointUnreachableError(...): ...                  # could not connect to the AWS endpoint
class AccessDeniedError(...): ...                         # AWS refused the call (AccessDenied*)
```

Each is in `__all__`, in the README's failure table with cause and remedy, and
has an example caller. Existing classes keep their names and bases.
`BinarySecretError` identifies a valid reference whose stored value is binary;
it is not an `InvalidReferenceError`. Messages name the entry and the remedy
and never contain a value or a credential.

### C2 — Reference grammar (the user's config surface)

```toml
[[vault_secret]]
job    = "<job>"            # and/or group = "<group>"
field  = "<secret-marked field>"
source = "aws-sm://<secret-id>[?<key>=<value>[&...]]"
#      | "aws-ssm://<parameter-name>[?<key>=<value>[&...]]"
#      | "<source> | <source> ..."   (core fallback chain, up to 5)
```

| Key | Value shape | Meaning |
|---|---|---|
| `profile` | non-empty | named profile from the shared AWS config; replaces the ambient chain for this value |
| `role` | `arn:aws[-partition]:iam::<12 digits>:role/<name>` | role assumed from the profile or ambient identity |
| `region` | region-shaped (`us-east-1`, `us-gov-west-1`, …) | client region |
| `account` | 12 digits | assertion against the resolved identity; never a selector |

The optional `?` is present only when at least one complete `key=value` entry
follows it. Refused before any AWS call: empty name, trailing `?`, empty entry
(`&&` or trailing `&`), empty key or value, repeated key, missing `=`, unknown
key, malformed `account`/`region`/`role`. `+` is literal;
`%XX` decodes. The README's tables and examples use only this form; the inline
`field = "aws-sm://…"` form is not published anywhere in the package.

### C3 — Entry points and package metadata

```toml
[project.entry-points."functualize.remote_providers"]
aws-sm  = "functualize_secrets_aws:SecretsManagerProvider"
aws-ssm = "functualize_secrets_aws:ParameterStoreProvider"
```

- `dependencies`: `functualize>=0.5.0,<0.6.0` **as released in 0.5.0**, set in
  the release PR beside the version bump (D3c); on this branch it stays
  `functualize>=0.1.0,<1.0.0`;
  `boto3>=1.34.0`, tested at that floor.
- Classifiers: `Development Status :: 3 - Alpha` (unchanged), Python 3, 3.11,
  3.12, 3.13, `Typing :: Typed`. `license = "Apache-2.0"`; no `License ::`
  classifier.
- Wheel contains `functualize_secrets_aws/py.typed` and the licence files.
- Distribution name, import name and entry-point names are unchanged. Not in
  `[all]`, not in the standalone binary.

### C4 — What `func builtin vault` shows (observed, owned by core)

The plugin does not render these surfaces; it must make them true:

- `vault status` lists `aws-sm` and `aws-ssm` under `Providers:` when installed.
- `vault sync` prints one line per failed entry naming the provider identifier
  and the failure, and exits `ExitCode.REFUSED` when anything did not land
  (`src/functualize/app/utils.py:2121` today prints `<provider>:
  <ExceptionClass> during fetch`). This feature leaves that rendering alone and
  makes `<ExceptionClass>` one of C1's names for every failure `spec.md` B8
  lists.
- `vault status`, `vault list` and `vault inspect` omit synced values and
  credentials in both plain and `--json` output. The same applies to stdout,
  stderr, log records and exception text at default and INFO logging.
- At DEBUG, `vault sync` passes botocore request headers and response bodies
  through unchanged; they may contain values and an access-key ID. This is the
  approved exception, not a clean-DEBUG guarantee.

### C4b — Core's `RemoteProvider` protocol text (D8)

Signature unchanged (`identifier`, `is_ready`, `fetch`). The docstrings say:

- where credentials come from is each provider's business (environment, a
  per-value override in the reference, a local CLI session); whatever the
  source, a provider never writes a credential to disk or into the vault and
  never puts one in an exception message;
- `is_ready()` answers, cheaply and without network calls, whether the provider
  can attempt a fetch at all. It returns `False` only when no fetch could
  succeed; when readiness depends on the reference, it returns `True` and lets
  `fetch()` raise a specifically named exception, because `vault sync` reports a
  failure by exception class name only.

### C5 — Environment variables the plugin and its tests read

| Variable | Read by | Effect |
|---|---|---|
| `AWS_ENDPOINT_URL` | botocore (not the plugin) | points every client at an emulator |
| standard AWS chain (`AWS_PROFILE`, `AWS_ACCESS_KEY_ID`, …, shared config files, SSO cache) | botocore | ambient identity when a reference names no `profile` |
| `FUNCTUALIZE_REQUIRE_EMULATOR` | the plugin's test fixtures only | `1` turns "no emulator reachable" from a skip into a failure (shared with the bitwarden feature, D1) |

### C6 — Examples (published commands)

| Example | Published command | Needs |
|---|---|---|
| `examples/vault_sync_journey/` | the README's steps: export a vault key, `func builtin vault sync`, then the job command | the emulator (`AWS_ENDPOINT_URL`) or real AWS |
| `examples/check_references/` | one command that checks a config file's `aws-sm`/`aws-ssm` sources offline and prints one line per problem | nothing; no network |

`examples/README.md` names both and gives each command.

### C7 — Scenario manifest

One file in the plugin package, in the format of
`examples/docs/scenarios/*.toml` (`[scenario]`, `[source]`, `[[steps]]` with
`engine`, `command`, `expected`), listing every command published by the README,
`examples/` and the docs sections that name this plugin. Each step is either run
in CI or names its owning developer-run tier (`credential-live` for separately
authorized real AWS). An unrun live step is recorded as not run and does not
fail the PR or tag gate.

### C8 — CI job row (shared shape, D1)

```yaml
plugin-credentials:                       # TRANSITIONAL(plugin-suites matrix)
  needs: spec-only-change
  name: plugin-credentials (${{ matrix.plugin }}, ${{ matrix.python }})
  strategy:
    fail-fast: false
    matrix:
      python: ["3.11", "3.12", "3.13"]
      plugin: [..., functualize-secrets-aws]
      include:
        - plugin: functualize-secrets-aws
          # emulator: floci/floci@sha256:<pinned>, readiness check, AWS_ENDPOINT_URL
  env:
    FUNCTUALIZE_REQUIRE_EMULATOR: "1"
  # identical steps for every row: plugin tests, examples, mypy <pkg>/src,
  # build -> twine check --strict -> fresh-venv wheel install + entry-point load + pip check;
  # emulator start is the only row-gated step (if: matrix.plugin == ...)
```

No repository secret and no real AWS credential is referenced.
