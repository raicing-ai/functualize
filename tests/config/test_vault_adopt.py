"""Tests for SecretsVault.adopt_provider and SecretsVault.record_push (ADR-052)."""

from __future__ import annotations

import inspect
import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING

import pytest

from functualize._config.vault import (
    KEY_BYTES,
    SecretsVault,
    VaultError,
    VaultOrigin,
    VaultOriginConflictError,
)

if TYPE_CHECKING:
    from pathlib import Path

_KEY = b"\x21" * KEY_BYTES
_SECRET = "adopt-secret-marker-4411"  # gitleaks:allow
_SYNCED_AT = "2026-12-30T17:00:00+00:00"
_UPDATED_SYNCED_AT = "2026-12-30T18:00:00+00:00"


@pytest.fixture
def vault(tmp_path: Path) -> SecretsVault:
    return SecretsVault(tmp_path / "vault.db", key_provider_id="test")


def _raw_row(vault: SecretsVault, key: str) -> tuple[bytes, bytes, str, str]:
    with sqlite3.connect(vault.path) as conn:
        row = conn.execute(
            "SELECT nonce, ciphertext, created_at, origin FROM secrets WHERE key = ?",
            (key,),
        ).fetchone()
    assert row is not None
    return row


class TestAdoptProvider:
    def test_transitions_direct_to_provider_preserving_ciphertext_and_created_at(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        nonce_before, ciphertext_before, created_before, origin_before = _raw_row(
            vault, "a.b"
        )
        assert origin_before == "direct"

        vault.adopt_provider(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token",
            synced_at=_SYNCED_AT,
        )

        nonce_after, ciphertext_after, created_after, origin_after = _raw_row(
            vault, "a.b"
        )
        assert origin_after == "provider"
        assert nonce_after == nonce_before
        assert ciphertext_after == ciphertext_before
        assert created_after == created_before
        assert vault.get("a.b", encryption_key=_KEY) == _SECRET

        entry = vault.list_entries()[0]
        assert entry.origin is VaultOrigin.PROVIDER
        assert entry.provider == "fake-w"
        assert entry.annotation == "fake-w://team/token"
        assert entry.synced_at == datetime.fromisoformat(_SYNCED_AT)

    def test_writes_push_audit_row_without_plaintext_secret(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        vault.adopt_provider(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token",
            synced_at=_SYNCED_AT,
        )

        records = vault.audit_records()
        push_rows = [r for r in records if r[3] == "push"]
        assert len(push_rows) == 1
        assert push_rows[0][1] == "a.b"
        assert push_rows[0][2] == "fake-w"
        assert push_rows[0][4] == "ok"
        assert all(_SECRET not in str(field) for row in records for field in row)

    def test_requires_no_encryption_key(self) -> None:
        params = set(inspect.signature(SecretsVault.adopt_provider).parameters)
        assert params == {"self", "key", "provider", "source", "synced_at"}

    def test_subsequent_sync_put_succeeds_after_adoption(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        vault.adopt_provider(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token",
            synced_at=_SYNCED_AT,
        )

        vault.put(
            "a.b",
            "rotated-from-remote",
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://team/token",
            replace=True,
        )
        assert vault.get("a.b", encryption_key=_KEY) == "rotated-from-remote"

    def test_put_still_refuses_origin_changes_in_both_directions(
        self, vault: SecretsVault
    ) -> None:
        vault.put("direct.k", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        with pytest.raises(VaultOriginConflictError):
            vault.put(
                "direct.k",
                "from-remote",
                encryption_key=_KEY,
                origin=VaultOrigin.PROVIDER,
                provider="fake-w",
                annotation="fake-w://direct",
                replace=True,
            )

        vault.adopt_provider(
            "direct.k",
            provider="fake-w",
            source="fake-w://direct",
            synced_at=_SYNCED_AT,
        )
        with pytest.raises(VaultOriginConflictError):
            vault.put(
                "direct.k",
                "typed-again",
                encryption_key=_KEY,
                origin=VaultOrigin.DIRECT,
                replace=True,
            )

    def test_missing_entry_is_refused_without_audit_row(
        self, vault: SecretsVault
    ) -> None:
        with pytest.raises(VaultError, match="no direct entry"):
            vault.adopt_provider(
                "missing.k",
                provider="fake-w",
                source="fake-w://missing",
                synced_at=_SYNCED_AT,
            )
        assert vault.list_entries() == []
        assert list(vault.audit_records()) == []

    def test_already_provider_entry_is_refused_without_mutating_row_or_audit(
        self, vault: SecretsVault
    ) -> None:
        vault.put(
            "prov.k",
            _SECRET,
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
        )
        entry_before = vault.list_entries()[0]
        audit_before = list(vault.audit_records())

        with pytest.raises(VaultError, match="no direct entry"):
            vault.adopt_provider(
                "prov.k",
                provider="other",
                source="other://new",
                synced_at=_SYNCED_AT,
            )

        assert vault.list_entries()[0] == entry_before
        assert list(vault.audit_records()) == audit_before


class TestRecordPush:
    def test_updates_metadata_and_logs_push_without_touching_ciphertext(
        self, vault: SecretsVault
    ) -> None:
        vault.put(
            "prov.k",
            _SECRET,
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
        )
        nonce_before, ciphertext_before, created_before, origin_before = _raw_row(
            vault, "prov.k"
        )

        vault.record_push(
            "prov.k",
            provider="fake-w",
            source="fake-w://new",
            synced_at=_UPDATED_SYNCED_AT,
        )

        nonce_after, ciphertext_after, created_after, origin_after = _raw_row(
            vault, "prov.k"
        )
        assert (nonce_after, ciphertext_after, created_after, origin_after) == (
            nonce_before,
            ciphertext_before,
            created_before,
            origin_before,
        )
        entry = vault.list_entries()[0]
        assert entry.provider == "fake-w"
        assert entry.annotation == "fake-w://new"
        assert entry.synced_at == datetime.fromisoformat(_UPDATED_SYNCED_AT)
        assert vault.get("prov.k", encryption_key=_KEY) == _SECRET

        push_rows = [r for r in vault.audit_records() if r[3] == "push"]
        assert len(push_rows) == 1
        assert push_rows[0][2] == "fake-w"
        assert push_rows[0][4] == "ok"

    def test_refuses_direct_and_missing_entries(self, vault: SecretsVault) -> None:
        vault.put("direct.k", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        audit_before = list(vault.audit_records())

        with pytest.raises(VaultError, match="no provider entry"):
            vault.record_push(
                "direct.k",
                provider="fake-w",
                source="fake-w://direct",
                synced_at=_SYNCED_AT,
            )
        with pytest.raises(VaultError, match="no provider entry"):
            vault.record_push(
                "missing.k",
                provider="fake-w",
                source="fake-w://missing",
                synced_at=_SYNCED_AT,
            )

        assert list(vault.audit_records()) == audit_before
