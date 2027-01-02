"""The encrypted local secrets vault (ADR-016).

Remote configuration values — an AWS Secrets Manager secret, an SSM parameter,
a Bitwarden item — are **synced into** this store, and jobs resolve against the
store rather than the network.

Why a cache and not a live fetch
--------------------------------

``FunctualizeApp()`` construction is ~73 ms, and ``RemoteSource`` carries a
30-second timeout. Resolving annotations live would put that timeout between
the operator and *every* job run, including runs of jobs that use no secret at
all. Here the network is touched when someone runs ``vault sync``, never
because a job ran, and a developer offline keeps working from what they last
synced.

What is encrypted, and what is not
----------------------------------

Only the **value**. ``key``, ``annotation``, ``provider`` and ``synced_at``
are stored in clear on purpose, so ``vault list`` can report what is held and
how fresh it is without the key being present. None of them is the secret —
knowing that ``database.password`` came from ``aws-sm://prod/db`` at 12:04
reveals nothing that the config file did not already say out loud. This is the
same split Turso's secrets vault makes between queryable metadata and an
unreadable value.

``audit_log`` never holds a value either.

Staleness
---------

``synced_at`` is what makes "how old is this?" answerable without the key, and
:meth:`SecretsVault.age` answers it from the **oldest** entry: a vault is only
as fresh as the value most likely to have been rotated behind it. Past
``[vault] max_age`` (default 24h) every run warns and **still runs** --
auto-syncing when stale was rejected in ADR-016 because it puts the network
back on the run path, which is the thing this store exists to remove.

Scope
-----

One vault per project. *Which* project is decided by
:mod:`~functualize._config.vault_paths`, which walks upward for
``.functualize/`` exactly as the discovery cache does — so every subdirectory of
one project reaches one vault. A repository you cloned to look at cannot read
the secrets of a project you actually work on.

This module used to make that claim while hashing the working directory
unconditionally, which is not the same rule and disagreed wherever a
``.functualize/`` directory existed.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Re-exported so the two existing importers (`_app/boot.py`, `app/utils.py`)
# keep working: the function moved for a cold-boot reason, not an API one.
from functualize._config.vault_paths import vault_path_for_project

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = [
    "DEFAULT_KEYRING_TIMEOUT",
    "DEFAULT_MAX_AGE",
    "ENV_KEYRING_TIMEOUT",
    "KEY_BYTES",
    "MAX_AGE_VAR",
    "InvalidDurationError",
    "KeyringLockedError",
    "KeyringUnavailableError",
    "KeyringUnverifiedError",
    "SecretsVault",
    "VaultDecryptionError",
    "VaultEntry",
    "VaultOrigin",
    "VaultEntryExistsError",
    "VaultEntryMissingError",
    "VaultEntryUnreadableError",
    "VaultFormatError",
    "VaultError",
    "VaultOriginConflictError",
    "app_keyring_timeout",
    "format_duration",
    "parse_duration",
    "resolve_keyring_timeout",
    "resolve_max_age",
    "vault_path_for_project",
]

logger = logging.getLogger(__name__)

#: AES-256 takes a 32-byte key. `VaultKeyProvider.get_key` returns exactly this.
KEY_BYTES = 32

#: Default staleness threshold (``contracts.md`` §5, ADR-016). A vault whose
#: oldest entry is older than this makes every run warn -- and still run.
DEFAULT_MAX_AGE = "24h"

#: Environment override for :data:`DEFAULT_MAX_AGE`.
#:
#: Spelled exactly as the settings store would generate for a ``vault.max_age``
#: setting (``FUNCTUALIZE_<SECTION>_<KEY>``), so registering it in the catalog
#: later adds a file path without renaming anything an operator already uses.
MAX_AGE_VAR = "FUNCTUALIZE_VAULT_MAX_AGE"

#: How long a run waits on the OS keyring before refusing, by default.
#:
#: The keyring is read **regardless of terminal**; this deadline is what
#: stands where the old stdin/stdout TTY gate stood. A locked keyring may
#: show its own unlock dialog inside the window — if it is unlocked in time
#: the run proceeds, otherwise it is refused with a message that names the
#: wait. functualize holds no timer of its own: when the keyring relocks,
#: the next run finds it locked again.
DEFAULT_KEYRING_TIMEOUT: Final = timedelta(seconds=30)

#: Environment spelling of the keyring wait, derived the same way the settings
#: store derives every ``FUNCTUALIZE_<SECTION>_<KEY>`` name, so registering
#: ``vault.keyring_timeout`` in the catalog later renames nothing an operator
#: already uses. Outranks any configured file value.
ENV_KEYRING_TIMEOUT: Final = "FUNCTUALIZE_VAULT_KEYRING_TIMEOUT"

#: Duration units, smallest first. Deliberately stops at weeks: months and
#: years are not fixed-length, and a staleness threshold that silently means
#: something different in February is worse than one that will not parse.
_DURATION_UNITS: tuple[tuple[str, int], ...] = (
    ("w", 604800),
    ("d", 86400),
    ("h", 3600),
    ("m", 60),
    ("s", 1),
)
_SECONDS_PER_UNIT = dict(_DURATION_UNITS)
_DURATION_TERM = re.compile(r"(\d+)([wdhms])")
_DURATION_RE = re.compile(r"(?:\d+[wdhms])+$")

#: AES-GCM's standard nonce width. A fresh one is drawn per write and stored
#: beside the ciphertext; reusing a nonce under one key destroys the security
#: of the mode entirely, so it is never derived from the key or the row.
_NONCE_BYTES = 12

#: Bumped when the table shapes below change. Stamped into ``PRAGMA
#: user_version`` by :func:`_upgrade`, which is what makes the upgrade run once.
_SCHEMA_VERSION = 2

#: Tables created by :data:`_SCHEMA`, checked before executing DDL so an
#: already-initialized store is not touched on write-session open.
_SCHEMA_TABLES: Final[frozenset[str]] = frozenset(
    {"secrets", "vault_meta", "audit_log"}
)

#: The one row of :data:`_SCHEMA`'s ``vault_meta`` table, encrypted under the
#: vault key. Fixed and non-secret on purpose: this is a **known-plaintext
#: check** of the key, which AES-GCM is designed to withstand, and it exists so
#: that "does this key open this store?" can be answered without decrypting
#: anybody's secret. It is *not* a key verifier in the KDF sense (ADR-023 §2).
_CHECK_PLAINTEXT = b"functualize-vault-check-v1"

#: Associated data for the check row. Distinct from a secret's AAD (its key
#: name), so a check row and a secret row can never be substituted for one
#: another even by an attacker who can edit the file.
_CHECK_AAD = b"functualize-vault-check"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS secrets (
    key          TEXT PRIMARY KEY,
    origin       TEXT NOT NULL DEFAULT 'provider',
    annotation   TEXT,
    provider     TEXT,
    nonce        BLOB NOT NULL,
    ciphertext   BLOB NOT NULL,
    created_at   TEXT,
    updated_at   TEXT,
    synced_at    TEXT,
    key_provider TEXT
);

CREATE TABLE IF NOT EXISTS vault_meta (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    nonce      BLOB NOT NULL,
    ciphertext BLOB NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    ts        TEXT NOT NULL,
    key       TEXT NOT NULL,
    provider  TEXT,
    action    TEXT NOT NULL,
    outcome   TEXT NOT NULL
);
"""


class VaultError(Exception):
    """Base class for vault failures."""


class VaultFormatError(VaultError):
    """An existing vault uses an unsupported entry identity format."""


class VaultDecryptionError(VaultError):
    """A stored value could not be authenticated with the supplied key.

    AES-GCM is authenticated, so a wrong key *fails* rather than returning
    plausible garbage. The message names the key provider in use, because "it
    did not decrypt" without saying which key was tried is the least useful
    thing this error could say.
    """


class KeyringLockedError(VaultError):
    """The OS keyring exists but did not release the key.

    Raised by the keychain provider when the backend reports the collection
    is locked, or the unlock prompt was dismissed. Distinct from
    :class:`KeyringUnavailableError` because the answers differ: a locked
    keyring may become readable (unlock it, or wait out the deadline), where
    a missing one cannot. Collapsing the two is what made the old refusal
    text claim no key was available on a machine that had one.
    """


class KeyringUnavailableError(VaultError):
    """No OS keyring can answer here at all.

    The ``keyring`` extra is not installed, the library resolves to its fail
    backend, there is no session bus, or backend initialization failed. The
    honest next step is ``$FUNCTUALIZE_VAULT_KEY`` or installing
    ``functualize[keychain]`` — not waiting, and never deleting a stored
    entry that may be perfectly fine.
    """


# A subclass of KeyringUnavailableError, so a caller that knows only the wider
# error still refuses rather than crashing; the resolver catches it first and
# reports its own outcome.
class KeyringUnverifiedError(KeyringUnavailableError):
    """A keyring backend nobody has proven can be read without a prompt.

    Not read by a run at all, because a run must never create an unlock
    prompt. The ways round it are ``$FUNCTUALIZE_VAULT_KEY`` and
    ``func builtin vault unlock``, which reads in the foreground.
    """


class VaultOrigin(StrEnum):
    """What wrote an entry. A :class:`~enum.StrEnum` so it serializes to the
    documented spelling without a second mapping.

    The distinction is not cosmetic: a provider entry is recoverable from
    upstream by ``vault sync`` and a direct one is not, so deletion, refresh and
    conflict all read this field (ADR-023 §3).
    """

    DIRECT = "direct"
    PROVIDER = "provider"


class VaultEntryUnreadableError(VaultError):
    """A stored entry exists and this machine cannot open it.

    Distinct from a *miss*, and that distinction is the whole of ADR-023 §1.
    An absent entry falls through to the environment or a config file, because
    nothing was stored and a lower-priority source is the honest answer. An
    entry that **is** stored is what the operator meant the job to use, so
    quietly running on something else hands them a different secret than they
    intended — while the run reports success.
    """


class VaultEntryMissingError(VaultError):
    """An explicit group read found no stored entry anywhere it may look.

    Raised only by the public ``Vault.read(group, field)`` call, and only after
    the whole candidate sequence came back empty: the active environment from
    the exact group up through its nearest ancestors, then the shared slot in
    the same order. A project with no vault file is the same answer. It is not
    "the exact address was absent" -- an ancestor or shared entry would have
    been returned.

    Deliberately distinct from :class:`VaultEntryUnreadableError`. A miss is
    "nothing was provisioned for this target", which a caller may decide on
    (decline to operate on it); an unreadable entry is "something was
    provisioned and this machine cannot open it", which must never be treated
    as absence. Ordinary config resolution does not raise this: a vault miss
    there still continues to the lower-priority sources (ADR-023 §1).

    Carries the requested address and field, never a value: there is none.
    """

    def __init__(self, group: str, field: str) -> None:
        self.group = group
        self.field = field
        super().__init__(
            f"No vault entry for group {group!r} field {field!r} in the active "
            f"environment or the shared slot, at this group or any ancestor. "
            f"Nothing is provisioned for it; `func builtin vault put` or "
            f"`func builtin vault sync` stores one."
        )


class VaultEntryExistsError(VaultError):
    """A write would have overwritten an entry without being asked to.

    ``put`` used to upsert unconditionally, which is right for ``sync`` — it
    exists to refresh — and wrong for a person typing a value at a prompt, who
    gets no second chance to notice they overwrote something.
    """


class VaultOriginConflictError(VaultError):
    """A write would have changed what wrote an entry.

    Refused in **both** directions and regardless of ``replace``, because the
    two failures are different and both are bad: ``sync`` silently replacing a
    typed-in value destroys the only copy there is, and a typed-in value
    quietly taking over a provider entry's key makes the next sync's conflict
    unexplainable. Changing provenance is a decision, so it is made explicitly
    (delete, then write) rather than as a side effect (ADR-023 §3).
    """


class VaultConcurrentModificationError(VaultError):
    """A local vault row changed between reading it and confirming metadata."""


@dataclass(frozen=True)
class VaultValueVersion:
    """Opaque row-version token binding push confirmation to the row read.

    Carries no plaintext — only the origin, authenticated ciphertext bytes
    (``nonce`` and ``ciphertext``), and ``updated_at`` of the read row.
    """

    origin: VaultOrigin
    nonce: bytes
    ciphertext: bytes
    updated_at: str


@dataclass(frozen=True)
class VaultEntry:
    """One stored secret's metadata. Deliberately carries no value.

    Returned by listing and status surfaces, which must be able to describe the
    vault without opening it.

    **Three fields are nullable and were not.** ``annotation``, ``provider`` and
    ``synced_at`` describe where a value was fetched *from*, and a value typed
    in by hand was not fetched from anywhere. Filler was rejected: a row
    claiming ``provider = "direct"`` makes every reader see a provider name that
    is not one, and a ``synced_at`` meaning "when I typed it" is untrue.

    One flat record rather than a per-origin hierarchy, because every consumer
    wants the whole row; splitting it would push an ``isinstance`` branch into
    ``list``, ``status`` and ``inspect`` alike.
    """

    key: str
    origin: VaultOrigin
    annotation: str | None
    provider: str | None
    created_at: datetime | None
    updated_at: datetime | None
    synced_at: datetime | None
    key_provider: str | None


class InvalidDurationError(VaultError):
    """A duration string could not be read.

    Never fatal in practice: :func:`resolve_max_age` catches it, says which
    setting was unusable, and carries on. A misspelled *warning threshold* must
    not be more disruptive than the warning it governs.
    """


def parse_duration(text: str) -> timedelta:
    """Read a duration string such as ``"24h"``, ``"7d"`` or ``"1d12h"``.

    Args:
        text: One or more ``<integer><unit>`` terms, units ``w d h m s``.
            Case and internal whitespace are ignored, with one exception:
            an uppercase ``M`` is refused rather than folded to minutes.

    Returns:
        The total duration.

    Raises:
        InvalidDurationError: Empty, misspelled, or missing a unit. A bare
            number is refused rather than assumed: ``max_age = "3600"`` reads
            as an hour to whoever wrote it and as an hour of *seconds* or of
            *days* to whoever guesses, and the two disagree by a factor of 24.
            ``1M`` is refused for the same reason.
    """
    stripped = text.strip()
    if not stripped:
        msg = "A vault max_age cannot be empty."
        raise InvalidDurationError(msg)
    if "M" in stripped:
        # Case-folding is a convenience for `24H`, and it must not become a
        # trap: `1M` means one month to most people who write it, and folding
        # it to `m` would silently make it one minute -- a factor of 43,200.
        # Months are not a fixed length, so the answer is a refusal, not a unit.
        msg = (
            f"Cannot read {text!r} as a duration. 'M' is not a unit: a month "
            f"has no fixed length, and reading it as 'm' would silently mean "
            f"minutes. Write the number of days or weeks instead."
        )
        raise InvalidDurationError(msg)
    cleaned = stripped.lower().replace(" ", "")
    if not _DURATION_RE.fullmatch(cleaned):
        units = ", ".join(unit for unit, _ in _DURATION_UNITS)
        detail = (
            " A duration needs a unit."
            if cleaned.isdigit()
            else " Expected terms like '24h', '7d' or '1d12h'."
        )
        msg = f"Cannot read {text!r} as a duration.{detail} Units: {units}."
        raise InvalidDurationError(msg)
    seconds = sum(
        int(amount) * _SECONDS_PER_UNIT[unit]
        for amount, unit in _DURATION_TERM.findall(cleaned)
    )
    return timedelta(seconds=seconds)


def format_duration(delta: timedelta) -> str:
    """Render a duration the way the staleness warning says it aloud.

    Two units at most -- ``"2d 3h"``, not ``"2d 3h 14m 9s"``. The reader is
    deciding whether to re-sync, and the seconds never change that answer.
    """
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return f"-{format_duration(-delta)}"
    parts: list[str] = []
    for unit, size in _DURATION_UNITS:
        amount, seconds = divmod(seconds, size)
        if amount:
            parts.append(f"{amount}{unit}")
        if len(parts) == 2:
            break
    return " ".join(parts) if parts else "0s"


def resolve_max_age(configured: str | None = None) -> timedelta:
    """The staleness threshold in force, from the environment or the app.

    Precedence is ``$FUNCTUALIZE_VAULT_MAX_AGE`` > the app's
    ``remote_first(max_age=...)`` > :data:`DEFAULT_MAX_AGE`, matching the
    settings store's documented ``default < project < env`` order so that
    registering ``vault.max_age`` in the catalog later changes no behaviour.

    An unusable value is **warned about and skipped**, not raised. This
    threshold governs a warning that never fails a run; letting a typo in it
    stop the tool would trade a small problem for a total one. The offending
    text is named, so it is loud without being fatal.

    Args:
        configured: ``ConfigSources.vault_max_age``, or None when unset.

    Returns:
        How old the vault may be before every run warns.
    """
    candidates = (
        (os.environ.get(MAX_AGE_VAR), f"${MAX_AGE_VAR}"),
        (configured, "remote_first(max_age=...)"),
    )
    for text, origin in candidates:
        if not text:
            continue
        try:
            return parse_duration(text)
        except InvalidDurationError as exc:
            logger.warning("Ignoring the vault max_age from %s: %s", origin, exc)
    return parse_duration(DEFAULT_MAX_AGE)


def resolve_keyring_timeout(configured: str | None = None) -> float:
    """The keyring wait in force, in seconds.

    Precedence is ``$FUNCTUALIZE_VAULT_KEYRING_TIMEOUT`` > the configured
    ``vault.keyring_timeout`` (from ``ConfigSources`` / the func settings
    chain) > :data:`DEFAULT_KEYRING_TIMEOUT`, matching
    :func:`resolve_max_age` and the settings store's documented
    ``default < global < project < env`` order.

    An unusable value is **warned about and skipped**, not raised, exactly as
    ``resolve_max_age`` behaves: the wait governs a refusal message, and a
    typo in it must not be more disruptive than the wait it governs. A bare
    number is refused by the shared duration parser (``"30"`` reads as
    seconds to whoever wrote it and as an instant timeout to whoever guesses);
    a zero-or-negative wait is refused here, because "do not wait at all" and
    "wait the default" are different decisions and the first one cannot be
    written by accident through a parsed duration of ``0``.

    Args:
        configured: ``ConfigSources.vault_keyring_timeout``, or None when
            unset. Read by the caller (the app layer) — this module never
            imports the settings store.

    Returns:
        Seconds to wait on the keyring before refusing.
    """
    candidates = (
        (os.environ.get(ENV_KEYRING_TIMEOUT), f"${ENV_KEYRING_TIMEOUT}"),
        (configured, "the vault keyring_timeout setting"),
    )
    for text, origin in candidates:
        if not text:
            continue
        try:
            seconds = parse_duration(text).total_seconds()
        except InvalidDurationError as exc:
            logger.warning(
                "Ignoring the vault keyring timeout from %s: %s", origin, exc
            )
            continue
        if seconds <= 0:
            logger.warning(
                "Ignoring the vault keyring timeout from %s: %r is not a"
                " positive wait; using the default.",
                origin,
                text,
            )
            continue
        return seconds
    return DEFAULT_KEYRING_TIMEOUT.total_seconds()


def app_keyring_timeout(app: Any | None) -> float:
    """The keyring wait configured on an app, resolved to seconds.

    The single ``getattr(app._config_sources, "vault_keyring_timeout", None)``
    chain, so the five-plus callers that need the wait do not each re-derive
    it. Reaches for a private attribute on purpose — the same intimacy
    ``vault_status`` and ``build_vault_source`` already carry for
    ``vault_max_age``, collapsed to one site.

    A library-mode app that never set the field gets env + default, exactly
    like a ``func``-hosted run with no ``[vault]`` section.
    """
    sources = getattr(app, "_config_sources", None)
    return resolve_keyring_timeout(getattr(sources, "vault_keyring_timeout", None))


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _parse_ts(text: str) -> datetime:
    """Read a stored ``synced_at``, always as an aware UTC instant.

    Everything this module writes is aware, but a row can also arrive from a
    hand-edited database or an older file. A naive value is read as UTC rather
    than left naive, because the alternative is a ``TypeError`` deep inside the
    age comparison rather than an answer.
    """
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


class SecretsVault:
    """A project's encrypted secret store.

    The key is supplied per operation rather than held for the object's
    lifetime, so metadata operations (:meth:`list_entries`, :meth:`age`) work
    with no key at all — which is what lets ``vault list`` and ``vault status``
    answer on a machine where the key is not available.
    """

    def __init__(self, path: Path, *, key_provider_id: str = "unknown") -> None:
        """Initialise a vault over a file path.

        Args:
            path: The vault database. Parent directories are created on demand.
            key_provider_id: Which :class:`~functualize.plugin.VaultKeyProvider`
                supplied the key, used only to make a decryption failure
                legible.
        """
        self._path = path
        self._key_provider_id = key_provider_id

    @property
    def path(self) -> Path:
        return self._path

    def _connect(self, *, create: bool = True) -> sqlite3.Connection:
        if not create:
            if not self._path.exists():
                raise FileNotFoundError(self._path)
            try:
                conn = sqlite3.connect(
                    self._path.resolve().as_uri() + "?mode=rw", uri=True
                )
            except sqlite3.OperationalError as exc:
                if not self._path.exists():
                    raise FileNotFoundError(self._path) from exc
                raise
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                existing_tables = {
                    str(row[0])
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if existing_tables and version != _SCHEMA_VERSION:
                    raise VaultFormatError(
                        "This vault uses the old identity format. Run "
                        "`func builtin vault clear` before using scoped secrets."
                    )
                if not _SCHEMA_TABLES.issubset(existing_tables):
                    raise FileNotFoundError(self._path)
            except BaseException:
                conn.close()
                raise
            return conn
        if self._path.exists():
            # Inspect through a read-only handle before WAL mode, DDL or the
            # upgrade path can modify a legacy store. Clear bypasses _connect.
            with closing(
                sqlite3.connect(self._path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as old:
                version = old.execute("PRAGMA user_version").fetchone()[0]
                has_schema = (
                    old.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
                    ).fetchone()
                    is not None
                )
            if has_schema and version != _SCHEMA_VERSION:
                raise VaultFormatError(
                    "This vault uses the old identity format. Run "
                    "`func builtin vault clear` before using scoped secrets."
                )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path)
        try:
            # WAL: `builtin parallel` runs several jobs at once, so concurrent
            # readers against a single writer is the normal access pattern, not an
            # edge case. Reads are frequent; writes happen only during `vault sync`.
            journal_mode = str(
                conn.execute("PRAGMA journal_mode").fetchone()[0]
            ).lower()
            if journal_mode != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            existing_tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not _SCHEMA_TABLES.issubset(existing_tables):
                conn.executescript(_SCHEMA)
            _upgrade(conn)
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def _session(self, *, create: bool = True) -> Iterator[sqlite3.Connection]:
        """A connection that commits on success and always closes.

        ``with self._connect()`` commits but never closes, so every caller
        leaked its connection — and its un-checkpointed WAL — to the cyclic
        garbage collector. A store could sit with pending WAL pages long
        after the call returned, and the collector's later checkpoint
        mutated the file at a moment no code was writing: a refused command
        against a legacy store appeared to change the store on one Python
        minor version and not another, because collection timing moved.
        Closing here makes the post-call state deterministic — committed
        and checkpointed before the caller sees control return.
        """
        conn = self._connect(create=create)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def _read_only_session(self) -> Iterator[sqlite3.Connection | None]:
        """Open an existing vault strictly read-only without mutating its directory.

        - When the vault file does not exist or has no tables, yields ``None``
          without creating any file.
        - When no non-empty ``-wal`` sidecar exists, opens the main file with
          ``?mode=ro&immutable=1`` so SQLite never creates ``-shm``/``-wal``
          sidecars and works inside ``0555`` read-only directories.
        - When a non-empty ``-wal`` sidecar is present (live writer with
          uncheckpointed committed frames), copies the main file and ``-wal``
          into an owner-only temporary directory and opens the snapshot there
          so all committed WAL frames are visible without touching the real
          vault directory.
        - Never runs DDL or ``PRAGMA user_version = ...`` on the real vault,
          and raises :class:`VaultFormatError` on legacy schema versions.
        """
        if not self._path.exists():
            yield None
            return

        wal_path = self._path.with_name(self._path.name + "-wal")
        has_wal = False
        try:
            has_wal = wal_path.stat().st_size > 0
        except FileNotFoundError:
            has_wal = False

        if has_wal:
            with tempfile.TemporaryDirectory(prefix="functualize-vault-ro-") as tmp_dir:
                tmp_db = _capture_consistent_wal_snapshot(
                    self._path, wal_path, Path(tmp_dir)
                )
                if tmp_db is not None:
                    conn = sqlite3.connect(tmp_db)
                    try:
                        if not _validate_read_only_schema(conn):
                            yield None
                            return
                        yield conn
                    finally:
                        conn.close()
                    return

        conn = sqlite3.connect(
            self._path.resolve().as_uri() + "?mode=ro&immutable=1",
            uri=True,
        )
        try:
            if not _validate_read_only_schema(conn):
                yield None
                return
            yield conn
        finally:
            conn.close()

    def _audit(
        self,
        conn: sqlite3.Connection,
        key: str,
        action: str,
        outcome: str,
        provider: str | None = None,
    ) -> None:
        conn.execute(
            "INSERT INTO audit_log (ts, key, provider, action, outcome)"
            " VALUES (?, ?, ?, ?, ?)",
            (_utcnow().isoformat(), key, provider, action, outcome),
        )

    def put(
        self,
        key: str,
        value: str,
        *,
        encryption_key: bytes,
        origin: VaultOrigin = VaultOrigin.PROVIDER,
        annotation: str | None = None,
        provider: str | None = None,
        replace: bool = False,
    ) -> None:
        """Encrypt and store one value.

        Args:
            key: Config key, e.g. ``"database.password"``.
            value: The plaintext secret. Never logged, never audited.
            encryption_key: 32 bytes.
            origin: What is doing the writing. ``PROVIDER`` is the default
                because ``sync`` is the older caller and the one that must not
                change behavior.
            annotation: The ``provider://reference`` it was declared as.
                ``None`` for a direct write — a typed-in value was not declared
                anywhere.
            provider: Which provider answered. ``None`` for a direct write.
            replace: Permit overwriting an existing entry of the *same* origin.
                ``sync`` passes it, because refreshing is what it is for; an
                interactive ``put`` does not, so a person cannot destroy a
                value by not knowing it was there.

        Raises:
            VaultError: If the key is not exactly :data:`KEY_BYTES` long.
            VaultEntryExistsError: An entry exists and ``replace`` is False.
            VaultOriginConflictError: An entry exists with a different origin.
                Never overridden by ``replace``; see that class.
        """
        _require_key(encryption_key)
        nonce = _random_nonce()
        ciphertext = AESGCM(encryption_key).encrypt(
            nonce, value.encode("utf-8"), key.encode("utf-8")
        )
        now = _utcnow().isoformat()
        synced_at = now if origin is VaultOrigin.PROVIDER else None
        with self._session() as conn:
            existing = conn.execute(
                "SELECT origin, created_at FROM secrets WHERE key = ?", (key,)
            ).fetchone()
            if existing is not None:
                if VaultOrigin(existing[0]) is not origin:
                    msg = (
                        f"{key!r} already holds a {existing[0]} entry and this "
                        f"write is {origin.value}. Changing what wrote an entry "
                        f"is not a side effect of writing it: remove the entry "
                        f"first if that is what you mean."
                    )
                    raise VaultOriginConflictError(msg)
                if not replace:
                    msg = (
                        f"{key!r} already holds a value. Pass --replace to "
                        f"overwrite it deliberately."
                    )
                    raise VaultEntryExistsError(msg)

            # Preserved across a replace: when the entry first appeared is a
            # fact about the entry, not about this write.
            created_at = existing[1] if existing is not None else now

            conn.execute(
                "INSERT INTO secrets"
                " (key, origin, annotation, provider, nonce, ciphertext,"
                "  created_at, updated_at, synced_at, key_provider)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET"
                " annotation=excluded.annotation, provider=excluded.provider,"
                " nonce=excluded.nonce, ciphertext=excluded.ciphertext,"
                " updated_at=excluded.updated_at,"
                " synced_at=excluded.synced_at,"
                " key_provider=excluded.key_provider",
                (
                    key,
                    origin.value,
                    annotation,
                    provider,
                    nonce,
                    ciphertext,
                    created_at,
                    now,
                    synced_at,
                    self._key_provider_id,
                ),
            )
            self._ensure_check_value(conn, encryption_key)
            # The action names what happened. Recording a typed-in value as a
            # "sync" would make the only trace of it say it came from a
            # provider it never touched.
            action = "sync" if origin is VaultOrigin.PROVIDER else "put"
            self._audit(conn, key, action, "ok", provider)

    def supersede(self, key: str, value: str, *, encryption_key: bytes) -> None:
        """Replace a **provider** entry with a direct one, in one transaction.

        The explicit form of the decision :class:`VaultOriginConflictError`
        refuses to make as a side effect of ``put``: the row becomes
        ``DIRECT``, and ``annotation``, ``provider`` and ``synced_at`` are
        cleared, because the new value was not fetched from anywhere. A later
        ``sync`` then refuses this key as a direct entry (ADR-023 §3), which is
        the consequence the caller is expected to have shown the user.

        ``created_at`` is kept: when the entry first appeared is a fact about
        the entry. The audit row's action is ``supersede``, so the trace says
        provenance changed rather than looking like an ordinary write.

        Raises:
            VaultError: No provider entry is stored at ``key`` — a direct entry
                is replaced with ``put(..., replace=True)``, and a missing one
                is written with ``put``.
        """
        _require_key(encryption_key)
        nonce = _random_nonce()
        ciphertext = AESGCM(encryption_key).encrypt(
            nonce, value.encode("utf-8"), key.encode("utf-8")
        )
        with self._session() as conn:
            changed = conn.execute(
                "UPDATE secrets SET origin = ?, annotation = NULL, provider = NULL,"
                " nonce = ?, ciphertext = ?, updated_at = ?, synced_at = NULL,"
                " key_provider = ?"
                " WHERE key = ? AND origin = ?",
                (
                    VaultOrigin.DIRECT.value,
                    nonce,
                    ciphertext,
                    _utcnow().isoformat(),
                    self._key_provider_id,
                    key,
                    VaultOrigin.PROVIDER.value,
                ),
            ).rowcount
            if changed != 1:
                msg = (
                    f"{key!r} holds no provider entry to supersede. Use put "
                    f"(with replace for an existing direct entry) instead."
                )
                raise VaultError(msg)
            self._ensure_check_value(conn, encryption_key)
            self._audit(conn, key, "supersede", "ok")

    def _preflight_confirmation_target(
        self,
        key: str,
        *,
        expected_origin: VaultOrigin,
        expected_version: VaultValueVersion | None,
        missing_msg: str,
    ) -> None:
        conflict_msg = (
            f"{key!r} changed locally before push confirmation; local row preserved."
        )
        if (
            expected_version is not None
            and expected_version.origin is not expected_origin
        ):
            raise VaultConcurrentModificationError(conflict_msg)
        try:
            with self._read_only_session() as conn:
                if conn is None:
                    if expected_version is not None:
                        raise VaultConcurrentModificationError(conflict_msg)
                    raise VaultError(missing_msg)
                row = conn.execute(
                    "SELECT origin, nonce, ciphertext, updated_at FROM secrets WHERE key = ?",
                    (key,),
                ).fetchone()
        except VaultFormatError as exc:
            if expected_version is not None:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            raise
        if expected_version is not None:
            if (
                row is None
                or VaultOrigin(row[0]) is not expected_origin
                or bytes(row[1]) != expected_version.nonce
                or bytes(row[2]) != expected_version.ciphertext
                or str(row[3]) != expected_version.updated_at
            ):
                raise VaultConcurrentModificationError(conflict_msg)
        elif row is None or VaultOrigin(row[0]) is not expected_origin:
            raise VaultError(missing_msg)

    def adopt_provider(
        self,
        key: str,
        *,
        provider: str,
        source: str,
        synced_at: str,
        expected_version: VaultValueVersion | None = None,
    ) -> None:
        """Transition a direct entry to a provider entry in one transaction.

        Called only after the remote backend confirms a write or confirms the
        same value is already stored there (ADR-052, amending ADR-023). Leaves
        ``nonce``, ``ciphertext``, and ``created_at`` unchanged; updates
        ``origin`` to ``PROVIDER`` with ``provider``, ``annotation``
        (``source``), ``synced_at``, and ``updated_at``, and writes an
        ``audit_log`` row with action ``"push"``.

        When ``expected_version`` is supplied, the update is bound to that
        read row version so a concurrent local change is preserved instead of
        being marked ``PROVIDER``.

        Raises:
            VaultConcurrentModificationError: ``expected_version`` was supplied
                and the local row changed or disappeared before confirmation.
            VaultError: No direct entry is stored at ``key`` (missing or
                already a provider entry).
        """
        conflict_msg = (
            f"{key!r} changed locally before push confirmation; local row preserved."
        )
        missing_msg = f"{key!r} holds no direct entry to adopt as a provider entry."
        self._preflight_confirmation_target(
            key,
            expected_origin=VaultOrigin.DIRECT,
            expected_version=expected_version,
            missing_msg=missing_msg,
        )
        now = _utcnow().isoformat()
        try:
            with self._session(create=False) as conn:
                if expected_version is not None:
                    changed = conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ? AND origin = ? AND nonce = ?"
                        " AND ciphertext = ? AND updated_at = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                            VaultOrigin.DIRECT.value,
                            expected_version.nonce,
                            expected_version.ciphertext,
                            expected_version.updated_at,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultConcurrentModificationError(conflict_msg)
                else:
                    changed = conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ? AND origin = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                            VaultOrigin.DIRECT.value,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultError(missing_msg)
                self._audit(conn, key, "push", "ok", provider)
        except FileNotFoundError as exc:
            if expected_version is not None:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            raise VaultError(missing_msg) from exc
        except VaultFormatError as exc:
            if expected_version is not None:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            raise

    def record_push(
        self,
        key: str,
        *,
        provider: str,
        source: str,
        synced_at: str,
        expected_version: VaultValueVersion | None = None,
    ) -> None:
        """Record a confirmed push for an existing provider entry in one transaction.

        Leaves ``nonce``, ``ciphertext``, ``origin``, and ``created_at``
        unchanged; updates ``annotation``, ``provider``, ``updated_at``, and
        ``synced_at``, and writes an ``audit_log`` row with action ``"push"``.

        When ``expected_version`` is supplied, the update is bound to that
        read row version so a concurrent local change is preserved.

        Raises:
            VaultConcurrentModificationError: ``expected_version`` was supplied
                and the local row changed or disappeared before confirmation.
            VaultError: No provider entry is stored at ``key``.
        """
        conflict_msg = (
            f"{key!r} changed locally before push confirmation; local row preserved."
        )
        missing_msg = f"{key!r} holds no provider entry to record push metadata for."
        self._preflight_confirmation_target(
            key,
            expected_origin=VaultOrigin.PROVIDER,
            expected_version=expected_version,
            missing_msg=missing_msg,
        )
        now = _utcnow().isoformat()
        try:
            with self._session(create=False) as conn:
                if expected_version is not None:
                    changed = conn.execute(
                        "UPDATE secrets SET annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ? AND origin = ? AND nonce = ?"
                        " AND ciphertext = ? AND updated_at = ?",
                        (
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                            VaultOrigin.PROVIDER.value,
                            expected_version.nonce,
                            expected_version.ciphertext,
                            expected_version.updated_at,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultConcurrentModificationError(conflict_msg)
                else:
                    changed = conn.execute(
                        "UPDATE secrets SET annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ? AND origin = ?",
                        (
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                            VaultOrigin.PROVIDER.value,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultError(missing_msg)
                self._audit(conn, key, "push", "ok", provider)
        except FileNotFoundError as exc:
            if expected_version is not None:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            raise VaultError(missing_msg) from exc
        except VaultFormatError as exc:
            if expected_version is not None:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            raise

    def _verify_check_value(
        self, conn: sqlite3.Connection, encryption_key: bytes
    ) -> None:
        """Raise ``VaultDecryptionError`` if ``vault_meta`` rejects ``encryption_key``."""
        row = conn.execute(
            "SELECT nonce, ciphertext FROM vault_meta WHERE id = 1"
        ).fetchone()
        if row is None:
            return
        try:
            AESGCM(encryption_key).decrypt(bytes(row[0]), bytes(row[1]), _CHECK_AAD)
        except InvalidTag as exc:
            msg = (
                f"Vault at {self._path} was written with a different key. "
                f"Supply the original key, or drop the store with "
                f"`func builtin vault clear` — it needs no key."
            )
            raise VaultDecryptionError(msg) from exc

    def _decrypt_row_value(
        self, key: str, nonce: bytes, ciphertext: bytes, encryption_key: bytes
    ) -> bytes:
        """Authenticate and decrypt one row, raising ``VaultDecryptionError`` on mismatch."""
        try:
            return AESGCM(encryption_key).decrypt(
                nonce, ciphertext, key.encode("utf-8")
            )
        except InvalidTag as exc:
            msg = (
                f"Could not decrypt {key!r} from {self._path}. The stored "
                f"value did not authenticate under the key supplied by the "
                f"{self._key_provider_id!r} key provider — most likely the "
                f"vault was written under a different key. Re-run "
                f"`func builtin vault sync` with the correct key."
            )
            raise VaultDecryptionError(msg) from exc

    def store_pushed_value(
        self,
        key: str,
        value: str,
        *,
        encryption_key: bytes,
        provider: str,
        source: str,
        synced_at: str,
        expected_version: VaultValueVersion | None = None,
        expect_absent: bool = False,
    ) -> bool:
        """Record a confirmed job push and its encrypted value in one transaction.

        Called only after the remote backend confirms a write or confirms the
        same value is already stored there.

        - Absent row: inserts a ``PROVIDER`` entry and writes the check value.
        - Existing ``DIRECT`` row: transitions ``DIRECT -> PROVIDER`` (keeping
          nonce, ciphertext, and ``created_at`` when plaintext matches, or
          re-encrypting otherwise) and returns ``True``.
        - Existing ``PROVIDER`` row: refreshes metadata (re-encrypting only if
          plaintext changed) and returns ``False``.

        When ``expected_version`` or ``expect_absent`` is supplied, the
        preflight check and write are bound to that local row state so a
        concurrent local edit or insert is preserved instead of overwritten.

        A key mismatch against ``vault_meta`` or the existing row always raises
        :class:`VaultDecryptionError` and leaves the existing row untouched.

        Appends one ``audit_log`` row with ``action = "push"``. ``put`` remains
        strict and continues to refuse origin transitions.
        """
        _require_key(encryption_key)
        if expected_version is not None and expect_absent:
            raise ValueError("cannot specify both expected_version and expect_absent")
        conflict_msg = (
            f"{key!r} changed locally before push confirmation; local row preserved."
        )

        # Read-only preflight before opening a writer so a stale confirmation,
        # missing/replaced DB, or mismatched key leaves disk state untouched.
        if expected_version is not None:
            try:
                with self._read_only_session() as conn:
                    if conn is None:
                        raise VaultConcurrentModificationError(conflict_msg)
                    self._verify_check_value(conn, encryption_key)
                    row = conn.execute(
                        "SELECT origin, nonce, ciphertext, updated_at FROM secrets WHERE key = ?",
                        (key,),
                    ).fetchone()
            except VaultFormatError as exc:
                raise VaultConcurrentModificationError(conflict_msg) from exc
            if (
                row is None
                or VaultOrigin(row[0]) is not expected_version.origin
                or bytes(row[1]) != expected_version.nonce
                or bytes(row[2]) != expected_version.ciphertext
                or str(row[3]) != expected_version.updated_at
            ):
                raise VaultConcurrentModificationError(conflict_msg)
            self._decrypt_row_value(key, bytes(row[1]), bytes(row[2]), encryption_key)
        elif expect_absent and self._path.exists():
            try:
                with self._read_only_session() as conn:
                    if conn is not None:
                        self._verify_check_value(conn, encryption_key)
                        row = conn.execute(
                            "SELECT 1 FROM secrets WHERE key = ?",
                            (key,),
                        ).fetchone()
                        if row is not None:
                            raise VaultConcurrentModificationError(conflict_msg)
            except VaultFormatError as exc:
                raise VaultConcurrentModificationError(conflict_msg) from exc

        now = _utcnow().isoformat()

        def _apply(conn: sqlite3.Connection) -> bool:
            self._verify_check_value(conn, encryption_key)
            existing = conn.execute(
                "SELECT origin, nonce, ciphertext, updated_at FROM secrets WHERE key = ?",
                (key,),
            ).fetchone()
            if expect_absent:
                if existing is not None:
                    raise VaultConcurrentModificationError(conflict_msg)
                nonce = _random_nonce()
                ciphertext = AESGCM(encryption_key).encrypt(
                    nonce, value.encode("utf-8"), key.encode("utf-8")
                )
                try:
                    changed = conn.execute(
                        "INSERT OR IGNORE INTO secrets"
                        " (key, origin, annotation, provider, nonce, ciphertext,"
                        "  created_at, updated_at, synced_at, key_provider)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            key,
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            nonce,
                            ciphertext,
                            now,
                            now,
                            synced_at,
                            self._key_provider_id,
                        ),
                    ).rowcount
                except sqlite3.IntegrityError as exc:
                    raise VaultConcurrentModificationError(conflict_msg) from exc
                if changed != 1:
                    raise VaultConcurrentModificationError(conflict_msg)
                self._ensure_check_value(conn, encryption_key)
                self._audit(conn, key, "push", "ok", provider)
                return False

            if expected_version is not None and (
                existing is None
                or VaultOrigin(existing[0]) is not expected_version.origin
                or bytes(existing[1]) != expected_version.nonce
                or bytes(existing[2]) != expected_version.ciphertext
                or str(existing[3]) != expected_version.updated_at
            ):
                raise VaultConcurrentModificationError(conflict_msg)

            if existing is None:
                nonce = _random_nonce()
                ciphertext = AESGCM(encryption_key).encrypt(
                    nonce, value.encode("utf-8"), key.encode("utf-8")
                )
                conn.execute(
                    "INSERT INTO secrets"
                    " (key, origin, annotation, provider, nonce, ciphertext,"
                    "  created_at, updated_at, synced_at, key_provider)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        key,
                        VaultOrigin.PROVIDER.value,
                        source,
                        provider,
                        nonce,
                        ciphertext,
                        now,
                        now,
                        synced_at,
                        self._key_provider_id,
                    ),
                )
                self._ensure_check_value(conn, encryption_key)
                self._audit(conn, key, "push", "ok", provider)
                return False

            origin = VaultOrigin(existing[0])
            adopted = origin is VaultOrigin.DIRECT
            old_nonce = bytes(existing[1])
            old_ciphertext = bytes(existing[2])
            decrypted = self._decrypt_row_value(
                key, old_nonce, old_ciphertext, encryption_key
            )
            try:
                same_plaintext = decrypted.decode("utf-8") == value
            except UnicodeDecodeError:
                same_plaintext = False

            if same_plaintext:
                if expected_version is not None:
                    changed = conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ? AND origin = ? AND nonce = ?"
                        " AND ciphertext = ? AND updated_at = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                            expected_version.origin.value,
                            expected_version.nonce,
                            expected_version.ciphertext,
                            expected_version.updated_at,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultConcurrentModificationError(conflict_msg)
                else:
                    conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " updated_at = ?, synced_at = ?"
                        " WHERE key = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            now,
                            synced_at,
                            key,
                        ),
                    )
            else:
                nonce = _random_nonce()
                ciphertext = AESGCM(encryption_key).encrypt(
                    nonce, value.encode("utf-8"), key.encode("utf-8")
                )
                if expected_version is not None:
                    changed = conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " nonce = ?, ciphertext = ?, updated_at = ?, synced_at = ?,"
                        " key_provider = ?"
                        " WHERE key = ? AND origin = ? AND nonce = ?"
                        " AND ciphertext = ? AND updated_at = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            nonce,
                            ciphertext,
                            now,
                            synced_at,
                            self._key_provider_id,
                            key,
                            expected_version.origin.value,
                            expected_version.nonce,
                            expected_version.ciphertext,
                            expected_version.updated_at,
                        ),
                    ).rowcount
                    if changed != 1:
                        raise VaultConcurrentModificationError(conflict_msg)
                else:
                    conn.execute(
                        "UPDATE secrets SET origin = ?, annotation = ?, provider = ?,"
                        " nonce = ?, ciphertext = ?, updated_at = ?, synced_at = ?,"
                        " key_provider = ?"
                        " WHERE key = ?",
                        (
                            VaultOrigin.PROVIDER.value,
                            source,
                            provider,
                            nonce,
                            ciphertext,
                            now,
                            synced_at,
                            self._key_provider_id,
                            key,
                        ),
                    )
            self._ensure_check_value(conn, encryption_key)
            self._audit(conn, key, "push", "ok", provider)
            return adopted

        if expected_version is not None:
            try:
                with self._session(create=False) as conn:
                    return _apply(conn)
            except (FileNotFoundError, VaultFormatError) as exc:
                raise VaultConcurrentModificationError(conflict_msg) from exc
        if expect_absent:
            try:
                with self._session() as conn:
                    return _apply(conn)
            except VaultFormatError as exc:
                raise VaultConcurrentModificationError(conflict_msg) from exc
        with self._session() as conn:
            return _apply(conn)

    def peek_for_push(
        self, key: str, *, encryption_key: bytes
    ) -> tuple[str, VaultValueVersion] | None:
        """Read one value and its row version without writing an audit row.

        Used by push planning and pre-write comparison so a read-only plan or
        refused push never mutates ``audit_log`` or creates a vault file.
        Ordinary reads via :meth:`get` remain audited.

        Raises:
            VaultDecryptionError: If the stored value does not authenticate
                under this key.
        """
        _require_key(encryption_key)
        with self._read_only_session() as conn:
            if conn is None:
                return None
            row = conn.execute(
                "SELECT origin, nonce, ciphertext, updated_at FROM secrets WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        origin = VaultOrigin(row[0])
        nonce = bytes(row[1])
        ciphertext = bytes(row[2])
        updated_at = str(row[3])
        try:
            plaintext = AESGCM(encryption_key).decrypt(
                nonce, ciphertext, key.encode("utf-8")
            )
        except InvalidTag as exc:
            msg = (
                f"Could not decrypt {key!r} from {self._path}. The stored "
                f"value did not authenticate under the key supplied by the "
                f"{self._key_provider_id!r} key provider — most likely the "
                f"vault was written under a different key. Re-run "
                f"`func builtin vault sync` with the correct key."
            )
            raise VaultDecryptionError(msg) from exc
        return (
            plaintext.decode("utf-8"),
            VaultValueVersion(
                origin=origin,
                nonce=nonce,
                ciphertext=ciphertext,
                updated_at=updated_at,
            ),
        )

    def get(self, key: str, *, encryption_key: bytes) -> str | None:
        """Decrypt and return one value, or None when it is not stored.

        A miss is not an error here — the caller decides what to do about it,
        and the configured behaviour is to fall through to the next config
        source with a warning (ADR-016).

        Raises:
            VaultDecryptionError: If the stored value does not authenticate
                under this key.
        """
        _require_key(encryption_key)
        with self._session() as conn:
            row = conn.execute(
                "SELECT nonce, ciphertext FROM secrets WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                self._audit(conn, key, "read", "miss")
                return None
            try:
                plaintext = AESGCM(encryption_key).decrypt(
                    row[0], row[1], key.encode("utf-8")
                )
            except InvalidTag as exc:
                self._audit(conn, key, "read", "error")
                msg = (
                    f"Could not decrypt {key!r} from {self._path}. The stored "
                    f"value did not authenticate under the key supplied by the "
                    f"{self._key_provider_id!r} key provider — most likely the "
                    f"vault was written under a different key. Re-run "
                    f"`func builtin vault sync` with the correct key."
                )
                raise VaultDecryptionError(msg) from exc
            self._audit(conn, key, "read", "ok")
            return plaintext.decode("utf-8")

    def _ensure_check_value(
        self, conn: sqlite3.Connection, encryption_key: bytes
    ) -> None:
        """Write the key check row if this store has none yet.

        Called from the write path rather than from ``init``, so that
        ``vault init --key-source env`` stays genuinely read-only and the vault
        file continues to appear on first *write* rather than before it.

        Never overwrites an existing row. If the store already has one written
        under a different key, replacing it here would erase the only evidence
        that the key changed — which is the thing the row exists to report.
        """
        if conn.execute("SELECT 1 FROM vault_meta WHERE id = 1").fetchone():
            return
        nonce = _random_nonce()
        conn.execute(
            "INSERT INTO vault_meta (id, nonce, ciphertext, created_at)"
            " VALUES (1, ?, ?, ?)",
            (
                nonce,
                AESGCM(encryption_key).encrypt(nonce, _CHECK_PLAINTEXT, _CHECK_AAD),
                _utcnow().isoformat(),
            ),
        )

    def opens_with(self, encryption_key: bytes) -> bool | None:
        """Whether this key is the one this store was written with.

        Returns:
            ``True`` or ``False`` once the store has a check row; ``None`` when
            it has none and the question cannot be answered.

        ``None`` is not a failure and must not be treated as one. A store
        upgraded from before this existed has no check row until its next
        write, and so does one that was created but never written. Callers
        treat unknown as "proceed as before", which is what keeps the upgrade
        from turning a working vault into a refusing one.

        **Decrypts no secret.** The check row is a fixed, non-secret plaintext,
        so this answers the key question without any value passing through the
        process — which is what lets ``inspect`` and ``status`` report
        readability while holding no plaintext at all (ADR-023 §2).
        """
        _require_key(encryption_key)
        with self._read_only_session() as conn:
            if conn is None:
                return None
            row = conn.execute(
                "SELECT nonce, ciphertext FROM vault_meta WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        try:
            AESGCM(encryption_key).decrypt(bytes(row[0]), bytes(row[1]), _CHECK_AAD)
        except InvalidTag:
            return False
        return True

    def delete(self, key: str) -> VaultEntry | None:
        """Remove one entry of either origin, returning what was removed.

        **Takes no encryption key, deliberately.** Metadata is stored in clear
        and a delete decrypts nothing, so this works on a store this machine
        cannot open — which is the whole point: it is the recovery path for a
        rotated or lost key, and requiring the key it is meant to rescue you
        from would make it useless exactly when it is needed (ADR-023 §3).

        Returns:
            The removed entry, or ``None`` if the key held nothing. A miss is
            success, not an error: asking for something to be gone that is
            already gone has been satisfied.
        """
        entries = {entry.key: entry for entry in self.list_entries()}
        removed = entries.get(key)
        if removed is None:
            return None
        with self._session() as conn:
            conn.execute("DELETE FROM secrets WHERE key = ?", (key,))
            self._audit(conn, key, "remove", "ok", removed.provider)
        return removed

    def list_entries(self) -> list[VaultEntry]:
        """Every stored entry's metadata. Requires **no** key.

        Requiring no key is what makes this the basis for both the listing
        surfaces and the recovery ones: ``vault remove`` has to work on a store
        this machine cannot open, and it learns what is there from here.
        """
        with self._read_only_session() as conn:
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT key, origin, annotation, provider, created_at,"
                " updated_at, synced_at, key_provider"
                " FROM secrets ORDER BY key"
            ).fetchall()
        return [
            VaultEntry(
                key=r[0],
                origin=VaultOrigin(r[1]),
                annotation=r[2],
                provider=r[3],
                created_at=_parse_ts(r[4]) if r[4] else None,
                updated_at=_parse_ts(r[5]) if r[5] else None,
                synced_at=_parse_ts(r[6]) if r[6] else None,
                key_provider=r[7],
            )
            for r in rows
        ]

    def oldest_sync(self) -> datetime | None:
        """When the least-recently-synced entry was written, or None if empty.

        Staleness is judged on the oldest entry rather than the newest: a vault
        is only as fresh as the value most likely to have been rotated behind
        it.
        """
        # SQLite's MIN ignores NULLs, which is exactly right now that direct
        # entries carry none: a value typed in by hand has never been synced,
        # so it cannot make the vault look stale (or look fresh).
        with self._session() as conn:
            row = conn.execute("SELECT MIN(synced_at) FROM secrets").fetchone()
        return _parse_ts(row[0]) if row and row[0] else None

    def age(self, *, now: datetime | None = None) -> timedelta | None:
        """How long ago the least-recently-synced entry was written.

        Returns None for an empty vault: nothing stored cannot be out of date,
        and warning about the freshness of no values would be noise on a first
        run, before anyone has had the chance to sync.

        A clock that has moved backwards produces a *negative* age, which is
        deliberately left as-is rather than clamped -- it compares as fresh, so
        skew cannot manufacture a staleness warning.
        """
        oldest = self.oldest_sync()
        if oldest is None:
            return None
        return (now if now is not None else _utcnow()) - oldest

    def audit_records(self) -> Iterator[tuple[str, str, str | None, str, str]]:
        """Every audit row, oldest first. Values never appear here."""
        with self._read_only_session() as conn:
            if conn is None:
                return
            yield from conn.execute(
                "SELECT ts, key, provider, action, outcome FROM audit_log"
                " ORDER BY rowid"
            ).fetchall()

    def clear(self) -> None:
        """Delete the vault file. Values live authoritatively in the remote."""
        self._path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            self._path.with_name(self._path.name + suffix).unlink(missing_ok=True)


_SNAPSHOT_MAX_ATTEMPTS: Final[int] = 5
_SQLITE_HEADER_BYTES: Final[int] = 100
_WAL_HEADER_BYTES: Final[int] = 32
_WAL_MAGICS: Final[frozenset[bytes]] = frozenset(
    {b"\x37\x7f\x06\x82", b"\x37\x7f\x06\x83"}
)


def _stat_key(stat_result: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        stat_result.st_dev,
        stat_result.st_ino,
        stat_result.st_size,
        stat_result.st_mtime_ns,
        stat_result.st_ctime_ns,
    )


def _read_prefix(path: Path, size: int) -> bytes:
    with path.open("rb") as fh:
        return fh.read(size)


def _file_digest(path: Path) -> bytes:
    digest = hashlib.blake2b(digest_size=32)
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.digest()


def _capture_consistent_wal_snapshot(
    db_path: Path, wal_path: Path, tmp_dir: Path
) -> Path | None:
    """Capture a verified coherent ``(db, wal)`` snapshot in ``tmp_dir``.

    Returns the path to ``tmp_db`` when a consistent pair is verified, or
    ``None`` when no non-empty ``-wal`` file remains (caller falls back to
    opening the main file immutably). Raises
    :class:`VaultConcurrentModificationError` if consistency cannot be
    established within :data:`_SNAPSHOT_MAX_ATTEMPTS`.
    """
    tmp_db = tmp_dir / db_path.name
    tmp_wal = tmp_dir / wal_path.name
    for _ in range(_SNAPSHOT_MAX_ATTEMPTS):
        try:
            wal_stat_before = wal_path.stat()
        except FileNotFoundError:
            return None
        if wal_stat_before.st_size == 0:
            return None

        try:
            db_stat_before = db_path.stat()
            db_hdr_before = _read_prefix(db_path, _SQLITE_HEADER_BYTES)
            wal_hdr_before = _read_prefix(wal_path, _WAL_HEADER_BYTES)
            shutil.copyfile(db_path, tmp_db)
            shutil.copyfile(wal_path, tmp_wal)
            db_stat_after = db_path.stat()
            wal_stat_after = wal_path.stat()
            if wal_stat_after.st_size == 0:
                tmp_db.unlink(missing_ok=True)
                tmp_wal.unlink(missing_ok=True)
                continue
            db_hdr_after = _read_prefix(db_path, _SQLITE_HEADER_BYTES)
            wal_hdr_after = _read_prefix(wal_path, _WAL_HEADER_BYTES)
            tmp_db_hdr = _read_prefix(tmp_db, _SQLITE_HEADER_BYTES)
            tmp_wal_hdr = _read_prefix(tmp_wal, _WAL_HEADER_BYTES)
            tmp_db_size = tmp_db.stat().st_size
            tmp_wal_size = tmp_wal.stat().st_size
            coherent = (
                _stat_key(db_stat_before) == _stat_key(db_stat_after)
                and _stat_key(wal_stat_before) == _stat_key(wal_stat_after)
                and db_hdr_before == db_hdr_after == tmp_db_hdr
                and wal_hdr_before == wal_hdr_after == tmp_wal_hdr
                and len(tmp_wal_hdr) == _WAL_HEADER_BYTES
                and tmp_wal_hdr[:4] in _WAL_MAGICS
                and tmp_db_size == db_stat_after.st_size
                and tmp_wal_size == wal_stat_after.st_size
                and _file_digest(db_path) == _file_digest(tmp_db)
                and _file_digest(wal_path) == _file_digest(tmp_wal)
            )
            if coherent:
                return tmp_db
        except FileNotFoundError:
            pass

        tmp_db.unlink(missing_ok=True)
        tmp_wal.unlink(missing_ok=True)

    raise VaultConcurrentModificationError(
        "Vault changed concurrently while reading a live WAL snapshot; "
        "retry when writes settle."
    )


def _validate_read_only_schema(conn: sqlite3.Connection) -> bool:
    """Validate schema presence and version on a read-only connection."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    has_schema = (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
        ).fetchone()
        is not None
    )
    if not has_schema:
        return False
    if version != _SCHEMA_VERSION:
        raise VaultFormatError(
            "This vault uses the old identity format. Run "
            "`func builtin vault clear` before using scoped secrets."
        )
    return True


def _upgrade(conn: sqlite3.Connection) -> None:
    """Stamp a newly created store; existing older stores are refused."""
    current_version = conn.execute("PRAGMA user_version").fetchone()[0]
    if current_version != _SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION:d}")


def _require_key(key: bytes) -> None:
    if len(key) != KEY_BYTES:
        msg = (
            f"Vault key must be exactly {KEY_BYTES} bytes for AES-256, got {len(key)}."
        )
        raise VaultError(msg)


def _random_nonce() -> bytes:
    return os.urandom(_NONCE_BYTES)
