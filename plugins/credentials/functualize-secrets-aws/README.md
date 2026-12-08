# functualize-secrets-aws

> **Status: Published** — Independently installable from PyPI.

AWS Secrets Manager (`aws-sm://`) and SSM Parameter Store (`aws-ssm://`) as
sources for functualize's encrypted local vault. You name where a secret lives
in a `[[vault_secret]]` block, `func builtin vault sync` fetches it once, and
your jobs read it from the vault — never from AWS. A job run makes no network
call, so jobs keep working offline and pay no AWS latency.

The plugin is opt-in: it is not part of `functualize[all]` or the standalone
binary, because boto3 is a large dependency most projects do not need.

## Installation

```bash
pip install functualize-secrets-aws

# The standalone binary carries its own Python; add the plugin to it instead:
func builtin plugin install functualize-secrets-aws
```

## Quick Start

A job declares a secret-marked config field:

```python
from pydantic import BaseModel

from functualize.job import Log
from functualize.types import Secret


class DeployConfig(BaseModel):
    db_password: Secret[str]


def deploy(log: Log, config: DeployConfig) -> None:
    password = config.db_password.get_secret_value()
    log(f"connecting with a {len(password)}-character password")
```

`config.base.toml` says where that field's value lives:

```toml
[[vault_secret]]
job = "deploy"
field = "db_password"
source = "aws-sm://prod/db-password"
```

Then fill the vault once, and run as often as you like:

```bash
export FUNCTUALIZE_VAULT_KEY=$(func builtin vault keygen)   # or: func builtin vault init
func builtin vault sync      # the only command that talks to AWS
func deploy                  # reads the vault; no network
```

`examples/vault_sync_journey/` is this, runnable against a local emulator.

## Features

- **Two sources, one grammar.** `aws-sm://<secret-id>` for Secrets Manager (a
  name or a full ARN) and `aws-ssm://<parameter-name>` for Parameter Store,
  `String` and `SecureString` alike. `SecureString` is always decrypted.
- **An identity per value.** `profile`, `role` and `region` choose whose
  credentials fetch each value; one config file can read from several accounts.
- **An account assertion.** `account=<12 digits>` refuses a value whose resolved
  identity is in any other account, before anything is stored.
- **Typos are errors.** An unknown override (`?porfile=`) is refused, with a
  suggestion, instead of silently resolving under the default identity.
- **Failures you can tell apart.** Each kind of failure has its own exception
  class, and `vault sync` names it (see *Failures*).
- **Nothing on disk but the vault.** Assumed-role credentials stay in memory;
  the vault stores resolved values, never credentials.
- **Free until used.** Installed but unconfigured, the plugin changes nothing
  and adds about 10 ms to a command; boto3 is imported only by `vault sync`.

## References and overrides

```text
aws-sm://<secret-id>[?<key>=<value>[&...]]
aws-ssm://<parameter-name>[?<key>=<value>[&...]]
```

| Key | Meaning |
|---|---|
| `profile` | A named profile from the shared AWS config; replaces the ambient credential chain for this value. |
| `role` | A full IAM role ARN to assume, from the profile (or the ambient chain). |
| `region` | The region the client is built for. |
| `account` | An **assertion**, not a selector: the resolved identity must be in this account, or the value is refused. |

```toml
[[vault_secret]]
job = "deploy"
field = "api_token"
source = "aws-ssm:///platform/api-token?profile=ops&region=eu-west-1&account=123456789012"
```

Values are percent-decoded, and `+` is kept as `+`. A source may chain
providers, tried in order: `"aws-sm://prod/db | aws-ssm:///prod/db"`.

## Credentials

Without overrides, boto3's ordinary chain applies: environment variables,
`AWS_PROFILE`, the shared config and credentials files, SSO, and instance
roles. `?profile=` replaces it for one value; `?role=` assumes a role on top.
Temporary credentials from `role` are cached per provider for the life of the
process, re-assumed five minutes before they expire, and never written
anywhere. A long-running app whose person behind a profile changed (`aws sso
login` as someone else) can drop them:

```python
from functualize.app import FunctualizeApp, remote_first

app = FunctualizeApp("my-platform", config_sources=remote_first())
app.config_registry.list_remote_providers()["aws-sm"].clear_credential_cache()
```

## Failures

`vault sync` prints a failed entry as `<provider>: <ExceptionClass> during
fetch`, keeps going with the other entries, and exits non-zero. Core never
prints a provider's message text, so the class name is what tells you what
happened:

| Exception | Cause | What to do |
|---|---|---|
| `UnknownOverrideError` | An override key this plugin does not know, such as `?porfile=`. | Use `profile`, `role`, `region` or `account`. |
| `InvalidReferenceError` | A malformed reference: empty name, repeated or empty key, bad `account`, `region` or `role` shape. | Fix the reference; `examples/check_references/` reports the exact problem offline. |
| `AccountMismatchError` | `account=` does not match the identity that resolved. | Use the profile or role for that account, or correct the assertion. |
| `SecretNotFoundError` | The reference is valid but nothing is stored under it (in that region). | Create the secret or parameter, or check `region`. |
| `BinarySecretError` | The Secrets Manager secret holds binary data, which has no string form. | Store it as a string (for example base64). |
| `CredentialsNotFoundError` | No credentials anywhere in the chain this value resolves with. | Set `AWS_PROFILE`, export credentials, or add `?profile=`. |
| `SsoSessionExpiredError` | The SSO login behind the profile has expired or was never made. | `aws sso login --profile <name>`, then sync again. |
| `RegionNotSetError` | No region from the reference, the profile or the environment. | Add `?region=`, set `AWS_REGION`, or set it in the profile. |
| `EndpointUnreachableError` | The AWS endpoint (or `AWS_ENDPOINT_URL`) could not be reached. | Check the network, the region and `AWS_ENDPOINT_URL`. |
| `AccessDeniedError` | AWS refused the call for the resolved identity. | Grant it read access (and `kms:Decrypt`), or pick another `profile`/`role`. |

Any other AWS failure shows botocore's own class (for example `ProfileNotFound`).
`<provider>: not installed` means no plugin provides that scheme.

**Debugging.** `func --log-level DEBUG` passes botocore's own wire log through
unchanged, and during `vault sync` that log includes response bodies — **the
secret values themselves** — and the access key id. Do not share DEBUG output
from a sync. At the default level and at `INFO` neither appears.

## The local-vault boundary

Only `func builtin vault sync` contacts AWS. Job runs, `vault status`, `vault
list` and `func --help` never do. Values are encrypted in a per-project vault;
the source, provider and sync time are stored in clear so `vault list` works
without the key. See *Remote Configuration* in the configuration guide.

## API Reference

Public names exported by `functualize_secrets_aws`:

- `SecretsManagerProvider` — the `aws-sm` provider: `fetch(reference)`, `is_ready()`, `identifier()`, `clear_credential_cache()`.
- `ParameterStoreProvider` — the `aws-ssm` provider, with the same methods.
- `parse_reference(reference)` — parse what follows `aws-sm://`/`aws-ssm://` into an `AwsReference`, or raise.
- `AwsReference` — a parsed reference: `name`, `profile`, `region`, `role`, `account`.
- `HONOURED_KEYS` — the four override keys.
- `InvalidReferenceError`, `UnknownOverrideError`, `AccountMismatchError`, `SecretNotFoundError`, `BinarySecretError`, `CredentialsNotFoundError`, `SsoSessionExpiredError`, `RegionNotSetError`, `EndpointUnreachableError`, `AccessDeniedError` — see *Failures*.

Both providers are registered through the `functualize.remote_providers`
entry-point group; functualize finds them on install.

## Development

The tests run against floci, a local AWS emulator, pinned by digest:

```bash
docker run -d --name functualize-secrets-aws-floci -p 127.0.0.1:4576:4566 \
  floci/floci@sha256:a0fbf944d7f338cc0856f1ef83831ea749ff2be71956eb7a7fce08fc21458e19
export AWS_ENDPOINT_URL=http://localhost:4576

uv run pytest plugins/credentials/functualize-secrets-aws/tests/ -v
uv run pytest plugins/credentials/functualize-secrets-aws/examples/ -v
```

Without `AWS_ENDPOINT_URL` the emulator tests skip; with
`FUNCTUALIZE_REQUIRE_EMULATOR=1` (as CI sets) they fail instead.
