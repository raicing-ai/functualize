"""The cached descriptor must agree with the live model.

The TUI resolves nothing about a field's *declaration*. It reads `secret`,
`required` and `default` from the cached `FieldDescriptor`, because
`build_command_panels` runs while the user types and importing a job module on
every keystroke would forfeit true-lazy boot (warm boot: zero imports). That is
deliberate — see ADR-008, Addendum A1.

It leaves one risk, and it is not the one the review first named. The risk is
not a second resolver drifting from the first: both readers bottom out in the
same `ResolutionChain`. The risk is the *cache* drifting from the *model*. If
it does, the TUI masks the wrong field and nothing notices, because every TUI
test would still be internally consistent with the cache it was given.

This module is the join. It asserts that what the cache carries is what the
live model says — for every declaration property a surface acts on.
"""

from __future__ import annotations

from enum import StrEnum

import pytest
from pydantic import BaseModel, Field

from functualize._config.chain import ResolutionChain
from functualize._config.job_config import JobConfigView
from functualize._config.resolved_field import resolve_job_fields
from functualize._config.sources import DefaultSource, EnvSource
from functualize._discovery.schema_extractor import extract_field_descriptors
from functualize._types.descriptors import _field_from_dict, _field_to_dict
from functualize.types import Secret  # noqa: TC001


class Mode(StrEnum):
    FAST = "fast"
    THOROUGH = "thorough"


class WideConfig(BaseModel):
    """Every declaration shape a surface has to render differently."""

    required_plain: str = Field(description="required, no default")
    required_secret: Secret[str] = Field(description="required credential")
    optional_secret: str = Field(
        default="", description="optional", json_schema_extra={"secret": True}
    )
    defaulted: str = Field(default="a-default")
    sort_key: str = Field(default="created_at")
    count: int = Field(default=10)
    flag: bool = Field(default=False)
    mode: Mode = Field(default=Mode.FAST)
    targets: list[str] = Field(default_factory=lambda: ["one"])


def _cached() -> dict[str, object]:
    """Descriptors as the TUI sees them: extracted, then through the cache."""
    return {
        fd.name: _field_from_dict(_field_to_dict(fd))
        for fd in extract_field_descriptors(WideConfig)
    }


def _resolved() -> dict[str, object]:
    """The same fields as the CLI seam derives them from the live model."""
    chain = ResolutionChain([EnvSource(), DefaultSource({})])
    view = JobConfigView(resolution_chain=chain, default_section_prefix="wide")
    return {f.name: f for f in resolve_job_fields(WideConfig, "wide", view)}


FIELD_NAMES = sorted(WideConfig.model_fields)


class TestTheCacheAndTheModelAgree:
    def test_every_field_is_present_in_both(self):
        assert sorted(_cached()) == FIELD_NAMES
        assert sorted(_resolved()) == FIELD_NAMES

    @pytest.mark.parametrize("name", FIELD_NAMES)
    def test_secretness_agrees(self, name):
        """The property the TUI masks on."""
        assert _cached()[name].secret is _resolved()[name].secret, (
            f"the cached descriptor and the live model disagree about whether "
            f"{name!r} is a secret — the TUI masks from the cache"
        )

    @pytest.mark.parametrize("name", FIELD_NAMES)
    def test_requiredness_agrees(self, name):
        """The property both surfaces render as `not set (required)`."""
        assert _cached()[name].required is _resolved()[name].required


class TestTheDeclarationsAreWhatTheyClaim:
    """Anchors, so a change to the extractor is a deliberate edit here."""

    def test_the_two_secret_markers_both_arrive(self):
        cached = _cached()
        assert cached["required_secret"].secret is True, "Secret[str] lost its marker"
        assert cached["optional_secret"].secret is True, "json_schema_extra lost"

    def test_a_secretish_name_is_not_a_secret(self):
        assert _cached()["sort_key"].secret is False

    def test_a_required_field_reads_as_required_on_both_sides(self):
        assert _cached()["required_plain"].required is True
        assert _resolved()["required_plain"].is_missing_required is True

    def test_a_secret_default_is_never_written_to_the_cache(self):
        """The cache is a file on disk; a credential must not reach it.

        `optional_secret` defaults to `""`, so this is asserted on the shape
        rather than the value: `_serialize_default` drops a secret's default
        outright, whatever it holds.
        """

        class WithSecretDefault(BaseModel):
            credential: str = Field(
                default="dev-key-in-the-default",
                json_schema_extra={"secret": True},
            )

        serialized = [
            _field_to_dict(fd) for fd in extract_field_descriptors(WithSecretDefault)
        ]
        assert serialized[0]["default"] is None
        assert "dev-key-in-the-default" not in repr(serialized)


# ── Cold and warm descriptors carry the same declaration (tasks 2.1/2.2) ────

_FID_OPTS = """
from typing import Annotated

from functualize.job import GroupOptions, PromptIfMissing


class ShipOptions(GroupOptions, group="fid"):
    region: Annotated[str, PromptIfMissing()] = "us"
"""

_FID_JOBS = """
from typing import Annotated

import fid_opts
from pydantic import BaseModel, Field

from functualize.job import PromptIfMissing, RunContext, job
from functualize.types import Secret

CALLS = []


def _made() -> str:
    CALLS.append("factory")
    return "made"


@job(group="fid")
def ship(
    opts: fid_opts.ShipOptions,
    name: Annotated[str, PromptIfMissing()],
    label: str = "x",
    note: str | None = None,
    stamp: str = Field(default_factory=_made),
) -> str:
    return name


@job(group="vault")
class Vault(BaseModel):
    password: Secret[str] = Secret("hunter2-default")
    rounds: int = 3

    def rotate(self, rc: RunContext, force: bool = False) -> str:
        return "ok"
"""

#: Independently written from the declarations above:
#: (required, default kind, prompt marker, secret).
_EXPECTED = {
    "fid.ship": {
        "name": (True, "required", True, False),
        "label": (False, "literal", False, False),
        "note": (False, "none", False, False),
        "stamp": (False, "factory", False, False),
    },
    "vault.rotate": {
        "force": (False, "literal", False, False),
        "password": (False, "literal", False, True),
        "rounds": (False, "literal", False, False),
    },
}


def _declared(descriptor) -> dict[str, tuple[object, ...]]:
    fields = {f.name: f for f in (*descriptor.parameters, *descriptor.config_fields)}
    return {
        name: (
            f.contract.required,
            f.contract.default_kind.value,
            f.contract.prompt_if_missing,
            f.secret,
        )
        for name, f in fields.items()
        if f.contract is not None and f.contract.json_schema is not None
    }


@pytest.fixture
def fidelity_project(tmp_path, monkeypatch):
    project = tmp_path / "project"
    jobs = project / "jobs"
    jobs.mkdir(parents=True)
    (project / ".functualize").mkdir()
    (jobs / "fid_opts.py").write_text(_FID_OPTS, encoding="utf-8")
    (jobs / "fid_jobs.py").write_text(_FID_JOBS, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    import sys

    # Each test's project imports its own `fid_opts`; a cached module from an
    # earlier test would hand this one another directory's class.
    for name in ("fid_opts", "fid_jobs"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(home))
    for key, suffix in (
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_STATE_HOME", ".local/state"),
    ):
        monkeypatch.setenv(key, str(home / suffix))
    from pathlib import Path

    monkeypatch.setattr(Path, "home", lambda: home)
    return tmp_path, jobs


def _boot(jobs):
    from functualize._app.state import AppState
    from functualize.app import FunctualizeApp, JobSources

    AppState.reset()
    app = FunctualizeApp(
        name="fidelity", job_sources=JobSources(directories=[str(jobs)], lazy=True)
    )
    try:
        return {name: app.get_job(name) for name in _EXPECTED}
    finally:
        AppState.reset()


class TestColdAndWarmAgree:
    def test_declared_metadata_survives_the_cache(self, fidelity_project) -> None:
        import sys

        _, jobs = fidelity_project
        cold = _boot(jobs)
        warm = _boot(jobs)
        assert all(d.function is not None for d in cold.values())
        assert all(d.function is None for d in warm.values())  # really warm
        for name, expected in _EXPECTED.items():
            assert _declared(cold[name]) == expected, name
            assert _declared(warm[name]) == expected, name
        # Discovery never ran the default factory.
        module = next(
            m
            for m in list(sys.modules.values())
            if getattr(m, "__file__", "") == str(jobs / "fid_jobs.py")
        )
        assert module.CALLS == []

    def test_injection_identity_survives_the_cache(self, fidelity_project) -> None:
        _, jobs = fidelity_project
        for descriptor in (_boot(jobs)["fid.ship"], _boot(jobs)["fid.ship"]):
            opts = {c.name: c for c in descriptor.omitted_contracts}["opts"]
            assert opts.injection is not None
            assert opts.injection.declaration == f"{jobs / 'fid_opts.py'}:ShipOptions"

    def test_cache_holds_no_secret_default_or_live_capability(
        self, fidelity_project
    ) -> None:
        root, jobs = fidelity_project
        _boot(jobs)
        written = [p.read_text(encoding="utf-8") for p in root.rglob("cache.json")]
        assert written, "the cold boot wrote no discovery cache"
        for text in written:
            assert "hunter2-default" not in text
            assert "input_collector" not in text
            assert '"made"' not in text

    def test_a_changed_marker_is_not_served_from_the_stale_cache(
        self, fidelity_project
    ) -> None:
        """D12: a declaration change invalidates the persisted projection."""
        _, jobs = fidelity_project
        _boot(jobs)
        assert _declared(_boot(jobs)["fid.ship"])["label"][2] is False
        source = jobs / "fid_jobs.py"
        source.write_text(
            source.read_text(encoding="utf-8").replace(
                'label: str = "x"',
                'label: Annotated[str, PromptIfMissing()] = "x"',
            ),
            encoding="utf-8",
        )
        changed = _boot(jobs)["fid.ship"]
        assert _declared(changed)["label"] == (False, "literal", True, False)
        assert _declared(_boot(jobs)["fid.ship"])["label"][2] is True


def test_resolve_job_fields_can_defer_default_factory_evaluation() -> None:
    calls: list[str] = []

    def make_token() -> str:
        calls.append("called")
        return "generated-token"

    class FactoryConfig(BaseModel):
        token: str = Field(default_factory=make_token)

    chain = ResolutionChain([EnvSource(), DefaultSource({})])
    view = JobConfigView(resolution_chain=chain, default_section_prefix="factory")

    deferred = resolve_job_fields(
        FactoryConfig, "factory", view, evaluate_defaults=False
    )
    assert calls == []
    assert len(deferred) == 1
    assert deferred[0].source == "default"
    assert deferred[0].is_set is True
    assert deferred[0].has_default_factory is True
    assert deferred[0].value is None

    evaluated = resolve_job_fields(FactoryConfig, "factory", view)
    assert calls == ["called"]
    assert evaluated[0].source == "default"
    assert evaluated[0].has_default_factory is True
    assert evaluated[0].value == "generated-token"
