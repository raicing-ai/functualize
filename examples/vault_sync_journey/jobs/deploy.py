"""Deployment job that reads a synced secret without printing it."""

from __future__ import annotations

import hashlib

from functualize.job import GroupOptions, job
from functualize.types import Secret  # noqa: TC001


class DeployOptions(GroupOptions, group="deploy"):
    token: Secret[str]


@job(group="deploy")
def run(options: DeployOptions) -> str:
    """Print only a short SHA-256 fingerprint of the active token."""
    digest = hashlib.sha256(options.token.get_secret_value().encode()).hexdigest()[:12]
    print(f"deploy: token fingerprint {digest}")
    return digest
