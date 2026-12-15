"""Round-trip: what the grammar renders, the dispatch parser accepts.

Spec AC-10's defect class, pinned as properties: two surfaces used to keep
their own copies of the flag vocabulary, and a divergence between the render
side (the click builders) and the accept side (func's pre-boot dispatch
parser) is what ``_types/flag_grammar.py`` exists to end. Each test here
derives its expectation **from the grammar tables** — never from a second
hand-written list — and asks an actual surface whether it honours the entry.

The surfaces asked:

- ``_cli/dispatch.py`` — ``detect_mode`` (routes by skipping flags and their
  values), ``is_known_global_flag`` (the "move it before the group" error
  path), ``_extract_global_options`` (pre-boot value assignment).
- ``_primitives/effective_inputs.py`` + ``_types/flag_grammar.py`` —
  ``build_effective_contract`` + ``accepted_spellings``, the single grammar
  spelling authority for job fields, group options, and warm discovery.

The ``flag_grammar`` values are data, not behaviour; a table entry no surface
honours is invisible until a user types it. These tests walk every entry in
the tables and check the surface answers for it.
"""

from __future__ import annotations

import pytest

from functualize._cli.dispatch import (
    Mode,
    _extract_global_options,
    detect_mode,
    is_known_global_flag,
)
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import (
    FieldDescriptor,
    GroupOptionsSpec,
    JobDescriptor,
)
from functualize._types.flag_grammar import (
    GLOBAL_BOOL_FLAGS,
    GLOBAL_OPTIONS_ALWAYS_VALUE,
    GLOBAL_OPTIONS_WITH_VALUE,
    OPTIONAL_VALUE_VALID_SET,
    flag_aliases,
    match_group_flag,
    negative_aliases,
    negative_flag_for,
)
from tests._support.declared_fields import declared


def _effective_spellings(
    fields: list[FieldDescriptor],
) -> dict[str, tuple[list[str], list[str]]]:
    """Return (positive_and_short, negative) spellings from the effective grammar."""
    ec = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=fields), {}
    )
    siblings = {item.key for item in ec.inputs}
    out: dict[str, tuple[list[str], list[str]]] = {}
    for item in ec.inputs:
        neg_flag = negative_flag_for(item.key, siblings)
        neg = [s for s in item.spellings if neg_flag is not None and s == neg_flag]
        pos = [s for s in item.spellings if s not in neg]
        out[item.key] = (pos, neg)
    return out


_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

_ALWAYS_VALUE_SAMPLE = "some-value"  # any non-dash token is fine for dispatch


def _sample_value(flag: str) -> str:
    """A value ``_extract_global_options`` will not reject for ``flag``.

    Most value flags accept any token; ``--log-level`` validates at the end of
    extraction, ``--discovery-depth`` parses an int, and the two selection-table
    flags validate against their own grammar valid-set.
    """
    if flag == "--log-level":
        return "DEBUG"
    if flag == "--discovery-depth":
        return "3"
    valid, _default = OPTIONAL_VALUE_VALID_SET.get(flag, ((), ""))
    if valid:
        return next(iter(valid))
    return _ALWAYS_VALUE_SAMPLE


def _field(
    name: str,
    annotation: str = "str",
    default: object = None,
    required: bool = False,
    short_flag: str | None = None,
    from_config_model: bool = False,
) -> FieldDescriptor:
    return declared(
        name=name,
        annotation=annotation,
        default=default,
        description=f"{name} field",
        required=required,
        short_flag=short_flag,
        from_config_model=from_config_model,
    )


# ─── The tables are internally consistent ───────────────────────────────────


def test_every_value_flag_is_always_value_and_the_tables_agree() -> None:
    # One arity: a flag is boolean or value-required. GLOBAL_OPTIONS_WITH_VALUE
    # is the global-flag detector's table; a flag it knows that ALWAYS_VALUE
    # does not would be one whose value the pre-boot parser never consumes,
    # and the reverse would be a flag invisible to --flag=value detection and
    # to the "move it before the group" advice.
    assert GLOBAL_OPTIONS_WITH_VALUE == GLOBAL_OPTIONS_ALWAYS_VALUE


def test_bool_flags_never_take_a_value() -> None:
    # A bool in a value table would make detect_mode eat the command name after
    # it (the --force comment in dispatch.py names exactly this failure).
    assert GLOBAL_BOOL_FLAGS.isdisjoint(GLOBAL_OPTIONS_WITH_VALUE)


def test_valid_set_covers_value_required_selection_flags() -> None:
    # OPTIONAL_VALUE_VALID_SET carries the accepted explicit values for the
    # value-required flags that have a selection table. A key outside
    # GLOBAL_OPTIONS_ALWAYS_VALUE is dead vocabulary — no parser branch reads
    # it — and the two flags whose arity moved in this change must both carry
    # their table so the invalid-value sentence can name the values.
    assert set(OPTIONAL_VALUE_VALID_SET) <= GLOBAL_OPTIONS_ALWAYS_VALUE
    assert {"--emit-format", "--perf-report"} <= set(OPTIONAL_VALUE_VALID_SET)
    for flag, (valid, default) in OPTIONAL_VALUE_VALID_SET.items():
        assert valid, f"{flag} has an empty valid set"
        # The default names what an *absent* flag means; it is no longer fed
        # back through validation (a bare flag is a missing value), but it
        # stays a legal explicit value so the default is typeable by name.
        assert default in valid, f"{flag}: default {default!r} not in its valid set"


# ─── Every value flag is accepted by the pre-boot dispatch parser ───────────


@pytest.mark.parametrize("flag", sorted(GLOBAL_OPTIONS_WITH_VALUE))
def test_dispatch_knows_every_value_flag(flag: str) -> None:
    # is_known_global_flag answers "one of func's own global flags" for the
    # misplaced-after-the-group error. Both spellings must be known.
    assert is_known_global_flag(flag)
    assert is_known_global_flag(f"{flag}=value")


@pytest.mark.parametrize("flag", sorted(GLOBAL_OPTIONS_WITH_VALUE))
def test_detect_mode_consumes_every_value_flag_with_its_value(
    flag: str,
) -> None:
    # `func <flag> <value> <job>` must route to the job: the flag and its value
    # are skipped, the job name is the first positional. For selection-table
    # flags the sample comes from the grammar's own valid set so it survives
    # validation.
    argv = ["func", flag, _sample_value(flag), "job"]
    mode, effective = detect_mode(argv, job_names={"job"})
    assert mode is Mode.JOB, f"{argv}: expected JOB, got {mode}"
    assert effective == ["job"], f"{argv}: value leaked as positional: {effective}"


def test_detect_mode_bool_flags_stand_alone() -> None:
    # A boolean never eats the next token: `func --no-dotenv deploy` routes to
    # the job, and the job name is the first positional.
    for flag in sorted(GLOBAL_BOOL_FLAGS):
        argv = ["func", flag, "job"]
        mode, effective = detect_mode(argv, job_names={"job"})
        assert mode is Mode.JOB, f"{argv}: expected JOB, got {mode}"
        assert effective == ["job"], f"{argv}: bool consumed the job name"
        assert is_known_global_flag(flag)


@pytest.mark.parametrize("flag", sorted(GLOBAL_OPTIONS_ALWAYS_VALUE))
def test_extract_assigns_value_after_every_always_value_flag(flag: str) -> None:
    # `--flag value`: both tokens consumed, the positional is the next one.
    opts, _cli = _extract_global_options(["func", flag, _sample_value(flag), "job"])
    assert opts.first_positional_index == 2, f"{flag}: value not consumed"


@pytest.mark.parametrize("flag", sorted(GLOBAL_OPTIONS_WITH_VALUE))
def test_extract_accepts_equals_spelling_for_every_value_flag(flag: str) -> None:
    # `--flag=value`: one token, value stored, positional is the next one.
    value = _sample_value(flag)
    opts, _cli = _extract_global_options(["func", f"{flag}={value}", "job"])
    assert opts.first_positional_index == 1, f"{flag}=value: not consumed as one"
    # The value must actually have been stored, not merely skipped.
    assigned = {
        name: getattr(opts, name)
        for name in (
            "log_level",
            "dotenv_file",
            "config_directory",
            "discovery_depth",
            "require_file_import",
            "require_file_prefix",
            "require_file_postfix",
            "require_file_marker",
            "require_job_prefix",
            "require_job_postfix",
            "require_job_decorators",
            "exclude",
            "perf_report",
            "perf_filter",
            "output",
            "import_libs",
            "run_tags",
        )
    }
    assert any(v is not None for v in assigned.values()), f"{flag}=value: dropped"


@pytest.mark.parametrize("flag", sorted(GLOBAL_OPTIONS_ALWAYS_VALUE))
def test_no_value_flag_is_spellable_as_a_bare_flag(flag: str) -> None:
    # A value-required flag with nothing after it is a usage error, not a
    # routing question: extraction exits 2 with the missing-value sentence
    # and assigns nothing. There is no spelling in which the flag stands
    # alone — the withdrawn lookahead used to leave it bare and default it.
    with pytest.raises(SystemExit) as exc_info:
        _extract_global_options(["func", flag])
    assert exc_info.value.code == 2, f"{flag}: bare flag did not exit 2"


# ─── The click builder's flag pair agrees with the negative rule ────────────


@pytest.mark.parametrize(
    "name", ["cache", "dry_run", "force", "prompt_gates", "a_long_field_name"]
)
def test_builder_renders_the_pair_negative_flag_for_names(name: str) -> None:
    # A plain boolean field renders as the grammar pair --x/--no-x: positive,
    # and negative — and the negative half is exactly negative_flag_for's answer.
    pos, neg = _effective_spellings([_field(name, annotation="bool", default=True)])[
        name
    ]
    assert pos == [f"--{name.replace('_', '-')}"]
    assert neg == [negative_flag_for(name, {name})]


def test_builder_pair_with_short_flag_and_underscore_name() -> None:
    # The short spelling rides the positive half; the negative half still is
    # negative_flag_for's answer (hyphenated), not an underscore variant.
    field = _field("dry_run", annotation="bool", default=True, short_flag="-n")
    pos, neg = _effective_spellings([field])["dry_run"]
    assert pos == ["--dry-run", "-n"]
    assert neg == ["--no-dry-run"]


def test_sibling_named_no_x_collapses_the_pair_to_the_positive_half() -> None:
    # negative_flag_for's ownership rule, through the effective grammar: a
    # sibling literally named no_cache owns the --no-cache spelling, so cache
    # has no negative half while no_cache has --no-cache/--no-no-cache.
    fields = [
        _field("cache", annotation="bool", default=True),
        _field("no_cache", annotation="bool", default=True),
    ]
    by_key = _effective_spellings(fields)
    assert by_key["cache"][0] == ["--cache"]
    assert by_key["cache"][1] == []
    assert by_key["no_cache"][0] == ["--no-cache"]
    assert by_key["no_cache"][1] == [
        negative_flag_for("no_cache", {"cache", "no_cache"})
    ]


def test_config_model_bool_renders_the_same_pair() -> None:
    # Group options are config-model fields (from_config_model=True) —
    # the same negative_flag_for decision must survive.
    field = _field("cache", annotation="bool", default=True, from_config_model=True)
    pos, neg = _effective_spellings([field])["cache"]
    assert pos == ["--cache"]
    assert neg == ["--no-cache"]


def test_value_field_renders_no_negative_half() -> None:
    # negative_flag_for does not know the field's type; accepted_spellings checks
    # Scalar.BOOL so a str field must not grow a --no- half.
    pos, neg = _effective_spellings([_field("env", annotation="str", default="dev")])[
        "env"
    ]
    assert pos == ["--env"]
    assert neg == []


# ─── Aliases the grammar produces are aliases match_group_flag matches ──────


@pytest.mark.parametrize(
    "name,annotation",
    [
        ("dry_run", "bool"),
        ("cache", "bool"),
        ("env", "str"),
        ("max_retries", "int"),
    ],
)
def test_every_positive_alias_matches_back_to_its_field(
    name: str, annotation: str
) -> None:
    field = _field(name, annotation=annotation, default=None)
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOptions", fields=[field])
    for alias in flag_aliases(field):
        matched = match_group_flag(alias, [spec])
        assert matched is not None, f"{alias}: grammar alias not matched back"
        matched_field, inline, negated = matched
        assert matched_field.name == name, f"{alias} resolved to {matched_field.name}"
        assert inline is None
        assert negated is False


@pytest.mark.parametrize("name", ["dry_run", "cache"])
def test_every_negative_alias_matches_back_as_a_negation(name: str) -> None:
    field = _field(name, annotation="bool", default=True)
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOptions", fields=[field])
    for alias in negative_aliases(field, [field.name]):
        matched = match_group_flag(alias, [spec])
        assert matched is not None, f"{alias}: negative alias not matched back"
        matched_field, inline, negated = matched
        assert matched_field.name == name
        assert inline is None
        assert negated is True


def test_rendered_pair_spellings_match_back_through_the_group_matcher() -> None:
    # The full circle for one surface: build the effective grammar spellings,
    # then walk the legacy matcher over every spelling the grammar emits.
    fields = [
        _field("cache", annotation="bool", default=True),
        _field("no_cache", annotation="bool", default=True),
        _field("env", annotation="str", default="dev"),
    ]
    spec = GroupOptionsSpec(group="deploy", class_name="DeployOptions", fields=fields)
    ec = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=fields), {}
    )
    rendered = [spelling for item in ec.inputs for spelling in item.spellings]
    # Ownership comes from the grammar's own alias sets: a rendered spelling
    # must resolve to the one field that declares it. --no-cache selects
    # no_cache positively (its own name) — not cache negatively — which is
    # exactly the collision negative_flag_for decides.
    names = [field.name for field in fields]
    resolved = [match_group_flag(spelling, [spec]) for spelling in rendered]
    assert all(m is not None for m in resolved), "a rendered spelling is unparseable"
    for spelling, matched in zip(rendered, resolved, strict=True):
        field, _inline, _negated = matched
        owners = [
            f.name
            for f in fields
            if spelling in flag_aliases(f) or spelling in negative_aliases(f, names)
        ]
        assert owners == [field.name], (
            f"{spelling}: matcher said {field.name}, grammar owners are {owners}"
        )
