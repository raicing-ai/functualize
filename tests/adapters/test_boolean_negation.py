"""Every boolean renders one way, and the collision rule is deterministic.

A boolean that is `true` in a config file could not be turned off from the
command line — the config ladder promises CLI > env > file and for booleans it
was three-quarters true. There were four boolean shapes rendering three
different ways, with no rule a reader could infer.

The shape assertions walk the effective grammar's **own output** (``build_effective_contract``
+ ``scan`` + ``reduce``). A hand-written table of expected flags is the thing that
stops tracking the grammar — the failure mode recorded in ADR-009.
"""

from __future__ import annotations

from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from functualize._discovery.providers import extract_signature
from functualize._discovery.schema_extractor import extract_field_descriptors
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import JobDescriptor
from functualize.app.utils import build_group_trie, reduce, scan
from functualize.job import Log, Option
from functualize.types import negative_flag_for


class AllShapes(BaseModel):
    """Config-model booleans, with and without a short flag."""

    cfg_bool: bool = Field(default=False, description="plain config bool")
    cfg_bool_short: Annotated[bool, Option("-s")] = Field(
        default=False, description="config bool with a short flag"
    )


def every_shape(
    log: Log,
    config: AllShapes,
    plain_bool: bool = True,
    plain_bool_short: Annotated[bool, Option("-p")] = True,
) -> None:
    """A job carrying all four boolean shapes the spec names."""


def _ec(fn, config_class):
    cfg = extract_field_descriptors(config_class) if config_class is not None else []
    return build_effective_contract(
        JobDescriptor(
            name=getattr(fn, "__name__", "job"),
            group=None,
            parameters=extract_signature(fn).parameters,
            config_fields=cfg,
        ),
        {},
    )


def _items(fn, config_class) -> dict:
    return {item.key: item for item in _ec(fn, config_class).inputs}


class TestEveryBooleanShapeGetsANegativeForm:
    """A3 — one declaration, one CLI shape."""

    @pytest.mark.parametrize(
        "field_name",
        ["cfg_bool", "cfg_bool_short", "plain_bool", "plain_bool_short"],
    )
    def test_the_shape_emits_a_negative(self, field_name: str) -> None:
        item = _items(every_shape, AllShapes)[field_name]

        expected = f"--no-{field_name.replace('_', '-')}"
        assert expected in item.spellings, f"{field_name} rendered {item.spellings}"

    def test_a_short_flag_does_not_cost_the_negative_form(self) -> None:
        """B3 — the shape that was the odd one out.

        A short flag used to replace the pair rather than sit beside it, so
        declaring `-s` silently removed the ability to turn the field off.
        """
        items = _items(every_shape, AllShapes)

        for name, short in (("cfg_bool_short", "-s"), ("plain_bool_short", "-p")):
            assert short in items[name].spellings, f"{name} lost its short flag"
            assert any(s.startswith("--no-") for s in items[name].spellings), (
                f"{name} lost its negative form"
            )

    def test_absence_still_means_absence(self) -> None:
        """A7 — the ladder is untouched.

        An absent config field produces no kwarg when ``include_transitional_defaults=False``
        so the resolution chain can supply the value.
        """
        ec = _ec(every_shape, AllShapes)
        trie = build_group_trie([("", "every_shape", "job")], builtin=False)
        reduced = reduce(
            scan(trie, lambda _j: ec, ["every_shape"]),
            ec,
            include_transitional_defaults=False,
        )
        assert "cfg_bool" not in reduced.kwargs
        assert "cfg_bool_short" not in reduced.kwargs


class TestTheCollisionRuleIsDeterministic:
    """A5 — `no_cache` wins, whichever order the two are declared in."""

    def test_the_rule_itself(self) -> None:
        assert negative_flag_for("cache", {"cache"}) == "--no-cache"
        assert negative_flag_for("cache", {"cache", "no_cache"}) is None
        assert negative_flag_for("no_cache", {"cache", "no_cache"}) == "--no-no-cache"

    @pytest.mark.parametrize("order", ["cache-first", "no_cache-first"])
    def test_declaration_order_does_not_change_the_answer(self, order: str) -> None:
        if order == "cache-first":

            class Cfg(BaseModel):
                cache: bool = Field(default=False)
                no_cache: bool = Field(default=False)
        else:

            class Cfg(BaseModel):  # type: ignore[no-redef]
                no_cache: bool = Field(default=False)
                cache: bool = Field(default=False)

        def target(log: Log, config: Cfg) -> None: ...

        items = _items(target, Cfg)

        assert "--no-cache" not in items["cache"].spellings, (
            "`cache` must yield --no-cache to the field literally named no_cache"
        )
        assert "--no-cache" in items["no_cache"].spellings, (
            "the literal field must own --no-cache"
        )


def optional_boolean(loud: bool | None = None) -> None:
    """A plain optional boolean has three values."""


def colliding_boolean(loud: bool | None = None, no_loud: bool = False) -> None:
    """The sibling owns the negative spelling."""


@pytest.mark.parametrize(
    "function, flags, expected",
    [
        (optional_boolean, (), None),
        (optional_boolean, ("--loud",), True),
        (optional_boolean, ("--no-loud",), False),
        (colliding_boolean, (), None),
        (colliding_boolean, ("--loud",), True),
        (colliding_boolean, ("--no-loud",), None),
    ],
)
def test_optional_boolean_click_values(function, flags, expected) -> None:
    ec = _ec(function, None)
    trie = build_group_trie([("", ec.job, "job")], builtin=False)
    reduced = reduce(
        scan(trie, lambda _j: ec, [ec.job, *flags]),
        ec,
        include_transitional_defaults=False,
    )
    assert not reduced.findings
    assert reduced.kwargs.get("loud") is expected


@pytest.mark.parametrize(
    "function, negative",
    [(optional_boolean, ("--no-loud",)), (colliding_boolean, ())],
)
def test_optional_boolean_option_shape(function, negative) -> None:
    items = _items(function, None)
    loud = items["loud"]
    expected = ("--loud", *negative)
    assert loud.spellings == expected
    if function is colliding_boolean:
        assert "--no-loud" in items["no_loud"].spellings
