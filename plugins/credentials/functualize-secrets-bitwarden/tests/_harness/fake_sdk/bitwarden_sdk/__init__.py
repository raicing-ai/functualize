"""A stand-in ``bitwarden_sdk``, loaded **as** ``bitwarden_sdk``.

The Secrets Manager provider's only transport is Bitwarden's SDK, a Rust
extension that talks to bitwarden.com. Secrets Manager has no self-hostable
implementation, so CI fakes it — here, at the library boundary, so the real
provider code (``_client.build_client``, ``unwrap``, the key lookup) runs
unchanged on top. It is a package on disk rather than a monkeypatch so it also
stands in inside a ``func`` child process (``PYTHONPATH``).

Configured entirely by files named in the environment, because a child reads
them at import:

``FUNCTUALIZE_FAKE_BWS_STATE``
    JSON: ``{"accounts": {<token>: {"organization": <uuid>, "secrets":
    [{"id", "key", "value", "project_ids"}]}}, "get_failure": str|null,
    "list_failure": str|null, "raises": bool}``. A token not in ``accounts``
    fails login.
``FUNCTUALIZE_FAKE_BWS_CALLS``
    JSON lines, one per call: ``settings`` (the dict the plugin built),
    ``login`` (a sha256 fingerprint of the token — never the token),
    ``get`` and ``list``.

Fails in either of the real SDK's two shapes. With ``"raises": true`` — what
``bitwarden-sdk`` 2.x does, and the default of
:class:`tests._harness.fake_bws.FakeBws` — every failure is a bare
``Exception``. With ``false`` it is reported in the return value,
``success=False``, as earlier releases did. The provider must name both.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STATE_VAR = "FUNCTUALIZE_FAKE_BWS_STATE"
CALLS_VAR = "FUNCTUALIZE_FAKE_BWS_CALLS"


def fingerprint(token: str) -> str:
    """What the call log records instead of a token."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def _record(call: str, **detail: Any) -> None:
    path = os.environ.get(CALLS_VAR)
    if path:
        with Path(path).open("a", encoding="utf-8") as log:
            log.write(json.dumps({"call": call, **detail}) + "\n")


def _state() -> dict[str, Any]:
    return dict(json.loads(Path(os.environ[STATE_VAR]).read_text(encoding="utf-8")))


class DeviceType:
    SDK = "SDK"


def client_settings_from_dict(settings: dict[str, Any]) -> dict[str, Any]:
    _record(
        "settings",
        apiUrl=settings.get("apiUrl"),
        identityUrl=settings.get("identityUrl"),
        deviceType=str(settings.get("deviceType")),
    )
    return dict(settings)


@dataclass
class _Response:
    success: bool = True
    data: Any = None
    error_message: str | None = None


@dataclass
class _Secret:
    id: str
    key: str
    value: str
    organization_id: str
    project_id: str | None = None
    note: str | None = None


@dataclass
class _Identifier:
    id: str
    key: str
    organization_id: str
    project_ids: list[str] = field(default_factory=list)


@dataclass
class _Identifiers:
    data: list[_Identifier]


@dataclass
class _Project:
    id: str
    name: str
    organization_id: str


@dataclass
class _Projects:
    data: list[_Project]


def _failed(message: str) -> _Response:
    """Fail the way the configured SDK shape fails."""
    if _state().get("raises"):
        raise Exception(message)  # noqa: TRY002 - exactly what the real SDK raises
    return _Response(success=False, error_message=message)


class _Auth:
    def __init__(self, client: BitwardenClient) -> None:
        self._client = client

    def login_access_token(self, token: str, state_file: Any = None) -> _Response:
        _record("login", token=fingerprint(token), state_file=state_file)
        account = _state()["accounts"].get(token)
        if account is None:
            return _failed("Invalid access token")
        self._client._account = account
        return _Response(data=object())


class _Secrets:
    def __init__(self, client: BitwardenClient) -> None:
        self._client = client

    def _account(self) -> dict[str, Any]:
        account = self._client._account
        if account is None:
            msg = "the fake SDK was used before login, which the real one refuses"
            raise AssertionError(msg)
        return account

    def get(self, secret_id: str) -> _Response:
        _record("get", id=secret_id)
        failure = _state().get("get_failure")
        if failure:
            return _failed(failure)
        account = self._account()
        for secret in account["secrets"]:
            if secret["id"] == secret_id:
                projects = secret.get("project_ids") or []
                return _Response(
                    data=_Secret(
                        id=secret["id"],
                        key=secret["key"],
                        value=secret["value"],
                        organization_id=account["organization"],
                        project_id=projects[0] if projects else None,
                    )
                )
        return _failed(f"404 Not Found: {secret_id}")

    def list(self, organization_id: str) -> _Response:
        _record("list", organization=organization_id)
        failure = _state().get("list_failure")
        if failure:
            return _failed(failure)
        account = self._account()
        if organization_id != account["organization"]:
            return _failed("403 Forbidden: the machine account is not a member")
        return _Response(
            data=_Identifiers(
                [
                    _Identifier(
                        id=s["id"],
                        key=s["key"],
                        organization_id=account["organization"],
                        project_ids=list(s.get("project_ids") or []),
                    )
                    for s in account["secrets"]
                ]
            )
        )


class _ProjectsClient:
    def __init__(self, client: BitwardenClient) -> None:
        self._client = client

    def _account(self) -> dict[str, Any]:
        account = self._client._account
        if account is None:
            msg = "the fake SDK was used before login, which the real one refuses"
            raise AssertionError(msg)
        return account

    def list(self, organization_id: str) -> _Response:
        _record("projects_list", organization=organization_id)
        failure = _state().get("projects_list_failure")
        if failure:
            return _failed(failure)
        account = self._account()
        if organization_id != account["organization"]:
            return _failed("403 Forbidden: the machine account is not a member")
        return _Response(
            data=_Projects(
                [
                    _Project(
                        id=p["id"],
                        name=p["name"],
                        organization_id=account["organization"],
                    )
                    for p in account.get("projects", [])
                ]
            )
        )


class BitwardenClient:
    def __init__(self, settings: Any = None) -> None:
        self._account: dict[str, Any] | None = None

    def auth(self) -> _Auth:
        return _Auth(self)

    def secrets(self) -> _Secrets:
        return _Secrets(self)

    def projects(self) -> _ProjectsClient:
        return _ProjectsClient(self)
