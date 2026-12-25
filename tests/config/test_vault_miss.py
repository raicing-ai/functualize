"""An unsynced explicit declaration warns about the lower source that won.

The warning uses the scoped declaration map, including when environment wins
over a config file, and never renders a secret or provider reference.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from functualize._config.chain import ResolutionChain
from functualize._config.vault import (
    KEY_BYTES,
    SecretsVault,
    VaultEntryUnreadableError,
    VaultOrigin,
)
from functualize._config.vault_key_resolver import VaultKeyResolver
from functualize._config.vault_source import VaultSource
from functualize._primitives.vault_identity import VaultIdentity

_KEY = b"\x11" * KEY_BYTES

#: Long and distinctive on purpose. A short value like "s3cret" can pass a leak
#: assertion by coincidence — it is a substring of nothing and a substring of
#: everything is what we need to rule out. If this string appears anywhere in
#: the log record, something rendered a secret.
_CONSPICUOUS = "PLAINTEXT-e7c41d9a-must-never-be-logged"  # gitleaks:allow

_ANNOTATION = "fake-sm://prod/db-password"
_FILE_FALLBACK = "file-fallback"


class _StaticSource:
    """A minimal lower-priority source, standing in for env or file."""

    def __init__(self, source_type: str, source_id: str, values: dict[str, Any]):
        self.source_type = source_type
        self.source_id = source_id
        self._values = values

    def _qualified(self, key: str, section: str | None) -> str:
        return f"{section}.{key}" if section else key

    def get(
        self, key: str, section: str | None = None, *, scope: str = "job"
    ) -> Any | None:
        return self._values.get(self._qualified(key, section))

    def has(self, key: str, section: str | None = None, *, scope: str = "job") -> bool:
        return self._qualified(key, section) in self._values

    def keys(self, section: str, *, scope: str = "job") -> set[str]:
        prefix = f"{section}."
        return {k[len(prefix) :] for k in self._values if k.startswith(prefix)}


@pytest.fixture
def synced_vault(tmp_path: Path) -> Path:
    """A vault that opens and holds one unrelated key, so it is `usable`."""
    path = tmp_path / "vault.db"
    SecretsVault(path).put(
        VaultIdentity("job", "database", "username").encode(),
        "app",
        annotation="fake-sm://prod/db-username",
        provider="fake-sm",
        encryption_key=_KEY,
    )
    return path


class _NothingStored:
    """A live keyring holding no vault key: a lookup ends NOT_STORED."""

    def identifier(self) -> str:
        return "keychain"

    def interactive(self) -> bool:
        return False

    def is_available(self) -> bool:
        return True

    def get_key(self, project_id: str) -> bytes | None:
        return None


def _resolver(key: bytes | None) -> VaultKeyResolver:
    """A fixed key, or — for `None` — a keyring that answers "nothing stored"."""
    if key is None:
        return VaultKeyResolver("proj", providers=[_NothingStored()], timeout=5.0)
    return VaultKeyResolver.fixed(key, "test")


def _source(vault_path: Path, *, key: bytes | None = _KEY) -> VaultSource:
    source = VaultSource(vault_path, key=_resolver(key))
    source.set_declaration_files(
        [
            (
                "config.dev.toml",
                {
                    "vault_secret": [
                        {"job": "database", "field": "password", "source": _ANNOTATION},
                        {
                            "job": "api",
                            "field": "token",
                            "source": "fake-ssm://prod/api-token",
                        },
                    ]
                },
            )
        ]
    )
    return source


def _chain(vault: VaultSource, below: _StaticSource) -> ResolutionChain:
    return ResolutionChain([vault, below])  # type: ignore[list-item]


class TestTheFallThroughStillHappens:
    """Warning is the point; blocking is not. Offline work must keep working."""

    def test_the_next_sources_value_is_returned(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(synced_vault), below)
        with caplog.at_level(logging.WARNING):
            resolved = chain.resolve("password", "database", secret=True)
        assert resolved.value == _FILE_FALLBACK
        assert resolved.source_type == "file"

    def test_a_warning_is_emitted_naming_the_declaration(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve(
                "password", "database", secret=True
            )
        assert len(caplog.records) == 1
        message = caplog.records[0].getMessage()
        assert "[[vault_secret]]" in message
        assert "database.password" in message

    def test_the_warning_names_the_source_that_answered_instead(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """'It fell through' is not actionable; 'it fell through to X' is."""
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve(
                "password", "database", secret=True
            )
        assert "config.dev.toml" in caplog.records[0].getMessage()

    def test_the_warning_names_the_fix(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve(
                "password", "database", secret=True
            )
        assert "vault sync" in caplog.records[0].getMessage()

    def test_it_says_the_job_gets_the_file_value_not_the_secret(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The consequence is the part an operator acts on."""
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve(
                "password", "database", secret=True
            )
        assert "resolved from file" in caplog.records[0].getMessage()


class TestOncePerKeyPerRun:
    def test_ten_reads_warn_once(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(synced_vault), below)
        with caplog.at_level(logging.WARNING):
            for _ in range(10):
                chain.resolve("password", "database", secret=True)
        assert len(caplog.records) == 1

    def test_two_different_keys_warn_twice(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Deduplication is per key, not a one-shot latch for the whole run."""
        below = _StaticSource(
            "file",
            "config.dev.toml",
            {
                "database.password": _FILE_FALLBACK,
                "api.token": "api-fallback",
            },
        )
        chain = _chain(_source(synced_vault), below)
        with caplog.at_level(logging.WARNING):
            chain.resolve("password", "database", secret=True)
            chain.resolve("token", "api", secret=True)
        assert len(caplog.records) == 2

    def test_introspect_shares_the_same_ledger(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """`resolve` and `introspect` walk one body, so they cannot diverge."""
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(synced_vault), below)
        with caplog.at_level(logging.WARNING):
            chain.resolve("password", "database", secret=True)
            chain.introspect("password", "database", secret=True)
        assert len(caplog.records) == 1

    def test_introspect_alone_warns(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Asserting only that the pair together warn *once* is vacuous — it
        passes just as well when `introspect` never warns at all. Caught by
        sabotage: giving `introspect` its own notification-free body left the
        shared-ledger test green.
        """
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(synced_vault), below)
        with caplog.at_level(logging.WARNING):
            chain.introspect("password", "database", secret=True)
        assert len(caplog.records) == 1
        assert "[[vault_secret]]" in caplog.records[0].getMessage()


class TestNothingSecretIsRendered:
    """The warning renders identity and provenance, never a resolved value."""

    def test_a_secret_from_a_lower_source_never_reaches_the_log(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An env var wins below an unsynced vault declaration.

        The warning names the winning source without exposing its value.
        """
        env = _StaticSource("env", "environ", {"database.password": _CONSPICUOUS})
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = ResolutionChain([_source(synced_vault), env, below])  # type: ignore[list-item]
        with caplog.at_level(logging.WARNING):
            resolved = chain.resolve("password", "database", secret=True)
        assert resolved.value == _CONSPICUOUS
        assert len(caplog.records) == 1
        message = caplog.records[0].getMessage()
        assert _CONSPICUOUS not in message
        assert "[[vault_secret]]" in message
        assert "env (environ)" in message

    def test_the_whole_log_record_is_clean_not_just_the_message(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A %s-style record carries its args separately from the message.

        Asserting only on `getMessage()` would miss a value smuggled in as an
        unused argument, which a formatter or a structured handler would then
        happily render.
        """
        env = _StaticSource("env", "environ", {"database.password": _CONSPICUOUS})
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = ResolutionChain([_source(synced_vault), env, below])  # type: ignore[list-item]
        with caplog.at_level(logging.WARNING):
            chain.resolve("password", "database", secret=True)
        record = caplog.records[0]
        assert _CONSPICUOUS not in repr(record.args)
        assert _CONSPICUOUS not in record.msg


class TestOnlyDeclaredKeysWarn:
    """Precision is what keeps the warning readable. A vault misses on almost
    every key it is ever asked about."""

    def test_an_ordinary_key_is_silent(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource("file", "config.dev.toml", {"database.port": 5432})
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve("port", "database")
        assert caplog.records == []

    def test_an_ordinary_url_is_silent(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """`https://…` parses as provider 'https' on shape alone. It is not
        an annotation, because `https` is not a registered provider."""
        below = _StaticSource(
            "file", "config.dev.toml", {"api.url": "https://api.example.com"}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(synced_vault), below).resolve("url", "api")
        assert caplog.records == []

    def test_a_key_the_vault_holds_is_silent(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource("file", "config.dev.toml", {"database.username": "wrong"})
        with caplog.at_level(logging.WARNING):
            resolved = _chain(_source(synced_vault), below).resolve(
                "username", "database", secret=True
            )
        assert resolved.value == "app"
        assert resolved.source_type == "remote"
        assert caplog.records == []

    def test_an_unusable_vault_warns_per_run_not_per_key(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """With no key every declared lookup falls through. It is said once,
        at the first declared value that needed the key — boot resolves
        nothing, so it can no longer say it — and never repeated per key,
        which would drown the message rather than sharpen it."""
        below = _StaticSource(
            "file",
            "config.dev.toml",
            {"database.password": _FILE_FALLBACK, "api.token": "api-value"},
        )
        chain = _chain(_source(synced_vault, key=None), below)
        with caplog.at_level(logging.WARNING):
            resolved = chain.resolve("password", "database", secret=True)
            second = chain.resolve("token", "api", secret=True)
        assert resolved.value == _FILE_FALLBACK
        assert second.value == "api-value"
        assert len(caplog.records) == 1
        message = caplog.records[0].getMessage()
        assert "vault key is not available" in message
        assert "func builtin vault init" in message

    def test_a_missing_key_everywhere_raises_rather_than_warning(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """MissingKeyError is louder than any warning this could emit."""
        from functualize._config.errors import MissingKeyError

        below = _StaticSource("file", "config.dev.toml", {})
        with caplog.at_level(logging.WARNING), pytest.raises(MissingKeyError):
            _chain(_source(synced_vault), below).resolve(
                "password", "database", secret=True
            )
        assert caplog.records == []


class TestTheFirstRunIsTheLoudestCase:
    """A key exported, `vault sync` never run — and nothing warned.

    Found by executing this feature's own documentation, not by a test. Every
    test in this file used the `synced_vault` fixture, whose docstring says
    outright that it exists "so it is `usable`" — so the one situation every
    new user meets first was the one situation no test covered.

    The cause was a single gate: `note_fallthrough` returned early on
    `usable`, which is `a key is available AND the file exists`. Its comment
    reasoned only about the missing-key half. The missing-*file* half is the
    opposite case: the key is there, nothing has been synced, and
    "run `vault sync`" is precisely the advice the warning gives.
    """

    def test_a_vault_that_was_never_synced_still_warns(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(tmp_path / "never-synced.db"), below)
        with caplog.at_level(logging.WARNING):
            resolved = chain.resolve("password", "database", secret=True)

        assert resolved.value == _FILE_FALLBACK
        assert len(caplog.records) == 1
        assert "[[vault_secret]]" in caplog.records[0].getMessage()

    def test_the_warning_names_the_command_that_would_fix_it(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The whole reason this case must not be silent: unlike a missing
        key, it has a one-command fix that the message can name."""
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            _chain(_source(tmp_path / "never-synced.db"), below).resolve(
                "password", "database", secret=True
            )
        assert "vault sync" in caplog.records[0].getMessage()

    def test_no_file_and_no_key_warns_once_about_the_key(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """No key outranks no file: `vault sync` could not help without one.
        Said once — the warning boot used to print, moved to the first
        declared value that needed the key — and not per key."""
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        chain = _chain(_source(tmp_path / "never-synced.db", key=None), below)
        with caplog.at_level(logging.WARNING):
            chain.resolve("password", "database", secret=True)
            chain.resolve("password", "database", secret=True)
        assert len(caplog.records) == 1
        assert "vault key is not available" in caplog.records[0].getMessage()

    def test_an_unsynced_vault_is_still_silent_about_ordinary_keys(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Opening the gate must not open it for everything: without the
        annotation test, a project that never synced would warn about every
        key it resolves."""
        below = _StaticSource("file", "config.dev.toml", {"database.port": "5432"})
        chain = _chain(_source(tmp_path / "never-synced.db"), below)
        with caplog.at_level(logging.WARNING):
            chain.resolve("port", "database")
        assert caplog.records == []

    def test_it_still_answers_nothing_and_creates_no_file(self, tmp_path: Path) -> None:
        """`usable` keeps both halves: opening a non-existent SQLite path
        would create one, and a source that reports `has()` and then yields
        None breaks the chain's contract."""
        path = tmp_path / "never-synced.db"
        source = _source(path)
        assert source.get("password", "database") is None
        assert source.has("password", "database") is False
        assert not path.exists()


class TestTheChainStaysGeneric:
    def test_a_source_without_the_hook_is_not_called(self, tmp_path: Path) -> None:
        """The hook is opt-in and duck-typed; `_StaticSource` lacks it."""
        a = _StaticSource("file", "a", {})
        b = _StaticSource("file", "b", {"x": 1})
        assert ResolutionChain([a, b]).resolve("x").value == 1  # type: ignore[list-item]

    def test_resolve_and_introspect_agree(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Including the alternatives, which is the whole point of the pair.

        Two sources below the vault both answer, so a body that stops at the
        winner returns an empty `alternatives` and fails here.
        """
        env = _StaticSource("env", "environ", {"database.password": _CONSPICUOUS})
        below = _StaticSource(
            "file", "config.dev.toml", {"database.password": _FILE_FALLBACK}
        )
        with caplog.at_level(logging.WARNING):
            one = ResolutionChain([_source(synced_vault), env, below]).resolve(  # type: ignore[list-item]
                "password", "database"
            )
            two = ResolutionChain([_source(synced_vault), env, below]).introspect(  # type: ignore[list-item]
                "password", "database"
            )
        assert one == two
        assert one.alternatives == [("file", "config.dev.toml", _FILE_FALLBACK)]


class TestFallthroughRecordsStillFeedDiagnostics:
    def test_misses_records_every_unanswered_key_not_just_warned_ones(
        self, synced_vault: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """`misses` and the warning answer different questions; 4.1 renders
        the former, an operator reads the latter. A plain field is neither:
        the vault is not asked for it."""
        source = _source(synced_vault)
        below = _StaticSource(
            "file",
            "config.dev.toml",
            {
                "database.port": 5432,
                "database.user": "app",
                "database.password": _FILE_FALLBACK,
            },
        )
        chain = _chain(source, below)
        with caplog.at_level(logging.WARNING):
            chain.resolve("port", "database")
            chain.resolve("user", "database", secret=True)
            chain.resolve("password", "database", secret=True)
        assert source.misses == ["database.user", "database.password"]
        assert len(caplog.records) == 1


class TestPresenceDecides:
    """ADR-023 §1. The rule is about what is *stored*, not about what wrote it.

    The pair of tests that matter are the first two: an absent entry must still
    fall through (ADR-016 §7, untouched), and a stored one must refuse. Getting
    only the second right would make a first run impossible; getting only the
    first right is the substitution this feature exists to close.
    """

    def test_an_absent_entry_still_falls_through(self, synced_vault: Path) -> None:
        """Unchanged, and the half that keeps offline work possible."""
        below = _StaticSource("env", "env", {"database.password": "from-env"})
        chain = _chain(_source(synced_vault, key=None), below)

        assert chain.resolve("password", "database", secret=True).value == "from-env"

    def test_a_stored_entry_with_no_key_refuses(self, synced_vault: Path) -> None:
        """The substitution being closed.

        `database.username` *is* stored. Returning the lower-priority value
        would hand the job a different credential than the one provisioned,
        and the run would report success.
        """
        below = _StaticSource("env", "env", {"database.username": "wrong-user"})
        chain = _chain(_source(synced_vault, key=None), below)

        with pytest.raises(VaultEntryUnreadableError):
            chain.resolve("username", "database", secret=True)

    def test_a_stored_entry_with_the_wrong_key_refuses(
        self, synced_vault: Path
    ) -> None:
        other = b"\x09" * len(_KEY)
        below = _StaticSource("env", "env", {"database.username": "wrong-user"})
        chain = _chain(_source(synced_vault, key=other), below)

        with pytest.raises(VaultEntryUnreadableError):
            chain.resolve("username", "database", secret=True)

    def test_it_refuses_for_a_provider_entry_too(self, synced_vault: Path) -> None:
        """Origin does not enter into it.

        `database.username` is provider-written. ADR-023 chose presence over
        origin precisely so there is one rule to explain rather than two that
        differ for a reason the user cannot see.
        """
        entry = SecretsVault(synced_vault).list_entries()[0]
        assert entry.origin is VaultOrigin.PROVIDER

        with pytest.raises(VaultEntryUnreadableError):
            _source(synced_vault, key=None).get("username", "database")

    def test_a_missing_vault_file_is_silent(self, tmp_path: Path) -> None:
        """Nothing stored anywhere, so nothing to refuse and nothing to say."""
        below = _StaticSource("env", "env", {"database.username": "from-env"})
        chain = _chain(_source(tmp_path / "absent.db", key=None), below)

        assert chain.resolve("username", "database", secret=True).value == "from-env"

    def test_the_refusal_names_the_keyless_recoveries(self, synced_vault: Path) -> None:
        """A refusal that does not say how to proceed is a dead end.

        `remove` and `clear` need no key, which is what makes them usable in
        exactly the situation that produced this error.
        """
        with pytest.raises(VaultEntryUnreadableError) as exc:
            _source(synced_vault, key=None).get("username", "database")

        message = str(exc.value)
        assert "vault remove --job database --field username" in message
        assert "vault clear" in message
        assert "need no key" in message

    def test_the_refusal_carries_no_value(self, synced_vault: Path) -> None:
        with pytest.raises(VaultEntryUnreadableError) as exc:
            _source(synced_vault, key=None).get("username", "database")

        assert "app" not in str(exc.value).split()

    def test_a_store_without_a_check_row_behaves_as_before(
        self, tmp_path: Path
    ) -> None:
        """Upgrade safety, at the resolution layer.

        A vault written before the check row existed answers `None` to "does
        this key open you?". Treating unknown as "wrong key" would make every
        pre-existing vault refuse on the first run after upgrading.
        """
        path = tmp_path / "vault.db"
        SecretsVault(path).put(
            VaultIdentity("job", "database", "username").encode(),
            "app",
            annotation="fake-sm://prod/db-username",
            provider="fake-sm",
            encryption_key=_KEY,
        )
        with sqlite3.connect(path) as conn:
            conn.execute("DELETE FROM vault_meta")

        assert _source(path).get("username", "database") == "app"


class TestScopedIdentity:
    """A vault entry is addressed by ``(scope, target, field)`` — Task 3.

    The storage key is the encoded :class:`VaultIdentity`, so the same target
    and field text under two scopes are two entries, and a flat
    ``section.field`` key is not any scoped entry at all.
    """

    def test_a_job_scoped_entry_answers_a_job_scoped_lookup(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "vault.db"
        SecretsVault(path).put(
            VaultIdentity("job", "deploy", "api_token").encode(),
            "job-value",
            encryption_key=_KEY,
        )

        assert _source(path).get("api_token", "deploy", scope="job") == "job-value"

    def test_group_read_prefers_active_ancestor_over_shared_exact(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        vault.put(
            VaultIdentity("group", "deploy.web", "token").encode(),
            "shared-exact",
            encryption_key=_KEY,
        )
        vault.put(
            VaultIdentity("group", "deploy", "token", "prod").encode(),
            "active-ancestor",
            encryption_key=_KEY,
        )
        source = VaultSource(path, key=_resolver(_KEY), environment="PROD")

        chain = _chain(source, _StaticSource("file", "config.toml", {}))
        assert chain.resolve(
            "token", "deploy.web", scope="group", secret=True
        ).value == ("active-ancestor")
        assert source.has("token", "deploy.web", scope="group")
        assert source.keys("deploy.web", scope="group") == {"token"}

    def test_job_read_is_exact_and_falls_back_to_shared(self, tmp_path: Path) -> None:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        vault.put(
            VaultIdentity("job", "deploy", "token", "prod").encode(),
            "parent-job",
            encryption_key=_KEY,
        )
        vault.put(
            VaultIdentity("job", "deploy.web", "token").encode(),
            "shared-exact",
            encryption_key=_KEY,
        )
        source = VaultSource(path, key=_resolver(_KEY), environment="prod")

        assert source.get("token", "deploy.web", scope="job") == "shared-exact"
        assert source.keys("deploy.web", scope="job") == {"token"}

    def test_present_active_candidate_refuses_before_shared_fallback(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        for identity in (
            VaultIdentity("group", "deploy", "token", "prod"),
            VaultIdentity("group", "deploy.web", "token"),
        ):
            vault.put(identity.encode(), "stored", encryption_key=_KEY)
        source = VaultSource(path, key=_resolver(None), environment="prod")

        with pytest.raises(VaultEntryUnreadableError):
            source.get("token", "deploy.web", scope="group")

    def test_the_same_text_under_two_scopes_is_two_entries(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        vault.put(
            VaultIdentity("job", "deploy", "token").encode(),
            "the-job-one",
            encryption_key=_KEY,
        )
        vault.put(
            VaultIdentity("group", "deploy", "token").encode(),
            "the-group-one",
            encryption_key=_KEY,
        )
        source = _source(path)

        assert source.get("token", "deploy", scope="job") == "the-job-one"
        assert source.get("token", "deploy", scope="group") == "the-group-one"

    def test_a_flat_key_is_no_scoped_entry(self, tmp_path: Path) -> None:
        """A pre-scope key never satisfies a scoped lookup, by either scope."""
        path = tmp_path / "vault.db"
        SecretsVault(path).put("deploy.token", "flat", encryption_key=_KEY)
        source = _source(path)

        assert source.get("token", "deploy", scope="job") is None
        assert source.get("token", "deploy", scope="group") is None

    def test_keys_decode_per_scope(self, tmp_path: Path) -> None:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        vault.put(
            VaultIdentity("group", "deploy", "token").encode(),
            "g",
            encryption_key=_KEY,
        )
        vault.put(
            VaultIdentity("job", "deploy", "token").encode(),
            "j",
            encryption_key=_KEY,
        )
        vault.put(
            VaultIdentity("group", "deploy.web", "other").encode(),
            "n",
            encryption_key=_KEY,
        )
        source = _source(path)

        assert source.keys("deploy", scope="group") == {"token"}
        assert source.keys("deploy", scope="job") == {"token"}
        assert source.keys("deploy.web", scope="group") == {"other", "token"}

    def test_has_is_scope_aware(self, tmp_path: Path) -> None:
        path = tmp_path / "vault.db"
        SecretsVault(path).put(
            VaultIdentity("group", "deploy", "token").encode(),
            "g",
            encryption_key=_KEY,
        )
        source = _source(path)

        assert source.has("token", "deploy", scope="group") is True
        assert source.has("token", "deploy", scope="job") is False

    def test_the_refusal_names_the_scoped_remove_command(self, tmp_path: Path) -> None:
        path = tmp_path / "vault.db"
        SecretsVault(path).put(
            VaultIdentity("group", "deploy.web", "iam_key").encode(),
            "g",
            encryption_key=_KEY,
        )

        with pytest.raises(VaultEntryUnreadableError) as exc:
            _source(path, key=None).get("iam_key", "deploy.web", scope="group")

        message = str(exc.value)
        assert "vault remove --group deploy.web --field iam_key" in message
        assert "vault clear" in message
        assert "need no key" in message

    def test_a_sectionless_lookup_is_never_a_vault_hit(self, tmp_path: Path) -> None:
        """No target means no identity, so the vault answers nothing rather
        than guessing a scope for a key it cannot name."""
        path = tmp_path / "vault.db"
        SecretsVault(path).put(
            VaultIdentity("job", "general", "debug").encode(),
            "g",
            encryption_key=_KEY,
        )
        source = _source(path)

        assert source.get("debug") is None
