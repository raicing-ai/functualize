"""The grammar & lazy/live command shells render the decisions made at discovery."""

from __future__ import annotations

import datetime as dt
from enum import Enum
from typing import Annotated
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from pydantic import BaseModel, Field

from functualize._discovery.providers import extract_signature
from functualize._discovery.schema_extractor import extract_field_descriptors
from functualize._primitives.argument_binding import ArgumentBinder
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._primitives.parameter_contract import (
    build_contracts,
    build_field_contract,
)
from functualize._types.descriptors import FieldDescriptor, JobDescriptor
from functualize._types.parameter_contract import Container, Scalar
from functualize.app.adapters.click_params import create_job_click_command
from functualize.app.adapters.lazy_command import make_lazy_command
from functualize.app.utils import build_group_trie, reduce, scan
from functualize.job.markers import Option
from functualize.types import Secret


class Color(Enum):
    RED = "red"
    BLUE = "blue"


class TypedSecretConfig(BaseModel):
    credential: Secret[str] = Secret("typed-key")
    public: str = "public-key"


class MarkedSecretConfig(BaseModel):
    credential: str = Field(default="marked-key", json_schema_extra={"secret": True})
    public: str = "public-key"


def _ec(fn: object, config_class: type[BaseModel] | None = None):
    params = extract_signature(fn).parameters  # type: ignore[arg-type]
    cfg = extract_field_descriptors(config_class) if config_class is not None else []
    return build_effective_contract(
        JobDescriptor(
            name=getattr(fn, "__name__", "job"),
            group=None,
            parameters=params,
            config_fields=cfg,
        ),
        {},
    )


def _by_key(ec) -> dict[str, object]:
    return {item.key: item for item in ec.inputs}


def test_required_marked_option_has_no_null_default() -> None:
    def run(p: Annotated[str, Option("-p")]) -> None:
        pass

    item = _by_key(_ec(run))["p"]
    assert item.contract is not None  # type: ignore[attr-defined]
    assert item.contract.required is True  # type: ignore[attr-defined]
    assert item.positional is False  # type: ignore[attr-defined]
    assert item.spellings == ("--p", "-p")  # type: ignore[attr-defined]
    assert item.contract.default_json == "__REQUIRED__"  # type: ignore[attr-defined]


def test_iso_duration_and_typed_default() -> None:
    def run(p: dt.timedelta = dt.timedelta(minutes=5)) -> None:
        pass

    ec = _ec(run)
    trie = build_group_trie([("", "run", "job")], builtin=False)
    binder = ArgumentBinder()
    contracts = build_contracts(run)

    r1 = reduce(
        scan(trie, lambda _j: ec, ["run", "--p", "PT1H"]),
        ec,
        include_transitional_defaults=False,
    )
    r2 = reduce(
        scan(trie, lambda _j: ec, ["run"]),
        ec,
        include_transitional_defaults=False,
    )
    b1 = binder.bind(run, contracts, dict(r1.kwargs), surface="app.cli")["p"]
    b2 = binder.bind(run, contracts, dict(r2.kwargs), surface="app.cli")["p"]
    assert b1 == dt.timedelta(hours=1) and isinstance(b1, dt.timedelta)
    assert b2 == dt.timedelta(minutes=5) and isinstance(b2, dt.timedelta)


def test_list_and_variadic_tuple_are_repeatable_options() -> None:
    def run(items: list[str] = [], pairs: tuple[str, ...] = ()) -> None:  # noqa: B006
        pass

    ec = _ec(run)
    items = _by_key(ec)
    assert items["items"].contract.cli.repeatable is True  # type: ignore[attr-defined]
    assert items["pairs"].contract.cli.repeatable is True  # type: ignore[attr-defined]
    trie = build_group_trie([("", "run", "job")], builtin=False)
    reduced = reduce(
        scan(
            trie,
            lambda _j: ec,
            ["run", "--items", "a", "--items", "b", "--pairs", "x", "--pairs", "y"],
        ),
        ec,
        include_transitional_defaults=False,
    )
    bound = ArgumentBinder().bind(
        run, build_contracts(run), dict(reduced.kwargs), surface="app.cli"
    )
    assert bound == {"items": ["a", "b"], "pairs": ("x", "y")}


def test_cached_fields_and_live_contracts_share_rendered_spellings() -> None:
    def run(verbose: bool = False, items: list[str] = []) -> None:  # noqa: B006
        pass

    contracts = build_contracts(run)
    fields = [
        FieldDescriptor(
            name=contract.name,
            default=contract.default_json,
            description=contract.description,
            required=contract.required,
            contract=contract,
        )
        for contract in contracts
    ]
    cold = _by_key(_ec(run))
    warm = _by_key(
        build_effective_contract(
            JobDescriptor(name="run", group=None, config_fields=fields), {}
        )
    )
    assert cold.keys() == warm.keys()
    for name in cold:
        assert cold[name].positional == warm[name].positional  # type: ignore[attr-defined]
        assert cold[name].spellings == warm[name].spellings  # type: ignore[attr-defined]
        assert (
            cold[name].contract.shape.container  # type: ignore[attr-defined]
            == warm[name].contract.shape.container  # type: ignore[attr-defined]
            == (Container.LIST if name == "items" else Container.NONE)
        )


@pytest.mark.parametrize(
    ("config_class", "secret_value"),
    [
        (TypedSecretConfig, "typed-key"),
        (MarkedSecretConfig, "marked-key"),
    ],
)
def test_secret_config_help_matches_cached_help_without_exposing_default(
    config_class: type[BaseModel], secret_value: str
) -> None:
    def run(config: config_class) -> None:  # type: ignore[valid-type]
        pass

    desc = JobDescriptor(
        name="run",
        group=None,
        module_path="test.mod",
        source_file="/tmp/test.py",
        config_fields=extract_field_descriptors(config_class),
    )
    mock_app = MagicMock()
    mock_app.get_job.return_value = None
    live_cmd = create_job_click_command(
        "run",
        run,
        job_config_class=config_class,
        app=mock_app,  # type: ignore[arg-type]
        surface="app.cli",
    )
    cached_cmd = make_lazy_command(desc, mock_app, surface="app.cli")

    runner = CliRunner()
    live_help = runner.invoke(live_cmd, ["--help"])
    cached_help = runner.invoke(cached_cmd, ["--help"])
    assert live_help.exit_code == cached_help.exit_code == 0
    assert live_help.output == cached_help.output
    assert secret_value not in live_help.output
    assert "public-key" in live_help.output


def test_the_live_command_hands_a_choice_to_the_door_as_text() -> None:
    """The grammar scanner offers choice spellings; the binding door makes the member."""

    def run(color: Color) -> None:
        pass

    ec = _ec(run)
    assert ec.inputs[0].contract is not None
    assert ec.inputs[0].contract.shape is not None
    assert ec.inputs[0].contract.shape.scalar is Scalar.ENUM
    trie = build_group_trie([("", "run", "job")], builtin=False)
    for raw, expected in (("red", Color.RED), ("blue", Color.BLUE)):
        reduced = reduce(
            scan(trie, lambda _j: ec, ["run", raw]),
            ec,
            include_transitional_defaults=False,
        )
        assert reduced.kwargs == {"color": raw}
        bound = ArgumentBinder().bind(
            run, build_contracts(run), dict(reduced.kwargs), surface="app.cli"
        )
        assert bound == {"color": expected}


def test_group_config_field_remains_an_option_without_a_click_default() -> None:
    class Options(BaseModel):
        target: str = Field(default="staging", description="deployment target")

    info = Options.model_fields["target"]
    contract = build_field_contract("target", info, group=True)
    field = FieldDescriptor(
        name="target",
        default="staging",
        description=contract.description,
        required=False,
        from_config_model=True,
        contract=contract,
    )
    ec = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=[field]), {}
    )
    item = _by_key(ec)["target"]
    assert item.positional is False  # type: ignore[attr-defined]
    assert "--target" in item.spellings  # type: ignore[attr-defined]
    trie = build_group_trie([("", "job", "job")], builtin=False)
    reduced = reduce(
        scan(trie, lambda _j: ec, ["job"]), ec, include_transitional_defaults=False
    )
    assert reduced.kwargs == {}
