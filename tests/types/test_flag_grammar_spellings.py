"""Independent expectation table and parity witnesses for ``accepted_spellings`` (K1 / G-1 / PD-2)."""

from __future__ import annotations

from typing import Annotated

import click
from pydantic import BaseModel

from functualize._cli.dispatch import walk_group_path
from functualize._discovery.providers import extract_signature
from functualize._primitives.di import Provide
from functualize._primitives.parameter_contract import (
    build_contracts,
    build_field_contract,
)
from functualize._types.cli_markers import Arg, Option, Stdin
from functualize._types.descriptors import GroupOptionsSpec
from functualize._types.parameter_contract import (
    CliSpelling,
    Container,
    ParameterContract,
    Scalar,
    ValueShape,
    Verdict,
)
from functualize.app.adapters.click_params import (
    build_click_params_from_fields,
    render_click_params,
)
from functualize.app.utils import build_group_trie
from functualize.types import (
    __all__ as types_all,
)
from functualize.types import (
    flag_aliases,
    match_group_flag,
    negative_aliases,
)
from tests._support.declared_fields import declared


def _contract_map(fn: object) -> dict[str, ParameterContract]:
    return {c.name: c for c in build_contracts(fn)}  # type: ignore[arg-type]


def _param_spellings(params: list[click.Parameter]) -> dict[str, tuple[str, ...]]:
    rendered: dict[str, tuple[str, ...]] = {}
    for param in params:
        if param.name is None:
            continue
        if isinstance(param, click.Option):
            rendered[param.name] = tuple([*param.opts, *param.secondary_opts])
        else:
            rendered[param.name] = ()
    return rendered


def test_accepted_spellings_matches_independent_expectation_table() -> None:
    from functualize._types.flag_grammar import accepted_spellings

    def _renamed(custom_name: Annotated[str, Option("--custom")] = "x") -> None:
        pass

    def _short(val: Annotated[str, Option("-c")] = "x") -> None:
        pass

    def _own_siblings(cache: bool = True, no_cache: bool = False) -> None:
        pass

    def _injected_sibling(
        cache: bool = True,
        no_cache: Annotated[str, Provide("cache")] = "injected",
    ) -> None:
        pass

    def _underscored(dry_run: bool = False) -> None:
        pass

    def _invocation_only(
        tags: dict[str, str],
        pair: tuple[int, str],
    ) -> None:
        pass

    def _positional_arg(target: Annotated[str, Arg()]) -> None:
        pass

    def _granted_stdin(payload: Annotated[str, Stdin(flag="--payload")] = "") -> None:
        pass

    class _PositionalConfig(BaseModel):
        item: Annotated[str, Arg()] = "ok"

    stdin_only = ParameterContract(
        name="raw",
        verdict=Verdict.ACCEPTED_FLAG,
        shape=ValueShape(Scalar.STR, Container.NONE),
        required=False,
        default_json="",
        cli=CliSpelling(long=None, stdin=True, stdin_flag=None),
        json_schema={"type": "string"},
    )
    rejected = _contract_map(lambda bad: None) if False else None
    assert rejected is None

    renamed_c = _contract_map(_renamed)["custom_name"]
    short_c = _contract_map(_short)["val"]
    own_map = _contract_map(_own_siblings)
    inj_map = _contract_map(_injected_sibling)
    dry_run_c = _contract_map(_underscored)["dry_run"]
    inv_map = _contract_map(_invocation_only)
    pos_c = _contract_map(_positional_arg)["target"]
    stdin_flag_c = _contract_map(_granted_stdin)["payload"]
    config_pos_c = build_field_contract("item", _PositionalConfig.model_fields["item"])

    rejected_c = ParameterContract(
        name="bad",
        verdict=Verdict.REJECTED_DISCOVERY,
        shape=ValueShape(Scalar.STR, Container.NONE),
        required=False,
        default_json="",
        cli=CliSpelling(long="--bad"),
        json_schema=None,
        reject_reason="refused",
    )

    table: list[
        tuple[str, ParameterContract | None, set[str], bool, tuple[str, ...]]
    ] = [
        ("renamed long", renamed_c, {"custom_name"}, False, ("--custom",)),
        ("declared short", short_c, {"val"}, False, ("--val", "-c")),
        (
            "own cache with value no_cache",
            own_map["cache"],
            {"cache", "no_cache"},
            False,
            ("--cache",),
        ),
        (
            "own no_cache",
            own_map["no_cache"],
            {"cache", "no_cache"},
            False,
            ("--no-cache", "--no-no-cache"),
        ),
        ("injected non-value no_cache", inj_map["no_cache"], {"cache"}, False, ()),
        (
            "cache beside injected no_cache",
            inj_map["cache"],
            {"cache"},
            False,
            ("--cache", "--no-cache"),
        ),
        (
            "underscore field (G-1 canonical only)",
            dry_run_c,
            {"dry_run"},
            False,
            ("--dry-run", "--no-dry-run"),
        ),
        ("invocation-only dict", inv_map["tags"], {"tags", "pair"}, False, ()),
        ("invocation-only fixed tuple", inv_map["pair"], {"tags", "pair"}, False, ()),
        ("positional parameter", pos_c, {"target"}, False, ()),
        ("positional-marked config field", config_pos_c, {"item"}, True, ("--item",)),
        ("stdin-only (no flag)", stdin_only, {"raw"}, False, ()),
        ("granted stdin flag", stdin_flag_c, {"payload"}, False, ("--payload",)),
        ("rejected discovery", rejected_c, {"bad"}, False, ()),
        ("none contract", None, set(), False, ()),
    ]

    for label, contract, value_siblings, from_config, expected in table:
        observed = accepted_spellings(contract, value_siblings, from_config=from_config)
        assert observed == expected, f"{label}: expected {expected}, got {observed}"
        assert not any("_" in spelling for spelling in observed), (
            f"{label}: underscore alias leaked into {observed}"
        )


def test_click_cold_and_warm_rendering_equal_independent_table() -> None:
    def deploy(
        target: Annotated[str, Option("--custom")] = "staging",
        verbose: Annotated[bool, Option("-v")] = False,
        dry_run: bool = False,
        cache: bool = True,
        no_cache: Annotated[str, Provide("cache")] = "injected",
        tags: dict[str, str] | None = None,
        payload: Annotated[str, Stdin(flag="--payload")] = "",
    ) -> None:
        pass

    expected_table: dict[str, set[str]] = {
        "target": {"--custom"},
        "verbose": {"--verbose", "--no-verbose", "-v"},
        "dry_run": {"--dry-run", "--no-dry-run"},
        "cache": {"--cache", "--no-cache"},
        "payload": {"--payload"},
    }

    cold_rendered = {
        k: set(v)
        for k, v in _param_spellings(
            render_click_params(build_contracts(deploy))
        ).items()
    }
    extraction = extract_signature(deploy)
    warm_rendered = {
        k: set(v)
        for k, v in _param_spellings(
            build_click_params_from_fields(extraction.parameters)
        ).items()
    }

    assert cold_rendered == expected_table
    assert warm_rendered == expected_table
    assert "--no-cache" in cold_rendered["cache"]
    assert "--no-cache" in warm_rendered["cache"]
    assert "no_cache" not in cold_rendered
    assert "no_cache" not in warm_rendered
    assert "tags" not in cold_rendered
    assert "tags" not in warm_rendered


def test_click_own_value_no_cache_suppresses_negative_cold_and_warm() -> None:
    def run(cache: bool = True, no_cache: bool = False) -> None:
        pass

    expected = {
        "cache": ("--cache",),
        "no_cache": ("--no-cache", "--no-no-cache"),
    }
    assert _param_spellings(render_click_params(build_contracts(run))) == expected
    assert (
        _param_spellings(
            build_click_params_from_fields(extract_signature(run).parameters)
        )
        == expected
    )


def test_deprecated_public_wrappers_delegate_without_underscore_aliases() -> None:
    assert "accepted_spellings" not in types_all

    dry_run = declared("dry_run", "bool", default=False, group=True)
    shorted = declared("dry_run", "bool", default=False, short_flag="-d", group=True)
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOpts", fields=[shorted])

    assert flag_aliases(dry_run) == ("--dry-run",)
    assert flag_aliases(shorted) == ("--dry-run", "-d")
    assert negative_aliases(dry_run, ["dry_run"]) == ("--no-dry-run",)

    assert match_group_flag("--dry-run", [spec]) == (shorted, None, False)
    assert match_group_flag("-d", [spec]) == (shorted, None, False)
    assert match_group_flag("--no-dry-run", [spec]) == (shorted, None, True)
    assert match_group_flag("--dry_run", [spec]) is None
    assert match_group_flag("--no_dry_run", [spec]) is None


def test_walk_group_path_q1_refuses_underscore_with_canonical_hint() -> None:
    dry_run = declared("dry_run", "bool", default=False, group=True)
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOpts", fields=[dry_run])
    trie = build_group_trie(
        [("deploy", "deploy.run", "job")],
        groups=["deploy"],
        builtin=False,
        group_options={"deploy": spec},
    )

    ok_pos = walk_group_path(trie, ["deploy", "--dry-run", "run"])
    assert ok_pos.bad_flag is None
    assert ok_pos.options == {"dry_run": True}

    ok_neg = walk_group_path(trie, ["deploy", "--no-dry-run", "run"])
    assert ok_neg.bad_flag is None
    assert ok_neg.options == {"dry_run": False}

    for bad_token, canonical in (
        ("--dry_run", "--dry-run"),
        ("--no_dry_run", "--no-dry-run"),
    ):
        bad = walk_group_path(trie, ["deploy", bad_token, "run"])
        assert bad.bad_flag == bad_token
        assert bad.bad_flag_hint is not None
        assert canonical in bad.bad_flag_hint
