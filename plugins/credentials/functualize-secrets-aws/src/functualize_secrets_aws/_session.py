"""Turning a parsed reference into a boto3 client.

Three things happen here, in this order, and the order is the contract:

1. **Source identity.** ``profile`` selects a named profile; without it, the
   ambient boto3 chain applies unchanged.
2. **Role assumption.** ``role`` is assumed *from* whatever step 1 produced, so
   the two compose rather than conflict.
3. **Account assertion.** ``account`` is checked against the identity that
   actually resulted, after any assumption. Checking before step 2 would
   assert the wrong thing.

Where the temporary credentials live
------------------------------------

In memory, in one :class:`SessionResolver` per provider object, for that
object's life. They are never written to disk and they never enter the vault:
the vault holds resolved *values*, and a credential is not one. Structurally
this is guaranteed by the seam rather than by care — the vault is filled from
what ``fetch()`` returns, and ``fetch()`` returns the secret string.

The cache is keyed by ``(profile, role, region)`` and honoured until five
minutes before expiry, so a sync fetching thirty secrets under one role calls
STS once rather than thirty times. It belongs to the provider, not to the
module: core builds one provider per app, so two apps in one process never share
assumed credentials, and clearing one provider's cache leaves every other's
alone (``.spec/CONSTITUTION.md`` forbids module-level mutable state).

Why boto3 is imported late
--------------------------

Core loads every remote-provider entry point on every boot, including
``func --help`` in a project that never declared a secret. Importing boto3 at
module load cost every such command 150-250 ms against a 50 ms plugin budget
(``contributor/reference/performance.md``). It is imported on the first
:meth:`SessionResolver.resolve`, which only ``vault sync`` reaches.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from functualize_secrets_aws._errors import AccountMismatchError

if TYPE_CHECKING:
    from functualize_secrets_aws._reference import AwsReference

__all__ = ["SessionResolver"]

#: Re-assume this long before the credentials actually expire, so a long sync
#: cannot start a fetch with credentials that die mid-call.
_EXPIRY_MARGIN = timedelta(minutes=5)

_SESSION_NAME = "functualize-config-sync"

_IdentityKey = tuple[str | None, str | None, str | None]


def _boto3() -> Any:
    """The one place boto3 is imported. botocore ships no type stubs."""
    import boto3  # type: ignore[import-untyped]

    return boto3


@dataclass(frozen=True)
class _Assumed:
    credentials: dict[str, Any]
    expires_at: datetime

    @property
    def usable(self) -> bool:
        return datetime.now(UTC) + _EXPIRY_MARGIN < self.expires_at


class SessionResolver:
    """Builds sessions for references, caching role assumptions per instance."""

    def __init__(self) -> None:
        self._assumed: dict[_IdentityKey, _Assumed] = {}
        self._lock = threading.Lock()

    def clear(self) -> None:
        """Drop this resolver's cached assumptions, and only this resolver's."""
        with self._lock:
            self._assumed.clear()

    def resolve(self, ref: AwsReference) -> Any:
        """Build the session this reference's credentials describe.

        Returns:
            A ``boto3.Session`` carrying the source identity, or the assumed
            role's temporary credentials when ``role`` is set.

        Raises:
            AccountMismatchError: ``account`` was asserted and does not match.
        """
        boto3 = _boto3()
        base = _base_session(boto3, ref)
        session = base

        if ref.role is not None:
            key = ref.identity_key
            with self._lock:
                cached = self._assumed.get(key)
                if cached is None or not cached.usable:
                    cached = _assume(ref, base)
                    self._assumed[key] = cached
            session = boto3.Session(
                region_name=ref.region or base.region_name, **cached.credentials
            )

        if ref.account is not None:
            _assert_account(session, ref)

        return session

    def client(self, ref: AwsReference, service: str) -> Any:
        """A client for ``service``, built for this reference's identity.

        ``AWS_ENDPOINT_URL`` is honoured by botocore itself, which is what lets
        the integration tests point at a local emulator without this plugin
        knowing anything about one.
        """
        return self.resolve(ref).client(service)


def _base_session(boto3: Any, ref: AwsReference) -> Any:
    """Step 1: the source identity, before any role is assumed."""
    kwargs: dict[str, Any] = {}
    if ref.profile is not None:
        kwargs["profile_name"] = ref.profile
    if ref.region is not None:
        kwargs["region_name"] = ref.region
    return boto3.Session(**kwargs)


def _assume(ref: AwsReference, base: Any) -> _Assumed:
    sts = base.client("sts")
    response = sts.assume_role(RoleArn=ref.role, RoleSessionName=_SESSION_NAME)
    creds = response["Credentials"]
    return _Assumed(
        credentials={
            "aws_access_key_id": creds["AccessKeyId"],
            "aws_secret_access_key": creds["SecretAccessKey"],
            "aws_session_token": creds["SessionToken"],
        },
        expires_at=creds["Expiration"],
    )


def _assert_account(session: Any, ref: AwsReference) -> None:
    identity = session.client("sts").get_caller_identity()
    actual = identity.get("Account")
    if actual != ref.account:
        raise AccountMismatchError(
            f"Reference asserts account {ref.account}, but the resolved "
            f"identity is in account {actual} "
            f"(arn: {identity.get('Arn')}).\n"
            f"  reference: {ref.name!r}\n"
            f"Refusing rather than reading a different account's value."
        )
