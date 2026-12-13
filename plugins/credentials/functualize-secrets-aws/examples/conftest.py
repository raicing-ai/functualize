"""Fixtures for the examples' tests: the emulator and the journey harness.

Loaded from the plugin's ``tests/`` directory **by file path**, not imported as
``tests.…``: a top-level ``tests`` package already belongs to core's root
suite, and both modules use only the standard library and pytest. So the
examples share one emulator rule and one isolated-machine harness with the
plugin's own tests instead of keeping a copy.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_TESTS = Path(__file__).resolve().parents[1] / "tests"


def _load(name: str, filename: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _TESTS / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


emulator = _load("functualize_secrets_aws_examples_emulator", "_emulator.py")
journey = _load("functualize_secrets_aws_examples_journey", "_journey.py")

emulator_url = emulator.emulator_url
emulator_env = emulator.emulator_env
