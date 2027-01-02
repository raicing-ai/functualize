"""The provider, against a fake SDK (remote-source-activation/5.2).

The single most important thing here: **the Bitwarden SDK does not raise on
failure.** Every call returns `ResponseFor…(success=False, data=None,
error_message=...)`. Reaching for `.data.value` without checking puts a `None`
into the vault, and a job then reads nothing where it expected a secret — with
no error anywhere. `unwrap` is the one place that turns the wrapper into a
value or an exception, and most of these tests exist to keep it there.
"""

from __future__ import annotations

from typing import Any

import pytest
from functualize_secrets_bitwarden import (
    ACCESS_TOKEN_VAR,
    AmbiguousKeyError,
    BitwardenAuthError,
    BitwardenRequestError,
    InvalidReferenceError,
    MissingOrganizationError,
    SecretNotFoundError,
    SecretsManagerProvider,
)
from functualize_secrets_bitwarden import _client as client_mod

from tests.conftest import (
    ORG,
    OTHER_ID,
    PROJECT_A,
    PROJECT_B,
    SECRET_ID,
    FakeAuthClient,
    FakeIdentifier,
    FakeResponse,
    FakeSecret,
    FakeSecretsClient,
)

#: Long and distinctive: a short value can satisfy a leak assertion by
#: coincidence. If this reaches an error message, something rendered a secret.
_SECRET = "PLAINTEXT-6d02af31-must-never-be-rendered"  # gitleaks:allow


def _secrets(**overrides: Any) -> FakeSecretsClient:
    return FakeSecretsClient(
        secrets={SECRET_ID: FakeSecret(value=_SECRET)}, **overrides
    )


class TestFetchingById:
    def test_a_uuid_resolves_in_one_call(self, bitwarden: Any) -> None:
        client = bitwarden(secrets=_secrets())
        assert SecretsManagerProvider().fetch(SECRET_ID) == _SECRET
        assert client.secrets().get_calls == [SECRET_ID]

    def test_it_never_lists(self, bitwarden: Any) -> None:
        """The whole point of the id form: no organization, no listing."""
        client = bitwarden(secrets=_secrets())
        SecretsManagerProvider().fetch(SECRET_ID)
        assert client.secrets().list_calls == []

    def test_a_missing_secret_raises(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets())
        with pytest.raises(BitwardenRequestError, match="404"):
            SecretsManagerProvider().fetch(OTHER_ID)

    def test_no_organization_is_needed(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets(), organization=None)
        assert SecretsManagerProvider().fetch(SECRET_ID) == _SECRET


class TestFetchingByKey:
    def _by_key(self, **kwargs: Any) -> FakeSecretsClient:
        return FakeSecretsClient(
            secrets={SECRET_ID: FakeSecret(value=_SECRET)},
            identifiers=[
                FakeIdentifier(id=SECRET_ID, key="DB_PASSWORD", project_ids=[PROJECT_A])
            ],
            **kwargs,
        )

    def test_a_key_name_resolves_through_the_listing(self, bitwarden: Any) -> None:
        client = bitwarden(secrets=self._by_key(), organization=ORG)
        assert SecretsManagerProvider().fetch("DB_PASSWORD") == _SECRET
        assert client.secrets().list_calls == [ORG]
        assert client.secrets().get_calls == [SECRET_ID]

    def test_an_unknown_key_raises_not_found(self, bitwarden: Any) -> None:
        bitwarden(secrets=self._by_key(), organization=ORG)
        with pytest.raises(SecretNotFoundError, match="NOPE"):
            SecretsManagerProvider().fetch("NOPE")

    def test_a_key_with_no_organization_says_what_to_do(self, bitwarden: Any) -> None:
        bitwarden(secrets=self._by_key(), organization=None)
        with pytest.raises(MissingOrganizationError) as exc:
            SecretsManagerProvider().fetch("DB_PASSWORD")
        message = str(exc.value)
        assert "BWS_ORGANIZATION_ID" in message
        assert "?organization=" in message
        assert "uuid" in message

    def test_the_annotation_overrides_the_environment(self, bitwarden: Any) -> None:
        other = "cccccccc-1111-2222-3333-444444444444"
        client = bitwarden(secrets=self._by_key(), organization=ORG)
        SecretsManagerProvider().fetch(f"DB_PASSWORD?organization={other}")
        assert client.secrets().list_calls == [other]


class TestAmbiguity:
    def _duplicated(self) -> FakeSecretsClient:
        return FakeSecretsClient(
            secrets={
                SECRET_ID: FakeSecret(value=_SECRET),
                OTHER_ID: FakeSecret(id=OTHER_ID, value="other"),
            },
            identifiers=[
                FakeIdentifier(
                    id=SECRET_ID, key="DB_PASSWORD", project_ids=[PROJECT_A]
                ),
                FakeIdentifier(id=OTHER_ID, key="DB_PASSWORD", project_ids=[PROJECT_B]),
            ],
        )

    def test_two_matches_raise_rather_than_picking(self, bitwarden: Any) -> None:
        """A wrong pick is a *working* run with the wrong credential — the
        quietest possible failure."""
        bitwarden(secrets=self._duplicated(), organization=ORG)
        with pytest.raises(AmbiguousKeyError):
            SecretsManagerProvider().fetch("DB_PASSWORD")

    def test_the_error_names_every_candidate(self, bitwarden: Any) -> None:
        bitwarden(secrets=self._duplicated(), organization=ORG)
        with pytest.raises(AmbiguousKeyError) as exc:
            SecretsManagerProvider().fetch("DB_PASSWORD")
        assert SECRET_ID in str(exc.value)
        assert OTHER_ID in str(exc.value)

    def test_the_error_says_how_to_disambiguate(self, bitwarden: Any) -> None:
        bitwarden(secrets=self._duplicated(), organization=ORG)
        with pytest.raises(AmbiguousKeyError, match=r"\?project=<uuid>"):
            SecretsManagerProvider().fetch("DB_PASSWORD")

    def test_a_project_narrows_it(self, bitwarden: Any) -> None:
        bitwarden(secrets=self._duplicated(), organization=ORG)
        assert (
            SecretsManagerProvider().fetch(f"DB_PASSWORD?project={PROJECT_A}")
            == _SECRET
        )

    def test_a_project_matching_nothing_raises_not_found(self, bitwarden: Any) -> None:
        empty = "dddddddd-1111-2222-3333-444444444444"
        bitwarden(secrets=self._duplicated(), organization=ORG)
        with pytest.raises(SecretNotFoundError, match=empty):
            SecretsManagerProvider().fetch(f"DB_PASSWORD?project={empty}")

    def test_project_ids_is_a_membership_test_not_equality(
        self, bitwarden: Any
    ) -> None:
        """`SecretIdentifierResponse.project_ids` is plural: a secret may sit
        in more than one project."""
        secrets = FakeSecretsClient(
            secrets={SECRET_ID: FakeSecret(value=_SECRET)},
            identifiers=[
                FakeIdentifier(
                    id=SECRET_ID, key="SHARED", project_ids=[PROJECT_A, PROJECT_B]
                )
            ],
        )
        bitwarden(secrets=secrets, organization=ORG)
        for project in (PROJECT_A, PROJECT_B):
            assert (
                SecretsManagerProvider().fetch(f"SHARED?project={project}") == _SECRET
            )


class TestTheResponseWrapperIsAlwaysChecked:
    """The SDK reports failure in the return value. Missing one check writes a
    None into the vault."""

    def test_a_failed_get_raises_with_the_sdk_message(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets(get_failure="403 Forbidden"))
        with pytest.raises(BitwardenRequestError, match="403 Forbidden"):
            SecretsManagerProvider().fetch(SECRET_ID)

    def test_a_failed_list_raises_with_the_sdk_message(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets(list_failure="401 Unauthorized"), organization=ORG)
        with pytest.raises(BitwardenRequestError, match="401 Unauthorized"):
            SecretsManagerProvider().fetch("DB_PASSWORD")

    def test_success_with_no_payload_raises(self) -> None:
        """Should not happen. If it does, the alternative to raising is a
        `None` in the vault."""
        with pytest.raises(BitwardenRequestError, match="returned nothing"):
            client_mod.unwrap(FakeResponse(success=True, data=None), "a secret")

    def test_a_failure_with_no_message_still_raises(self) -> None:
        with pytest.raises(BitwardenRequestError, match="no reason given"):
            client_mod.unwrap(FakeResponse(success=False), "a secret")

    def test_a_secret_with_a_null_value_raises(self, bitwarden: Any) -> None:
        secrets = FakeSecretsClient(secrets={SECRET_ID: FakeSecret(value=None)})
        bitwarden(secrets=secrets)
        with pytest.raises(SecretNotFoundError, match="no value"):
            SecretsManagerProvider().fetch(SECRET_ID)


class TestAuthentication:
    def test_no_token_raises_naming_the_variable(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets(), token=None)
        with pytest.raises(BitwardenAuthError, match=ACCESS_TOKEN_VAR):
            SecretsManagerProvider().fetch(SECRET_ID)

    def test_a_rejected_token_raises_with_the_reason(self, bitwarden: Any) -> None:
        bitwarden(
            secrets=_secrets(), auth=FakeAuthClient(failure="invalid access token")
        )
        with pytest.raises(BitwardenAuthError, match="invalid access token"):
            SecretsManagerProvider().fetch(SECRET_ID)

    def test_the_state_file_is_never_written(self, bitwarden: Any) -> None:
        """An auth-state file on disk is a credential at rest. Same reasoning
        as the AWS provider's in-memory STS cache."""
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        SecretsManagerProvider().fetch(SECRET_ID)
        assert auth.logins == [("0.abc.def:ghi", None)]

    def test_login_happens_once_per_process(self, bitwarden: Any) -> None:
        """A sync fetching thirty secrets authenticates once."""
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        provider = SecretsManagerProvider()
        provider.fetch(SECRET_ID)
        provider.fetch(SECRET_ID)
        assert len(auth.logins) == 1

    def test_a_changed_token_logs_in_again_on_the_same_provider(
        self, bitwarden: Any, monkeypatch: Any
    ) -> None:
        """The provider instance lives as long as the app; the token need not.

        A cache that ignored which token built it would answer the second
        fetch from the first account — the identity defect a module-level
        client had.
        """
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        provider = SecretsManagerProvider()
        provider.fetch(SECRET_ID)
        monkeypatch.setenv("BWS_ACCESS_TOKEN", "0.second.account:xyz")
        provider.fetch(SECRET_ID)
        assert [token for token, _ in auth.logins] == [
            "0.abc.def:ghi",
            "0.second.account:xyz",
        ]

    def test_a_changed_endpoint_logs_in_again(
        self, bitwarden: Any, monkeypatch: Any
    ) -> None:
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        provider = SecretsManagerProvider()
        provider.fetch(SECRET_ID)
        monkeypatch.setenv("BWS_API_URL", "https://bw.internal/api")
        provider.fetch(SECRET_ID)
        assert len(auth.logins) == 2

    def test_separate_providers_hold_separate_clients(self, bitwarden: Any) -> None:
        """Two apps in one process each own their client — nothing is shared."""
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        SecretsManagerProvider().fetch(SECRET_ID)
        SecretsManagerProvider().fetch(SECRET_ID)
        assert len(auth.logins) == 2

    def test_the_module_keeps_no_client(self) -> None:
        """Nothing global to clear, so nothing is exported to clear it."""
        import functualize_secrets_bitwarden as package

        assert not hasattr(client_mod, "_CLIENT")
        assert "clear_client_cache" not in package.__all__


class TestConfiguration:
    def test_the_endpoints_default_to_bitwarden_cloud(self) -> None:
        settings = client_mod._settings()
        assert settings["apiUrl"] == "https://api.bitwarden.com"
        assert settings["identityUrl"] == "https://identity.bitwarden.com"

    def test_the_endpoints_are_overridable(self, monkeypatch: Any) -> None:
        """For a self-hosted *Bitwarden* server. Not Vaultwarden, which does
        not implement Secrets Manager at all."""
        monkeypatch.setenv("BWS_API_URL", "https://bw.internal/api")
        monkeypatch.setenv("BWS_IDENTITY_URL", "https://bw.internal/identity")
        settings = client_mod._settings()
        assert settings["apiUrl"] == "https://bw.internal/api"
        assert settings["identityUrl"] == "https://bw.internal/identity"


class TestNothingRendersTheValue:
    def test_an_ambiguity_error_names_ids_only(self, bitwarden: Any) -> None:
        secrets = FakeSecretsClient(
            secrets={
                SECRET_ID: FakeSecret(value=_SECRET),
                OTHER_ID: FakeSecret(id=OTHER_ID, value=_SECRET),
            },
            identifiers=[
                FakeIdentifier(id=SECRET_ID, key="K"),
                FakeIdentifier(id=OTHER_ID, key="K"),
            ],
        )
        bitwarden(secrets=secrets, organization=ORG)
        with pytest.raises(AmbiguousKeyError) as exc:
            SecretsManagerProvider().fetch("K")
        assert _SECRET not in str(exc.value)

    def test_a_request_error_carries_no_value(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets(get_failure=f"failed reading {_SECRET}"[:20]))
        with pytest.raises(BitwardenRequestError) as exc:
            SecretsManagerProvider().fetch(SECRET_ID)
        assert _SECRET not in str(exc.value)

    def test_the_provider_holds_no_fetched_state(self, bitwarden: Any) -> None:
        bitwarden(secrets=_secrets())
        provider = SecretsManagerProvider()
        provider.fetch(SECRET_ID)
        assert _SECRET not in repr(vars(provider))


class TestTheEntryPointContract:
    def test_the_identifier_matches_the_annotation_scheme(self) -> None:
        assert SecretsManagerProvider().identifier() == "bws"

    def test_it_satisfies_the_protocol(self) -> None:
        from functualize._config.protocols import RemoteProvider

        assert isinstance(SecretsManagerProvider(), RemoteProvider)

    def test_is_ready_is_false_with_no_token(self) -> None:
        assert SecretsManagerProvider().is_ready() is False

    def test_is_ready_is_true_with_a_token(self, monkeypatch: Any) -> None:
        monkeypatch.setenv(ACCESS_TOKEN_VAR, "0.abc.def:ghi")
        assert SecretsManagerProvider().is_ready() is True

    def test_is_ready_makes_no_network_call(self, bitwarden: Any) -> None:
        """Readiness is asked per value; a round-trip each time is a fetch,
        not a check."""
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        SecretsManagerProvider().is_ready()
        assert auth.logins == []

    def test_a_bad_reference_fails_before_authenticating(self, bitwarden: Any) -> None:
        auth = FakeAuthClient()
        bitwarden(secrets=_secrets(), auth=auth)
        with pytest.raises(InvalidReferenceError):
            SecretsManagerProvider().fetch("K?porject=x")
        assert auth.logins == []

    def test_bws_provider_remains_read_only(self) -> None:
        from functualize._config.protocols import RemoteProvider

        provider = SecretsManagerProvider()
        assert isinstance(provider, RemoteProvider)
        for method in ("current", "store", "create"):
            assert not hasattr(provider, method)


class TestProjectNamesAndDecoding:
    """`?project=<name>` resolution and percent-decoding against fake_sdk."""

    def test_project_name_resolves_via_fake_sdk(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Project, Secret

        token = "0.project-name.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(SECRET_ID, "DB_PASSWORD", _SECRET, project_ids=(PROJECT_A,)),
                Secret(
                    OTHER_ID, "DB_PASSWORD", "other-value", project_ids=(PROJECT_B,)
                ),
            ],
            projects=[
                Project(PROJECT_A, "Team/Prod"),
                Project(PROJECT_B, "Staging"),
            ],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate():
            assert (
                SecretsManagerProvider().fetch("DB_PASSWORD?project=Team%2FProd")
                == _SECRET
            )
            assert any(c["call"] == "projects_list" for c in bws.calls())

    def test_project_uuid_does_not_list_projects(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Project, Secret

        token = "0.project-uuid.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(SECRET_ID, "DB_PASSWORD", _SECRET, project_ids=(PROJECT_A,))
            ],
            projects=[Project(PROJECT_A, "Prod")],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate():
            assert (
                SecretsManagerProvider().fetch(f"DB_PASSWORD?project={PROJECT_A}")
                == _SECRET
            )
            assert not any(c["call"] == "projects_list" for c in bws.calls())

    def test_duplicate_project_name_raises_ambiguous_with_ids(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Project, Secret

        token = "0.dup-project.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(SECRET_ID, "DB_PASSWORD", _SECRET, project_ids=(PROJECT_A,))
            ],
            projects=[
                Project(PROJECT_A, "shared"),
                Project(PROJECT_B, "shared"),
            ],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate(), pytest.raises(AmbiguousKeyError) as exc:
            SecretsManagerProvider().fetch("DB_PASSWORD?project=shared")
        assert PROJECT_A in str(exc.value)
        assert PROJECT_B in str(exc.value)
        assert _SECRET not in str(exc.value)

    def test_unknown_project_name_raises_not_found(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Project, Secret

        token = "0.missing-project.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(SECRET_ID, "DB_PASSWORD", _SECRET, project_ids=(PROJECT_A,))
            ],
            projects=[Project(PROJECT_A, "Prod")],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate(), pytest.raises(SecretNotFoundError, match="Nope"):
            SecretsManagerProvider().fetch("DB_PASSWORD?project=Nope")

    def test_percent_decoded_secret_name_and_hint(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Secret

        token = "0.decode.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(SECRET_ID, "API/100%", _SECRET),
                Secret(OTHER_ID, "RAW%5FKEY", "raw-value"),
            ],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate():
            assert SecretsManagerProvider().fetch("API%2F100%25") == _SECRET
            with pytest.raises(SecretNotFoundError, match="%25"):
                SecretsManagerProvider().fetch("RAW%5FKEY")

    def test_padded_project_name_matches_exact_not_trimmed(
        self, tmp_path: Any, monkeypatch: Any
    ) -> None:
        from tests._harness.fake_bws import FakeBws, Project, Secret

        token = "0.padded-project.test-token"  # gitleaks:allow
        bws = FakeBws(root=tmp_path)
        bws.add_account(
            token,
            ORG,
            secrets=[
                Secret(
                    SECRET_ID, "DB_PASSWORD", "unpadded-val", project_ids=(PROJECT_A,)
                ),
                Secret(OTHER_ID, "DB_PASSWORD", "padded-val", project_ids=(PROJECT_B,)),
            ],
            projects=[
                Project(PROJECT_A, "Ops"),
                Project(PROJECT_B, " Ops "),
            ],
        )
        monkeypatch.setenv("BWS_ACCESS_TOKEN", token)
        monkeypatch.setenv("BWS_ORGANIZATION_ID", ORG)

        with bws.activate():
            assert SecretsManagerProvider().fetch("DB_PASSWORD?project=%20Ops%20") == (
                "padded-val"
            )
            assert SecretsManagerProvider().fetch("DB_PASSWORD?project=Ops") == (
                "unpadded-val"
            )
