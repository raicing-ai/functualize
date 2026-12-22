"""A stand-in for the ``secretstorage`` package: a Secret Service with no D-Bus.

Not imported by anything in functualize itself. :class:`FakeKeyring` makes a
process load it **as** ``secretstorage`` — through a two-line shim package on a
child's ``PYTHONPATH``, or by swapping ``sys.modules`` in the current process —
so ``keyring``'s real Secret Service backend and functualize's real Secret
Service adapter run end to end against a keyring the test controls.

Its whole configuration is the environment, because a ``func`` child process
must read it at import:

``FUNCTUALIZE_FAKE_KEYRING_MODE``
    ``unlocked``, ``locked``, ``empty`` (unlocked, nothing stored), ``absent``
    (no Secret Service on the bus) or ``raises`` (any touch fails the run).
``FUNCTUALIZE_FAKE_KEYRING_UNLOCK``
    The answer to an unlock prompt: ``accept`` (default) or ``cancel``.
``FUNCTUALIZE_FAKE_KEYRING_STATE``
    A JSON file holding ``{"locked": bool, "secret": str | null}``, shared by
    every process of one test, so an unlock in one is what the next one finds.
``FUNCTUALIZE_FAKE_KEYRING_CALLS``
    A file receiving one line per touch: ``import``, ``dbus_init``,
    ``get_secret``, ``unlock``.
"""

from __future__ import annotations

import json
import os
import types
from pathlib import Path
from typing import Any

__all__: list[str] = []  # nothing here is public API; FakeKeyring is

MODE_VAR = "FUNCTUALIZE_FAKE_KEYRING_MODE"
UNLOCK_VAR = "FUNCTUALIZE_FAKE_KEYRING_UNLOCK"
STATE_VAR = "FUNCTUALIZE_FAKE_KEYRING_STATE"
CALLS_VAR = "FUNCTUALIZE_FAKE_KEYRING_CALLS"

#: ``keyring``'s Secret Service backend refuses a ``secretstorage`` older than
#: 3.2; this is the version the stand-in claims to be.
__version_tuple__ = (3, 5, 0)

_DEFAULT = "/org/freedesktop/secrets/aliases/default"


def _record(what: str) -> None:
    path = os.environ.get(CALLS_VAR)
    if path:
        with Path(path).open("a", encoding="utf-8") as calls:
            calls.write(f"{what}\n")


_record("import")


class SecretStorageException(Exception):  # noqa: N818 - mirrors secretstorage
    """Base of every error the real package raises."""


class ItemNotFoundException(SecretStorageException):  # noqa: N818 - mirrors secretstorage
    """No such collection or item."""


class LockedException(SecretStorageException):  # noqa: N818 - mirrors secretstorage
    """The collection is locked."""


class SecretServiceNotAvailableException(SecretStorageException):  # noqa: N818 - mirrors secretstorage
    """No Secret Service is running on the session bus."""


#: ``secretstorage.exceptions``, which the real package exposes as a submodule.
exceptions = types.ModuleType("secretstorage.exceptions")
for _name in (
    "SecretStorageException",
    "ItemNotFoundException",
    "LockedException",
    "SecretServiceNotAvailableException",
):
    setattr(exceptions, _name, globals()[_name])


def _mode() -> str:
    return os.environ.get(MODE_VAR, "unlocked")


def _load() -> dict[str, Any]:
    return dict(json.loads(Path(os.environ[STATE_VAR]).read_text(encoding="utf-8")))


def _save(state: dict[str, Any]) -> None:
    Path(os.environ[STATE_VAR]).write_text(json.dumps(state), encoding="utf-8")


class _Connection:
    def close(self) -> None:
        pass

    def __enter__(self) -> _Connection:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def dbus_init() -> _Connection:
    _record("dbus_init")
    mode = _mode()
    if mode == "raises":
        msg = "the keyring was touched by a run that must not touch it"
        raise AssertionError(msg)
    if mode == "absent":
        msg = "no Secret Service on the bus"
        raise SecretServiceNotAvailableException(msg)
    return _Connection()


def check_service_availability(connection: object) -> bool:
    return _mode() != "absent"


class _Item:
    def get_secret(self) -> bytes:
        state = _load()
        if state["locked"]:
            msg = "Item is locked!"
            raise LockedException(msg)
        _record("get_secret")
        return str(state["secret"]).encode()

    def is_locked(self) -> bool:
        return bool(_load()["locked"])


class Collection:
    def __init__(self, connection: object, collection_path: str = _DEFAULT) -> None:
        if collection_path != _DEFAULT:
            raise ItemNotFoundException(collection_path)
        self.connection = connection

    def is_locked(self) -> bool:
        return bool(_load()["locked"])

    def search_items(self, attributes: dict[str, str]) -> Any:
        if _load()["secret"] is not None:
            yield _Item()

    def unlock(self) -> bool:
        """Return whether the prompt was dismissed, as ``secretstorage`` does."""
        _record("unlock")
        if os.environ.get(UNLOCK_VAR, "accept") == "cancel":
            return True
        state = _load()
        state["locked"] = False
        _save(state)
        return False


def get_default_collection(connection: object, session: object = None) -> Collection:
    return Collection(connection)
