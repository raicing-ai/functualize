"""One named class per failure, mapped from AWS's own (spec B8; contracts C1).

Under ``vault sync`` only the class name reaches the user, so these tests pin
the mapping from real botocore exception instances — not stand-ins — to the
plugin's classes, the classes' bases, and that a message names the entry and a
remedy while carrying nothing from AWS's response text.
"""

from __future__ import annotations

import functualize_secrets_aws as pkg
import pytest
from botocore import exceptions as bx
from functualize_secrets_aws import (
    AccessDeniedError,
    AccountMismatchError,
    BinarySecretError,
    CredentialsNotFoundError,
    EndpointUnreachableError,
    InvalidReferenceError,
    RegionNotSetError,
    SecretNotFoundError,
    SsoSessionExpiredError,
    UnknownOverrideError,
    parse_reference,
)
from functualize_secrets_aws._errors import translate

_LEAK = "AWS-RESPONSE-TEXT-SENTINEL"

REF = parse_reference("prod/db?profile=deploy")
BARE = parse_reference("prod/db")


def _client_error(code: str) -> bx.ClientError:
    return bx.ClientError(
        {"Error": {"Code": code, "Message": f"{code}: {_LEAK}"}}, "GetSecretValue"
    )


MAPPED = [
    (bx.NoCredentialsError(), CredentialsNotFoundError, "?profile="),
    (
        bx.PartialCredentialsError(provider="env", cred_var=_LEAK),
        CredentialsNotFoundError,
        "?profile=",
    ),
    (
        bx.UnauthorizedSSOTokenError(),
        SsoSessionExpiredError,
        "aws sso login --profile deploy",
    ),
    (bx.SSOTokenLoadError(error_msg=_LEAK), SsoSessionExpiredError, "aws sso login"),
    (
        bx.TokenRetrievalError(provider="sso", error_msg=_LEAK),
        SsoSessionExpiredError,
        "aws sso login",
    ),
    (bx.NoRegionError(), RegionNotSetError, "?region="),
    (
        bx.EndpointConnectionError(endpoint_url=f"http://{_LEAK}"),
        EndpointUnreachableError,
        "AWS_ENDPOINT_URL",
    ),
    (
        bx.ConnectTimeoutError(endpoint_url=f"http://{_LEAK}"),
        EndpointUnreachableError,
        "AWS_ENDPOINT_URL",
    ),
    (_client_error("AccessDeniedException"), AccessDeniedError, "?role="),
    (_client_error("AccessDenied"), AccessDeniedError, "?role="),
]


@pytest.mark.parametrize(
    ("aws", "ours", "remedy"),
    MAPPED,
    ids=[type(a).__name__ + ":" + o.__name__ for a, o, _ in MAPPED],
)
def test_each_aws_failure_gets_its_named_class(
    aws: Exception, ours: type[Exception], remedy: str
) -> None:
    translated = translate(aws, REF)

    assert type(translated) is ours
    message = str(translated)
    assert "'prod/db'" in message
    assert remedy in message
    assert _LEAK not in message


def test_the_sso_remedy_names_no_profile_when_none_was_given() -> None:
    translated = translate(bx.UnauthorizedSSOTokenError(), BARE)

    assert "`aws sso login`" in str(translated)


@pytest.mark.parametrize(
    "aws",
    [
        bx.ProfileNotFound(profile="nope"),
        _client_error("ThrottlingException"),
        ValueError("not an AWS error"),
    ],
    ids=["ProfileNotFound", "Throttling", "ValueError"],
)
def test_anything_else_is_left_to_botocore(aws: Exception) -> None:
    assert translate(aws, REF) is None


@pytest.mark.parametrize(
    ("cls", "base"),
    [
        (UnknownOverrideError, InvalidReferenceError),
        (InvalidReferenceError, ValueError),
        (BinarySecretError, ValueError),
        (AccountMismatchError, RuntimeError),
        (SecretNotFoundError, KeyError),
        (CredentialsNotFoundError, RuntimeError),
        (SsoSessionExpiredError, RuntimeError),
        (RegionNotSetError, RuntimeError),
        (EndpointUnreachableError, ConnectionError),
        (AccessDeniedError, PermissionError),
    ],
)
def test_the_bases(cls: type[Exception], base: type[Exception]) -> None:
    assert issubclass(cls, base)


def test_a_binary_secret_is_not_called_an_invalid_reference() -> None:
    assert not issubclass(BinarySecretError, InvalidReferenceError)


def test_an_unknown_override_raises_its_own_class() -> None:
    with pytest.raises(UnknownOverrideError, match="Did you mean 'profile'"):
        parse_reference("prod/db?porfile=deploy")


def test_every_plugin_exception_lives_in_one_module_and_is_public() -> None:
    classes = {
        name
        for name in pkg.__all__
        if isinstance(getattr(pkg, name), type)
        and issubclass(getattr(pkg, name), Exception)
    }

    assert len(classes) == 10
    assert {getattr(pkg, n).__module__ for n in classes} == {
        "functualize_secrets_aws._errors"
    }
