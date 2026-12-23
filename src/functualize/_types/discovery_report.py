"""What discovery could not read, retained instead of only logged.

A job module that fails to load contributes no jobs and writes one line to
stderr. By the time an operator asks "why is my job missing?", that line has
scrolled past, and ``builtin info`` shows a short list with no explanation --
so the only way to see the cause is to reproduce the boot with the logger
turned up.

Two separate stages can reject a module, and until this existed both were
invisible:

* **parse** -- the AST/pre-filter stage, which reads a file without executing
  it. A plain typo lands here, at the nine sites that catch ``SyntaxError``
  and return a default. This is the *more likely* failure and the one STATUS
  follow-up #12 is about.
* **import** -- the provider actually executing the module. A missing
  dependency lands here.

Both append to one list under one key, so a consumer never has to know which
stage rejected what. The catch sites keep catching: a broken module must stay
non-fatal to the scan, it just stops being invisible.

Why a ContextVar rather than a parameter threaded through: the parse-stage
sites live on ``ModulePreFilter`` implementations in ``_primitives``, which
have no reference to the provider running them and cannot acquire one --
``_primitives`` may not import ``_discovery``. A provider opens a collection
scope around its scan; anything that fails inside it records. Nothing records
when no scope is open, which is what keeps a stray parse elsewhere in the
process out of a discovery report.

This module is in ``_types`` because both ``_primitives`` and ``_discovery``
must reach it, and ``_types`` is the only layer beneath both. It imports
nothing internal, per the constitution.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "CLASS_JOB_NAME_COLLISION",
    "ClassJobCollisionDetail",
    "DiscoveryFailure",
    "JobNameCollisionDetail",
    "class_job_name_collision",
    "collecting_discovery_failures",
    "job_name_collision",
    "record_discovery_failure",
    "record_discovery_finding",
    "reserved_section_name",
    "reserved_section_table",
]

#: ``DiscoveryFailure.error_type`` for a job-name collision. Not an exception
#: class name -- the other values in that field are, and a collision is not
#: raised anywhere -- so it is named here rather than spelled at each site.
JOB_NAME_COLLISION = "JobNameCollision"

#: ``DiscoveryFailure.error_type`` for a strict collision -- one a class job is
#: party to, where the name is registered to *nobody*. A different value from
#: :data:`JOB_NAME_COLLISION` because the payload means something else: that one
#: says "one of these two runs", this one says "neither does".
CLASS_JOB_NAME_COLLISION = "ClassJobNameCollision"

#: ``DiscoveryFailure.error_type`` for a name that is also a declared settings
#: section. Like :data:`JOB_NAME_COLLISION` this is not an exception class
#: name: nothing is raised, the job registers, and the record exists so the
#: one address two different things answer to is never discovered by surprise.
RESERVED_SECTION_NAME = "ReservedSectionName"


@dataclass(frozen=True)
class JobNameCollisionDetail:
    """In-memory claimant data for a job-name collision.

    The legacy failure payload remains unchanged; delivery surfaces use these
    fields so neither source path nor Python name is parsed from prose.
    """

    canonical_name: str
    dropped_python_name: str
    dropped_source_file: str
    registered_python_name: str
    registered_source_file: str


@dataclass(frozen=True)
class ClassJobCollisionDetail:
    """In-memory claimant data for a strict (class-job) name collision.

    ``claimants`` pairs a *qualified* name with the file it came from --
    ``"OtherPostgres.start"`` for a class job, the function's own Python name
    otherwise. ``JobDescriptor.python_name`` is the method name alone, so a
    record built from it would name two class-job claimants identically.
    """

    canonical_name: str
    claimants: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class DiscoveryFailure:
    """One finding about a module's discovery, and why it is there.

    Most entries are a module discovery could not read. Two kinds are not: a
    job-name collision, which is derived from the retained entries rather than
    raised, and a finding a module states about its own code — an abstract
    ``@job`` class, a method whose group disagrees with its class — which is
    recorded while the module is imported and replayed on a pass that validates
    it instead. Both are still the operator's answer to "why is my job not
    here", which is the only thing this type is for.

    Attributes:
        module: The module's name -- its file stem. Not the dotted import
            path: at the parse stage no import has been attempted, so no
            dotted path exists yet, and reporting one for the import stage
            only would make the two halves of the list inconsistent.
        path: Absolute path to the file, which is the identifier an operator
            can act on.
        error_type: The exception class name. ``"SyntaxError"`` is the marker
            that separates a parse failure from an import one.
        message: ``str(exc)``, unmodified.
        unread: The file did not load, so what it declares is unknown. False
            for a finding about a module that did.
    """

    module: str
    path: str
    error_type: str
    message: str
    collision: JobNameCollisionDetail | ClassJobCollisionDetail | None = None
    unread: bool = False

    def as_dict(self) -> dict[str, str]:
        """The payload shape published by ``builtin info``."""
        return {
            "module": self.module,
            "path": self.path,
            "error_type": self.error_type,
            "message": self.message,
        }


_ACTIVE: ContextVar[list[DiscoveryFailure] | None] = ContextVar(
    "functualize_discovery_failures", default=None
)


@contextmanager
def collecting_discovery_failures() -> Generator[list[DiscoveryFailure]]:
    """Collect every failure recorded inside this scope.

    A provider wraps one scan in this and keeps the result. Scopes nest: an
    inner one collects into its own list and the outer one does not see it,
    which is deliberate -- a provider delegating to another provider should
    report what *it* scanned.
    """
    collected: list[DiscoveryFailure] = []
    token = _ACTIVE.set(collected)
    try:
        yield collected
    finally:
        _ACTIVE.reset(token)


def record_discovery_finding(failure: DiscoveryFailure) -> None:
    """Record an already-built finding, if anyone is collecting.

    :func:`record_discovery_failure` takes an exception, because every site
    that calls it is inside an ``except`` block. A job-name collision has no
    exception -- nothing is raised for it -- so it arrives here already shaped.

    Same contract otherwise: a no-op outside a collection scope, never raises,
    and identical records collapse so one fact is reported once however many
    times it is observed in a scan.
    """
    collected = _ACTIVE.get()
    if collected is None:
        return
    try:
        if failure not in collected:
            collected.append(failure)
    except Exception:  # pragma: no cover - defensive; see record_discovery_failure
        return


def job_name_collision(
    *,
    canonical_name: str,
    kept_module: str,
    kept_python_name: str,
    dropped_module: str,
    dropped_python_name: str,
    dropped_path: str,
    kept_path: str = "",
) -> DiscoveryFailure:
    """The record for two functions resolving to one canonical job name.

    A collision is a discovery finding like any other -- a job the user wrote
    that is not in the CLI -- so it is reported through ``DiscoveryFailure``
    rather than through a second report type. It is *not* an exception: both
    registration paths keep the last claimant and skip the rest, so nothing
    is raised and ``error_type`` carries :data:`JOB_NAME_COLLISION` instead of
    a class name.

    Built here rather than at the two detection sites so the message is
    written once. The record describes the *dropped* claimant, because that is
    the file an operator has to edit.

    Args:
        canonical_name: The single address both claimants resolved to.
        kept_module: Module of the claimant that is registered.
        kept_python_name: Python name of the claimant that is registered.
        dropped_module: Module of the claimant that is unavailable.
        dropped_python_name: Python name of the claimant that is unavailable.
        dropped_path: Path to the dropped claimant's file, or any stand-in
            when no file exists (a dynamically registered function).

    Returns:
        The failure record, ready to publish.
    """
    return DiscoveryFailure(
        module=dropped_module,
        path=dropped_path,
        error_type=JOB_NAME_COLLISION,
        message=(
            f"{dropped_python_name!r} (in {dropped_module!r}) and "
            f"{kept_python_name!r} (in {kept_module!r}) both resolve to the job "
            f"{canonical_name!r}. Job names are normalized to "
            f"lowercase-hyphenated form, so these are one address: "
            f"{kept_python_name!r} is registered and {dropped_python_name!r} is "
            f"not available. Rename one."
        ),
        collision=JobNameCollisionDetail(
            canonical_name=canonical_name,
            dropped_python_name=dropped_python_name,
            dropped_source_file=dropped_path,
            registered_python_name=kept_python_name,
            registered_source_file=kept_path,
        ),
    )


def class_job_name_collision(
    *,
    canonical_name: str,
    claimants: tuple[tuple[str, str], ...],
    module: str,
    path: str,
) -> DiscoveryFailure:
    """The record for a name a class job and another claimant both resolve to.

    A class job makes a collision *strict*: no claimant is registered, because
    picking one would hide a job the user wrote rather than run it under a name
    they never spelled. The message therefore names every claimant and its
    file, and says so.

    Built here, beside :func:`job_name_collision`, so both renderings of "one
    name, more than one claimant" are written once.

    Args:
        canonical_name: The single address every claimant resolved to.
        claimants: ``(qualified_name, source_file)`` per claimant, in claim
            order. The qualified name is ``Class.method`` for a class job.
        module: Value for :attr:`DiscoveryFailure.module`.
        path: Value for :attr:`DiscoveryFailure.path`.

    Returns:
        The failure record, ready to publish.
    """
    rendered = ", ".join(f"{name!r} ({source})" for name, source in claimants[:-1])
    listed = f"{rendered} and {claimants[-1][0]!r} ({claimants[-1][1]})"
    count = len(claimants)
    declared = "twice" if count == 2 else f"{count} times"
    outcome = "Neither is registered." if count == 2 else "None of them is registered."
    return DiscoveryFailure(
        module=module,
        path=path,
        error_type=CLASS_JOB_NAME_COLLISION,
        message=(
            f"Job name {canonical_name!r} is declared {declared}: {listed}. {outcome}"
        ),
        collision=ClassJobCollisionDetail(
            canonical_name=canonical_name,
            claimants=claimants,
        ),
    )


def reserved_section_name(
    *,
    name: str,
    section: str,
    module: str,
    path: str,
) -> DiscoveryFailure:
    """The record for a name that is also a declared settings section.

    A job or group called ``shell`` takes the same word a settings table is
    spelled with, so a ``[shell]`` table in a job config file reads as
    settings and never reaches that job's own configuration. Nothing is
    ambiguous to the program -- the job registers and the setting is read from
    its own document -- but the two-meaning name is worth saying out loud once,
    which is what this record does.

    Built here for the same reason :func:`job_name_collision` is: one message,
    written once, reached through the same channel. ``error_type`` carries
    :data:`RESERVED_SECTION_NAME` rather than a class name because nothing was
    raised -- ``as_dict`` publishes the same four fields either way, so a
    surface that lists discovery failures needs no new branch.

    Args:
        name: The discovered address, dotted for a group (``shell.deploy``).
        section: The declared settings section the address collides with.
        module: The module or config file the name came from.
        path: Path to that file, which is what an operator edits.

    Returns:
        The failure record, ready to publish.
    """
    return DiscoveryFailure(
        module=module,
        path=path,
        error_type=RESERVED_SECTION_NAME,
        message=(
            f"{name!r} (in {module!r}) is named after the reserved settings "
            f"section [{section}]. The job is registered as usual, but a "
            f"[{section}] table is read as settings, so it never reaches this "
            f"job's configuration. Rename the job or the group."
        ),
    )


def reserved_section_table(
    *,
    section: str,
    module: str,
    path: str,
) -> DiscoveryFailure:
    """The record for a settings table found in a job config file.

    Same ``error_type`` as :func:`reserved_section_name` and the same channel:
    one finding says the *name* is spoken for, the other says the *table* is in
    the wrong document, and an operator reading ``info`` should not have to
    learn two vocabularies to see either. What differs is the fix, so it
    differs in the message -- the table's home is the settings document, and a
    finding that does not say so leaves the reader to guess.

    Args:
        section: The declared settings section the table names.
        module: The config file's stem, named as a module reads.
        path: Path to the file the table was found in.

    Returns:
        The failure record, ready to publish.
    """
    return DiscoveryFailure(
        module=module,
        path=path,
        error_type=RESERVED_SECTION_NAME,
        message=(
            f"[{section}] in {path} is a settings section, not a job's "
            f"configuration table. Settings are declared in "
            f".functualize.toml [{section}] (or [tool.functualize] in "
            f"pyproject.toml); move it there."
        ),
    )


def record_discovery_failure(source_file: Path | str, exc: BaseException) -> None:
    """Record that ``source_file`` could not be read, if anyone is collecting.

    A no-op outside a collection scope, so a catch site can call this
    unconditionally and stay free of any knowledge about who is scanning.

    Never raises. A diagnostic that can break the scan it is diagnosing is
    worse than no diagnostic, and these call sites are all inside ``except``
    blocks whose whole purpose is to keep a broken module non-fatal.
    """
    collected = _ACTIVE.get()
    if collected is None:
        return
    try:
        text = str(source_file)
        stem = text.rsplit("/", 1)[-1]
        failure = DiscoveryFailure(
            module=stem[:-3] if stem.endswith(".py") else stem,
            path=text,
            error_type=type(exc).__name__,
            message=str(exc),
            unread=True,
        )
        # A composite pre-filter is several filters, each of which parses the
        # file itself -- so one broken module is genuinely rejected three or
        # four times in a single scan. Reporting it once per filter would tell
        # an operator there are four problems where there is one, and the
        # count is an artifact of the filter configuration rather than of the
        # tree. Identical records collapse; a *different* failure for the same
        # path (an OSError after a SyntaxError, say) is a separate fact and
        # stays.
        if failure not in collected:
            collected.append(failure)
    except Exception:  # pragma: no cover - defensive; see the docstring
        return
