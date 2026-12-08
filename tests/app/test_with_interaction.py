"""``functualize.app.utils.with_interaction``: the public reach for ``_cli`` doors.

A door that must bind a surface before the run starts resolves the grant here,
and gets exactly what the engine's own resolution gives.
"""

from __future__ import annotations

from functualize._types.run_request import (
    InteractionGrant,
    RunRequest,
    interaction_scope,
    resolve_interaction,
)
from functualize.app.utils import with_interaction


def test_resolves_a_terminal_door_like_the_engine() -> None:
    request = with_interaction(RunRequest(job_name="j", surface="tui.shell"))
    assert request.interaction is not None
    assert request.interaction.terminal is True
    # The engine re-applies the rule; a resolved request is a fixed point.
    assert resolve_interaction(request) is request


def test_returns_the_grant_resolve_interaction_gives() -> None:
    supplied = InteractionGrant(terminal=True, lineage=object())
    request = RunRequest(job_name="j", surface="http", interaction=supplied)
    ours = with_interaction(request).interaction
    theirs = resolve_interaction(request).interaction
    assert ours is not None and theirs is not None
    assert (ours.terminal, ours.lineage) == (theirs.terminal, theirs.lineage)


def test_inside_a_headless_run_it_cannot_mint_a_terminal_grant() -> None:
    ambient = InteractionGrant(terminal=False, lineage=object())
    with interaction_scope(ambient):
        request = with_interaction(RunRequest(job_name="j", surface="tui.shell"))
    assert request.interaction is not None
    assert request.interaction.terminal is False
    assert request.interaction.lineage is ambient.lineage
