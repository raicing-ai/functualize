"""Unambiguous storage identity for one scoped vault secret."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from functualize._types.naming import normalize_group_path

VaultScope = Literal["group", "job"]

#: The environment name that addresses **shared** entries (the vault identity design): as
#: ``config.base.*`` applies to every environment, an entry written under
#: ``FUNCTUALIZE_ENV=base`` serves every environment. Matches
#: ``_config.roles.BASE_SLOT`` by rule, not by import — ``_primitives`` may not
#: import a peer layer — and a test pins the two equal.
SHARED_SLOT = "base"


def _slot(environment: str | None) -> str | None:
    """Fold an environment name to its slot; ``None`` stays "none named"."""
    return None if environment is None else environment.strip().casefold()


@dataclass(frozen=True)
class VaultIdentity:
    """A group option or job config field, independent of dotted path parsing.

    ``environment`` is ``base`` for the entry every environment shares, and None
    when no environment was named. Both are stored under the same key, but they
    are not equal: a removal has to know which of the two was meant.
    """

    scope: VaultScope
    target: str
    field: str
    environment: str | None = None

    def __post_init__(self) -> None:
        if self.scope not in ("group", "job"):
            raise ValueError(f"Unknown vault scope: {self.scope!r}")
        if not self.target.strip() or not self.field.strip():
            raise ValueError("Vault target and field must both be nonempty")
        if self.environment is not None:
            if not isinstance(self.environment, str) or not self.environment.strip():
                raise ValueError("Vault environment must be a nonempty string")
            object.__setattr__(self, "environment", _slot(self.environment))

    @classmethod
    def for_group(
        cls, address: str, field: str, environment: str | None = None
    ) -> VaultIdentity:
        """The one stored spelling of a group address and field name.

        Every group entry is stored under its canonical address
        (``cloud_dev.d1`` as ``cloud-dev.d1``) and the Python field name
        (``api-token`` as ``api_token``), so whoever names one starts here.
        """
        return cls(
            "group",
            normalize_group_path(address),
            field.replace("-", "_"),
            environment,
        )

    def encode(self) -> str:
        """Return the SQLite key and AES-GCM associated data spelling."""
        parts = [self.scope, self.target, self.field]
        # The shared slot has one stored spelling: no environment.
        if self.environment is not None and self.environment != SHARED_SLOT:
            parts.append(self.environment)
        return json.dumps(
            parts,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @classmethod
    def lookup_candidates(
        cls, scope: VaultScope, target: str, field: str, environment: str | None
    ) -> tuple[VaultIdentity, ...]:
        """Try active entries before shared entries, nearest group first."""
        if scope not in ("group", "job"):
            raise ValueError(f"Unknown vault scope: {scope!r}")
        targets: tuple[str, ...] = (target,)
        if scope == "group":
            parts = target.split(".")
            targets = tuple(".".join(parts[:end]) for end in range(len(parts), 0, -1))
        # Under SHARED_SLOT the active slot *is* shared: consult it once.
        slots = dict.fromkeys((_slot(environment) or SHARED_SLOT, SHARED_SLOT))
        return tuple(
            cls(scope, candidate, field, slot)
            for slot in slots
            for candidate in targets
        )

    @classmethod
    def decode(cls, key: str) -> VaultIdentity:
        """Reject malformed and pre-scope keys instead of guessing their scope."""
        try:
            parts = json.loads(key)
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid scoped vault identity") from exc
        if (
            not isinstance(parts, list)
            or len(parts) not in (3, 4)
            or not all(isinstance(part, str) for part in parts)
        ):
            raise ValueError("Invalid scoped vault identity")
        # A stored key without an environment is the shared entry.
        scope, target, name = parts[:3]
        return cls(scope, target, name, parts[3] if len(parts) == 4 else SHARED_SLOT)
