"""The run's interaction grant: terminal eligibility plus an opaque lineage.

Pins the resolution rules every later routing decision relies on: the door
policy is total, a grant can only be lowered (never raised) by a supplied or an
ambient grant, nested doors inherit only from the explicit request, and the
grant never reaches equality, the hash, ``repr`` or a wire payload.
"""

from __future__ import annotations

import asyncio
import dataclasses
from concurrent.futures import ThreadPoolExecutor
from typing import get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st

from functualize._types.run_request import (
    RUN_SURFACES,
    SURFACE_POLICY,
    InteractionGrant,
    PromptAuthority,
    RunRequest,
    current_interaction,
    interaction_scope,
    is_machine_format,
    nested_request,
    request_from_envelope,
    resolve_interaction,
)

TERMINAL_DOORS = {
    "func.job",
    "func.group",
    "func.single-file",
    "app.cli",
    "app.execute",
    "func.builtin",
    "tui.inline",
    "tui.shell",
}
HEADLESS_DOORS = {
    "mcp.tool",
    "mcp.run-job",
    "mcp.async",
    "http",
    "lambda",
    "event.job-submit",
}
NESTED_DOORS = {
    "invoke",
    "invoke.parallel",
    "engine.step",
    "engine.dependency",
    "app.parallel",
}


def _req(surface: str, grant: InteractionGrant | None = None) -> RunRequest:
    return RunRequest(job_name="j", surface=surface, interaction=grant)  # type: ignore[arg-type]


# ── totality ────────────────────────────────────────────────────────────────


def test_every_door_declares_a_prompt_authority() -> None:
    assert TERMINAL_DOORS | HEADLESS_DOORS | NESTED_DOORS == RUN_SURFACES
    for surface, policy in SURFACE_POLICY.items():
        assert policy.prompt_authority in get_args(PromptAuthority), surface
    by_policy = {
        "terminal": TERMINAL_DOORS,
        "headless": HEADLESS_DOORS,
        "inherit": NESTED_DOORS,
    }
    for authority, doors in by_policy.items():
        assert {
            s for s, p in SURFACE_POLICY.items() if p.prompt_authority == authority
        } == doors


@pytest.mark.parametrize("surface", sorted(RUN_SURFACES))
def test_every_door_resolves_to_a_grant(surface: str) -> None:
    grant = resolve_interaction(_req(surface)).interaction
    assert grant is not None
    assert grant.terminal is (surface in TERMINAL_DOORS)


# ── root doors ──────────────────────────────────────────────────────────────


def test_a_root_door_mints_a_fresh_lineage_each_time() -> None:
    a = resolve_interaction(_req("func.job")).interaction
    b = resolve_interaction(_req("func.job")).interaction
    assert a is not None and b is not None
    assert a.lineage is not b.lineage


@pytest.mark.parametrize("surface", sorted(HEADLESS_DOORS))
def test_a_supplied_terminal_grant_on_a_wire_door_resolves_non_eligible(
    surface: str,
) -> None:
    supplied = InteractionGrant(terminal=True, lineage=object())
    grant = resolve_interaction(_req(surface, supplied)).interaction
    assert grant is not None
    assert grant.terminal is False
    assert grant.lineage is supplied.lineage


def test_a_supplied_grant_lowers_a_terminal_door() -> None:
    supplied = InteractionGrant(terminal=False, lineage=object())
    grant = resolve_interaction(_req("app.execute", supplied)).interaction
    assert grant is not None and grant.terminal is False


@pytest.mark.parametrize("surface", ["app.execute", "func.job", "http"])
def test_ambient_headless_lowers_a_root_door_and_shares_its_lineage(
    surface: str,
) -> None:
    ambient = InteractionGrant(terminal=False, lineage=object())
    grant = resolve_interaction(_req(surface), ambient=ambient).interaction
    assert grant is not None
    assert grant.terminal is False
    assert grant.lineage is ambient.lineage


def test_ambient_terminal_keeps_a_terminal_root_door_eligible() -> None:
    ambient = InteractionGrant(terminal=True, lineage=object())
    grant = resolve_interaction(_req("app.execute"), ambient=ambient).interaction
    assert grant is not None
    assert grant.terminal is True
    assert grant.lineage is ambient.lineage


def test_ambient_terminal_never_raises_a_headless_door() -> None:
    ambient = InteractionGrant(terminal=True, lineage=object())
    grant = resolve_interaction(_req("http"), ambient=ambient).interaction
    assert grant is not None and grant.terminal is False


def test_ambient_also_narrows_a_grant_supplied_at_a_root_door() -> None:
    """A grant minted outside a headless run cannot escalate inside it."""
    supplied = InteractionGrant(terminal=True, lineage=object())
    ambient = InteractionGrant(terminal=False, lineage=object())
    grant = resolve_interaction(
        _req("app.execute", supplied), ambient=ambient
    ).interaction
    assert grant is not None and grant.terminal is False


# ── nested doors ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("surface", sorted(NESTED_DOORS))
def test_a_nested_door_without_a_grant_is_not_eligible(surface: str) -> None:
    grant = resolve_interaction(_req(surface)).interaction
    assert grant is not None and grant.terminal is False


@pytest.mark.parametrize("surface", sorted(NESTED_DOORS))
def test_a_nested_door_never_reads_ambient(surface: str) -> None:
    ambient = InteractionGrant(terminal=True, lineage=object())
    grant = resolve_interaction(_req(surface), ambient=ambient).interaction
    assert grant is not None
    assert grant.terminal is False
    assert grant.lineage is not ambient.lineage


def test_nested_request_carries_the_grant() -> None:
    parent = resolve_interaction(_req("func.job"))
    child = resolve_interaction(nested_request(parent, job_name="c", surface="invoke"))
    assert child.interaction is parent.interaction


_surfaces = st.sampled_from(sorted(RUN_SURFACES))
_nested = st.sampled_from(sorted(NESTED_DOORS | TERMINAL_DOORS | HEADLESS_DOORS))


@given(root=_surfaces, chain=st.lists(_nested, max_size=6), ambient=st.booleans())
def test_no_descendant_has_more_eligibility_than_its_root(
    root: str, chain: list[str], ambient: bool
) -> None:
    current = resolve_interaction(_req(root))
    assert current.interaction is not None
    root_terminal = current.interaction.terminal
    for surface in chain:
        child = nested_request(current, job_name="c", surface=surface)
        # A root door reached from inside a run sees the parent as ambient.
        current = resolve_interaction(
            child, ambient=current.interaction if ambient else None
        )
        assert current.interaction is not None
        # The copied grant is intersected at root doors and inherited at
        # nested ones, so eligibility can only fall along the chain.
        assert current.interaction.terminal <= root_terminal


# ── idempotence ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("surface", sorted(RUN_SURFACES))
def test_resolution_is_idempotent(surface: str) -> None:
    once = resolve_interaction(_req(surface))
    twice = resolve_interaction(once)
    assert twice is once


# ── the grant is not part of the request's value ────────────────────────────


def test_equal_requests_with_different_grants_compare_and_hash_equal() -> None:
    a = _req("func.job", InteractionGrant(True, object()))
    b = _req("func.job", InteractionGrant(False, object()))
    assert a == b
    assert hash(a) == hash(b)


def test_the_grant_is_not_in_repr() -> None:
    request = resolve_interaction(_req("func.job"))
    assert "interaction" not in repr(request)
    assert "lineage" not in repr(request.interaction)


def test_grants_compare_by_identity() -> None:
    lineage = object()
    assert InteractionGrant(True, lineage) != InteractionGrant(True, lineage)


def test_the_grant_is_frozen() -> None:
    grant = InteractionGrant(True, object())
    with pytest.raises(dataclasses.FrozenInstanceError):
        grant.terminal = False  # type: ignore[misc]


def test_an_envelope_carrying_an_interaction_key_leaves_it_none() -> None:
    request = request_from_envelope(
        {"arguments": {}, "interaction": {"terminal": True}},
        job_name="j",
        surface="http",
    )
    assert request.interaction is None


# ── the ambient scope ───────────────────────────────────────────────────────


def test_scope_restores_the_previous_value_after_an_exception() -> None:
    grant = InteractionGrant(True, object())
    assert current_interaction() is None
    with pytest.raises(RuntimeError), interaction_scope(grant):
        assert current_interaction() is grant
        raise RuntimeError
    assert current_interaction() is None


def test_nested_scopes_restore_in_lifo_order() -> None:
    outer = InteractionGrant(True, object())
    inner = InteractionGrant(False, object())
    with interaction_scope(outer):
        with interaction_scope(inner):
            assert current_interaction() is inner
        assert current_interaction() is outer
    assert current_interaction() is None


def test_asyncio_to_thread_sees_the_scope() -> None:
    grant = InteractionGrant(False, object())

    async def main() -> InteractionGrant | None:
        return await asyncio.to_thread(current_interaction)

    with interaction_scope(grant):
        assert asyncio.run(main()) is grant


def test_a_thread_pool_worker_does_not_see_the_scope() -> None:
    grant = InteractionGrant(False, object())
    with interaction_scope(grant), ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(current_interaction).result() is None


# ── machine formats ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fmt", "machine"),
    [
        ("json", True),
        ("ndjson", True),
        ("auto", False),
        ("raw", False),
        ("none", False),
    ],
)
def test_is_machine_format(fmt: str, machine: bool) -> None:
    assert is_machine_format(fmt) is machine
