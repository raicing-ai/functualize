"""Tests for SecretsVault.adopt_provider and SecretsVault.record_push (ADR-052)."""

from __future__ import annotations

import inspect
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from functualize._config.vault import (
    KEY_BYTES,
    SecretsVault,
    VaultConcurrentModificationError,
    VaultError,
    VaultFormatError,
    VaultOrigin,
    VaultOriginConflictError,
    VaultValueVersion,
)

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
        assert "encryption_key" not in params
        assert params == {
            "self",
            "key",
            "provider",
            "source",
            "synced_at",
            "expected_version",
        }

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


class TestPeekForPush:
    def test_returns_value_and_version_without_writing_audit_row(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        audit_before = list(vault.audit_records())

        snapshot = vault.peek_for_push("a.b", encryption_key=_KEY)

        assert snapshot is not None
        value, version = snapshot
        assert value == _SECRET
        assert isinstance(version, VaultValueVersion)
        assert version.origin is VaultOrigin.DIRECT
        assert list(vault.audit_records()) == audit_before

        # Ordinary reads remain audited.
        assert vault.get("a.b", encryption_key=_KEY) == _SECRET
        audit_after = list(vault.audit_records())
        assert len(audit_after) == len(audit_before) + 1
        assert audit_after[-1][3] == "read"

    def test_missing_vault_file_returns_none_without_creating_db(
        self, tmp_path: Path
    ) -> None:
        missing_path = tmp_path / "does-not-exist.db"
        store = SecretsVault(missing_path, key_provider_id="test")

        assert store.peek_for_push("a.b", encryption_key=_KEY) is None
        assert not missing_path.exists()

    def test_readonly_methods_preserve_existing_sqlite_bytes(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        before_bytes = vault.path.read_bytes()

        entries = vault.list_entries()
        snapshot = vault.peek_for_push("a.b", encryption_key=_KEY)
        records = list(vault.audit_records())

        assert len(entries) == 1
        assert snapshot is not None
        assert snapshot[0] == _SECRET
        assert len(records) == 1
        assert vault.path.read_bytes() == before_bytes

    def test_readonly_methods_leave_checkpointed_dir_and_bytes_unchanged_including_0555(
        self, tmp_path: Path
    ) -> None:
        vault_dir = tmp_path / "vault_dir"
        vault_dir.mkdir()
        store = SecretsVault(vault_dir / "vault.db", key_provider_id="test")
        store.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        with closing(sqlite3.connect(store.path)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        # Baseline before any vault read: no -shm or -wal sidecars exist.
        assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
        before_bytes = store.path.read_bytes()

        # Writable directory check.
        assert len(store.list_entries()) == 1
        snapshot = store.peek_for_push("a.b", encryption_key=_KEY)
        assert snapshot is not None
        assert snapshot[0] == _SECRET
        assert len(list(store.audit_records())) == 1
        assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
        assert store.path.read_bytes() == before_bytes

        # Read-only 0555 directory check.
        vault_dir.chmod(0o555)
        try:
            assert len(store.list_entries()) == 1
            snapshot_ro = store.peek_for_push("a.b", encryption_key=_KEY)
            assert snapshot_ro is not None
            assert snapshot_ro[0] == _SECRET
            assert len(list(store.audit_records())) == 1
            assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
            assert store.path.read_bytes() == before_bytes
        finally:
            vault_dir.chmod(0o755)

    def test_readonly_methods_read_committed_uncheckpointed_wal_frames(
        self, tmp_path: Path
    ) -> None:
        vault_dir = tmp_path / "wal_vault"
        vault_dir.mkdir()
        store = SecretsVault(vault_dir / "vault.db", key_provider_id="test")
        store.put("a.b", "initial", encryption_key=_KEY, origin=VaultOrigin.DIRECT)

        # Hold a reader snapshot open so the writer's update stays in -wal.
        reader = sqlite3.connect(store.path)
        try:
            reader.execute("BEGIN DEFERRED")
            reader.execute("SELECT count(*) FROM secrets").fetchone()

            store.put(
                "a.b",
                "wal-committed",
                encryption_key=_KEY,
                origin=VaultOrigin.DIRECT,
                replace=True,
            )
            wal_path = store.path.with_name(store.path.name + "-wal")
            assert wal_path.exists()
            assert wal_path.stat().st_size > 0

            entries = store.list_entries()
            snapshot = store.peek_for_push("a.b", encryption_key=_KEY)
            records = list(store.audit_records())

            assert len(entries) == 1
            assert snapshot is not None
            assert snapshot[0] == "wal-committed"
            assert [row[3] for row in records] == ["put", "put"]
        finally:
            reader.close()

    def test_readonly_methods_raise_vault_format_error_on_legacy_schema(
        self, tmp_path: Path
    ) -> None:
        vault_dir = tmp_path / "legacy_vault"
        vault_dir.mkdir()
        db_path = vault_dir / "vault.db"
        with closing(sqlite3.connect(db_path)) as conn:
            conn.execute("CREATE TABLE secrets (key TEXT PRIMARY KEY)")
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        before_bytes = db_path.read_bytes()
        store = SecretsVault(db_path, key_provider_id="test")

        with pytest.raises(VaultFormatError):
            store.peek_for_push("a.b", encryption_key=_KEY)
        with pytest.raises(VaultFormatError):
            store.list_entries()
        with pytest.raises(VaultFormatError):
            list(store.audit_records())

        assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
        assert db_path.read_bytes() == before_bytes

    def test_live_wal_snapshot_retries_and_reads_fresh_state_after_interleaved_checkpoint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        vault_dir = tmp_path / "wal_retry_vault"
        vault_dir.mkdir()
        store = SecretsVault(vault_dir / "vault.db", key_provider_id="test")
        store.put("a.b", "stale", encryption_key=_KEY, origin=VaultOrigin.DIRECT)

        reader = sqlite3.connect(store.path)
        wal_path = store.path.with_name(store.path.name + "-wal")
        real_copyfile = shutil.copyfile
        injected = 0
        captured_tmp_dirs: list[Path] = []
        try:
            reader.execute("BEGIN DEFERRED")
            reader.execute("SELECT count(*) FROM secrets").fetchone()
            store.put(
                "a.b",
                "fresh",
                encryption_key=_KEY,
                origin=VaultOrigin.DIRECT,
                replace=True,
            )
            assert wal_path.exists()
            assert wal_path.stat().st_size > 0

            def _copy_with_checkpoint(
                src: Any, dst: Any, *args: Any, **kwargs: Any
            ) -> Any:
                nonlocal injected
                if Path(src) == store.path:
                    captured_tmp_dirs.append(Path(dst).parent)
                result = real_copyfile(src, dst, *args, **kwargs)
                if Path(src) == store.path and injected == 0:
                    injected += 1
                    reader.close()
                    with closing(sqlite3.connect(store.path)) as conn:
                        cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    assert cp[0] == 0
                    assert store.get("a.b", encryption_key=_KEY) == "fresh"
                return result

            monkeypatch.setattr(shutil, "copyfile", _copy_with_checkpoint)
            snapshot = store.peek_for_push("a.b", encryption_key=_KEY)
        finally:
            reader.close()

        assert injected == 1
        assert len(captured_tmp_dirs) == 1
        assert snapshot is not None
        assert snapshot[0] == "fresh"
        assert all(not d.exists() for d in captured_tmp_dirs)

    def test_live_wal_snapshot_raises_concurrent_modification_when_retries_exhausted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        vault_dir = tmp_path / "wal_exhaust_vault"
        vault_dir.mkdir()
        store = SecretsVault(vault_dir / "vault.db", key_provider_id="test")
        store.put("a.b", "stale", encryption_key=_KEY, origin=VaultOrigin.DIRECT)

        holders: list[sqlite3.Connection] = [sqlite3.connect(store.path)]
        wal_path = store.path.with_name(store.path.name + "-wal")
        real_copyfile = shutil.copyfile
        attempts = 0
        try:
            holders[0].execute("BEGIN DEFERRED")
            holders[0].execute("SELECT count(*) FROM secrets").fetchone()
            store.put(
                "a.b",
                "fresh",
                encryption_key=_KEY,
                origin=VaultOrigin.DIRECT,
                replace=True,
            )
            assert wal_path.exists()
            assert wal_path.stat().st_size > 0

            def _always_churn(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
                nonlocal attempts
                result = real_copyfile(src, dst, *args, **kwargs)
                if Path(src) == store.path:
                    attempts += 1
                    for conn in holders:
                        conn.close()
                    holders.clear()
                    with closing(sqlite3.connect(store.path)) as conn:
                        cp = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    assert cp[0] == 0
                    new_holder = sqlite3.connect(store.path)
                    new_holder.execute("BEGIN DEFERRED")
                    new_holder.execute("SELECT count(*) FROM secrets").fetchone()
                    holders.append(new_holder)
                    assert store.get("a.b", encryption_key=_KEY) == "fresh"
                    assert wal_path.exists()
                    assert wal_path.stat().st_size > 0
                return result

            monkeypatch.setattr(shutil, "copyfile", _always_churn)
            with pytest.raises(VaultConcurrentModificationError):
                store.peek_for_push("a.b", encryption_key=_KEY)
        finally:
            for conn in holders:
                conn.close()

        assert attempts == 5


class TestVersionBoundConfirmation:
    def test_adopt_provider_succeeds_for_matching_version(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        snapshot = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert snapshot is not None
        _value, version = snapshot

        vault.adopt_provider(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token",
            synced_at=_SYNCED_AT,
            expected_version=version,
        )

        entry = vault.list_entries()[0]
        assert entry.origin is VaultOrigin.PROVIDER
        assert entry.synced_at == datetime.fromisoformat(_SYNCED_AT)

    def test_adopt_provider_preserves_concurrently_replaced_direct_row(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        snapshot = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert snapshot is not None
        _value, version = snapshot

        vault.put(
            "a.b",
            "newer-local",
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
            replace=True,
        )
        audit_before = list(vault.audit_records())

        with pytest.raises(VaultConcurrentModificationError):
            vault.adopt_provider(
                "a.b",
                provider="fake-w",
                source="fake-w://team/token",
                synced_at=_SYNCED_AT,
                expected_version=version,
            )

        entry = vault.list_entries()[0]
        assert entry.origin is VaultOrigin.DIRECT
        assert entry.annotation is None
        assert entry.provider is None
        assert entry.synced_at is None
        assert list(vault.audit_records()) == audit_before
        assert vault.get("a.b", encryption_key=_KEY) == "newer-local"

    def test_record_push_preserves_concurrently_replaced_provider_row(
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
        snapshot = vault.peek_for_push("prov.k", encryption_key=_KEY)
        assert snapshot is not None
        _value, version = snapshot

        vault.put(
            "prov.k",
            "newer-synced",
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
            replace=True,
        )
        audit_before = list(vault.audit_records())

        with pytest.raises(VaultConcurrentModificationError):
            vault.record_push(
                "prov.k",
                provider="fake-w",
                source="fake-w://new",
                synced_at=_UPDATED_SYNCED_AT,
                expected_version=version,
            )

        entry = vault.list_entries()[0]
        assert entry.annotation == "fake-w://old"
        assert list(vault.audit_records()) == audit_before
        assert vault.get("prov.k", encryption_key=_KEY) == "newer-synced"

    def test_adopt_provider_stale_refusal_leaves_bytes_and_dir_unchanged(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        snapshot = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert snapshot is not None
        _value, version = snapshot

        vault.put(
            "a.b",
            "newer-local",
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
            replace=True,
        )
        vault_dir = vault.path.parent
        before_dir = sorted(p.name for p in vault_dir.iterdir())
        before_bytes = vault.path.read_bytes()
        before_entries = vault.list_entries()
        before_audit = list(vault.audit_records())
        assert before_dir == ["vault.db"]

        with pytest.raises(VaultConcurrentModificationError):
            vault.adopt_provider(
                "a.b",
                provider="fake-w",
                source="fake-w://team/token",
                synced_at=_SYNCED_AT,
                expected_version=version,
            )

        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault.path.read_bytes() == before_bytes
        assert vault.list_entries() == before_entries
        assert list(vault.audit_records()) == before_audit

        vault_dir.chmod(0o555)
        try:
            with pytest.raises(VaultConcurrentModificationError):
                vault.adopt_provider(
                    "a.b",
                    provider="fake-w",
                    source="fake-w://team/token",
                    synced_at=_SYNCED_AT,
                    expected_version=version,
                )
            assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
            assert vault.path.read_bytes() == before_bytes
        finally:
            vault_dir.chmod(0o755)

    def test_record_push_stale_refusal_leaves_bytes_and_dir_unchanged(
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
        snapshot = vault.peek_for_push("prov.k", encryption_key=_KEY)
        assert snapshot is not None
        _value, version = snapshot

        vault.put(
            "prov.k",
            "newer-synced",
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
            replace=True,
        )
        vault_dir = vault.path.parent
        before_dir = sorted(p.name for p in vault_dir.iterdir())
        before_bytes = vault.path.read_bytes()
        before_entries = vault.list_entries()
        before_audit = list(vault.audit_records())
        assert before_dir == ["vault.db"]

        with pytest.raises(VaultConcurrentModificationError):
            vault.record_push(
                "prov.k",
                provider="fake-w",
                source="fake-w://new",
                synced_at=_UPDATED_SYNCED_AT,
                expected_version=version,
            )

        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault.path.read_bytes() == before_bytes
        assert vault.list_entries() == before_entries
        assert list(vault.audit_records()) == before_audit

        vault_dir.chmod(0o555)
        try:
            with pytest.raises(VaultConcurrentModificationError):
                vault.record_push(
                    "prov.k",
                    provider="fake-w",
                    source="fake-w://new",
                    synced_at=_UPDATED_SYNCED_AT,
                    expected_version=version,
                )
            assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
            assert vault.path.read_bytes() == before_bytes
        finally:
            vault_dir.chmod(0o755)

    def test_confirmation_on_absent_db_never_recreates_file(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        direct_snap = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert direct_snap is not None
        _dv, direct_version = direct_snap

        vault.put(
            "prov.k",
            _SECRET,
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
        )
        prov_snap = vault.peek_for_push("prov.k", encryption_key=_KEY)
        assert prov_snap is not None
        _pv, prov_version = prov_snap

        vault_dir = vault.path.parent
        for item in list(vault_dir.iterdir()):
            item.unlink()
        assert not vault.path.exists()

        with pytest.raises(VaultConcurrentModificationError):
            vault.adopt_provider(
                "a.b",
                provider="fake-w",
                source="fake-w://team/token",
                synced_at=_SYNCED_AT,
                expected_version=direct_version,
            )
        with pytest.raises(VaultError):
            vault.adopt_provider(
                "a.b",
                provider="fake-w",
                source="fake-w://team/token",
                synced_at=_SYNCED_AT,
            )
        with pytest.raises(VaultConcurrentModificationError):
            vault.record_push(
                "prov.k",
                provider="fake-w",
                source="fake-w://new",
                synced_at=_UPDATED_SYNCED_AT,
                expected_version=prov_version,
            )
        with pytest.raises(VaultError):
            vault.record_push(
                "prov.k",
                provider="fake-w",
                source="fake-w://new",
                synced_at=_UPDATED_SYNCED_AT,
            )
        assert not vault.path.exists()
        assert sorted(p.name for p in vault_dir.iterdir()) == []

    def test_forced_audit_failure_rolls_back_with_zero_byte_change(
        self, vault: SecretsVault, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        direct_snap = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert direct_snap is not None
        _dv, direct_version = direct_snap

        vault.put(
            "prov.k",
            _SECRET,
            encryption_key=_KEY,
            origin=VaultOrigin.PROVIDER,
            provider="fake-w",
            annotation="fake-w://old",
        )
        prov_snap = vault.peek_for_push("prov.k", encryption_key=_KEY)
        assert prov_snap is not None
        _pv, prov_version = prov_snap

        vault_dir = vault.path.parent
        before_dir = sorted(p.name for p in vault_dir.iterdir())
        before_bytes = vault.path.read_bytes()
        before_entries = vault.list_entries()
        before_audit = list(vault.audit_records())
        assert before_dir == ["vault.db"]

        def _boom(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("forced audit failure")

        monkeypatch.setattr(vault, "_audit", _boom)

        with pytest.raises(RuntimeError, match="forced audit failure"):
            vault.adopt_provider(
                "a.b",
                provider="fake-w",
                source="fake-w://team/token",
                synced_at=_SYNCED_AT,
                expected_version=direct_version,
            )
        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault.path.read_bytes() == before_bytes
        assert vault.list_entries() == before_entries
        assert list(vault.audit_records()) == before_audit

        with pytest.raises(RuntimeError, match="forced audit failure"):
            vault.record_push(
                "prov.k",
                provider="fake-w",
                source="fake-w://new",
                synced_at=_UPDATED_SYNCED_AT,
                expected_version=prov_version,
            )
        assert sorted(p.name for p in vault_dir.iterdir()) == before_dir
        assert vault.path.read_bytes() == before_bytes
        assert vault.list_entries() == before_entries
        assert list(vault.audit_records()) == before_audit

    def test_successful_confirmation_preserves_wal_and_schema_version(
        self, vault: SecretsVault
    ) -> None:
        vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
        direct_snap = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert direct_snap is not None
        _dv, direct_version = direct_snap

        vault.adopt_provider(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token",
            synced_at=_SYNCED_AT,
            expected_version=direct_version,
        )
        prov_snap = vault.peek_for_push("a.b", encryption_key=_KEY)
        assert prov_snap is not None
        _pv, prov_version = prov_snap

        vault.record_push(
            "a.b",
            provider="fake-w",
            source="fake-w://team/token-v2",
            synced_at=_UPDATED_SYNCED_AT,
            expected_version=prov_version,
        )

        entry = vault.list_entries()[0]
        assert entry.origin is VaultOrigin.PROVIDER
        assert entry.provider == "fake-w"
        assert entry.annotation == "fake-w://team/token-v2"
        assert entry.synced_at == datetime.fromisoformat(_UPDATED_SYNCED_AT)
        push_audits = [r for r in vault.audit_records() if r[3] == "push"]
        assert len(push_audits) == 2

        with closing(
            sqlite3.connect(vault.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            journal_mode = str(
                conn.execute("PRAGMA journal_mode").fetchone()[0]
            ).lower()
            user_version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert journal_mode == "wal"
        assert user_version == 2


class TestConfirmationOpenIsolation:
    @pytest.mark.parametrize("method", ["adopt_provider", "record_push"])
    @pytest.mark.parametrize("with_version", [True, False])
    def test_disappearance_at_rw_open_returns_typed_refusal(
        self,
        vault: SecretsVault,
        monkeypatch: pytest.MonkeyPatch,
        method: str,
        with_version: bool,
    ) -> None:
        if method == "adopt_provider":
            vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
            snap = vault.peek_for_push("a.b", encryption_key=_KEY)
            key = "a.b"
        else:
            vault.put(
                "prov.k",
                _SECRET,
                encryption_key=_KEY,
                origin=VaultOrigin.PROVIDER,
                provider="fake-w",
                annotation="fake-w://old",
            )
            snap = vault.peek_for_push("prov.k", encryption_key=_KEY)
            key = "prov.k"
        assert snap is not None
        _val, version = snap
        vault_dir = vault.path.parent
        real_connect = sqlite3.connect
        triggered = False

        def _unlink_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal triggered
            if not triggered and isinstance(target, str) and "?mode=rw" in target:
                triggered = True
                for item in list(vault_dir.iterdir()):
                    item.unlink()
            return real_connect(target, *args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", _unlink_on_rw_open)
        expected_exc = VaultConcurrentModificationError if with_version else VaultError
        kwargs: dict[str, Any] = {
            "provider": "fake-w",
            "source": "fake-w://team/token",
            "synced_at": _SYNCED_AT,
        }
        if with_version:
            kwargs["expected_version"] = version

        with pytest.raises(expected_exc):
            getattr(vault, method)(key, **kwargs)

        assert triggered is True
        assert not vault.path.exists()
        assert sorted(p.name for p in vault_dir.iterdir()) == []

    @pytest.mark.parametrize("method", ["adopt_provider", "record_push"])
    @pytest.mark.parametrize("with_version", [True, False])
    def test_empty_replacement_at_rw_open_never_initializes_file(
        self,
        vault: SecretsVault,
        monkeypatch: pytest.MonkeyPatch,
        method: str,
        with_version: bool,
    ) -> None:
        if method == "adopt_provider":
            vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
            snap = vault.peek_for_push("a.b", encryption_key=_KEY)
            key = "a.b"
        else:
            vault.put(
                "prov.k",
                _SECRET,
                encryption_key=_KEY,
                origin=VaultOrigin.PROVIDER,
                provider="fake-w",
                annotation="fake-w://old",
            )
            snap = vault.peek_for_push("prov.k", encryption_key=_KEY)
            key = "prov.k"
        assert snap is not None
        _val, version = snap
        vault_dir = vault.path.parent
        real_connect = sqlite3.connect
        triggered = False

        def _replace_empty_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal triggered
            if not triggered and isinstance(target, str) and "?mode=rw" in target:
                triggered = True
                for item in list(vault_dir.iterdir()):
                    item.unlink()
                vault.path.write_bytes(b"")
            return real_connect(target, *args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", _replace_empty_on_rw_open)
        expected_exc = VaultConcurrentModificationError if with_version else VaultError
        kwargs: dict[str, Any] = {
            "provider": "fake-w",
            "source": "fake-w://team/token",
            "synced_at": _SYNCED_AT,
        }
        if with_version:
            kwargs["expected_version"] = version

        with pytest.raises(expected_exc):
            getattr(vault, method)(key, **kwargs)

        assert triggered is True
        assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
        assert vault.path.read_bytes() == b""

    @pytest.mark.parametrize("method", ["adopt_provider", "record_push"])
    @pytest.mark.parametrize("with_version", [True, False])
    def test_legacy_v1_replacement_at_rw_open_preserves_file_byte_identical(
        self,
        vault: SecretsVault,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        method: str,
        with_version: bool,
    ) -> None:
        if method == "adopt_provider":
            vault.put("a.b", _SECRET, encryption_key=_KEY, origin=VaultOrigin.DIRECT)
            snap = vault.peek_for_push("a.b", encryption_key=_KEY)
            key = "a.b"
        else:
            vault.put(
                "prov.k",
                _SECRET,
                encryption_key=_KEY,
                origin=VaultOrigin.PROVIDER,
                provider="fake-w",
                annotation="fake-w://old",
            )
            snap = vault.peek_for_push("prov.k", encryption_key=_KEY)
            key = "prov.k"
        assert snap is not None
        _val, version = snap

        legacy_path = tmp_path / "legacy.db"
        with closing(sqlite3.connect(legacy_path)) as legacy_conn:
            legacy_conn.execute("CREATE TABLE secrets (key TEXT PRIMARY KEY)")
            legacy_conn.execute("PRAGMA user_version = 1")
            legacy_conn.commit()
        legacy_bytes = legacy_path.read_bytes()

        vault_dir = vault.path.parent
        real_connect = sqlite3.connect
        triggered = False

        def _replace_legacy_on_rw_open(target: Any, *args: Any, **kwargs: Any) -> Any:
            nonlocal triggered
            if not triggered and isinstance(target, str) and "?mode=rw" in target:
                triggered = True
                for item in list(vault_dir.iterdir()):
                    item.unlink()
                vault.path.write_bytes(legacy_bytes)
            return real_connect(target, *args, **kwargs)

        monkeypatch.setattr(sqlite3, "connect", _replace_legacy_on_rw_open)
        expected_exc = (
            VaultConcurrentModificationError if with_version else VaultFormatError
        )
        kwargs: dict[str, Any] = {
            "provider": "fake-w",
            "source": "fake-w://team/token",
            "synced_at": _SYNCED_AT,
        }
        if with_version:
            kwargs["expected_version"] = version

        with pytest.raises(expected_exc):
            getattr(vault, method)(key, **kwargs)

        assert triggered is True
        assert sorted(p.name for p in vault_dir.iterdir()) == ["vault.db"]
        assert vault.path.read_bytes() == legacy_bytes
