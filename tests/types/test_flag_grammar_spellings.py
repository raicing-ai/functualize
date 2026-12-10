"""Independent expectation table and parity witnesses for ``accepted_spellings`` (K1 / G-1 / PD-2)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel

from functualize._discovery.providers import extract_signature
from functualize._primitives.di import Provide
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._primitives.parameter_contract import (
    build_contracts,
    build_field_contract,
)
from functualize._types.cli_markers import Arg, Option, Stdin
from functualize._types.descriptors import GroupOptionsSpec, JobDescriptor
from functualize._types.flag_grammar import accepted_spellings
from functualize._types.parameter_contract import (
    CliSpelling,
    Container,
    ParameterContract,
    Scalar,
    ValueShape,
    Verdict,
)
from functualize.app.utils import build_group_trie, reduce, scan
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


def _live_spellings(fn: object) -> dict[str, tuple[str, ...]]:
    contracts = build_contracts(fn)  # type: ignore[arg-type]
    value_siblings = {
        c.name
        for c in contracts
        if c.json_schema is not None and c.verdict is not Verdict.INJECTED
    }
    return {
        c.name: spellings
        for c in contracts
        if (spellings := accepted_spellings(c, value_siblings))
    }


def _warm_spellings(fn: object) -> dict[str, tuple[str, ...]]:
    extraction = extract_signature(fn)  # type: ignore[arg-type]
    ec = build_effective_contract(
        JobDescriptor(
            name=getattr(fn, "__name__", "job"),
            group=None,
            parameters=extraction.parameters,
        ),
        {},
    )
    return {item.key: item.spellings for item in ec.inputs if item.spellings}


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

    cold_rendered = {k: set(v) for k, v in _live_spellings(deploy).items()}
    warm_rendered = {k: set(v) for k, v in _warm_spellings(deploy).items()}

    assert cold_rendered == expected_table
    assert warm_rendered == expected_table
    assert "--no-cache" in cold_rendered["cache"]
    assert "--no-cache" in warm_rendered["cache"]
    assert "no_cache" not in cold_rendered
    assert "no_cache" not in warm_rendered
    assert "tags" not in cold_rendered
    assert "tags" not in warm_rendered


def test_own_value_no_cache_suppresses_negative_live_and_warm() -> None:
    def run(cache: bool = True, no_cache: bool = False) -> None:
        pass

    expected = {
        "cache": ("--cache",),
        "no_cache": ("--no-cache", "--no-no-cache"),
    }
    assert _live_spellings(run) == expected
    assert _warm_spellings(run) == expected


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


def test_scan_q1_refuses_underscore_with_canonical_hint() -> None:
    dry_run = declared("dry_run", "bool", default=False, group=True)
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOpts", fields=[dry_run])
    trie = build_group_trie(
        [("deploy", "deploy.run", "job")],
        groups=["deploy"],
        builtin=False,
        group_options={"deploy": spec},
    )

    def _contracts_for(job: str):
        return build_effective_contract(
            JobDescriptor(name=job, group="deploy"),
            {"deploy": spec},
        )

    ok_pos = scan(trie, _contracts_for, ["deploy", "--dry-run", "run"])
    assert not ok_pos.findings
    assert (
        reduce(ok_pos, _contracts_for("deploy.run")).group_option_values["dry_run"]
        is True
    )

    ok_neg = scan(trie, _contracts_for, ["deploy", "--no-dry-run", "run"])
    assert not ok_neg.findings
    assert (
        reduce(ok_neg, _contracts_for("deploy.run")).group_option_values["dry_run"]
        is False
    )

    for bad_token, canonical in (
        ("--dry_run", "--dry-run"),
        ("--no_dry_run", "--no-dry-run"),
    ):
        bad = scan(trie, _contracts_for, ["deploy", bad_token, "run"])
        assert bad.findings
        assert bad.findings[0].code == "input_underscore_flag"
        assert bad.findings[0].name == bad_token
        assert bad.findings[0].claims[0].field == canonical
