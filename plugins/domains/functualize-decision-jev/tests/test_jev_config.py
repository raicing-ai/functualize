"""The public Jev settings contract."""

from __future__ import annotations

import pytest
from functualize_decision_jev import JevConfig
from pydantic import ValidationError

from functualize.app.utils import is_secret_field

_SENTINEL = "sk-sentinel-3f9a1c7e-never-print-me"


def test_defaults_and_secret_marker() -> None:
    config = JevConfig()

    assert config.endpoint == "https://api.typesafe.ai/v1/systemone"
    assert config.model == "jev-1.13-free"
    assert config.timeout_seconds == 30.0
    assert config.api_key is None
    assert is_secret_field(JevConfig.model_fields["api_key"])


def test_key_is_masked_in_repr() -> None:
    rendered = repr(JevConfig(api_key=_SENTINEL))

    assert "•••" in rendered
    assert _SENTINEL not in rendered


def test_unknown_keys_are_ignored_without_discarding_declared_fields() -> None:
    config = JevConfig(
        api_key=_SENTINEL,
        endpoint="https://example.invalid/systemone",
        foo=1,
        endpiont="x",
    )

    assert config.endpoint == "https://example.invalid/systemone"
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == _SENTINEL
    assert not hasattr(config, "foo")
    assert not hasattr(config, "endpiont")


def test_timeout_string_is_coerced_to_float() -> None:
    assert JevConfig(timeout_seconds="45").timeout_seconds == 45.0


def test_settings_are_frozen() -> None:
    config = JevConfig()

    with pytest.raises(ValidationError):
        config.model = "other"
