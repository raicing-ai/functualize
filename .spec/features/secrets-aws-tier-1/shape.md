| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed |
| Owner | Maintainer |
| Product | Functualize |
| Last reviewed | 2026-12-03, awaiting maintainer review |
| Carried by | AWS credential-source Tier 1 work |
| Depends on | Local-vault remote-source boundary |

## 1. The shape at a glance (shape)

A developer declares a remote source for a secret-marked job field, syncs it into
the encrypted local vault, and then runs the job from that vault:

```toml
[[vault_secret]]
job = "deploy"
field = "api_token"
source = "aws-ssm:///platform/api-token?profile=ops&region=eu-west-1&account=123456789012"
```

```console
$ func builtin vault sync
<the configured value is fetched into the local vault>
$ func deploy
<the job reads the local value; no AWS call>
$ func builtin vault inspect --job deploy --field api_token --json
<metadata and reference, never the value or credentials>
```

The angle-bracketed lines describe outcomes, not literal CLI output. The same
shape applies to `aws-sm://` (Secrets Manager) and `aws-ssm://` (Parameter Store).

## 2. Problem

An AWS value must be selected under the intended identity without making every
job run depend on AWS. A typo such as `?porfile=ops`, or an empty override block
such as `prod/db?`, must not silently use the ambient identity:

```text
source = "aws-sm://prod/db?"    # current parser accepts this as prod/db
source = "aws-sm://prod/db?porfile=ops"  # refused as UnknownOverrideError
```

The first current outcome is unsafe because the request looks constrained but
the constraint disappears before credential resolution.

## 3. Current reality

At the branch base, `_reference.py:158-164` parses overrides only under
`if query:`. A trailing `?` therefore produces an `AwsReference` with no
overrides. `_reference.py:127-143` already refuses empty entries and missing
`=` once parsing begins. `__init__.py:100-110` exposes
`clear_credential_cache()` on each provider. `_errors.py:38-93` declares the
named public failures. Core's `vault_cmd.py:93`, `:199` and `:936` expose
`list`, `status` and `inspect`, each with `--json`; inspect includes source
reference metadata. The package README warns at `:144-147` that a DEBUG sync
passes botocore response bodies through, including values.

The proposed change at the parser boundary is visible in this before/after pair:

```text
Before: parse_reference("prod/db?") -> AwsReference(name="prod/db", ...)
After:  parse_reference("prod/db?") -> InvalidReferenceError, before AWS
```

## 4. Use cases (shape)

### UC-1 — Sync once, then run offline

**Actor and goal:** a developer wants a job to use a Secrets Manager string or
an SSM `String`/decrypted `SecureString` without network access at run time.

```console
$ func builtin vault sync
<value stored in the encrypted local vault>
$ func deploy
<reads the synced value with outbound connections blocked>
```

**Outcome:** a later job run makes zero provider calls. No credential is stored
in the vault. `vault status`, `vault list` and `vault inspect` show metadata,
including the source reference where applicable, but no value.

### UC-2 — Refuse a malformed or wrong-identity source

**Actor and goal:** a developer wants a bad reference to fail before contacting
AWS, and a wrong account to fail before a value is stored.

```text
aws-sm://prod/db?                    -> InvalidReferenceError, no AWS call
aws-sm://prod/db?profile=ops&        -> InvalidReferenceError, no AWS call
aws-sm://prod/db?profile=ops&profile=qa -> InvalidReferenceError, no AWS call
aws-sm://prod/db?porfile=ops         -> UnknownOverrideError, no AWS call
aws-sm://prod/db?account=123456789012 -> AccountMismatchError if resolved account differs
```

**Outcome:** the failed entry is refused with `ExitCode.REFUSED`, while other
entries continue syncing. The account assertion is checked after identity
resolution and before storing the value.

### UC-3 — A long-lived application changes identity

**Actor and goal:** an app owner changes the person behind an AWS profile and
needs its next sync to assume a role under that new identity.

```python
from functualize.app import FunctualizeApp, remote_first

app = FunctualizeApp("my-platform", config_sources=remote_first())
app.config_registry.list_remote_providers()["aws-sm"].clear_credential_cache()
```

**Outcome:** only that provider object's cached role assumptions are dropped.
Another provider or another app in the process keeps its cache.

### UC-4 — CI checks the public boundary

**Actor and goal:** CI proves the package works without a real AWS account.

```text
fixture/emulator -> vault sync -> encrypted local vault -> offline job run
seeded value and credential sentinels -> all output channels and vault views
```

**Outcome:** the emulator test executes rather than skips. No real AWS keys or
secrets enter PR CI. A missing required emulator fails the test run.

## 5. The shape, surface by surface (shape)

### Reference and identity

```text
aws-sm://<secret-id>[?<key>=<value>[&<key>=<value>...]]
aws-ssm://<parameter-name>[?<key>=<value>[&<key>=<value>...]]
```

`<secret-id>` is a name or ARN; `<parameter-name>` is an SSM name, often with a
leading slash. The name is nonempty and keeps slashes, colons and ARNs. The
optional `?` is present **only when at least one complete entry follows it**.
Allowed keys are `profile`, `role`, `region`, `account`, once each, in any order:

| Key | Example | Meaning |
| --- | --- | --- |
| `profile` | `profile=ops` | use that named AWS profile for this value |
| `role` | `role=arn:aws:iam::123456789012:role/Deploy` | assume a full role ARN from the selected or ambient identity |
| `region` | `region=eu-west-1` | build this value's client in that region |
| `account` | `account=123456789012` | assert the resolved account; never select one |

The parser refuses an empty name, trailing `?`, empty entry (`&&` or trailing
`&`), empty key or value, repeated key, missing `=`, unknown key, and malformed
`role`/`region`/`account` before any AWS call. An unknown key uses
`UnknownOverrideError`, a subtype of `InvalidReferenceError`; other malformed
references use `InvalidReferenceError`. `account` has exactly 12 digits;
`role` is a full IAM role ARN; `region` has a region-shaped value. Percent
encoding is decoded, while `+` stays literal rather than becoming a space.

### Public API and refusals

```python
from functualize_secrets_aws import (
    ParameterStoreProvider,
    SecretsManagerProvider,
    parse_reference,
)

ref = parse_reference("/platform/api-token?profile=ops&region=eu-west-1")
assert ref.profile == "ops"
assert SecretsManagerProvider().identifier() == "aws-sm"
assert ParameterStoreProvider().identifier() == "aws-ssm"
```

Both provider classes expose `identifier()`, `is_ready()`, `fetch(reference)`
and `clear_credential_cache()`. `fetch` receives the part after `://` and
parses it before creating an AWS client. `clear_credential_cache()` returns
`None` and drops only that object's cached role assumptions, keyed by
`(profile, role, region)`. It does not erase the local vault, change a profile,
revoke AWS credentials, or clear another provider's or app's cache. There is
no package-level `clear_credential_cache()` function.

For a failed entry, `vault sync` renders this existing core shape and exits
`ExitCode.REFUSED`; the plugin adds no traceback, and other entries continue:

```text
aws-sm: InvalidReferenceError during fetch
aws-sm: UnknownOverrideError during fetch
aws-ssm: AccountMismatchError during fetch
```

| Cause | Public class | Status at branch base |
| --- | --- | --- |
| unknown override | `UnknownOverrideError` | added by this feature |
| other malformed reference | `InvalidReferenceError` | existed |
| account assertion mismatch | `AccountMismatchError` | existed |
| secret or parameter absent | `SecretNotFoundError` | existed |
| binary Secrets Manager value | `BinarySecretError` | added by this feature |
| credentials missing | `CredentialsNotFoundError` | added by this feature |
| expired SSO session | `SsoSessionExpiredError` | added by this feature |
| region missing | `RegionNotSetError` | added by this feature |
| endpoint unreachable | `EndpointUnreachableError` | added by this feature |
| access denied | `AccessDeniedError` | added by this feature |

An unclassified botocore failure retains its botocore class; a provider that is
not installed uses core's `<provider>: not installed` wording. Direct Python
callers may read an exception message naming the reference and a remedy; it
must contain no value or credential.

### CLI, configuration, observable output

`[[vault_secret]]` source strings and the two entry-point schemes are the
configuration surface. No new CLI flag, wire format, UI or screen is added.
`vault sync` fetches and stores locally. Job runs read locally. For each of
`func builtin vault status`, `list`, and `inspect --job deploy --field api_token`,
both plain and `--json` output omit the seeded value and all credential
sentinels. The same absence holds for stdout, stderr, captured log records,
exception text and `repr` at default and INFO logging, in successful journeys
and refusals. The assertions use known sentinel strings.

**DEBUG exception:** `func --log-level DEBUG builtin vault sync` may expose
botocore request headers and response bodies, including secret values and an
access-key ID. Botocore's DEBUG records pass through unchanged by the accepted
logging decision. This shape does not promise a clean DEBUG sync. The plugin's
own messages do not log values or credentials.

## 6. Diagrams (shape)

```text
BEFORE/AFTER boundary (unchanged)
config [[vault_secret]] -> core vault sync -> aws-sm / aws-ssm provider -> AWS
                                              | resolved string
                                              v
                                     encrypted local vault
                                              |
                                              v
                                            job run
                                     (no provider or AWS call)

Shape correction at the provider edge:
reference -> parse/validate -> credentials/client -> AWS fetch -> vault write
             ^ trailing ? now refuses here, before credentials/client
```

```text
sync:    source -> parser -> identity/account check -> emulator or AWS -> local vault
run:     job -> local vault -> value; zero network/provider calls
inspect: local vault metadata -> plain/JSON; no decrypted value
```

## 7. Binding, provisional and illustrative (shape)

- **Binding:** `aws-sm://`, `aws-ssm://`, `[[vault_secret]]`, the four override
  keys and their meanings, the complete-entry grammar and pre-AWS refusals,
  the class names in §5, `ExitCode.REFUSED`, per-provider
  `clear_credential_cache()` scope, `vault status`/`list`/`inspect` in plain and
  JSON output, local-vault-only runs, and the DEBUG sync exception.
- **Provisional:** exact prose around direct API exception remedies, success
  transcript wording, and the presentation of status/list/inspect metadata.
- **Illustrative:** `deploy`, `api_token`, `/platform/api-token`, `ops`,
  `eu-west-1`, `prod/db`, the role ARN and account digits in examples, and all
  angle-bracketed outcome lines. They carry no real credential.

## 8. Boundaries and non-goals

| Surface | Owner and rule |
| --- | --- |
| Grammar, credential resolution, AWS fetch | This opt-in plugin; invalid references fail before AWS. |
| Sync, vault storage, status/list/inspect rendering | Core; plugin supplies values and named failures. |
| Job execution | Core reads the encrypted local vault; it never consults AWS. |
| PR CI | Emulator/fixtures only, with no real AWS credentials. |

This does not rename the distribution or providers, add it to `[all]` or the
standalone binary, redesign the vault, filter botocore's DEBUG wire logging, or
authorize a live AWS test. An operator-only live check needs separate approval.

## 9. Candidate models

**Selected: explicit, strict per-value overrides with local sync.**

```text
aws-sm://prod/db?profile=ops&account=123456789012
    -> check identity, fetch once at sync, then read the local vault
```

**Rejected: tolerate an empty query or typo as an absent override.**

```text
aws-sm://prod/db?  -> silently use ambient identity
```

That loses the caller's expressed identity constraint. **Rejected: fetch on
every job run.** `func deploy -> AWS` would make an offline run fail and expose
each run to network and credential availability.

## 10. Hypotheses and risks

The core must pass the reference after `://` intact and preserve parser
refusals as class names. A regression that normalizes away `?` would invalidate
the pre-AWS refusal. Botocore DEBUG output remains a deliberate exposure;
operators must avoid sharing DEBUG sync logs. The metadata reference may reveal
the secret's location and profile name even while values remain encrypted.

## 11. Next falsifiable experiment

Run the public parser probe at the implementation head:

```bash
uv run python -c 'from functualize_secrets_aws import parse_reference, InvalidReferenceError; parse_reference("prod/db?")'
```

Expected after the correction: `InvalidReferenceError` and a nonzero exit,
before any AWS call. The branch base instead returns normally, so this is a
known red probe. In the journey test, seed distinct value and credential
sentinels, run status/list/inspect in plain and JSON, and fail if any sentinel
appears. A passing journey that omits inspect does not establish this shape.

## 12. Open questions

No product-shape fork remains. The maintainer must approve or revise this
proposed surface before the existing spec and plan can count as gated. Work on
other credential sources can proceed independently.

## 13. Outcome

Proposed for maintainer review. No approval is implied by this file or by a
review-surface click.
