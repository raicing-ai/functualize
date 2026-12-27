"""One tag: how a text splits, what is reserved, and the provided job tags."""

from __future__ import annotations

import pytest

from functualize._types.tags import (
    Tag,
    is_reserved,
    provided_job_tags,
    quote_tag,
    split_tag,
)


@pytest.mark.parametrize(
    ("text", "name", "value"),
    [
        ("slow", "slow", None),
        ("team=data", "team", "data"),
        ("team:data", "team", "data"),
        ("note:a=b", "note", "a=b"),
        ("note=a:b", "note", "a:b"),
        ("deploy:op:up", "deploy", "op:up"),
        ("job.owner:ana", "job.owner", "ana"),
        ("note=two words", "note", "two words"),
    ],
)
def test_a_tag_splits_at_the_first_separator(
    text: str, name: str, value: str | None
) -> None:
    assert split_tag(text) == Tag(name, value, text)
    assert split_tag(text).key == name


@pytest.mark.parametrize("text", ["Data Team", "Env=prod", "nightly=", "=x", "", "é"])
def test_what_does_not_fit_is_a_label_with_its_whole_text(text: str) -> None:
    assert split_tag(text) == Tag(None, None, text)
    assert split_tag(text).key == text


def test_only_the_func_prefix_is_reserved() -> None:
    assert is_reserved("func.job")
    assert is_reserved("func.anything=x")
    assert not is_reserved("func")
    assert not is_reserved("function=x")


def test_a_job_sits_in_every_enclosing_group() -> None:
    texts = [tag.text for tag in provided_job_tags("infra.db.backup", "infra.db")]
    assert texts == [
        "func.job=infra.db.backup",
        "func.group=infra",
        "func.group=infra.db",
    ]


def test_a_job_without_a_group_has_no_group_tag() -> None:
    assert [tag.text for tag in provided_job_tags("load", None)] == ["func.job=load"]


def test_quote_escapes_quotes_and_backslashes() -> None:
    assert quote_tag('a "b" \\c') == '"a \\"b\\" \\\\c"'
