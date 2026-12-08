"""Keep package tests independent of operator credentials and Jev settings."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _isolate_jev_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in tuple(os.environ):
        if name.startswith("JEV_") or name == "OPENCODE_API_KEY":
            monkeypatch.delenv(name)
