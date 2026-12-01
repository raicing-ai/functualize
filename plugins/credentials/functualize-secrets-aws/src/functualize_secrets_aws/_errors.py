"""Every way a fetch can fail, one class each, and the table that maps AWS's.

Why a class per failure
-----------------------

``func builtin vault sync`` reports a failed entry as
``<provider>: <ExceptionClass> during fetch`` and deliberately never prints the
exception's text, which for a provider in general may carry credentials or a
response body. So under ``vault sync`` **the class name is the whole message**,
and two failures that share a class are indistinguishable to the user.
``InvalidReferenceError`` for a binary secret, or botocore's
``EndpointConnectionError`` for an unreachable emulator, read as nothing at all
next to a name that says what happened. The README's failure table maps each
name to its cause and remedy.

Each message still names the entry and the remedy, for callers that do read
the text (direct API use, the ``check_references`` example). A message is built
from the parsed reference and a fixed remedy only, never from AWS's response,
so it cannot carry a value or a credential.

This module imports nothing from the package and nothing from AWS's SDK.
:func:`translate` recognises botocore's exceptions by their qualified class
names along the raised exception's MRO, so the plugin needs no import of
``botocore``, a distribution it does not declare (it arrives through boto3).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from functualize_secrets_aws._reference import AwsReference

__all__ = [
    "AccessDeniedError",
    "AccountMismatchError",
    "BinarySecretError",
    "CredentialsNotFoundError",
    "EndpointUnreachableError",
    "InvalidReferenceError",
    "RegionNotSetError",
    "SecretNotFoundError",
    "SsoSessionExpiredError",
    "UnknownOverrideError",
    "translate",
]


class InvalidReferenceError(ValueError):
    """A reference this provider cannot make sense of.

    Raised at parse time, before any AWS call, so a typo costs a clear message
    rather than a confusing API error or — worse — a silent resolution under
    the wrong identity.
    """


class UnknownOverrideError(InvalidReferenceError):
    """The reference names an override key this provider does not honour.

    Its own class because it is the commonest typo (``?porfile=``) and the one
    whose silent acceptance would resolve the value under the wrong identity.
    """


class AccountMismatchError(RuntimeError):
    """The resolved identity is not in the account the reference asserted.

    Loud by design. The alternative — carrying on — means reading some *other*
    account's secret while the config file says which account was meant.
    """


class SecretNotFoundError(KeyError):
    """The reference parsed and the call succeeded, but nothing is there.

    Distinct from :class:`InvalidReferenceError` (the annotation is wrong) and
    from a connection failure (AWS could not be reached): this one means the
    annotation is right and the secret has not been created.
    """


class BinarySecretError(ValueError):
    """The secret holds ``SecretBinary``, which has no faithful string form.

    Not an :class:`InvalidReferenceError`: the reference is fine, the stored
    value is the problem. Guessing an encoding would hand a job silently wrong
    bytes.
    """


class CredentialsNotFoundError(RuntimeError):
    """No AWS credentials anywhere in the chain this entry resolves with."""


class SsoSessionExpiredError(RuntimeError):
    """The SSO login behind this entry's profile has expired or was never made."""


class RegionNotSetError(RuntimeError):
    """No region from the reference, the profile or the environment."""


class EndpointUnreachableError(ConnectionError):
    """The AWS (or emulator) endpoint could not be reached."""


class AccessDeniedError(PermissionError):
    """AWS refused the call for the identity this entry resolved to."""


def _where(ref: AwsReference) -> str:
    profile = f" (profile {ref.profile!r})" if ref.profile else ""
    return f"{ref.name!r}{profile}"


def _login_hint(ref: AwsReference) -> str:
    return f"aws sso login --profile {ref.profile}" if ref.profile else "aws sso login"


def translate(exc: BaseException, ref: AwsReference) -> Exception | None:
    """This plugin's named exception for an AWS SDK failure, or ``None``.

    ``None`` means "not one of ours to name": the caller re-raises the original,
    whose botocore class is then what ``vault sync`` shows.
    """
    kinds = {f"{cls.__module__}.{cls.__qualname__}" for cls in type(exc).__mro__}

    def is_a(*names: str) -> bool:
        return any(f"botocore.exceptions.{name}" in kinds for name in names)

    where = _where(ref)
    if is_a("SSOError", "TokenRetrievalError"):
        return SsoSessionExpiredError(
            f"The AWS SSO login used for {where} has expired or is missing. "
            f"Run `{_login_hint(ref)}`, then sync again."
        )
    if is_a("NoCredentialsError", "PartialCredentialsError"):
        return CredentialsNotFoundError(
            f"No AWS credentials were found for {where}. Set AWS_PROFILE, export "
            f"credentials, or add ?profile=<name> to the reference."
        )
    if is_a("NoRegionError"):
        return RegionNotSetError(
            f"No AWS region for {where}. Add ?region=<region> to the reference, "
            f"set AWS_REGION, or set a region in the profile."
        )
    if is_a("EndpointConnectionError", "ConnectTimeoutError"):
        return EndpointUnreachableError(
            f"Could not reach the AWS endpoint for {where}. Check the network, "
            f"AWS_ENDPOINT_URL if it is set, and the region."
        )
    if is_a("ClientError"):
        response = getattr(exc, "response", None) or {}
        code = str(response.get("Error", {}).get("Code", ""))
        if code.startswith("AccessDenied"):
            return AccessDeniedError(
                f"AWS refused access to {where} for the resolved identity. Grant "
                f"it read access (and kms:Decrypt for an encrypted value), or "
                f"choose another ?profile= or ?role=."
            )
    return None
