"""Against a real AWS API surface, not a fake (spec.md A9).

The fakes in `test_providers.py` prove the plugin's own logic. They cannot
prove that `get_secret_value` is the right call, that `WithDecryption` actually
decrypts, or that a `SecureString` differs from a `String` in the way this
plugin assumes — every one of those is an assertion about AWS, and a fake
restates the assumption instead of testing it.

The endpoint comes from `AWS_ENDPOINT_URL`, which botocore honours itself, so
any LocalStack-compatible emulator works and the plugin needs no knowledge of
one. The pinned image and the start command are in `_emulator.py`.

Without a reachable endpoint every test here skips, or **fails** when
`FUNCTUALIZE_REQUIRE_EMULATOR=1` (CI). It never falls back to a fake: a green
run that silently tested nothing is worse than a skip that says so.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from functualize_secrets_aws import (
    ParameterStoreProvider,
    SecretNotFoundError,
    SecretsManagerProvider,
)

if TYPE_CHECKING:
    from ._emulator import Seeder

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def seeded(seeder: Seeder) -> Any:
    """This run's own fixtures, removed afterwards by the seeder."""
    values = {
        "secret": "s3cret-from-secrets-manager",  # gitleaks:allow
        "plain": "https://api.internal",
        "secure": "tok-abc123",  # gitleaks:allow
    }
    names = {
        "secret": seeder.secret("db-password", values["secret"]),
        "plain": seeder.parameter("api-url", values["plain"]),
        "secure": seeder.parameter("api-token", values["secure"], secure=True),
    }
    return names, values


class TestAgainstTheRealApi:
    def test_a_secrets_manager_secret_resolves(self, seeded: Any) -> None:
        names, values = seeded
        assert SecretsManagerProvider().fetch(names["secret"]) == values["secret"]

    def test_an_ssm_string_resolves(self, seeded: Any) -> None:
        names, values = seeded
        assert ParameterStoreProvider().fetch(names["plain"]) == values["plain"]

    def test_an_ssm_securestring_is_readable(self, seeded: Any) -> None:
        """A `SecureString` reaches the job as its plaintext.

        Older floci releases did not encrypt, so this alone cannot tell a
        decrypted read from an undecrypted one. The pinned floci 2.5.0 does
        encrypt (measured: `WithDecryption=False` returns ciphertext), which is
        what lets the next test prove decryption rather than skip.
        """
        names, values = seeded
        assert ParameterStoreProvider().fetch(names["secure"]) == values["secure"]

    def test_decryption_is_proven_wherever_the_endpoint_encrypts(
        self, seeded: Any
    ) -> None:
        """Strengthens itself on an endpoint that really encrypts.

        Skips against Floci, passes meaningfully against real AWS or any
        emulator that implements KMS — so pointing `AWS_ENDPOINT_URL` at a
        stronger backend upgrades the suite without editing it.
        """
        import boto3

        names, values = seeded
        ssm = boto3.client("ssm")
        undecrypted = ssm.get_parameter(Name=names["secure"], WithDecryption=False)[
            "Parameter"
        ]["Value"]
        if undecrypted == values["secure"]:
            pytest.skip(
                "This endpoint does not encrypt SecureString "
                "(WithDecryption=False returns plaintext), so it cannot "
                "distinguish a decrypted read."
            )
        assert ParameterStoreProvider().fetch(names["secure"]) == values["secure"]
        assert ParameterStoreProvider().fetch(names["secure"]) != undecrypted

    def test_the_region_override_reaches_the_client(self, seeded: Any) -> None:
        names, values = seeded
        reference = f"{names['plain']}?region=us-east-1"
        assert ParameterStoreProvider().fetch(reference) == values["plain"]

    def test_a_missing_secret_raises_not_found(self, seeded: Any) -> None:
        with pytest.raises(SecretNotFoundError):
            SecretsManagerProvider().fetch("functualize-test/definitely-absent")

    def test_a_missing_parameter_raises_not_found(self, seeded: Any) -> None:
        with pytest.raises(SecretNotFoundError):
            ParameterStoreProvider().fetch("/functualize-test/definitely-absent")

    def test_is_ready_is_true_against_the_emulator(self, seeded: Any) -> None:
        assert SecretsManagerProvider().is_ready() is True


class TestTheFallbackChain:
    """A9: a chain resolves through to the entry that answers.

    Assembled here rather than asserted through the resolution chain, because
    what needs proving against the real API is that a *failed* provider raises
    something the chain can recognise as "try the next one" — a fake decides
    that by construction.
    """

    def test_a_chain_falls_through_to_the_entry_that_answers(self, seeded: Any) -> None:
        from functualize._config.manifest import parse_annotation

        names, values = seeded
        chain = f"aws-sm://functualize-test/absent | aws-ssm://{names['plain']}"
        providers = {
            "aws-sm": SecretsManagerProvider(),
            "aws-ssm": ParameterStoreProvider(),
        }

        resolved = None
        attempted = []
        for annotation in parse_annotation(chain) or []:
            attempted.append(annotation.provider)
            try:
                resolved = providers[annotation.provider].fetch(annotation.reference)
                break
            except SecretNotFoundError:
                continue

        assert attempted == ["aws-sm", "aws-ssm"], "the first entry was not tried"
        assert resolved == values["plain"]

    def test_per_entry_overrides_survive_the_chain(self, seeded: Any) -> None:
        """Core splits a chain on ` | ` and hands each reference over whole,
        query string included."""
        from functualize._config.manifest import parse_annotation

        names, _ = seeded
        chain = f"aws-sm://absent?region=eu-west-1 | aws-ssm://{names['plain']}?region=us-east-1"
        parsed = parse_annotation(chain) or []
        assert parsed[0].reference.endswith("?region=eu-west-1")
        assert parsed[1].reference.endswith("?region=us-east-1")
