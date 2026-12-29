"""`functualize.testing.FakeKeyring` drives core's real keyring path, in a child and in-process.

Runs go through public core reads (`vault_key_state`, `vault_unlock`), so what is
pinned is what a project's own test would see: the real ``keyring`` Secret
Service backend and functualize's real adapter running on top of the fake.
Tests inspect the fake's public `stored_key` directly, never its private state file.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from functualize.testing import FakeKeyring

pytest.importorskip("keyring", reason="FakeKeyring needs the keyring extra")
pytestmark = pytest.mark.skipif(
    sys.platform in ("darwin", "win32"),
    reason="FakeKeyring stands in for the Linux Secret Service only",
)

_KEY = "5c" * 32

#: state → (vault_key_state status, key_stored)
_EXPECTED = {
    "unlocked": ("unlocked", True),
    "locked": ("locked", None),
    "empty": ("unlocked", False),
    "absent": ("no_keyring", None),
    "raises": ("no_keyring", None),
}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project with a vault file, so the key probe has something to open.

    `XDG_DATA_HOME` is pinned here so this process and every child agree on
    where that vault file is.
    """
    from functualize._config.vault_paths import vault_path_for_project

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    vault = vault_path_for_project(root)
    vault.parent.mkdir(parents=True, exist_ok=True)
    vault.touch()
    return root


def _child_env(tmp_path: Path, keyring: FakeKeyring) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("FUNCTUALIZE_", "XDG_", "PYTHON_KEYRING"))
    }
    env.update(
        HOME=str(tmp_path / "home"),
        XDG_DATA_HOME=str(tmp_path / "data"),
        XDG_CONFIG_HOME=str(tmp_path / "config"),
        XDG_CACHE_HOME=str(tmp_path / "cache"),
        XDG_STATE_HOME=str(tmp_path / "state"),
    )
    env.update(keyring.env())
    return env


def _child(code: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


#: Run before a probe, in a child or in-process. A state probe gives up after a
#: fraction of a second and answers `unknown`, by design; on a busy machine the
#: probe's first imports alone can take longer. These tests are about which
#: state is read, not how fast, so they let it finish. Wrapping (instead of
#: editing defaults) makes a renamed parameter fail here loudly.
_PATIENT = """
from functools import partialmethod
from functualize._config.vault_key_resolver import VaultKeyResolver
from functualize._config.vault_keyring_secretservice import SecretServiceAdapter
VaultKeyResolver.key_state = partialmethod(VaultKeyResolver.key_state, cap=30.0)
SecretServiceAdapter.__init__ = partialmethod(
    SecretServiceAdapter.__init__, state_bound=30.0
)
"""


def _probe(cwd: Path) -> str:
    return (
        f"{_PATIENT}"
        "from functualize.app.vault import vault_key_state\n"
        f"s = vault_key_state(cwd={str(cwd)!r})\n"
        "print(s.status.value, s.key_stored)\n"
    )


@pytest.mark.parametrize("state", list(_EXPECTED))
def test_a_child_process_reads_the_state_it_was_given(
    state: Any, tmp_path: Path, project: Path
) -> None:
    keyring = FakeKeyring(tmp_path / "keyring", state=state, key=_KEY)

    result = _child(_probe(project), _child_env(tmp_path, keyring))

    status, stored = _EXPECTED[state]
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [status, str(stored)]
    assert keyring.calls()[0] == "import", "the child did not load the fake"
    assert "unlock" not in keyring.calls(), "a state probe must never prompt"


@pytest.mark.parametrize("state", list(_EXPECTED))
def test_activate_puts_the_current_process_on_the_fake_and_restores_it(
    state: Any, tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import keyring.core as keyring_core
    from keyring.backends import SecretService

    from functualize._config.vault_key_resolver import VaultKeyResolver
    from functualize._config.vault_keyring_secretservice import SecretServiceAdapter
    from functualize.app.vault import vault_key_state

    # Registered first, so what `_PATIENT` replaces is put back after the test.
    monkeypatch.setattr(VaultKeyResolver, "key_state", VaultKeyResolver.key_state)
    monkeypatch.setattr(SecretServiceAdapter, "__init__", SecretServiceAdapter.__init__)
    exec(_PATIENT, {})

    # The cached backend is read, never `get_keyring()`: that would select one,
    # and selecting one on a workstation probes the real keyring.
    backend_before = keyring_core._keyring_backend
    secretstorage_before = sys.modules.get("secretstorage")
    global_before = getattr(SecretService, "secretstorage", None)
    keyring = FakeKeyring(tmp_path / "keyring", state=state, key=_KEY)

    with keyring.activate():
        answer = vault_key_state(cwd=project)

    status, stored = _EXPECTED[state]
    assert (answer.status.value, answer.key_stored) == (status, stored)
    assert keyring_core._keyring_backend is backend_before
    assert sys.modules.get("secretstorage") is secretstorage_before
    assert getattr(SecretService, "secretstorage", None) is global_before
    assert not any(k.startswith("FUNCTUALIZE_FAKE_KEYRING_") for k in os.environ)


@pytest.mark.parametrize(
    ("answer", "locked_after"), [("accept", False), ("cancel", True)]
)
def test_an_unlock_answer_persists_for_the_next_process(
    answer: Any, locked_after: bool, tmp_path: Path, project: Path
) -> None:
    keyring = FakeKeyring(tmp_path / "keyring", state="locked", key=_KEY, unlock=answer)
    env = _child_env(tmp_path, keyring)

    unlock = _child(
        "from functualize.app.vault import vault_unlock\n"
        "try:\n"
        f"    vault_unlock(cwd={str(project)!r})\n"
        "    print('unlocked')\n"
        "except Exception as exc:\n"
        "    print(type(exc).__name__)\n",
        env,
    )

    assert unlock.returncode == 0, unlock.stderr
    assert "unlock" in keyring.calls()
    assert keyring.locked is locked_after
    after = _child(_probe(project), env)
    assert after.stdout.split()[0] == ("locked" if locked_after else "unlocked")


@pytest.mark.parametrize(
    ("state", "stored"), [("unlocked", _KEY), ("locked", _KEY), ("empty", None)]
)
def test_a_child_run_leaves_the_stored_key_observable(
    state: Any, stored: str | None, tmp_path: Path, project: Path
) -> None:
    """After a child ran through ``env()``, the fake reports the key it holds.

    The value comes from the public property, never from the fake's state file:
    a project's test has no other supported way to see what the run left.
    """
    keyring = FakeKeyring(tmp_path / "keyring", state=state, key=_KEY)
    env = _child_env(tmp_path, keyring)

    if state == "locked":
        # The run this observes is an unlock: the stored key survives it.
        unlock = _child(
            "from functualize.app.vault import vault_unlock\n"
            f"vault_unlock(cwd={str(project)!r})\n"
            "print('unlocked')\n",
            env,
        )
        assert unlock.stdout.split() == ["unlocked"], unlock.stderr

    probe = _child(_probe(project), env)

    assert probe.returncode == 0, probe.stderr
    assert keyring.stored_key == stored
    assert keyring.calls()[0] == "import", "the child did not load the fake"


def test_a_child_that_misses_the_shim_still_cannot_reach_a_real_keyring(
    tmp_path: Path, project: Path
) -> None:
    """If the shim ever fails to load, the real `secretstorage` runs — and it
    must find no session bus, never the developer's real keyring (this exact
    failure reached the real bus once, while this test's twin was sabotaged)."""
    keyring = FakeKeyring(tmp_path / "keyring", state="locked", key=_KEY)
    env = _child_env(tmp_path, keyring)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in env["PYTHONPATH"].split(os.pathsep) if "keyring" not in p
    )

    result = _child(_probe(project), env)

    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[0] == "no_keyring"
    assert keyring.calls() == [], "the fake was loaded after all"


def test_a_keyring_holding_a_key_must_be_given_one(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="holds a key"):
        FakeKeyring(tmp_path, state="locked")


def test_an_unknown_state_or_answer_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown keyring state"):
        FakeKeyring(tmp_path, state="frozen", key=_KEY)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Unknown unlock answer"):
        FakeKeyring(tmp_path, key=_KEY, unlock="maybe")  # type: ignore[arg-type]


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_it_refuses_a_platform_core_reads_through_another_adapter(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    with pytest.raises(RuntimeError, match="Linux Secret Service"):
        FakeKeyring(tmp_path, key=_KEY)


def test_importing_the_testing_package_touches_no_keyring(tmp_path: Path) -> None:
    """The stand-in records `import` when it loads; the public package must not
    load it, or every test importing `functualize.testing` would be a touch."""
    keyring = FakeKeyring(tmp_path / "keyring", key=_KEY)
    result = _child("import functualize.testing", {**os.environ, **keyring.env()})
    assert result.returncode == 0, result.stderr
    assert keyring.calls() == []


def test_the_child_and_the_public_side_agree_on_the_variable_names() -> None:
    from functualize.testing import _secretstorage, fake_keyring

    assert (
        fake_keyring._MODE_VAR,
        fake_keyring._UNLOCK_VAR,
        fake_keyring._STATE_VAR,
        fake_keyring._CALLS_VAR,
    ) == (
        _secretstorage.MODE_VAR,
        _secretstorage.UNLOCK_VAR,
        _secretstorage.STATE_VAR,
        _secretstorage.CALLS_VAR,
    )
