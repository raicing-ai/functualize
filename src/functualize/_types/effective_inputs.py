"""Frozen records of one job's effective input namespace (no logic, no I/O).

A selected job accepts inputs from four declarations: its own signature
parameters, its class instance fields, the ``GroupOptions`` declared along its
group path, and ``GroupOptions`` it injects from outside that path. These
records say, for each accepted input, who declared it, where, under which
configuration/vault address it is stored, and from which command-path node a
flag spelling for it may appear. They carry declarations only: never a live
value, a resolved source, a default-factory result or a collector.

The builder lives in :mod:`functualize._primitives.effective_inputs`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from functualize._types.parameter_contract import ParameterContract

__all__ = [
    "EffectiveInput",
    "EffectiveInputContract",
    "InputClaim",
    "InputFinding",
    "InputOwner",
    "InputReach",
    "InputSite",
    "OwnerKind",
    "StorageAddress",
]


class OwnerKind(Enum):
    """Which declaration owns an input."""

    JOB = "job"
    CLASS = "class"
    GROUP = "group"


class InputReach(Enum):
    """How an input reaches the selected job."""

    OWN = "own"  # the job's own parameter or its class instance field
    PATH = "path"  # GroupOptions declared on the job's group path
    OFF_PATH = "off_path"  # GroupOptions injected from outside the path


@dataclass(frozen=True)
class InputOwner:
    """The declaring job, class or group.

    ``path`` is the dotted identity: the job name for ``JOB``, the class's
    effective group for ``CLASS`` and the declared group for ``GROUP``.
    ``declaration`` names the declaring class (job class or ``GroupOptions``
    subclass), empty for a function job.
    """

    kind: OwnerKind
    path: str
    declaration: str = ""


@dataclass(frozen=True)
class InputSite:
    """The source a declaration came from."""

    source_file: str
    module_path: str = ""


@dataclass(frozen=True)
class StorageAddress:
    """The configuration/vault section an input is stored under.

    A storage address is not a command token: class fields are stored at the
    class's group even though they are typed after the job token, and an
    off-path group keeps its own section.
    """

    scope: OwnerKind
    section: str


@dataclass(frozen=True)
class EffectiveInput:
    """One accepted input of a selected job.

    ``key`` is the canonical wire key (``RunRequest.kwargs`` for own inputs,
    ``group_option_values`` for group inputs). ``spellings`` are the
    normalized CLI flag spellings (empty for a positional). ``earliest`` is
    the command-path prefix from which a flag spelling may appear: the
    declaring group for a path group option, the full job path otherwise.
    ``consumed`` is False only for a path group option the job does not
    inject; supplying such a value is refused, never silently dropped.
    """

    key: str
    owner: InputOwner
    site: InputSite
    address: StorageAddress
    reach: InputReach
    earliest: tuple[str, ...]
    spellings: tuple[str, ...]
    positional: bool
    consumed: bool
    required: bool
    secret: bool
    prompt_if_missing: bool
    contract: ParameterContract | None = None


@dataclass(frozen=True)
class InputClaim:
    """One declaration claiming a contested key or spelling."""

    owner: InputOwner
    site: InputSite
    field: str


@dataclass(frozen=True)
class InputFinding:
    """A typed, value-free refusal finding about one job's inputs.

    ``code`` is one of the stable codes ``input_name_conflict`` (two
    declarations claim one wire key or flag spelling) and
    ``unused_group_option`` (a supplied group value the job does not consume).
    ``name`` is the contested wire key or flag spelling.
    """

    code: str
    job: str
    name: str
    claims: tuple[InputClaim, ...]


@dataclass(frozen=True)
class EffectiveInputContract:
    """The effective input namespace of one selected job.

    ``findings`` aggregates every independent admission conflict; a contract
    with findings is not admitted and its job refuses, while other jobs keep
    their own contracts.
    """

    job: str
    command_path: tuple[str, ...]
    site: InputSite
    inputs: tuple[EffectiveInput, ...]
    findings: tuple[InputFinding, ...] = ()

    @property
    def admitted(self) -> bool:
        return not self.findings
