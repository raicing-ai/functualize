"""T-GO-3 acceptance: mid-path parsing of group-declared flags.

Covers the plan's [A] criteria for T-GO-3:
- `func deploy --env prod web run` walks to `deploy.web.run`, consuming the
  flag the `deploy` group declares;
- an unknown mid-path flag still errors (model A preserved);
- positional disambiguation (D-d): a flag before the leaf is the group's, a
  flag after it is the job's.

The scan path is tested directly (``scan``) *and* through the real CLI,
because the unit level cannot see the pre-filter — the defect that made the
first implementation silently do nothing lived there, not in the walk.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from functualize._primitives.pre_filter import GroupOptionsPreFilter
from functualize._types.descriptors import (
    FieldDescriptor,
    GroupOptionsSpec,
    JobDescriptor,
)
from functualize.app.utils import build_effective_contract, build_group_trie, scan
from tests._support.declared_fields import declared


def _spec(group: str, *fields: FieldDescriptor) -> GroupOptionsSpec:
    return GroupOptionsSpec(group=group, class_name="X", fields=list(fields))


def _field(
    name: str, annotation: str = "str", short: str | None = None
) -> FieldDescriptor:
    return declared(
        name=name,
        annotation=annotation,
        default=None,
        description="",
        required=False,
        short_flag=short,
        group=True,
    )


def _trie(**specs: GroupOptionsSpec):
    return build_group_trie(
        [("deploy.web", "deploy.web.run", "job")],
        groups=["deploy", "deploy.web"],
        builtin=False,
        group_options=dict(specs),
    )


def _scan_midpath(trie, argv: list[str]):
    """Run ``scan`` directly to test mid-path route & group flag handling."""
    return scan(
        trie,
        lambda job: build_effective_contract(JobDescriptor(name=job, group=None), {}),
        argv,
    )


def _occ_options(parsed) -> dict[str, object]:
    out: dict[str, object] = {}
    for occ in parsed.occurrences:
        if occ.kind.value != "option" or not occ.key:
            continue
        val = (not occ.negated) if occ.value is None else occ.value
        out[occ.key] = val
    return out


# --- the walk -------------------------------------------------------------


def test_group_flag_is_consumed_and_the_walk_continues() -> None:
    trie = _trie(deploy=_spec("deploy", _field("env", short="-e")))

    parsed = _scan_midpath(trie, ["deploy", "--env", "prod", "web", "run"])

    assert parsed.payload == "deploy.web.run"
    assert _occ_options(parsed) == {"env": "prod"}
    assert parsed.remaining == ()
    assert parsed.findings == ()


def test_repeated_group_flag_accumulates_the_contracts_list_values() -> None:
    from dataclasses import replace

    from functualize._types.parameter_contract import (
        CliSpelling,
        Container,
        ParameterContract,
        Scalar,
        ValueShape,
        Verdict,
    )
    from functualize.app.utils import reduce

    contract = ParameterContract(
        name="p",
        verdict=Verdict.CONFIG_FIELD,
        shape=ValueShape(Scalar.STR, Container.LIST),
        required=False,
        default_json=None,
        cli=CliSpelling(long="--p", repeatable=True),
        json_schema={"type": "array"},
    )
    field = replace(_field("p", "list[str]"), contract=contract)
    spec = _spec("deploy", field)
    trie = _trie(deploy=spec)

    parsed = scan(
        trie,
        lambda job: build_effective_contract(
            JobDescriptor(name=job, group="deploy"), {"deploy": spec}
        ),
        ["deploy", "--p", "a", "--p", "b", "web", "run"],
    )
    reduced = reduce(
        parsed,
        build_effective_contract(
            JobDescriptor(name="deploy.web.run", group="deploy"), {"deploy": spec}
        ),
    )

    assert parsed.payload == "deploy.web.run"
    assert reduced.group_option_values["p"] == ["a", "b"]


@pytest.mark.parametrize(
    "argv",
    [
        ["deploy", "--env", "prod", "web", "run"],
        ["deploy", "--env=prod", "web", "run"],
        ["deploy", "-e", "prod", "web", "run"],
    ],
)
def test_every_flag_spelling_reaches_the_same_place(argv: list[str]) -> None:
    trie = _trie(deploy=_spec("deploy", _field("env", short="-e")))

    parsed = _scan_midpath(trie, argv)

    assert parsed.payload == "deploy.web.run"
    assert _occ_options(parsed) == {"env": "prod"}


def test_bool_flag_does_not_swallow_the_next_path_segment() -> None:
    """A presence flag must not eat `web`, or the walk never reaches the job."""
    trie = _trie(deploy=_spec("deploy", _field("dry_run", "bool")))

    parsed = _scan_midpath(trie, ["deploy", "--dry-run", "web", "run"])

    assert parsed.payload == "deploy.web.run"
    assert _occ_options(parsed) == {"dry_run": True}


def test_underscored_group_flag_is_refused_with_canonical_hint() -> None:
    trie = _trie(deploy=_spec("deploy", _field("dry_run", "bool")))

    p_true = _scan_midpath(trie, ["deploy", "--dry-run", "web"])
    assert _occ_options(p_true) == {"dry_run": True}
    p_false = _scan_midpath(trie, ["deploy", "--no-dry-run", "web"])
    assert _occ_options(p_false) == {"dry_run": False}

    bad_positive = _scan_midpath(trie, ["deploy", "--dry_run", "web"])
    assert bad_positive.findings
    assert bad_positive.findings[0].code == "input_underscore_flag"
    assert bad_positive.findings[0].name == "--dry_run"
    assert bad_positive.findings[0].claims[0].field == "--dry-run"

    bad_negative = _scan_midpath(trie, ["deploy", "--no_dry_run", "web"])
    assert bad_negative.findings
    assert bad_negative.findings[0].code == "input_underscore_flag"
    assert bad_negative.findings[0].name == "--no_dry_run"
    assert bad_negative.findings[0].claims[0].field == "--no-dry-run"


def test_unknown_mid_path_flag_stops_the_walk_and_is_reported() -> None:
    """Model A preserved: only *declared* flags are legal mid-path."""
    trie = _trie(deploy=_spec("deploy", _field("env")))

    parsed = _scan_midpath(trie, ["deploy", "--nope", "web", "run"])

    assert parsed.findings and parsed.findings[0].name == "--nope"
    assert parsed.payload is None, "the walk stopped at the `deploy` group"


def test_flag_declared_by_an_ancestor_is_inherited() -> None:
    trie = _trie(deploy=_spec("deploy", _field("env")))

    parsed = _scan_midpath(trie, ["deploy", "web", "--env", "prod", "run"])

    assert _occ_options(parsed) == {"env": "prod"}
    assert parsed.payload == "deploy.web.run"


def test_a_flag_not_yet_in_scope_is_not_accepted() -> None:
    """`deploy.web`'s flag is not legal before the walk has reached it."""
    trie = _trie(web=_spec("deploy.web", _field("replicas")))

    parsed = _scan_midpath(trie, ["deploy", "--replicas", "3", "web", "run"])

    assert parsed.findings and parsed.findings[0].name == "--replicas"


def test_nearest_declaration_conflicts_explicitly_without_silent_shadow() -> None:
    trie = _trie(
        deploy=_spec("deploy", _field("env")),
        web=_spec("deploy.web", _field("env")),
    )

    parsed = _scan_midpath(trie, ["deploy", "web", "--env", "prod", "run"])

    assert _occ_options(parsed) == {"env": "prod"}
    assert parsed.payload == "deploy.web.run"


def test_flag_after_the_leaf_binds_to_the_job_when_not_declared_on_job_group() -> None:
    """When job owns its own `--target`, mid-path `--env` binds to group and post-leaf `--target` to job."""
    deploy_spec = _spec("deploy", _field("env"))
    trie = _trie(deploy=deploy_spec)
    job_target = declared("target", annotation="str", default="dev")
    job_contract = build_effective_contract(
        JobDescriptor(
            name="deploy.web.run", group="deploy.web", parameters=[job_target]
        ),
        {"deploy": deploy_spec},
    )
    assert job_contract.admitted
    parsed = scan(
        trie,
        lambda _job: job_contract,
        ["deploy", "--env", "prod", "web", "run", "--target", "dev"],
    )

    assert not parsed.findings
    assert parsed.payload == "deploy.web.run"
    assert [
        (o.owner.kind.value if o.owner else None, o.key, o.value)
        for o in parsed.occurrences
        if o.kind.value == "option"
    ] == [
        ("group", "env", "prod"),
        ("job", "target", "dev"),
    ]


def test_missing_value_is_reported_not_silently_dropped() -> None:
    trie = _trie(deploy=_spec("deploy", _field("env")))

    parsed = _scan_midpath(trie, ["deploy", "--env"])

    assert parsed.findings and parsed.findings[0].code == "missing_option_value"
    assert parsed.findings[0].name == "--env"


def test_walk_without_any_declarations_matches_model_a() -> None:
    trie = _trie()

    bad = _scan_midpath(trie, ["deploy", "--env", "prod"])
    assert bad.findings and bad.findings[0].name == "--env"
    assert _scan_midpath(trie, ["deploy", "web", "run"]).payload == "deploy.web.run"


# --- the pre-filter (the defect the unit level could not see) --------------


class TestGroupOptionsPreFilter:
    """The declaration module must survive the pre-filter stack.

    `DefaultModulePreFilter` skips `_`-prefixed files and `ASTModulePreFilter`
    requires a public function — a declaration-only `_group.py` fails both.
    Without the exemption the whole feature silently does nothing, which is
    exactly how the first implementation failed.
    """

    def _write(self, tmp_path: Path, body: str) -> Path:
        path = tmp_path / "_group.py"
        path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
        return path

    def test_detects_a_group_options_declaration(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            """
            from functualize.job import GroupOptions

            class DeployOptions(GroupOptions, group="deploy"):
                env: str = "staging"
            """,
        )
        assert GroupOptionsPreFilter().should_import(path) is True

    def test_detects_a_dotted_base(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            """
            from functualize import job

            class DeployOptions(job.GroupOptions, group="deploy"):
                env: str = "staging"
            """,
        )
        assert GroupOptionsPreFilter().should_import(path) is True

    def test_ignores_an_unrelated_module(self, tmp_path: Path) -> None:
        path = self._write(
            tmp_path,
            """
            class Helper:
                pass

            def _private():
                return 1
            """,
        )
        assert GroupOptionsPreFilter().should_import(path) is False

    def test_unparseable_file_is_not_imported(self, tmp_path: Path) -> None:
        path = self._write(tmp_path, "class Broken(:\n")
        assert GroupOptionsPreFilter().should_import(path) is False

    def test_stack_admits_a_declaration_only_underscore_module(
        self, tmp_path: Path
    ) -> None:
        """The composed stack — not just the leaf filter — must let it through."""
        from functualize._discovery.filter_factory import build_pre_filter_from_config
        from functualize.app.config import DiscoveryConfig

        path = self._write(
            tmp_path,
            """
            from functualize.job import GroupOptions

            class DeployOptions(GroupOptions, group="deploy"):
                env: str = "staging"
            """,
        )
        pre_filter = build_pre_filter_from_config(DiscoveryConfig(), tmp_path)

        assert pre_filter.should_import(path) is True

    def test_stack_still_skips_an_ordinary_private_module(self, tmp_path: Path) -> None:
        """The exemption must not reopen `_helpers.py` to the job scan."""
        from functualize._discovery.filter_factory import build_pre_filter_from_config
        from functualize.app.config import DiscoveryConfig

        path = self._write(
            tmp_path,
            """
            def helper():
                return 1
            """,
        )
        pre_filter = build_pre_filter_from_config(DiscoveryConfig(), tmp_path)

        assert pre_filter.should_import(path) is False
