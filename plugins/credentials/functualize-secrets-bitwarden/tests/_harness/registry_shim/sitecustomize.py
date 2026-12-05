"""Make a ``func`` child boot without this plugin's remote providers.

AC-10 wants the same project run **with and without the plugin**, and AC-13
wants a boot in which one entry point fails to load — neither is reachable by
editing installed metadata inside a test, which would mutate the environment
for every later test and for the developer. This module is put on the child's
``PYTHONPATH`` instead, where ``site`` imports it before ``func`` exists.

``REGISTRY_SHIM_MODE`` selects the mode:

``absent``
    The distribution is hidden from ``importlib.metadata``, so the plugin is
    "not installed": nothing registers ``bwpm``/``bws``.
``broken:<name>``
    The distribution stays visible, but loading entry point ``<name>`` raises
    ``ImportError`` — a provider that cannot be imported.

Patch ``importlib.metadata.distributions`` rather than ``entry_points``:
``entry_points()`` iterates ``distributions()`` through the module global, so
this works on the 3.11 ``SelectableGroups`` view and the 3.12+ ``EntryPoints``
alike.
"""

import importlib.metadata as metadata
import os

_PLUGIN = "functualize-secrets-bitwarden"
_GROUP = "functualize.remote_providers"

_MODE = os.environ.get("REGISTRY_SHIM_MODE", "absent")


def _distribution_name(dist) -> str:
    try:
        return str(dist.metadata["Name"] or "").lower()
    except Exception:  # noqa: BLE001 - unreadable metadata is not this shim's problem
        return ""


if _MODE == "absent":
    _real_distributions = metadata.distributions

    def distributions(**kwargs):
        for dist in _real_distributions(**kwargs):
            if _distribution_name(dist) != _PLUGIN:
                yield dist

    metadata.distributions = distributions

elif _MODE.startswith("broken:"):
    _broken = _MODE.split(":", 1)[1]
    _real_load = metadata.EntryPoint.load

    def load(self, *args, **kwargs):
        if self.name == _broken and self.group == _GROUP:
            raise ImportError(f"simulated: the {_broken} provider cannot be imported")
        return _real_load(self, *args, **kwargs)

    metadata.EntryPoint.load = load
