"""A fake OS keyring for testing what a project does with each keyring state.

The vault key can come from ``$FUNCTUALIZE_VAULT_KEY`` or from the OS keyring,
and a keyring can be unlocked, locked, empty or missing — each of which a run
answers differently. :class:`FakeKeyring` puts a test in charge of that state
without touching the machine's real keyring, which a test must never unlock,
lock or prompt on.

It stands in for the Secret Service (the Linux keyring): the real ``keyring``
backend and functualize's real keyring adapter run unchanged on top of it, so
what a test observes is what a user's run would do. Usage::

    keyring = FakeKeyring(tmp_path / "keyring", state="locked", key=key_hex)

    # A `func` child process:
    subprocess.run(["func", "deploy"], env={**os.environ, **keyring.env()})

    # This process (an embedding FunctualizeApp):
    with keyring.activate():
        app.run("deploy")

    assert "unlock" not in keyring.calls()   # a run never asked for an unlock

Requires the ``keychain`` extra (``functualize[keychain]``). Linux only: on macOS
and Windows functualize reads the platform's own keyring through a different
adapter, so a Secret Service fake would test nothing a user runs there.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["FakeKeyring", "FakeKeyringState"]

FakeKeyringState = Literal["unlocked", "locked", "empty", "absent", "raises"]
"""``unlocked`` and ``locked`` hold ``key``; ``empty`` is unlocked and holds
nothing; ``absent`` has no Secret Service at all; ``raises`` fails any process
that touches it — for runs that must never reach the keyring."""

_UnlockAnswer = Literal["accept", "cancel"]
_HOLDS_A_KEY: frozenset[str] = frozenset({"unlocked", "locked"})

_SHIM = (
    "import sys\n"
    "from functualize.testing import _secretstorage as _fake\n"
    "sys.modules[__name__] = _fake\n"
    "sys.modules[__name__ + '.exceptions'] = _fake.exceptions\n"
)

_SECRET_SERVICE_BACKEND = "keyring.backends.SecretService.Keyring"

_MISSING = object()

#: A session-bus address nothing listens on.
_NO_BUS = "unix:path=/nonexistent/functualize-fake-keyring-has-no-bus"

# The stand-in's own configuration names. Spelled here rather than imported
# from `_secretstorage`, because importing that module *is* a recorded touch
# ("import"), and `import functualize.testing` must not be one.
_MODE_VAR = "FUNCTUALIZE_FAKE_KEYRING_MODE"
_UNLOCK_VAR = "FUNCTUALIZE_FAKE_KEYRING_UNLOCK"
_STATE_VAR = "FUNCTUALIZE_FAKE_KEYRING_STATE"
_CALLS_VAR = "FUNCTUALIZE_FAKE_KEYRING_CALLS"


class FakeKeyring:
    """A Secret Service a test configures, shared by every process of one test.

    Args:
        root: A scratch directory the fake owns: the shim package, the shared
            state file and the call log live here.
        state: What the keyring holds when the test starts.
        key: The stored vault key (hex). Required for ``unlocked`` and
            ``locked``; ignored otherwise.
        unlock: The answer a person gives when a run asks to unlock.

    Raises:
        RuntimeError: On macOS or Windows, where functualize does not read the
            Secret Service.
        ValueError: An unknown state or answer, or a missing ``key``.
    """

    def __init__(
        self,
        root: Path,
        *,
        state: FakeKeyringState = "unlocked",
        key: str | None = None,
        unlock: _UnlockAnswer = "accept",
    ) -> None:
        if sys.platform in ("darwin", "win32"):
            msg = (
                f"FakeKeyring stands in for the Linux Secret Service; on "
                f"{sys.platform} functualize reads the platform keyring through a "
                f"different adapter, so this fake would test nothing a user runs."
            )
            raise RuntimeError(msg)
        if state not in get_args(FakeKeyringState):
            msg = f"Unknown keyring state {state!r}; use one of {get_args(FakeKeyringState)}."
            raise ValueError(msg)
        if unlock not in get_args(_UnlockAnswer):
            msg = f"Unknown unlock answer {unlock!r}; use 'accept' or 'cancel'."
            raise ValueError(msg)
        if state in _HOLDS_A_KEY and not key:
            msg = f"A {state!r} keyring holds a key: pass key=<hex>."
            raise ValueError(msg)

        self._root = Path(root)
        self._state = state
        self._unlock = unlock
        shim = self._root / "site" / "secretstorage"
        shim.mkdir(parents=True, exist_ok=True)
        (shim / "__init__.py").write_text(_SHIM, encoding="utf-8")
        self._state_file.write_text(
            json.dumps(
                {
                    "locked": state == "locked",
                    "secret": key if state in _HOLDS_A_KEY else None,
                }
            ),
            encoding="utf-8",
        )
        self._calls_file.write_text("", encoding="utf-8")

    @property
    def _state_file(self) -> Path:
        return self._root / "state.json"

    @property
    def _calls_file(self) -> Path:
        return self._root / "calls.log"

    def _fake_vars(self) -> dict[str, str]:
        return {
            # Defence in depth: if the shim ever fails to load, the real
            # `secretstorage` would connect to the session bus the test
            # inherited — the developer's real keyring. Point it nowhere.
            "DBUS_SESSION_BUS_ADDRESS": _NO_BUS,
            "PYTHON_KEYRING_BACKEND": _SECRET_SERVICE_BACKEND,
            _MODE_VAR: self._state,
            _UNLOCK_VAR: self._unlock,
            _STATE_VAR: str(self._state_file),
            _CALLS_VAR: str(self._calls_file),
        }

    def env(self) -> dict[str, str]:
        """The variables that make a child process use this keyring.

        Merge them over the child's environment. ``PYTHONPATH`` puts the shim
        first and keeps whatever the current process already had after it.
        """
        existing = os.environ.get("PYTHONPATH", "")
        pythonpath = os.pathsep.join(
            p for p in (str(self._root / "site"), existing) if p
        )
        return {**self._fake_vars(), "PYTHONPATH": pythonpath}

    @contextmanager
    def activate(self) -> Iterator[None]:
        """Make the current process use this keyring until the block exits.

        Runs the backend selection a fresh process runs — ``keyring`` loading
        the backend ``PYTHON_KEYRING_BACKEND`` names and checking that it is
        viable — so an ``absent`` or ``raises`` keyring is no keyring here
        exactly as it is in a child. Restores the environment,
        ``sys.modules``, the Secret Service backend's module globals and the
        cached ``keyring`` backend on exit, whatever the block raised.
        """
        import keyring.core as keyring_core
        from keyring.backends import SecretService, fail

        from functualize.testing import _secretstorage

        names = ("secretstorage", "secretstorage.exceptions")
        saved_modules = {name: sys.modules.get(name) for name in names}
        backend_globals = ("secretstorage", "exceptions")
        saved_globals = {
            name: getattr(SecretService, name, _MISSING) for name in backend_globals
        }
        variables = self._fake_vars()
        saved_env = {name: os.environ.get(name) for name in variables}
        # Read, never `get_keyring()`: that initialises a backend when none is
        # cached yet, which on a workstation probes the real keyring.
        saved_backend = keyring_core._keyring_backend
        try:
            os.environ.update(variables)
            sys.modules["secretstorage"] = _secretstorage
            sys.modules["secretstorage.exceptions"] = _secretstorage.exceptions
            # The backend module bound `secretstorage` when it was imported.
            SecretService.secretstorage = _secretstorage  # type: ignore[attr-defined]
            SecretService.exceptions = _secretstorage.exceptions  # type: ignore[attr-defined]
            try:
                keyring_core.init_backend()
            except Exception:  # noqa: BLE001 - not viable: a fresh process gets no keyring
                keyring_core.set_keyring(fail.Keyring())  # type: ignore[no-untyped-call]
            yield
        finally:
            keyring_core._keyring_backend = saved_backend
            for name, value in saved_globals.items():
                if value is _MISSING:
                    if hasattr(SecretService, name):
                        delattr(SecretService, name)
                else:
                    setattr(SecretService, name, value)
            for name, module in saved_modules.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
            for name, value in saved_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def calls(self) -> list[str]:
        """Every touch so far, in order: ``import`` (a child process loaded
        the fake), ``dbus_init``, ``get_secret``, ``unlock`` (a prompt was
        requested)."""
        return self._calls_file.read_text(encoding="utf-8").split()

    @property
    def locked(self) -> bool:
        """Whether the keyring is locked now — after any unlock a run made."""
        return bool(json.loads(self._state_file.read_text(encoding="utf-8"))["locked"])

    @property
    def stored_key(self) -> str | None:
        """The vault key the keyring holds now — ``None`` when it holds none.

        Read from the state every process of the test shares, so it is what a
        run left behind, an unlock included. Read-only: the fake serves the key
        it was built with and never accepts a new one.
        """
        state = json.loads(self._state_file.read_text(encoding="utf-8"))
        stored: str | None = state["secret"]
        return stored
