"""Tests for WritableProvider protocol and vault_write_outcome classification."""

from __future__ import annotations

import inspect

import pytest

from functualize._config.protocols import (
    VAULT_WRITE_OUTCOMES,
    CreateDestinationProvider,
    RemoteProvider,
    WritableProvider,
    classify_write_exception,
)


class _ReadOnlyProvider:
    def identifier(self) -> str:
        return "readonly"

    def is_ready(self) -> bool:
        return True

    def fetch(self, reference: str) -> str:
        return f"val:{reference}"


class _WritableProvider(_ReadOnlyProvider):
    def current(self, reference: str) -> str | None:
        return None

    def store(self, reference: str, value: str) -> None:
        pass

    def create(self, reference: str, value: str) -> str:
        return f"id:{reference}"


class _MissingCurrent(_ReadOnlyProvider):
    def store(self, reference: str, value: str) -> None:
        pass

    def create(self, reference: str, value: str) -> str:
        return f"id:{reference}"


class _MissingStore(_ReadOnlyProvider):
    def current(self, reference: str) -> str | None:
        return None

    def create(self, reference: str, value: str) -> str:
        return f"id:{reference}"


class _MissingCreate(_ReadOnlyProvider):
    def current(self, reference: str) -> str | None:
        return None

    def store(self, reference: str, value: str) -> None:
        pass


class _RefusedError(Exception):
    vault_write_outcome = "refused"


class _ConflictError(Exception):
    vault_write_outcome = "conflict"


class _MissingError(Exception):
    vault_write_outcome = "missing"


class _InvalidDestinationError(Exception):
    vault_write_outcome = "invalid_destination"


class _InstanceMarkerError(Exception):
    def __init__(self, outcome: object) -> None:
        super().__init__("secret-leak-marker")  # gitleaks:allow
        self.vault_write_outcome = outcome


class _PoisonedStrError(Exception):
    def __str__(self) -> str:
        raise AssertionError("classify_write_exception must not call str(exc)")


def test_readonly_provider_is_not_writable() -> None:
    provider = _ReadOnlyProvider()
    assert isinstance(provider, RemoteProvider)
    assert not isinstance(provider, WritableProvider)


def test_writable_provider_satisfies_both_protocols() -> None:
    provider = _WritableProvider()
    assert isinstance(provider, RemoteProvider)
    assert isinstance(provider, WritableProvider)


@pytest.mark.parametrize(
    "incomplete",
    [_MissingCurrent(), _MissingStore(), _MissingCreate()],
    ids=["missing_current", "missing_store", "missing_create"],
)
def test_partial_implementation_is_not_writable(incomplete: object) -> None:
    assert isinstance(incomplete, RemoteProvider)
    assert not isinstance(incomplete, WritableProvider)


def test_create_signature_has_no_container_parameter() -> None:
    params = tuple(inspect.signature(WritableProvider.create).parameters)
    assert params == ("self", "reference", "value")


def test_create_destination_provider_is_optional_extension() -> None:
    class _CreateStatusProvider(_WritableProvider):
        def create_destination(self, reference: str, value: str) -> tuple[str, bool]:
            return f"id:{reference}", False

    plain = _WritableProvider()
    assert isinstance(plain, WritableProvider)
    assert not isinstance(plain, CreateDestinationProvider)

    extended = _CreateStatusProvider()
    assert isinstance(extended, WritableProvider)
    assert isinstance(extended, CreateDestinationProvider)


def test_vault_write_outcomes_constant() -> None:
    assert (
        frozenset({"refused", "conflict", "missing", "invalid_destination"})
        == VAULT_WRITE_OUTCOMES
    )


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_RefusedError("denied"), "refused"),
        (_ConflictError("stale"), "conflict"),
        (_MissingError("gone"), "missing"),
        (_InvalidDestinationError("bad"), "invalid_destination"),
    ],
)
def test_classify_class_level_outcome_marker(exc: BaseException, expected: str) -> None:
    assert classify_write_exception(exc) == expected


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("refused", "refused"),
        ("conflict", "conflict"),
        ("missing", "missing"),
        ("invalid_destination", "invalid_destination"),
        ("other", "failed"),
        (42, "failed"),
        (None, "failed"),
    ],
)
def test_classify_instance_level_outcome_marker(outcome: object, expected: str) -> None:
    assert classify_write_exception(_InstanceMarkerError(outcome)) == expected


def test_classify_unmarked_exception_returns_failed_without_reading_str() -> None:
    assert classify_write_exception(RuntimeError("secret-leak-marker")) == "failed"
    assert classify_write_exception(_PoisonedStrError()) == "failed"
