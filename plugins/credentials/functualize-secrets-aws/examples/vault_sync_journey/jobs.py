"""The job: it reads two secrets from the vault and never contacts AWS.

It prints a short fingerprint of each value rather than the value, which is
how you check which secret you got without exposing it.
"""

import hashlib

from pydantic import BaseModel

from functualize.job import Log
from functualize.types import Secret


class DeployConfig(BaseModel):
    db_password: Secret[str]
    api_token: Secret[str]


def _fingerprint(secret: Secret[str]) -> str:
    return hashlib.sha256(secret.get_secret_value().encode()).hexdigest()[:12]


def deploy(log: Log, config: DeployConfig) -> None:
    log(f"db_password fingerprint {_fingerprint(config.db_password)}")
    log(f"api_token fingerprint {_fingerprint(config.api_token)}")
