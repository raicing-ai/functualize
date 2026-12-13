"""Failing-first grammar unit witnesses for `scan` and `reduce` (plan Req 3, PD-1, PD-3)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Annotated

from functualize._discovery.group_options_extractor import extract_group_options_spec
from functualize._discovery.providers import extract_signature
from functualize._primitives.command_scan import scan
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._primitives.occurrence_reduction import reduce
from functualize._types.cli_markers import Arg, Option, Stdin
from functualize._types.descriptors import GroupOptionsSpec, JobDescriptor
from functualize._types.group_options import GroupOptions
from functualize._types.invocation import OccurrenceKind, PendingKind
from functualize.app.utils import build_group_trie
from functualize.job import PromptIfMissing

if TYPE_CHECKING:
    from functualize._types.naming import GroupTrie


class EnvOpts(GroupOptions, group="deploy"):
    env: str = "dev"
    dry_run: bool = False


class OffPathOpts(GroupOptions, group="auth"):
    profile: str = "default"


def _descriptor(
    fn: object,
    *,
    name: str,
    group: str | None = None,
) -> JobDescriptor:
    sig = extract_signature(fn)  # type: ignore[arg-type]
    return JobDescriptor(
        name=name,
        group=group,
        parameters=sig.parameters,
        config_fields=sig.parameters,
        omitted_contracts=sig.omitted_contracts,
    )


def _setup() -> tuple[GroupTrie, dict[str, JobDescriptor], dict[str, GroupOptionsSpec]]:
    def ship(
        target: Annotated[str, Arg()],
        env_opts: EnvOpts,
        auth_opts: OffPathOpts,
        verbose: Annotated[bool, Option("-v", "--verbose")] = False,
        quiet: Annotated[bool, Option("-q", "--quiet")] = False,
        name: Annotated[str, Option("-n", "--name")] = "",
        label: Annotated[str, Option("--label")] = "",
        count: Annotated[int, Option("--count")] = 1,
        tags: Annotated[list[str], Option("--tags")] = [],  # noqa: B006
    ) -> None:
        pass

    def dual(
        env: Annotated[str, Option("--env")] = "dev",
        item: Annotated[str, Arg()] = "default-item",
    ) -> None:
        pass

    def web(
        service: Annotated[str, Arg()] = "api",
    ) -> None:
        pass

    def unused_job(
        env_opts: Annotated[str, Option("--only-mine")] = "x",
    ) -> None:
        pass

    def stream(
        data: Annotated[Iterator[str], Stdin()],
        bare_stdin: Annotated[str, Stdin(flag="--from-file")] = "",
    ) -> None:
        pass

    def default_factory_job(
        item: Annotated[str, Option("--item")] = "x",
        no_opt: Annotated[bool, Option("--flag")] = False,
    ) -> None:
        pass

    group_specs = {
        "deploy": extract_group_options_spec(EnvOpts),
        "auth": extract_group_options_spec(OffPathOpts),
    }
    descriptors = {
        "deploy.ship": _descriptor(ship, name="deploy.ship", group="deploy"),
        "deploy": _descriptor(dual, name="deploy", group=None),
        "deploy.web": _descriptor(web, name="deploy.web", group="deploy"),
        "deploy.unused": _descriptor(unused_job, name="deploy.unused", group="deploy"),
        "stream": _descriptor(stream, name="stream", group=None),
        "factory-job": _descriptor(default_factory_job, name="factory-job"),
    }
    trie = build_group_trie(
        [(d.group, d.name, "job") for d in descriptors.values()],
        [],
        group_options=group_specs,
    )
    return trie, descriptors, group_specs


def _scan_and_reduce(argv: list[str], *, partial: bool = False):
    trie, descriptors, group_specs = _setup()
    contracts = {
        name: build_effective_contract(desc, group_specs)
        for name, desc in descriptors.items()
    }
    parsed = scan(trie, lambda j: contracts[j], argv, partial=partial)
    contract = contracts[parsed.payload] if parsed.payload else None
    reduced = reduce(parsed, contract) if contract is not None else None
    return parsed, reduced


def test_syntax_table_preserved_rows() -> None:
    """Every preserved row of plan.md Requirement 3 scans & reduces identically."""
    # Short cluster -vq + -nfoo + -n=foo + --label=foo + value taking -5 / --verbose
    parsed, reduced = _scan_and_reduce(
        [
            "deploy",
            "ship",
            "-vq",
            "-nfoo",
            "--label=--verbose",
            "--count",
            "-5",
            "prod",
        ]
    )
    assert parsed.findings == ()
    assert reduced is not None and reduced.findings == ()
    assert reduced.kwargs == {
        "verbose": True,
        "quiet": True,
        "name": "foo",
        "label": "--verbose",
        "count": "-5",
        "target": "prod",
    }

    # Short with '=' and mixed cluster -vnfoo
    _, r_eq = _scan_and_reduce(["deploy", "ship", "-vn=bar", "prod"])
    assert r_eq is not None and r_eq.findings == ()
    assert r_eq.kwargs["verbose"] is True and r_eq.kwargs["name"] == "=bar"

    # Collection repeat in order + group flag AFTER job token + equal typed scalar repeat
    _, r_rep = _scan_and_reduce(
        [
            "deploy",
            "ship",
            "prod",
            "--tags",
            "a",
            "--tags",
            "b",
            "--count",
            "2",
            "--count",
            "02",
            "--env",
            "staging",
            "--profile",
            "ops",
        ]
    )
    assert r_rep is not None and r_rep.findings == ()
    assert r_rep.kwargs["tags"] == ["a", "b"]
    assert r_rep.kwargs["count"] == "02" or int(str(r_rep.kwargs["count"])) == 2
    assert r_rep.group_option_values == {"env": "staging", "profile": "ops"}

    # Negative number as positional without '--' refuses; with '--' passes as literal tail
    p_neg, _ = _scan_and_reduce(["deploy", "ship", "-5"])
    assert any(f.code == "unknown_option" and f.name == "-5" for f in p_neg.findings)

    p_lit, r_lit = _scan_and_reduce(["deploy", "ship", "-v", "--", "-q"])
    assert p_lit.findings == ()
    assert [o.token for o in p_lit.occurrences if o.kind is OccurrenceKind.LITERAL] == [
        "-q"
    ]
    assert r_lit is not None and r_lit.literal_tail == ("-q",)
    assert r_lit.kwargs["target"] == "-q"


def test_approved_refusals_and_dual_node_child_outrank() -> None:
    """Repeat conflict, underscore refusal, bool=false hint, unused group opt, dual node."""
    # Unequal scalar repeat conflicts deterministically (PD-1: ordered by position)
    _, r_conflict = _scan_and_reduce(
        [
            "deploy",
            "--env",
            "prod",
            "--env",
            "staging",
            "ship",
            "--count",
            "2",
            "--count",
            "3",
            "x",
        ]
    )
    assert r_conflict is not None
    assert [f.code for f in r_conflict.findings] == [
        "input_repeat_conflict",
        "input_repeat_conflict",
    ]
    assert [f.name for f in r_conflict.findings] == ["env", "count"]

    # Underscore group flag refused naming canonical hyphenated form (G-1)
    p_under, _ = _scan_and_reduce(["deploy", "--dry_run", "ship", "x"])
    assert any(
        f.code == "input_underscore_flag"
        and any(c.field == "--dry-run" for c in f.claims)
        for f in p_under.findings
    )

    # Inline value on bool flag refuses with '--no-...' hint
    p_inline, _ = _scan_and_reduce(["deploy", "--dry-run=false", "ship", "x"])
    assert any(
        f.code == "input_inline_bool"
        and any("--no-dry-run" in c.field for c in f.claims)
        for f in p_inline.findings
    )

    # Unconsumed path group option refuses cleanly
    _, r_unused = _scan_and_reduce(["deploy", "--env", "prod", "unused"])
    assert r_unused is not None
    assert [f.code for f in r_unused.findings] == ["unused_group_option"]

    # Child token on dual node outranks positional (web navigates to deploy.web)
    p_child, _ = _scan_and_reduce(["deploy", "web"])
    assert p_child.path == ("deploy", "web") and p_child.payload == "deploy.web"

    # Bare dual node selects dual job; option keeps dual job
    p_dual, r_dual = _scan_and_reduce(["deploy", "--env", "prod"])
    assert p_dual.path == ("deploy",) and p_dual.payload == "deploy"
    assert r_dual is not None and r_dual.kwargs == {"env": "prod"}

    # Granted stdin flag parses as long option; stdin-only (long=None, stdin_flag=None) accepts no CLI flag
    _, r_stdin = _scan_and_reduce(["stream", "--from-file", "in.txt"])
    assert r_stdin is not None and r_stdin.kwargs == {"bare_stdin": "in.txt"}

    from functualize._types.descriptors import FieldDescriptor
    from functualize._types.parameter_contract import (
        CliSpelling,
        Container,
        ParameterContract,
        Scalar,
        ValueShape,
        Verdict,
    )

    stdin_only_c = ParameterContract(
        name="raw",
        verdict=Verdict.ACCEPTED_FLAG,
        shape=ValueShape(Scalar.STR, Container.NONE),
        required=False,
        default_json="",
        cli=CliSpelling(long=None, stdin=True, stdin_flag=None),
        json_schema={"type": "string"},
    )
    raw_fd = FieldDescriptor(
        name="raw",
        default="",
        description="",
        required=False,
        is_stdin=True,
        contract=stdin_only_c,
    )
    ec_stdin = build_effective_contract(
        JobDescriptor(
            name="stdin-only", group=None, parameters=(raw_fd,), config_fields=()
        ),
        {},
    )
    t_stdin = build_group_trie([(None, "stdin-only", "job")], [])
    p_bad_stdin = scan(t_stdin, lambda _j: ec_stdin, ["stdin-only", "--raw", "x"])
    assert any(f.code == "unknown_option" for f in p_bad_stdin.findings)


def test_partial_mode_and_unadmitted_contract_never_picks_winner() -> None:
    """partial=True reports pending without error; conflicted contracts emit admission findings."""
    p_val, _ = _scan_and_reduce(["deploy", "ship", "--label"], partial=True)
    assert p_val.pending is not None
    assert p_val.pending.kind is PendingKind.EXPECTS_VALUE
    assert p_val.pending.key == "label"

    p_lit, _ = _scan_and_reduce(["deploy", "ship", "z", "--", "a"], partial=True)
    assert p_lit.pending is not None
    assert p_lit.pending.kind is PendingKind.IN_LITERAL_TAIL

    class ClashOpts(GroupOptions, group="clash"):
        target: str = "a"

    def clash(
        opts: ClashOpts,
        target: Annotated[str, Option("--target")] = "b",
    ) -> None:
        pass

    desc = _descriptor(clash, name="clash.run", group="clash")
    specs = {"clash": extract_group_options_spec(ClashOpts)}
    trie = build_group_trie([(desc.group, desc.name, "job")], [], group_options=specs)
    contract = build_effective_contract(desc, specs)
    parsed = scan(trie, lambda _j: contract, ["clash", "run", "--target", "x"])
    assert any(f.code == "input_name_conflict" for f in parsed.findings)


def test_pd3_variadic_arg_remains_absent_through_reduce_and_unmarked_bool() -> None:
    """PD-3: omitted variadic Arg stays ABSENT in reduce; marked vs unmarked bool."""

    def with_empty_var(
        marked_req_bool: Annotated[bool, PromptIfMissing()],
        pure_req_bool: bool,
        unmarked_bool: bool = False,
        items: Annotated[tuple[str, ...], Arg()] = (),
    ) -> None:
        pass

    def with_nonempty_var(
        items: Annotated[tuple[str, ...], Arg()] = ("a", "b"),
    ) -> None:
        pass

    d_empty = _descriptor(with_empty_var, name="empty-var")
    d_nonempty = _descriptor(with_nonempty_var, name="nonempty-var")
    c_empty = build_effective_contract(d_empty, {})
    c_nonempty = build_effective_contract(d_nonempty, {})
    trie = build_group_trie(
        [(None, "empty-var", "job"), (None, "nonempty-var", "job")], []
    )

    p1 = scan(trie, lambda _n: c_empty, ["empty-var"])
    r1 = reduce(p1, c_empty)
    assert "items" not in r1.kwargs, "PD-3: omitted variadic must stay absent"
    assert "marked_req_bool" not in r1.kwargs, "PromptIfMissing bool stays absent"
    assert "pure_req_bool" not in r1.kwargs, (
        "omitted bool kept absent for binder default"
    )

    p2 = scan(trie, lambda _n: c_nonempty, ["nonempty-var"])
    r2 = reduce(p2, c_nonempty)
    assert "items" not in r2.kwargs, "PD-3: non-empty variadic default stays absent"

    p3 = scan(trie, lambda _n: c_nonempty, ["nonempty-var", "x", "y"])
    r3 = reduce(p3, c_nonempty)
    assert r3.kwargs["items"] == ["x", "y"]
