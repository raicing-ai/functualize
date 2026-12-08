"""Check a config file's AWS secret references offline, before anyone syncs.

For every `aws-sm://` and `aws-ssm://` source in the file's `[[vault_secret]]`
blocks, it parses the reference exactly as the plugin will, and checks that a
provider for the scheme is installed. No network, no credentials: a fit for a
pre-commit hook or a CI lint step.

    python check_references.py [config.toml ...]

Exits 1 if anything is wrong, printing one line per problem.
"""

import sys
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

from functualize_secrets_aws import (
    HONOURED_KEYS,
    AwsReference,
    InvalidReferenceError,
    UnknownOverrideError,
    parse_reference,
)

SCHEMES = ("aws-sm", "aws-ssm")


def _summary(ref: AwsReference) -> str:
    chosen = [
        f"{key}={getattr(ref, key)}" for key in HONOURED_KEYS if getattr(ref, key)
    ]
    return ", ".join(chosen) or "ambient credentials"


def _check(path: Path, installed: set[str]) -> int:
    problems = 0
    for entry in tomllib.loads(path.read_text()).get("vault_secret", []):
        for source in entry["source"].split("|"):
            scheme, _, reference = source.strip().partition("://")
            if scheme not in SCHEMES:
                continue
            where = f"{path.name}: {source.strip()}"
            if scheme not in installed:
                problems += 1
                print(f"{where} -> no provider installed for {scheme}")
                continue
            try:
                ref = parse_reference(reference)
            except UnknownOverrideError as exc:
                problems += 1
                first = str(exc).splitlines()[0]
                print(f"{where} -> {first}")
            except InvalidReferenceError as exc:
                problems += 1
                print(f"{where} -> {str(exc).splitlines()[0]}")
            else:
                print(f"{where} -> ok ({_summary(ref)})")
    return problems


def _main(paths: list[Path]) -> int:
    installed = {ep.name for ep in entry_points(group="functualize.remote_providers")}
    problems = sum(_check(path, installed) for path in paths)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(_main([Path(p) for p in sys.argv[1:]] or [Path("config.base.toml")]))
