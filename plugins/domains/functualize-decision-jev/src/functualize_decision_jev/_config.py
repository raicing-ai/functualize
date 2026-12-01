"""Configuration for the Jev decision provider."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from functualize.types import (
    Secret,  # noqa: TC001 - Pydantic evaluates this field at runtime
)


# TRANSITIONAL(2.2): the provider still uses its dataclass until its credential path moves here.
class JevConfig(BaseModel):
    """The provider's settings, resolved from the ``[jev]`` section."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    endpoint: str = "https://api.typesafe.ai/v1/systemone"
    model: str = "jev-1.13-free"
    timeout_seconds: float = 30.0
    api_key: Secret[str] | None = Field(
        default=None, json_schema_extra={"secret": True}
    )
