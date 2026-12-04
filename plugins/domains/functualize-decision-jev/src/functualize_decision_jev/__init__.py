"""Functualize decision provider backed by the Jev model service.

``JevPlugin`` is loaded through the ``functualize.plugins`` entry point and
registers the ``decision`` gate strategy. ``JevConfig`` describes the
``[jev]`` settings, including a secret-marked ``api_key``.
"""

from typing import TYPE_CHECKING

from functualize_decision_jev._plugin import JevPlugin

if TYPE_CHECKING:
    from functualize_decision_jev._config import JevConfig

__all__ = ["JevConfig", "JevPlugin"]


def __getattr__(name: str) -> object:
    if name == "JevConfig":
        from functualize_decision_jev._config import JevConfig

        globals()[name] = JevConfig
        return JevConfig
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
