"""The opt-in marker is declaration metadata, not an active prompt route."""

from __future__ import annotations

from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from functualize._primitives.di import Provide
from functualize._primitives.parameter_contract import (
    build_contracts,
    build_field_contract,
)
from functualize._types.from_job import FromJob, FromStep
from functualize._types.parameter_contract import DefaultKind, Verdict
from functualize.job import Arg, Option, PromptIfMissing, Stdin


@pytest.mark.parametrize("future", [False, True], ids=["eager", "pep563"])
@pytest.mark.parametrize("marker", ["", "Arg()", "Option('-v')", "Stdin()"])
@pytest.mark.parametrize("optional", [False, True], ids=["required", "default-none"])
@pytest.mark.parametrize("reverse", [False, True], ids=["prompt-last", "prompt-first"])
def test_marker_declarations_are_metadata_only(
    future: bool, marker: str, optional: bool, reverse: bool
) -> None:
    markers = (
        ("PromptIfMissing()", marker) if reverse else (marker, "PromptIfMissing()")
    )
    metadata = ", ".join(filter(None, markers))
    annotation = f"Annotated[{'str | None' if optional else 'str'}, {metadata}]"
    source = "from __future__ import annotations\n" if future else ""
    source += (
        f"def job(value: {annotation}{' = None' if optional else ''}):\n    pass\n"
    )
    namespace = {
        "Annotated": Annotated,
        "Arg": Arg,
        "Option": Option,
        "Stdin": Stdin,
        "PromptIfMissing": PromptIfMissing,
    }
    exec(compile(source, "<prompt-marker>", "exec", dont_inherit=True), namespace)
    contract = build_contracts(namespace["job"])[0]
    assert contract.verdict in {Verdict.ACCEPTED_FLAG, Verdict.ACCEPTED_POSITIONAL}
    assert contract.prompt_if_missing is True
    assert contract.required is (not optional)
    assert contract.cli is not None


@pytest.mark.parametrize("future", [False, True], ids=["eager", "pep563"])
def test_invalid_from_step_pair_is_classified_before_skip(future: bool) -> None:
    source = "from __future__ import annotations\n" if future else ""
    source += (
        "def job(value: Annotated[str, FromStep('absent'), PromptIfMissing()]):\n"
        "    pass\n"
    )
    namespace = {
        "Annotated": Annotated,
        "FromStep": FromStep,
        "PromptIfMissing": PromptIfMissing,
    }
    exec(compile(source, "<invalid-pair>", "exec", dont_inherit=True), namespace)
    contracts = build_contracts(namespace["job"])
    assert len(contracts) == 1, (
        "the FromStep fast path must not silently skip this pair"
    )
    assert contracts[0].verdict is Verdict.REJECTED_DISCOVERY
    assert "PromptIfMissing" in (contracts[0].reject_reason or "")


@pytest.mark.parametrize(
    "other", [FromJob("upstream"), Provide("provider"), PromptIfMissing()]
)
def test_injected_or_repeated_prompt_marker_is_rejected(other: object) -> None:
    def job(value: Annotated[str, PromptIfMissing(), other]) -> None:  # type: ignore[valid-type]
        pass

    contract = build_contracts(job)[0]
    assert contract.verdict is Verdict.REJECTED_DISCOVERY


def test_config_field_marker_is_retained_and_unmarked_field_is_not_promptable() -> None:
    class Config(BaseModel):
        prompted: Annotated[str | None, PromptIfMissing()] = None
        ordinary: str = Field(default="legacy")

    marked = build_field_contract("prompted", Config.model_fields["prompted"])
    plain = build_field_contract("ordinary", Config.model_fields["ordinary"])
    assert marked.prompt_if_missing is True
    assert plain.prompt_if_missing is False
    assert marked.default_json is None
    assert plain.default_json == "legacy"


def test_public_marker_is_the_internal_value_type() -> None:
    from functualize._types.cli_markers import PromptIfMissing as Internal

    assert PromptIfMissing is Internal
    assert PromptIfMissing() == PromptIfMissing()


@pytest.mark.parametrize("future", [False, True], ids=["eager", "pep563"])
def test_marked_bool_requiredness_table(future: bool) -> None:
    """B9: a marked bool with no default is required and stays a flag."""
    source = "from __future__ import annotations\n" if future else ""
    source += (
        "def job(\n"
        "    marked: Annotated[bool, PromptIfMissing()],\n"
        "    marked_option: Annotated[bool, Option('-m'), PromptIfMissing()],\n"
        "    marked_arg: Annotated[bool, Arg(), PromptIfMissing()],\n"
        "    marked_nullable: Annotated[bool | None, PromptIfMissing()],\n"
        "    bare: bool,\n"
        "    marked_false: Annotated[bool, PromptIfMissing()] = False,\n"
        "    bare_false: bool = False,\n"
        "):\n    pass\n"
    )
    namespace = {
        "Annotated": Annotated,
        "Arg": Arg,
        "Option": Option,
        "PromptIfMissing": PromptIfMissing,
    }
    exec(compile(source, "<bool-table>", "exec", dont_inherit=True), namespace)
    contracts = {c.name: c for c in build_contracts(namespace["job"])}
    observed = {
        name: (
            c.verdict,
            c.required,
            c.default_kind,
            c.default_json if not c.required else "REQ",
            c.cli.long if c.cli else None,
        )
        for name, c in contracts.items()
    }
    flag, positional = Verdict.ACCEPTED_FLAG, Verdict.ACCEPTED_POSITIONAL
    req, lit = DefaultKind.REQUIRED, DefaultKind.LITERAL
    assert observed == {
        "marked": (flag, True, req, "REQ", "--marked"),
        "marked_false": (flag, False, lit, False, "--marked-false"),
        "marked_option": (flag, True, req, "REQ", "--marked-option"),
        "marked_arg": (positional, True, req, "REQ", None),
        "marked_nullable": (flag, True, req, "REQ", "--marked-nullable"),
        "bare": (flag, False, lit, False, "--bare"),
        "bare_false": (flag, False, lit, False, "--bare-false"),
    }


def test_marked_bool_click_rendering_is_unchanged() -> None:
    """Q1: the live flag still registers as an optional bool on the CLI grammar.

    Readiness for the missing marked value belongs to shared preparation
    (3.2) and the cutover (6.4); CLI reduction omits absent flags without
    raising a missing-flag parse finding.
    """
    from functualize._discovery.providers import extract_signature
    from functualize._primitives.effective_inputs import build_effective_contract
    from functualize._types.descriptors import JobDescriptor
    from functualize.app.utils import build_group_trie, reduce, scan

    def job(
        marked: Annotated[bool, PromptIfMissing()],
        bare: bool = False,
    ) -> None:
        pass

    ec = build_effective_contract(
        JobDescriptor(
            name="job",
            group=None,
            parameters=extract_signature(job).parameters,
        ),
        {},
    )
    items = {item.key: item for item in ec.inputs}
    for name in ("marked", "bare"):
        assert items[name].positional is False
    assert (
        items["marked"].contract is not None
        and items["marked"].contract.prompt_if_missing is True
    )
    assert items["marked"].spellings == ("--marked", "--no-marked")
    trie = build_group_trie([("", "job", "job")], builtin=False)
    reduced = reduce(
        scan(trie, lambda _j: ec, ["job"]), ec, include_transitional_defaults=False
    )
    assert not reduced.findings
    assert dict(reduced.kwargs) == {}
