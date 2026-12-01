"""Building and authenticating the Bitwarden Secrets Manager client.

Configuration, all from the environment
---------------------------------------

Everything this provider needs comes from environment variables:

``BWS_ACCESS_TOKEN``
    The machine-account access token. Canonical: this is the variable the real
    ``bws`` CLI reads.

``BWS_ORGANIZATION_ID``
    Needed only to resolve a secret by key name. The uuid form does not use it.

``BWS_API_URL`` / ``BWS_IDENTITY_URL``
    **This plugin's own names**, defaulting to Bitwarden's cloud. The ``bws``
    CLI has no environment variable for these — it uses ``bws config`` and a
    ``--server-url`` flag — so there was no canonical name to adopt. Stated
    plainly because inventing a ``BWS_``-prefixed variable that Bitwarden does
    not define is exactly the kind of thing a reader will otherwise assume is
    official.

The state file is off
---------------------

``login_access_token`` accepts a path where the SDK persists auth state. It is
left at ``None``, so nothing touches the disk: the vault holds resolved values,
and a credential is not one.

No module state
---------------

This module builds and authenticates a client; it keeps none. The provider
instance owns the client it built, keyed by the identity it was built for
(:func:`client_identity` — the token and both endpoints), so one sync
authenticates once, and a token changed within one process authenticates again
instead of quietly answering from the previous account. A module-level cache
did exactly that before: it ignored which token had built it.

The trap this module exists to close
------------------------------------

The SDK reports failure in two shapes. ``bitwarden-sdk`` 2.x — every version
this plugin accepts — raises a bare ``Exception`` for a rejected or malformed
token, an unreachable server, and a refused request alike. Earlier releases
returned a wrapper instead::

    ResponseForSecretResponse(success=False, data=None, error_message="...")

A bare ``Exception`` escaping reaches the sync report as ``bws: Exception
during fetch`` — a refusal with no name and no fix. An unchecked wrapper is
worse: ``response.data.value`` is an ``AttributeError`` at best, and a ``None``
written into the vault at worst. So every SDK call goes through
:func:`request` (or, for the login, :func:`build_client`), which turns either
shape into this plugin's own exception, with the access token scrubbed from
the SDK's message and the SDK's exception, whose frames hold the token,
dropped from the chain.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from functualize_secrets_bitwarden._reference import BwsReference

__all__ = [
    "BitwardenAuthError",
    "BitwardenRequestError",
    "MissingOrganizationError",
    "build_client",
    "client_identity",
    "organization_for",
    "request",
    "unwrap",
]

ACCESS_TOKEN_VAR = "BWS_ACCESS_TOKEN"
ORGANIZATION_VAR = "BWS_ORGANIZATION_ID"

_DEFAULT_API_URL = "https://api.bitwarden.com"
_DEFAULT_IDENTITY_URL = "https://identity.bitwarden.com"


class BitwardenAuthError(RuntimeError):
    """No access token, or the token was rejected."""


class BitwardenRequestError(RuntimeError):
    """The SDK reported a failed call.

    Carries the SDK's own ``error_message``, which describes the request and
    never the secret.
    """


class MissingOrganizationError(RuntimeError):
    """A key-name reference was used with no organization to search."""


#: Who a client authenticates as, and where: (access token, API URL, identity URL).
ClientIdentity = tuple[str, str, str]


def client_identity() -> ClientIdentity:
    """The identity the environment names now.

    Raises:
        BitwardenAuthError: ``$BWS_ACCESS_TOKEN`` is unset.
    """
    token = os.environ.get(ACCESS_TOKEN_VAR)
    if not token:
        raise BitwardenAuthError(
            f"${ACCESS_TOKEN_VAR} is not set. Create a machine account "
            f"access token in Bitwarden Secrets Manager and export it."
        )
    return (
        token,
        os.environ.get("BWS_API_URL", _DEFAULT_API_URL),
        os.environ.get("BWS_IDENTITY_URL", _DEFAULT_IDENTITY_URL),
    )


def _sdk() -> Any:
    """The SDK, imported on first use only: installing this plugin must not
    load a Rust extension into every ``func`` boot."""
    import bitwarden_sdk  # type: ignore[import-untyped]  # the SDK ships no py.typed

    return bitwarden_sdk


def _settings(
    api_url: str | None = None, identity_url: str | None = None
) -> dict[str, str]:
    return {
        "apiUrl": api_url or os.environ.get("BWS_API_URL", _DEFAULT_API_URL),
        "identityUrl": identity_url
        or os.environ.get("BWS_IDENTITY_URL", _DEFAULT_IDENTITY_URL),
        "deviceType": _sdk().DeviceType.SDK,
        "userAgent": "functualize",
    }


def build_client(identity: ClientIdentity) -> Any:
    """Build a client and authenticate it as ``identity``. Holds nothing.

    Raises:
        BitwardenAuthError: The service rejected the token.
    """
    token, api_url, identity_url = identity
    sdk = _sdk()
    client = sdk.BitwardenClient(
        sdk.client_settings_from_dict(_settings(api_url, identity_url))
    )
    # state_file stays None: nothing this plugin holds should outlive the
    # process, and an auth-state file on disk is a credential at rest.
    reason: str | None = None
    try:
        response = client.auth().login_access_token(token, None)
    except Exception as raised:  # noqa: BLE001 - the SDK raises a bare Exception
        reason = _scrubbed(raised, token)
    else:
        if not getattr(response, "success", False):
            reason = _scrubbed(
                getattr(response, "error_message", None) or "no reason given", token
            )
    if reason is not None:
        raise BitwardenAuthError(
            f"Bitwarden did not accept ${ACCESS_TOKEN_VAR}: {reason}"
        )
    return client


def organization_for(ref: BwsReference) -> str:
    """The organization to search for a key-name reference.

    Raises:
        MissingOrganizationError: Neither the annotation nor the environment
            says which organization to search.
    """
    organization = ref.organization or os.environ.get(ORGANIZATION_VAR)
    if not organization:
        raise MissingOrganizationError(
            f"Resolving {ref.label!r} by key name needs an organization. "
            f"Set ${ORGANIZATION_VAR}, add '?organization=<uuid>' to the "
            f"annotation, or address the secret by its uuid instead."
        )
    return organization


def _scrubbed(message: object, token: str | None = None) -> str:
    """The SDK's message, with the access token removed should it ever echo it."""
    text = str(message)
    for secret in (token, os.environ.get(ACCESS_TOKEN_VAR)):
        if secret:
            text = text.replace(secret, "<token>")
    return text


def request(call: Callable[[], Any], what: str) -> Any:
    """Make one SDK call and return its payload, whichever way the SDK fails.

    Args:
        call: The SDK call, e.g. ``lambda: client.secrets().get(secret_id)``.
        what: What was being fetched, for the error message.

    Returns:
        The response's payload.

    Raises:
        BitwardenRequestError: The SDK raised, reported failure, or returned
            no payload.
    """
    reason: str | None = None
    try:
        response = call()
    except Exception as raised:  # noqa: BLE001 - the SDK raises a bare Exception
        reason = _scrubbed(raised)
    if reason is not None:
        # Raised outside the handler: the SDK's exception, whose frames hold
        # the client and its token, is not chained onto this one.
        raise BitwardenRequestError(f"Bitwarden could not return {what}: {reason}")
    return unwrap(response, what)


def unwrap(response: Any, what: str) -> Any:
    """Return a successful response's payload, or raise.

    The wrapper half of :func:`request`: an SDK that reports failure in its
    return value. Skipping it once puts a ``None`` in the vault and a job
    reads nothing where it expected a secret.

    Args:
        response: A ``ResponseFor…`` wrapper.
        what: What was being fetched, for the error message.

    Returns:
        ``response.data``.

    Raises:
        BitwardenRequestError: The call failed, or succeeded with no payload.
    """
    if not getattr(response, "success", False):
        reason = getattr(response, "error_message", None) or "no reason given"
        raise BitwardenRequestError(
            f"Bitwarden could not return {what}: {_scrubbed(reason)}"
        )
    data = getattr(response, "data", None)
    if data is None:
        # `success=True, data=None` should not happen. If it ever does, the
        # alternative to raising is writing None into the vault.
        raise BitwardenRequestError(
            f"Bitwarden reported success but returned nothing for {what}."
        )
    return data
