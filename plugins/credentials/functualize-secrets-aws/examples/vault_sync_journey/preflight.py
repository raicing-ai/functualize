"""Check that every declared AWS secret can be read, before syncing it.

Fetches each `aws-sm`/`aws-ssm` source in config.base.toml directly through the
plugin's providers and prints whether it worked. It stores nothing and prints a
fingerprint, never the value. On failure it prints the exception's class and
message, which, unlike `vault sync`'s one-line summary, include the remedy.

    python preflight.py [config.toml]
"""

import hashlib
import sys
import tomllib
from pathlib import Path

from functualize_secrets_aws import (
    AccessDeniedError,
    AccountMismatchError,
    BinarySecretError,
    CredentialsNotFoundError,
    EndpointUnreachableError,
    InvalidReferenceError,
    ParameterStoreProvider,
    RegionNotSetError,
    SecretNotFoundError,
    SecretsManagerProvider,
    SsoSessionExpiredError,
)

#: Every failure the providers name. Anything else is botocore's own.
KNOWN = (
    InvalidReferenceError,
    AccountMismatchError,
    SecretNotFoundError,
    BinarySecretError,
    CredentialsNotFoundError,
    SsoSessionExpiredError,
    RegionNotSetError,
    EndpointUnreachableError,
    AccessDeniedError,
)


def _main(config: Path) -> int:
    providers = {
        "aws-sm": SecretsManagerProvider(),
        "aws-ssm": ParameterStoreProvider(),
    }
    failures = 0
    for entry in tomllib.loads(config.read_text()).get("vault_secret", []):
        for source in entry["source"].split("|"):
            scheme, _, reference = source.strip().partition("://")
            provider = providers.get(scheme)
            if provider is None:
                continue
            try:
                value = provider.fetch(reference)
            except KNOWN as exc:
                failures += 1
                print(f"FAIL {source.strip()}: {type(exc).__name__}: {exc}")
                continue
            digest = hashlib.sha256(value.encode()).hexdigest()[:12]
            print(f"ok   {source.strip()} (fingerprint {digest})")
    # A long-lived process would do this after its identity changed; a script
    # that exits anyway does it only to show where the cache lives.
    for provider in providers.values():
        provider.clear_credential_cache()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(_main(Path(sys.argv[1] if len(sys.argv) > 1 else "config.base.toml")))
