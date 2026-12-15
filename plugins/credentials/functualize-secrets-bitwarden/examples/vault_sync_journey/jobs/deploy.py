"""A job that needs a credential and must never show it."""

import hashlib

from pydantic import BaseModel, Field

from functualize.job.decorators import job
from functualize.types import Secret


class DeployConfig(BaseModel):
    token: Secret[str] = Field(description="The deploy credential, from the vault")


@job
def deploy(config: DeployConfig) -> None:
    """Prove which credential arrived without printing it.

    A short SHA-256 fingerprint lets you compare it with the item you meant,
    the way an SSH key is checked by its fingerprint and never by its body.
    """
    value = config.token.get_secret_value()
    fingerprint = hashlib.sha256(value.encode()).hexdigest()[:12]
    print(f"deploy: token received, fingerprint {fingerprint}")
