"""The query language: answers, refusals with their place, and two laws."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from functualize._primitives.tag_query import OriginTag, TagQueryError, parse_query
from functualize._types.tags import provided_job_tags, quote_tag, split_tag


def _run(job: str = "", start: str = "", *, name: str = "x") -> list[OriginTag]:
    tags: list[OriginTag] = [("job", split_tag(t)) for t in job.split("|") if t]
    tags += [("start", split_tag(t)) for t in start.split("|") if t]
    tags += [
        (None, tag) for tag in provided_job_tags(name, name.rpartition(".")[0] or None)
    ]
    return tags


@pytest.mark.parametrize(
    ("query", "job", "start", "expected"),
    [
        ("team=data", "team=data", "", True),
        ("team = data", "team=data", "", True),
        ("team:data", "team=data", "", True),
        ("team=data", "team:data", "", True),
        ("team=data", "team=Data", "", False),
        ("team!=data", "team=web", "", True),
        ("team!=data", "", "", True),
        ("team!=data", "team=data", "", False),
        ("team and team!=data", "", "", False),
        ("quality", "quality", "", True),
        ("quality", "quality=good", "", True),
        ("quality=good", "quality", "", False),
        ("env in (prod, staging)", "", "env=staging", True),
        ("env in (prod,staging)", "", "env=dev", False),
        ("env not in (prod, staging)", "", "env=dev", True),
        ("env not in (prod, staging)", "", "", True),
        ("team=data and env=prod", "team=data", "env=prod", True),
        ("team=data and env=prod", "team=data", "", False),
        ("team=data or team=web", "team=web", "", True),
        ("not slow", "", "", True),
        ("not slow", "slow", "", False),
        ("not not slow", "slow", "", True),
        ("(team=data or team=web) and slow", "team=web|slow", "", True),
        # `and` binds before `or`, and `not` before both.
        ("a or b and c", "a", "", True),
        ("(a or b) and c", "a", "", False),
        ("not a and b", "b", "", True),
        ("not (a and b)", "b", "", True),
        # Two origins, and two values from one origin.
        ("start/team=ops", "team=data", "team=ops", True),
        ("start/team=data", "team=data", "team=ops", False),
        ("job/team=data", "team=data", "team=ops", True),
        ("team=tax", "team=billing|team=tax", "", True),
        ("team!=tax", "team=billing|team=tax", "", False),
        # Names that are words, labels, and values that need care.
        ('"in"=4', "in=4", "", True),
        ("android", "android", "", True),
        ('"Data Team"', "Data Team", "", True),
        ('not "x(y)"', "Data Team", "", True),
        ('note="two words"', "", "note=two words", True),
        ('note in ("a,b", c)', "", "note=a,b", True),
        ('q="say \\"hi\\""', "", 'q=say "hi"', True),
        ("path=start/x", "", "path=start/x", True),
        ("u=p=q", "", "u=p=q", True),
        ("a=!@/:", "", "a=!@/:", True),
    ],
)
def test_answers(query: str, job: str, start: str, expected: bool) -> None:
    assert parse_query(query, scope="run").matches(_run(job, start)) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [("infra.plan", True), ("infra.db.backup", True), ("infrared.scan", False)],
)
def test_a_group_holds_its_subgroups_and_nothing_else(
    name: str, expected: bool
) -> None:
    query = parse_query("func.group=infra", scope="job")
    assert query.matches(_run(name=name)) is expected


@pytest.mark.parametrize(
    ("query", "position", "reason"),
    [
        ("", 0, "the query is empty"),
        ("  ", 0, "the query is empty"),
        ("team=data env=prod", 10, "expected 'and', 'or' or the end"),
        ("env in ()", 8, "a value is missing"),
        ("env in prod", 7, "expected '(' after 'in'"),
        ("env in (a b)", 10, "expected ',' or ')'"),
        ("a==b", 1, "write '=' instead of '=='"),
        ("a == b", 2, "write '=' instead of '=='"),
        ("a=", 2, "a value is missing"),
        ("a && b", 2, "write 'and' instead of '&&'"),
        ("a || b", 2, "write 'or' instead of '||'"),
        ("!slow", 0, "write 'not' instead of '!'"),
        ("a=1, b=2", 3, "write 'and' instead of ','"),
        ("a AND b", 2, "write 'and' in small letters"),
        ("NOT a", 0, "write 'not' in small letters"),
        ("(a", 2, "expected ')'"),
        ("a and", 5, "a tag name is missing"),
        ("and=1", 0, "'and' cannot stand here; a tag called and needs quotes"),
        ("not=1", 0, "a tag called not needs quotes"),
        ('"team=data"', 0, "write a tag without quotes, or quote only its value"),
        ('"Data Team"=x', 0, '"Data Team" is a label, so it has no value'),
        ('a="b', 2, "the quote is not closed, or has a wrong backslash"),
        ('a="b\\n"', 2, "the quote is not closed, or has a wrong backslash"),
        ('a=x"y', 2, "a value with a double quote in it needs quotes"),
        ("a@b", 0, "this is not a tag name; other text needs quotes"),
        ("step/a=1", 0, "unknown origin 'step'; use 'job/', 'start/' or 'live/'"),
        ("start/func.job=x", 0, "func.job has no origin; write it without 'start/'"),
    ],
)
def test_a_mistake_is_refused_at_its_place(
    query: str, position: int, reason: str
) -> None:
    with pytest.raises(TagQueryError) as caught:
        parse_query(query, scope="run")
    assert (caught.value.reason, caught.value.position) == (reason, position)
    assert str(caught.value) == f"{reason}\n  {query}\n  {' ' * position}^"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("live/quality=suspect", True),
        ("live/quality", True),
        ("quality=suspect", True),
        ("live/quality=good", False),
        ("start/quality=suspect", False),
        ("live/env=prod", False),
        ("live/quality=suspect and start/env=prod", True),
        ("not live/env", True),
    ],
)
def test_live_tags_have_their_own_origin(query: str, expected: bool) -> None:
    run = [
        ("job", split_tag("quality=good")),
        ("start", split_tag("env=prod")),
        ("live", split_tag("quality=suspect")),
    ]
    assert parse_query(query, scope="run").matches(run) is expected


def test_a_job_search_refuses_live_tags_at_their_place() -> None:
    with pytest.raises(TagQueryError) as caught:
        parse_query("team=data and live/quality", scope="job")
    assert caught.value.reason == "jobs have no live tags; only runs do"
    assert caught.value.position == 14


def test_an_unknown_provided_name_lists_the_known_ones() -> None:
    with pytest.raises(TagQueryError, match=r"no tag func\.color; it has func\.job"):
        parse_query("func.color=red", scope="run")


@pytest.mark.parametrize(
    ("query", "position", "listed"),
    [
        ("func.status=failed", 12, "abandoned"),
        ("func.status in (failure, nope)", 25, "failure"),
        ("func.surface=nope", 13, "mcp.tool"),
    ],
)
def test_an_unknown_state_or_surface_lists_the_known_ones(
    query: str, position: int, listed: str
) -> None:
    with pytest.raises(TagQueryError) as caught:
        parse_query(query, scope="run")
    assert caught.value.position == position
    assert listed in caught.value.reason


@pytest.mark.parametrize(
    "query", ["func.status=failure", "a and func.surface=http", "start/env=prod"]
)
def test_a_job_search_refuses_what_only_runs_have(query: str) -> None:
    parse_query(query, scope="run")
    with pytest.raises(TagQueryError, match="only runs do"):
        parse_query(query, scope="job")


def test_deep_nesting_is_a_refusal_and_a_long_query_is_not() -> None:
    with pytest.raises(TagQueryError, match="nested too deeply"):
        parse_query("(" * 5000 + "a" + ")" * 5000, scope="run")
    long = parse_query(" or ".join(["a=1"] * 5000 + ["b"]), scope="run")
    assert long.matches(_run("b"))


def test_a_query_says_which_names_it_uses() -> None:
    query = parse_query('func.job=x or (team and not "Data Team")', scope="job")
    assert query.names == {"func.job", "team", "Data Team"}


_NAMES = st.sampled_from(["a", "b", "c"])
_VALUES = st.sampled_from(["1", "2"])
_TERMS = st.one_of(
    _NAMES,
    st.builds("{}={}".format, _NAMES, _VALUES),
    st.builds("{}!={}".format, _NAMES, _VALUES),
    st.builds("start/{}={}".format, _NAMES, _VALUES),
    st.builds("{} not in ({}, 3)".format, _NAMES, _VALUES),
)
_QUERIES = st.recursive(
    _TERMS,
    lambda inner: st.one_of(
        st.builds("({} and {})".format, inner, inner),
        st.builds("({} or {})".format, inner, inner),
        st.builds("not {}".format, inner),
    ),
    max_leaves=8,
)
_TAG_LISTS = st.lists(
    st.tuples(
        st.sampled_from(["job", "start"]),
        st.one_of(_NAMES, st.builds("{}={}".format, _NAMES, _VALUES)).map(split_tag),
    ),
    max_size=5,
)


@given(_QUERIES, _TAG_LISTS)
def test_a_query_and_its_not_split_everything_in_two(
    query: str, tags: list[OriginTag]
) -> None:
    found = parse_query(query, scope="run").matches(tags)
    assert parse_query(f"not ({query})", scope="run").matches(tags) is not found


@given(st.text(min_size=1))
def test_a_quoted_value_finds_its_own_tag(value: str) -> None:
    query = parse_query(f"note={quote_tag(value)}", scope="run")
    assert query.matches([("start", split_tag(f"note={value}"))])


@given(st.text(min_size=1).filter(lambda text: split_tag(text).name is None))
def test_a_quoted_label_finds_itself_or_is_reserved(label: str) -> None:
    try:
        query = parse_query(quote_tag(label), scope="run")
    except TagQueryError:
        assert label.startswith("func.")
    else:
        assert query.matches([("job", split_tag(label))])
