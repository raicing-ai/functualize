"""Give the examples the plugin's own test harness.

The examples are tested the way the plugin is: through ``func`` in an isolated
child, against the fake ``bw`` and — when one is configured — a real
Vaultwarden. Those backends and fixtures live in ``tests/``, one directory up;
this makes them importable here instead of keeping a second copy.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PLUGIN = Path(__file__).resolve().parents[1]
if str(_PLUGIN) not in sys.path:
    sys.path.insert(0, str(_PLUGIN))

from tests.conftest import (  # noqa: E402
    bw_shim,
    bwpm_backend,
    no_ambient_bitwarden,
    pytest_configure,
    vaultwarden,
)

__all__ = [
    "bw_shim",
    "bwpm_backend",
    "no_ambient_bitwarden",
    "pytest_configure",
    "vaultwarden",
]
