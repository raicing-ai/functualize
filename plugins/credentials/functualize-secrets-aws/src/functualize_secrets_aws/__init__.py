"""AWS remote configuration providers for functualize.

Two providers over one grammar:

* ``aws-sm`` — Secrets Manager (:class:`SecretsManagerProvider`)
* ``aws-ssm`` — SSM Parameter Store, including ``SecureString``
  (:class:`ParameterStoreProvider`)

Both are registered through the ``functualize.remote_providers`` entry-point
group, which is what ``remote_first()`` refuses to boot without. They are
consulted by ``func builtin vault sync``, not during job execution: a run reads
the project's encrypted local vault and never touches the network (ADR-016).

Readiness, and where failures are reported
-------------------------------------------

One config file may need different accounts, roles or profiles for different
values, so credentials are resolved per value, from the reference's own
``profile``/``role``/``region`` or else the ambient boto3 chain. Whether a
value's credentials work is therefore only knowable per value, at fetch time.
``is_ready`` answers the one thing it can know without a reference: whether the
AWS SDK is installed, so a fetch can be attempted at all. Every credential
problem then surfaces from ``fetch`` as its own named exception
(``CredentialsNotFoundError``, ``SsoSessionExpiredError``, …), which is what
``vault sync`` shows the user. A ``False`` here would instead collapse them all
into core's single "not ready" reason, and would wrongly skip a value whose own
``?profile=`` has credentials while the ambient chain has none.
"""

from __future__ import annotations

from importlib.util import find_spec
from typing import TYPE_CHECKING, Any

from functualize_secrets_aws._errors import (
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
    translate,
)
from functualize_secrets_aws._reference import (
    HONOURED_KEYS,
    AwsReference,
    parse_reference,
)
from functualize_secrets_aws._session import SessionResolver

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "HONOURED_KEYS",
    "AccessDeniedError",
    "AccountMismatchError",
    "AwsReference",
    "BinarySecretError",
    "CredentialsNotFoundError",
    "EndpointUnreachableError",
    "InvalidReferenceError",
    "ParameterStoreProvider",
    "RegionNotSetError",
    "SecretNotFoundError",
    "SecretsManagerProvider",
    "SsoSessionExpiredError",
    "UnknownOverrideError",
    "parse_reference",
]


class _AwsProvider:
    """Shared behaviour: parse, build a client, fetch, never log the value."""

    #: Overridden by each subclass; also the entry-point key.
    _identifier = ""
    #: The boto3 service name this provider talks to.
    _service = ""

    def identifier(self) -> str:
        return self._identifier

    def __init__(self) -> None:
        self._resolver = SessionResolver()

    def is_ready(self) -> bool:
        """Whether a fetch can be attempted: the AWS SDK is installed.

        Looks the package up without importing it, so asking costs nothing on
        boot. Credentials are judged per value by :meth:`fetch` (see the module
        docstring).
        """
        return find_spec("boto3") is not None

    def clear_credential_cache(self) -> None:
        """Drop this provider's cached role assumptions.

        For a long-lived process whose person behind a profile changed (for
        example ``aws sso login`` as someone else): the cache is keyed by
        ``(profile, role, region)``, which that does not change. Other
        providers, and other apps' providers, keep theirs.
        """
        self._resolver.clear()

    def fetch(self, reference: str) -> str:
        """Resolve one reference to its value.

        Args:
            reference: Everything after ``aws-sm://`` or ``aws-ssm://``,
                exactly as core passed it — opaque to core, parsed here.

        Returns:
            The value, as a string.

        Raises:
            InvalidReferenceError: The reference is malformed;
                ``UnknownOverrideError`` when it names an unknown override key.
            AccountMismatchError: ``account`` was asserted and does not match.
            SecretNotFoundError: The reference is valid and nothing is stored
                under it.
            BinarySecretError: The secret holds binary data.
            CredentialsNotFoundError, SsoSessionExpiredError,
            RegionNotSetError, EndpointUnreachableError, AccessDeniedError:
                The AWS SDK failed in that way; the original is chained.

            Any other AWS failure is raised as botocore's own exception.
        """
        ref = parse_reference(reference)
        try:
            return self._read(self._resolver.client(ref, self._service), ref)
        except Exception as exc:
            named = translate(exc, ref)
            if named is None:
                raise
            raise named from exc

    def _read(self, client: Any, ref: AwsReference) -> str:
        raise NotImplementedError


def _not_found(ref: AwsReference, what: str) -> SecretNotFoundError:
    # The reference is safe to render -- it names where a value lives and
    # carries no value (the same reasoning the vault's fall-through warning
    # rests on). The value itself never appears in an error.
    return SecretNotFoundError(f"No {what} named {ref.name!r} in AWS.")


def _guard_missing(
    client: Any,
    codes: tuple[str, ...],
    call: Callable[[], Any],
    ref: AwsReference,
    what: str,
) -> Any:
    """Run an AWS call, turning its 'not found' codes into one exception.

    Secrets Manager and Parameter Store spell absence differently
    (``ResourceNotFoundException`` vs ``ParameterNotFound``), and botocore
    builds those exception classes dynamically per client, so they are reached
    through ``client.exceptions`` rather than imported.
    """
    known = tuple(
        getattr(client.exceptions, code)
        for code in codes
        if hasattr(client.exceptions, code)
    )
    try:
        return call()
    except known as exc:
        raise _not_found(ref, what) from exc


class SecretsManagerProvider(_AwsProvider):
    """``aws-sm://<secret-id>[?...]`` — AWS Secrets Manager."""

    _identifier = "aws-sm"
    _service = "secretsmanager"

    def _read(self, client: Any, ref: AwsReference) -> str:
        response = _guard_missing(
            client,
            ("ResourceNotFoundException",),
            lambda: client.get_secret_value(SecretId=ref.name),
            ref,
            "secret",
        )
        if "SecretString" in response:
            return str(response["SecretString"])
        # A binary secret has no faithful string form, and guessing an encoding
        # would hand a job silently-wrong bytes.
        raise BinarySecretError(
            f"Secret {ref.name!r} holds binary data, which has no string form "
            f"a config value can carry."
        )


class ParameterStoreProvider(_AwsProvider):
    """``aws-ssm://<parameter-name>[?...]`` — SSM Parameter Store.

    ``WithDecryption`` is always on. It is ignored for ``String`` and
    ``StringList``, so there is no knob to get wrong, and a ``SecureString``
    read without it returns ciphertext — a value that would round-trip into the
    vault and reach a job looking exactly like a secret while being useless.
    """

    _identifier = "aws-ssm"
    _service = "ssm"

    def _read(self, client: Any, ref: AwsReference) -> str:
        response = _guard_missing(
            client,
            ("ParameterNotFound", "ParameterVersionNotFound"),
            lambda: client.get_parameter(Name=ref.name, WithDecryption=True),
            ref,
            "parameter",
        )
        return str(response["Parameter"]["Value"])
