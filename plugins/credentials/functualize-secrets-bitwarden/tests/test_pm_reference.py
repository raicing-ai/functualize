"""The ``bwpm://`` grammar, parsed in isolation — no subprocess, no session.

Every refusal here is decided before any ``bw`` invocation could spawn; the
provider tests pin that property by asserting an empty invocation log after
a grammar error.
"""

from __future__ import annotations

import pytest
from functualize_secrets_bitwarden import (
    CUSTOM_FIELD_PREFIX,
    PM_FIELDS,
    InvalidReferenceError,
    PmReference,
    parse_pm_reference,
)

from tests.conftest import ITEM_ID

UUID = ITEM_ID


class TestTheTwoSegmentShape:
    def test_a_uuid_item_is_told_from_a_name(self) -> None:
        by_id = parse_pm_reference(f"{UUID}/password")
        assert by_id.item_id == UUID
        assert by_id.item_name is None
        assert by_id.field == "password"

        by_name = parse_pm_reference("deploy-token/password")
        assert by_name.item_name == "deploy-token"
        assert by_name.item_id is None

    def test_the_split_is_on_the_first_slash(self) -> None:
        """A `field:` name may itself hold a slash; the item side may not."""
        ref = parse_pm_reference(f"{UUID}/field:ops/api-key")
        assert ref.custom_field == "ops/api-key"

    def test_a_field_is_never_defaulted(self) -> None:
        with pytest.raises(InvalidReferenceError, match="never defaulted"):
            parse_pm_reference("deploy-token")

    def test_an_empty_item_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="No item"):
            parse_pm_reference("/password")

    def test_an_empty_field_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="No field"):
            parse_pm_reference("deploy-token/")

    def test_an_empty_reference_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="No item"):
            parse_pm_reference("")


class TestTheFieldSlot:
    def test_every_builtin_field_is_honoured(self) -> None:
        for field in PM_FIELDS:
            ref = parse_pm_reference(f"deploy-token/{field}")
            assert ref.field == field
            assert ref.custom_field is None

    def test_an_unknown_field_is_an_error_not_a_noop(self) -> None:
        """The AWS plugin's rule: `?profile=prod` must not resolve quietly."""
        with pytest.raises(InvalidReferenceError, match="Unknown field 'api-key'"):
            parse_pm_reference("deploy-token/api-key")

    def test_an_unknown_field_suggests_the_field_prefix(self) -> None:
        with pytest.raises(
            InvalidReferenceError, match=f"{CUSTOM_FIELD_PREFIX}api-key"
        ):
            parse_pm_reference("deploy-token/api-key")

    @pytest.mark.parametrize("reference", ["deploy-token/api-key", "deploy-token/"])
    def test_the_honoured_fields_read_as_a_list(self, reference: str) -> None:
        """Both refusals name the fields the way a person writes a list."""
        with pytest.raises(InvalidReferenceError) as raised:
            parse_pm_reference(reference)
        assert ", ".join(PM_FIELDS) + ", or a custom field" in str(raised.value)

    def test_a_builtin_looking_custom_name_is_addressed_with_the_prefix(
        self,
    ) -> None:
        """`field:password` is a custom field *named* password — parse keeps
        the two apart, and extraction decides what exists."""
        ref = parse_pm_reference("deploy-token/field:password")
        assert ref.custom_field == "password"
        assert ref.field is None

    def test_an_empty_field_prefix_name_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="no name"):
            parse_pm_reference("deploy-token/field:")

    def test_a_uuid_cannot_be_a_field(self) -> None:
        """A uuid-shaped second segment is not one of the five slots; it
        fails as an unknown field rather than being mistaken for an id."""
        with pytest.raises(InvalidReferenceError, match="Unknown field"):
            parse_pm_reference(f"deploy-token/{UUID}")


class TestQueryOptions:
    def test_collection_and_organization_parse(self) -> None:
        ref = parse_pm_reference(
            "deploy-token/password?collection=Team%2FDev&organization=Acme%20Corp"
        )
        assert ref.item_name == "deploy-token"
        assert ref.field == "password"
        assert ref.collection == "Team/Dev"
        assert ref.organization == "Acme Corp"
        assert ref.vault is None

    def test_vault_personal_parses(self) -> None:
        ref = parse_pm_reference("deploy-token/password?vault=personal")
        assert ref.item_name == "deploy-token"
        assert ref.vault == "personal"
        assert ref.collection is None
        assert ref.organization is None

    def test_unknown_query_key_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="Unknown override 'profile'"):
            parse_pm_reference("deploy-token/password?profile=prod")

    def test_a_bare_question_mark_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="Empty query string"):
            parse_pm_reference("deploy-token/password?")

    def test_duplicate_query_key_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="more than once"):
            parse_pm_reference("deploy-token/password?collection=a&collection=b")

    def test_empty_query_value_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="empty value"):
            parse_pm_reference("deploy-token/password?collection=")

    def test_unsupported_vault_value_is_refused(self) -> None:
        with pytest.raises(InvalidReferenceError, match="Only 'vault=personal'"):
            parse_pm_reference("deploy-token/password?vault=team")

    @pytest.mark.parametrize("other", ["collection=ops", "organization=acme"])
    def test_vault_personal_excludes_collection_and_organization(
        self, other: str
    ) -> None:
        with pytest.raises(InvalidReferenceError, match="cannot be combined"):
            parse_pm_reference(f"deploy-token/password?vault=personal&{other}")

    @pytest.mark.parametrize(
        "query",
        [
            "collection=ops",
            "organization=acme",
            "vault=personal",
            "collection=ops&organization=acme",
        ],
    )
    def test_a_uuid_refuses_any_query(self, query: str) -> None:
        with pytest.raises(InvalidReferenceError, match="cannot apply"):
            parse_pm_reference(f"{UUID}/password?{query}")


class TestPercentDecoding:
    def test_item_name_with_slash_and_percent_decodes(self) -> None:
        ref = parse_pm_reference("Team%2FDev%20100%25/password")
        assert ref.item_name == "Team/Dev 100%"

    def test_custom_field_decodes(self) -> None:
        ref = parse_pm_reference("deploy-token/field:ops%2Fapi%20key%25")
        assert ref.custom_field == "ops/api key%"

    def test_plus_is_preserved_literally(self) -> None:
        ref = parse_pm_reference("a+b/password?collection=c+d")
        assert ref.item_name == "a+b"
        assert ref.collection == "c+d"

    def test_encoded_edge_whitespace_is_preserved_in_query_values(self) -> None:
        ref = parse_pm_reference(
            "deploy-token/password?collection=%20Team%20&organization=%20Acme%20"
        )
        assert ref.collection == " Team "
        assert ref.organization == " Acme "
        padded = parse_pm_reference("deploy-token/password? collection = %20Team%20 ")
        assert padded.collection == " Team "

    def test_unencoded_whitespace_only_query_value_is_empty(self) -> None:
        with pytest.raises(InvalidReferenceError, match="empty value"):
            parse_pm_reference("deploy-token/password?collection=   ")

    def test_percent_encoded_builtin_field_decodes_once(self) -> None:
        ref = parse_pm_reference("demo/%70assword?vault=personal")
        assert ref.field == "password"
        assert ref.custom_field is None
        assert ref.vault == "personal"

        for field in PM_FIELDS:
            encoded = "".join(f"%{ord(ch):02X}" for ch in field)
            parsed = parse_pm_reference(f"demo/{encoded}")
            assert parsed.field == field
            assert parsed.custom_field is None

    def test_double_encoded_builtin_field_stays_literal_and_refuses(self) -> None:
        with pytest.raises(InvalidReferenceError, match="Unknown field '%70assword'"):
            parse_pm_reference("demo/%2570assword?vault=personal")

    def test_encoded_field_prefix_delimiter_is_not_treated_as_custom_field(
        self,
    ) -> None:
        with pytest.raises(
            InvalidReferenceError, match="Unknown field 'field:api-key'"
        ):
            parse_pm_reference("demo/field%3Aapi-key")

    def test_encoded_name_after_literal_field_prefix_is_custom_field(self) -> None:
        ref = parse_pm_reference("demo/field:%70assword")
        assert ref.custom_field == "password"
        assert ref.field is None

    @pytest.mark.parametrize(
        "bad",
        [
            "100%/password",
            "item/field:bad%2",
            "item/password?collection=bad%ZZ",
            "item/password?collection=%FF",
        ],
    )
    def test_malformed_percent_encoding_is_refused(self, bad: str) -> None:
        with pytest.raises(InvalidReferenceError, match="%25"):
            parse_pm_reference(bad)


class TestTheLabel:
    def test_the_label_names_parts_never_values(self) -> None:
        ref = parse_pm_reference("deploy-token/field:api-key")
        assert ref.label == "deploy-token/field:api-key"
        by_id = parse_pm_reference(f"{UUID}/totp")
        assert by_id.label == f"{UUID}/totp"
        scoped = parse_pm_reference(
            "deploy-token/password?collection=ops&organization=acme"
        )
        assert scoped.label == "deploy-token/password?collection=ops&organization=acme"
        personal = parse_pm_reference("deploy-token/password?vault=personal")
        assert personal.label == "deploy-token/password?vault=personal"


class TestNothingLeaksIntoErrors:
    @pytest.mark.parametrize(
        ("reference", "marker"),
        [
            ("deploy-token", "deploy-token"),
            ("deploy-token/", "'deploy-token/'"),
            ("deploy-token/bogus", "'deploy-token/bogus'"),
        ],
    )
    def test_errors_echo_the_reference_for_debugging(
        self, reference: str, marker: str
    ) -> None:
        """The reference is config-file text, not a value — quoting it in the
        error is what makes a typo debuggable."""
        with pytest.raises(InvalidReferenceError) as exc:
            parse_pm_reference(reference)
        assert marker in str(exc.value)


class TestTheDataclass:
    def test_it_is_frozen(self) -> None:
        ref = parse_pm_reference("deploy-token/password")
        with pytest.raises(AttributeError):
            ref.field = "username"  # type: ignore[misc]

    def test_the_parsed_contract_is_frozen_and_typed(self) -> None:
        assert PmReference.__dataclass_params__.frozen is True
