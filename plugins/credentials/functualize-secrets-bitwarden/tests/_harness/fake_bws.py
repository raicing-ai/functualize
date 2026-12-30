"""Drive the stand-in ``bitwarden_sdk`` (``fake_sdk/bitwarden_sdk``) from a test.

Same shape as ``functualize.testing.FakeKeyring``: ``env()`` for a ``func``
child, ``activate()`` for the current process, ``calls()`` to see what was
touched. Accounts are keyed by access token, so a wrong or changed token is a
different account — exactly the distinction the provider must not blur.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

FAKE_SDK_DIR = Path(__file__).resolve().parent / "fake_sdk"
STATE_VAR = "FUNCTUALIZE_FAKE_BWS_STATE"
CALLS_VAR = "FUNCTUALIZE_FAKE_BWS_CALLS"


@dataclass(frozen=True)
class Secret:
    id: str
    key: str
    value: str
    project_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    id: str
    name: str


@dataclass
class FakeBws:
    """A Secrets Manager the test seeds, shared by every process of one test."""

    root: Path
    accounts: dict[str, dict[str, Any]] = field(default_factory=dict)
    get_failure: str | None = None
    list_failure: str | None = None
    projects_list_failure: str | None = None
    #: Fail by raising a bare ``Exception``, as ``bitwarden-sdk`` 2.x does;
    #: ``False`` reports ``success=False`` in the return value instead.
    raises: bool = True

    def __post_init__(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self._calls_file.write_text("", encoding="utf-8")
        self.save()

    @property
    def _state_file(self) -> Path:
        return self.root / "bws-state.json"

    @property
    def _calls_file(self) -> Path:
        return self.root / "bws-calls.jsonl"

    def add_account(
        self,
        token: str,
        organization: str,
        secrets: list[Secret],
        projects: list[Project] | None = None,
    ) -> FakeBws:
        self.accounts[token] = {
            "organization": organization,
            "secrets": [
                {
                    "id": s.id,
                    "key": s.key,
                    "value": s.value,
                    "project_ids": list(s.project_ids),
                }
                for s in secrets
            ],
            "projects": [{"id": p.id, "name": p.name} for p in (projects or [])],
        }
        self.save()
        return self

    def save(self) -> None:
        self._state_file.write_text(
            json.dumps(
                {
                    "accounts": self.accounts,
                    "get_failure": self.get_failure,
                    "list_failure": self.list_failure,
                    "projects_list_failure": self.projects_list_failure,
                    "raises": self.raises,
                }
            ),
            encoding="utf-8",
        )

    def _vars(self) -> dict[str, str]:
        return {STATE_VAR: str(self._state_file), CALLS_VAR: str(self._calls_file)}

    def env(self) -> dict[str, str]:
        """Merge over a child's environment: the fake SDK first on PYTHONPATH."""
        existing = os.environ.get("PYTHONPATH", "")
        path = os.pathsep.join(p for p in (str(FAKE_SDK_DIR), existing) if p)
        return {**self._vars(), "PYTHONPATH": path}

    @contextmanager
    def activate(self) -> Iterator[None]:
        """Make this process import the fake as ``bitwarden_sdk``; restore after."""
        spec = importlib.util.spec_from_file_location(
            "bitwarden_sdk", FAKE_SDK_DIR / "bitwarden_sdk" / "__init__.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        saved_module = sys.modules.get("bitwarden_sdk")
        saved_env = {name: os.environ.get(name) for name in self._vars()}
        try:
            os.environ.update(self._vars())
            # Registered before it executes: its dataclasses look themselves
            # up in `sys.modules` while being defined.
            sys.modules["bitwarden_sdk"] = module
            spec.loader.exec_module(module)
            yield
        finally:
            if saved_module is None:
                sys.modules.pop("bitwarden_sdk", None)
            else:
                sys.modules["bitwarden_sdk"] = saved_module
            for name, value in saved_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def calls(self) -> list[dict[str, Any]]:
        text = self._calls_file.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line]
