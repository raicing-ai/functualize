"""The pre-boot run-tag grammar and layer merge."""

from __future__ import annotations

import re
from pathlib import Path
from types import MappingProxyType

import pytest
from hypothesis import given
from hypothesis import strategies as st

from functualize._config.run_tags import (
    RunTagError,
    merge_layers,
    parse_config_list,
    parse_env,
    parse_flag_list,
    parse_tag,
    resolve_run_tags,
)
from functualize._config.settings_layers import SettingsLayer
from functualize._types.tags import quote_tag


def test_parse_tag_splits_only_first_colon() -> None:
    assert parse_tag("url:https://x", where="--run-tag") == ("url", "https://x")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("harness", "--run-tag 'harness': a run tag is key:value (missing ':')."),
        (":claude", "--run-tag ':claude': a run tag needs a key before ':'."),
        ("harness:", "--run-tag 'harness:': a run tag needs a value after ':'."),
        (
            "model: opus",
            "--run-tag 'model: opus': a run tag cannot contain whitespace.",
        ),
        (
            "k:a,b",
            "--run-tag 'k:a,b': a run tag value cannot contain ','.",
        ),
        (
            "Model:opus",
            "--run-tag 'Model:opus': a run tag key uses a-z, 0-9, '.', '_' and '-'.",
        ),
    ],
)
def test_tag_refusals_are_typed_and_source_specific(text: str, message: str) -> None:
    with pytest.raises(RunTagError) as error:
        parse_tag(text, where="--run-tag")
    assert isinstance(error.value, RunTagError)
    assert str(error.value) == message


def test_value_length_boundary() -> None:
    assert parse_tag("k:" + "x" * 256, where="--run-tag")[1] == "x" * 256
    with pytest.raises(RunTagError, match="cannot exceed 256 characters"):
        parse_tag("k:" + "x" * 257, where="--run-tag")


def test_env_skips_blank_items_and_trims() -> None:
    assert parse_env("${unset}, model:opus".replace("${unset}", "")) == {
        "model": "opus"
    }
    assert parse_env(",,") == {}


@pytest.mark.parametrize(
    ("parse", "items", "message"),
    [
        (
            parse_env,
            "a:b, :x",
            "FUNCTUALIZE_RUN_TAGS item 2 ':x': a run tag needs a key before ':'.",
        ),
        (
            parse_env,
            "s:1,s:2",
            "FUNCTUALIZE_RUN_TAGS gives run tag key 's' twice (items 1 and 2).",
        ),
        (
            parse_config_list,
            ["a:b", ":x"],
            "[run] tags item 2 ':x': a run tag needs a key before ':'.",
        ),
        (
            parse_config_list,
            ["s:1", "s:2"],
            "[run] tags gives run tag key 's' twice (items 1 and 2).",
        ),
        (
            parse_flag_list,
            ["s:1", "s:2"],
            "run tag key 's' is given twice (--run-tag s:1, --run-tag s:2).",
        ),
    ],
)
def test_layer_refusals_are_typed(parse: object, items: object, message: str) -> None:
    with pytest.raises(RunTagError) as error:
        parse(items)  # type: ignore[operator]
    assert isinstance(error.value, RunTagError)
    assert str(error.value) == message


def test_config_type_refusals() -> None:
    with pytest.raises(RunTagError, match="global config must be a list"):
        parse_config_list("a:b")
    with pytest.raises(RunTagError, match="item 2: a run tag must be a string"):
        parse_config_list(["a:b", 42])


def test_cross_layer_override_and_immutable_result() -> None:
    tags = merge_layers(
        parse_config_list(["host:laptop", "model:old"]),
        parse_env("model:opus"),
        parse_flag_list(["model:sonnet"]),
    )
    assert tags == {"host": "laptop", "model": "sonnet"}
    assert isinstance(tags, MappingProxyType)
    with pytest.raises(TypeError):
        tags["model"] = "changed"  # type: ignore[index]


def test_maximum_counts_distinct_merged_keys() -> None:
    first = {f"k{i}": "x" for i in range(32)}
    assert len(merge_layers(first, {"k0": "y"})) == 32
    with pytest.raises(RunTagError, match="at most 32 run tags"):
        merge_layers(first, {"extra": "x"})


def _layer(path: str, kind: str, items: object) -> SettingsLayer:
    prefix = "tool.functualize" if path.endswith("pyproject.toml") else ""
    return SettingsLayer(Path(path), kind, prefix, {"run": {"tags": items}})


def test_selected_layers_merge_from_global_to_nearest_then_env_and_flag() -> None:
    layers = (
        _layer("/checkout/child/.functualize.toml", "project", ["tier:near"]),
        _layer(
            "/checkout/pyproject.toml",
            "project",
            ["host:outer", "tier:outer"],
        ),
        _layer("/home/config.toml", "global", ["host:global", "base:yes"]),
    )

    result = resolve_run_tags(
        layers,
        environ={"FUNCTUALIZE_RUN_TAGS": "tier:env,model:old"},
        flag_items=["model:new"],
    )

    assert dict(result) == {
        "host": "outer",
        "base": "yes",
        "tier": "env",
        "model": "new",
    }
    assert isinstance(result, MappingProxyType)


@pytest.mark.parametrize(
    ("path", "items", "detail"),
    [
        ("/checkout/.functualize.toml", ["a:1", ":x"], "item 2 ':x'"),
        (
            "/checkout/pyproject.toml",
            ["s:1", "s:2"],
            "gives run tag key 's' twice (items 1 and 2)",
        ),
        ("/checkout/.functualize.toml", "a:1", "must be a list of strings"),
    ],
)
def test_selected_file_refusal_names_path_and_item(
    path: str, items: object, detail: str
) -> None:
    with pytest.raises(RunTagError) as error:
        resolve_run_tags((_layer(path, "project", items),), environ={})
    assert path in str(error.value)
    assert detail in str(error.value)
    if path.endswith("pyproject.toml"):
        assert "[tool.functualize.run] tags" in str(error.value)


def test_environment_still_uses_strict_grammar_through_layer_resolver() -> None:
    with pytest.raises(RunTagError, match="FUNCTUALIZE_RUN_TAGS"):
        resolve_run_tags((), environ={"FUNCTUALIZE_RUN_TAGS": "a:1,B"})


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("nightly", {"nightly": None}),
        ("env=prod,nightly", {"env": "prod", "nightly": None}),
        ("note:a=b", {"note": "a=b"}),
        ("deploy:op:up", {"deploy": "op:up"}),
        ("a=b:c", {"a": "b:c"}),
        ("note=a,b", {"note": "a", "b": None}),
        ('note="a,b"', {"note": "a,b"}),
        ('note="a,b" , env=prod', {"note": "a,b", "env": "prod"}),
        ('note="two words"', {"note": "two words"}),
        (r'note="say \"hi\" \\"', {"note": 'say "hi" \\'}),
        ('a=x"y', {"a": 'x"y'}),
        ("env=prod,", {"env": "prod"}),
    ],
)
def test_typed_text_splits_at_commas_and_quotes_keep_them(
    typed: str, expected: dict[str, str | None]
) -> None:
    assert parse_flag_list([typed]) == expected
    assert parse_env(typed) == expected


@pytest.mark.parametrize(
    ("typed", "reason"),
    [
        ("note=two words", "a value with a space in it needs double quotes"),
        ("note= x", "a value with a space in it needs double quotes"),
        ('note="a,b', "the double quote is not closed"),
        ('note="a"b', "or text follows it"),
        (r'note="a\n"', "the double quote is not closed"),
        ('note=""', "needs a value after '='"),
        ("nightly:", "needs a value after ':'"),
        ("=x", "needs a key before '='"),
        ("Nightly", "a run tag key uses"),
        ("func.job", "names that start with 'func.' belong to Functualize"),
        ("ok,func.job=x", "'func.job=x': names that start with 'func.'"),
        ("nightly,nightly=1", "'nightly'"),
    ],
)
def test_typed_text_refusals(typed: str, reason: str) -> None:
    for parse in (parse_env, lambda text: parse_flag_list([text])):
        with pytest.raises(RunTagError) as error:
            parse(typed)
        assert reason.replace("a value with", "a run tag value with") in str(
            error.value
        )


def test_an_empty_flag_is_refused_and_an_empty_variable_is_not() -> None:
    for empty in ("", " ", ","):
        assert parse_env(empty) == {}
        with pytest.raises(RunTagError, match="a run tag is missing"):
            parse_flag_list([empty])


def test_a_settings_string_is_one_tag_with_ordinary_text() -> None:
    assert parse_config_list(
        ["note=a,b", 'q="x"', "s=two words", "nightly", "c: x"]
    ) == {"note": "a,b", "q": '"x"', "s": "two words", "nightly": None, "c": " x"}
    for refused in ("a,b", "Env=1", "x=", "func.job=x", ""):
        with pytest.raises(RunTagError, match="item 1"):
            parse_config_list([refused])


def test_a_name_alone_and_a_value_override_each_other_by_layer() -> None:
    assert merge_layers({"nightly": None}, {"nightly": "1"}) == {"nightly": "1"}
    assert merge_layers({"nightly": "1"}, {"nightly": None}) == {"nightly": None}


# -- What 0.5.1 accepted keeps its meaning ----------------------------------
#
# A copy of the 0.5.1 reader. It exists only to compare.


def _parse_0_5_1(items: list[str]) -> dict[str, str] | None:
    parsed: dict[str, str] = {}
    for item in items:
        key, _, value = item.partition(":")
        if (
            not value
            or any(char.isspace() for char in item)
            or "," in value
            or re.fullmatch(r"[a-z0-9][a-z0-9._-]*", key) is None
            or len(value) > 256
            or key in parsed
        ):
            return None
        parsed[key] = value
    return parsed


def _env_0_5_1(raw: str) -> dict[str, str] | None:
    return _parse_0_5_1([item.strip() for item in raw.split(",") if item.strip()])


def _renamed(tags: dict[str, str]) -> bool:
    """Compatibility items 1 and 2: ``func.`` names and an opening quote."""
    return any(
        key.startswith("func.") or value.startswith('"') for key, value in tags.items()
    )


@given(st.text(alphabet='ab.A:=, -1"\\\n', max_size=12))
def test_text_accepted_by_0_5_1_keeps_its_meaning(raw: str) -> None:
    before = _env_0_5_1(raw)
    if before is not None and not _renamed(before):
        assert parse_env(raw) == before
    single = _parse_0_5_1([raw])
    if single is not None and not _renamed(single):
        assert parse_flag_list([raw]) == single
    if single is not None and not any(key.startswith("func.") for key in single):
        assert parse_config_list([raw]) == single


@given(st.text(min_size=1, max_size=40))
def test_every_value_can_be_typed_in_quotes(value: str) -> None:
    typed = f"note={quote_tag(value)}, nightly"
    assert parse_env(typed) == {"note": value, "nightly": None}
