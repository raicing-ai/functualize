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
from functualize._types.parameter_contract import Verdict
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
