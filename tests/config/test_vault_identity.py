"""Scoped identities and the refusal of the pre-scope vault format."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from functualize._config.vault import SecretsVault, VaultError
from functualize._primitives.vault_identity import VaultIdentity

#: The wrong key a refusal is probed with — 32 valid bytes that open nothing.
_WRONG_KEY = b"\x01" * 32


def test_group_and_job_with_same_target_and_field_have_distinct_keys() -> None:
    group = VaultIdentity("group", "deploy", "token")
    job = VaultIdentity("job", "deploy", "token")

    assert group.encode() == '["group","deploy","token"]'
    assert job.encode() == '["job","deploy","token"]'
    assert group.encode() != job.encode()


def test_dots_belong_to_the_target_and_round_trip() -> None:
    original = VaultIdentity("job", "deploy.service", "iam_key", "base")

    assert VaultIdentity.decode(original.encode()) == original


def test_environment_identity_is_distinct_and_normalized() -> None:
    shared = VaultIdentity("job", "deploy.web", "token")
    active = VaultIdentity("job", "deploy.web", "token", " PrOd ")

    assert shared.encode() == '["job","deploy.web","token"]'
    assert active.encode() == '["job","deploy.web","token","prod"]'
    assert VaultIdentity.decode(active.encode()) == active
    assert active != shared


def test_group_candidates_try_all_active_ancestors_before_shared() -> None:
    candidates = VaultIdentity.lookup_candidates(
        "group", "deploy.web.api", "token", "PROD"
    )

    assert [(item.target, item.environment) for item in candidates] == [
        ("deploy.web.api", "prod"),
        ("deploy.web", "prod"),
        ("deploy", "prod"),
        ("deploy.web.api", "base"),
        ("deploy.web", "base"),
        ("deploy", "base"),
    ]


def test_job_candidates_stay_exact() -> None:
    candidates = VaultIdentity.lookup_candidates("job", "deploy.web", "token", "prod")

    assert [(item.target, item.environment) for item in candidates] == [
        ("deploy.web", "prod"),
        ("deploy.web", "base"),
    ]


@pytest.mark.parametrize(
    "key",
    [
        "deploy.token",
        '["other","deploy","token"]',
        '["group","","token"]',
        '["group","deploy",""]',
        '["group","deploy","token",""]',
        '["group","deploy","token",null]',
        '["group","deploy","token","prod","extra"]',
    ],
)
def test_malformed_or_legacy_keys_are_not_guessed_into_a_scope(key: str) -> None:
    with pytest.raises(ValueError):
        VaultIdentity.decode(key)


def _v1_store(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE secrets (
                key TEXT PRIMARY KEY, origin TEXT NOT NULL, annotation TEXT,
                provider TEXT, nonce BLOB NOT NULL, ciphertext BLOB NOT NULL,
                created_at TEXT, updated_at TEXT, synced_at TEXT,
                key_provider TEXT
            );
            CREATE TABLE vault_meta (
                id INTEGER PRIMARY KEY, nonce BLOB NOT NULL,
                ciphertext BLOB NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE audit_log (
                ts TEXT NOT NULL, key TEXT NOT NULL, provider TEXT,
                action TEXT NOT NULL, outcome TEXT NOT NULL
            );
            PRAGMA user_version = 1;
            """
        )


@pytest.mark.parametrize("operation", ["list", "get", "put", "delete"])
def test_v1_store_refuses_without_changing_bytes(
    tmp_path: Path, operation: str
) -> None:
    path = tmp_path / "vault.db"
    _v1_store(path)
    before = path.read_bytes()
    vault = SecretsVault(path)
    key = '["job","deploy","token"]'

    with pytest.raises(VaultError, match="func builtin vault clear"):
        if operation == "list":
            vault.list_entries()
        elif operation == "get":
            vault.get(key, encryption_key=_WRONG_KEY)
        elif operation == "put":
            vault.put(key, "example", encryption_key=_WRONG_KEY)
        else:
            vault.delete(key)

    assert path.read_bytes() == before
    vault.clear()
    assert not path.exists()


class TestBaseIsTheSharedSlot:
    """Vault identity design: the environment name ``base`` addresses shared entries.

    Measured before the fix: a direct ``put`` under ``FUNCTUALIZE_ENV=base``
    stored ``["group","deploy","token","base"]`` — a fourth environment that a
    ``prod`` run never consulted — while a ``config.base.*`` declaration of the
    same identity was shared. One identity, two spellings.
    """

    @pytest.mark.parametrize("spelling", ["base", "BASE", " Base "])
    def test_base_is_the_shared_identity(self, spelling: str) -> None:
        shared = VaultIdentity("group", "deploy", "token", spelling)

        assert shared.environment == "base"
        assert shared.encode() == '["group","deploy","token"]'
        assert VaultIdentity.decode(shared.encode()) == shared

    def test_naming_no_environment_is_not_naming_the_shared_one(self) -> None:
        """The difference is in the value itself, so no copy can lose it."""
        shared = VaultIdentity.decode('["group","deploy","token"]')
        unnamed = VaultIdentity("group", "deploy", "token")

        assert unnamed != shared
        assert unnamed.encode() == shared.encode()
        for copy in (replace(shared), VaultIdentity(**asdict(shared))):
            assert copy == shared
            assert copy.environment == "base"

    def test_a_base_run_consults_shared_entries_once(self) -> None:
        candidates = VaultIdentity.lookup_candidates(
            "group", "deploy.web", "token", "base"
        )

        assert [(item.target, item.environment) for item in candidates] == [
            ("deploy.web", "base"),
            ("deploy", "base"),
        ]

    def test_the_slot_name_matches_the_config_layers(self) -> None:
        from functualize._config.roles import BASE_SLOT
        from functualize._primitives.vault_identity import SHARED_SLOT

        assert SHARED_SLOT == BASE_SLOT
