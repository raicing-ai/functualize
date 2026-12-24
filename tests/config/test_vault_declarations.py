"""Scoped declarations remain distinct across config files."""

from __future__ import annotations

import pytest

from functualize._config.vault_declarations import (
    VaultDeclarationError,
    parse_vault_declarations,
)
from functualize._primitives.vault_identity import VaultIdentity


def test_two_scopes_with_the_same_text_are_distinct() -> None:
    parsed = parse_vault_declarations(
        [
            (
                "config.base.toml",
                {
                    "vault_secret": [
                        {"group": "deploy", "field": "token", "source": "fake-sm://a"},
                        {"job": "deploy", "field": "token", "source": "fake-sm://b"},
                    ]
                },
            )
        ]
    )
    assert [item.identity for item in parsed] == [
        VaultIdentity("group", "deploy", "token", "base"),
        VaultIdentity("job", "deploy", "token", "base"),
    ]
    assert [item.chain[0].reference for item in parsed] == ["a", "b"]


def test_grouped_job_is_distinct_from_group_and_ungrouped_job() -> None:
    parsed = parse_vault_declarations(
        [
            (
                "config.Prod.toml",
                {
                    "vault_secret": [
                        {
                            "group": "deploy.web",
                            "field": "token",
                            "source": "fake-sm://a",
                        },
                        {
                            "group": "deploy",
                            "job": "web",
                            "field": "token",
                            "source": "fake-sm://b",
                        },
                        {"job": "web", "field": "token", "source": "fake-sm://c"},
                    ]
                },
            )
        ]
    )

    assert [item.identity for item in parsed] == [
        VaultIdentity("group", "deploy.web", "token", "prod"),
        VaultIdentity("job", "deploy.web", "token", "prod"),
        VaultIdentity("job", "web", "token", "prod"),
    ]


def test_base_and_unslotted_share_an_identity_but_named_overlay_is_distinct() -> None:
    block = {"job": "deploy", "field": "token", "source": "fake-sm://a"}
    parsed = parse_vault_declarations(
        [
            ("config.base.toml", {"vault_secret": [block]}),
            ("config.prod.toml", {"vault_secret": [block]}),
        ]
    )
    assert [item.identity.environment for item in parsed] == ["base", "prod"]

    with pytest.raises(VaultDeclarationError, match="duplicate"):
        parse_vault_declarations(
            [
                ("config.base.toml", {"vault_secret": [block]}),
                ("config.toml", {"vault_secret": [block]}),
            ]
        )


def test_dotted_job_refuses_with_composed_spelling() -> None:
    with pytest.raises(VaultDeclarationError, match="--group deploy --job web"):
        parse_vault_declarations(
            [
                (
                    "config.base.toml",
                    {
                        "vault_secret": [
                            {
                                "job": "deploy.web",
                                "field": "token",
                                "source": "fake-sm://a",
                            }
                        ]
                    },
                )
            ]
        )


@pytest.mark.parametrize(
    "block",
    [
        {"field": "token", "source": "fake-sm://a"},
        {"job": "deploy", "source": "fake-sm://a"},
        {"job": "deploy", "field": "token", "source": "literal"},
        {"job": "deploy", "field": "token", "source": "fake-sm://a", "value": "unsafe"},
    ],
)
def test_malformed_blocks_fail_with_location(block: dict[str, str]) -> None:
    with pytest.raises(VaultDeclarationError, match="config.base.toml"):
        parse_vault_declarations([("config.base.toml", {"vault_secret": [block]})])


def test_duplicate_across_files_fails_before_merge() -> None:
    block = {"job": "deploy", "field": "token", "source": "fake-sm://a"}
    with pytest.raises(VaultDeclarationError, match="config.base.toml") as exc:
        parse_vault_declarations(
            [
                ("config.base.toml", {"vault_secret": [block]}),
                ("config.toml", {"vault_secret": [block]}),
            ]
        )
    assert "config.toml" in str(exc.value)


def test_ordinary_sections_are_not_declarations() -> None:
    assert (
        parse_vault_declarations(
            [("config.base.toml", {"deploy": {"endpoint": "https://example.com"}})]
        )
        == []
    )


def _undeclared(value: object) -> list[tuple[str, dict[str, object]]]:
    block = {
        "group": "cloud_dev.d1",
        "field": "api-token",
        "source": "fake-sm://a",
        "undeclared": value,
    }
    return [("config.base.toml", {"vault_secret": [block]})]


def test_an_undeclared_block_is_canonical_and_marked() -> None:
    [item] = parse_vault_declarations(_undeclared(True))
    assert item.undeclared is True
    assert item.identity == VaultIdentity("group", "cloud-dev.d1", "api_token", "base")


def test_undeclared_must_be_a_boolean() -> None:
    with pytest.raises(VaultDeclarationError, match="true or false"):
        parse_vault_declarations(_undeclared("yes"))


def test_a_blank_field_is_not_blamed_on_the_source() -> None:
    [(path, sections)] = _undeclared(True)
    sections["vault_secret"][0]["field"] = "  "  # type: ignore[index]

    with pytest.raises(VaultDeclarationError, match="field must both be nonempty"):
        parse_vault_declarations([(path, sections)])
