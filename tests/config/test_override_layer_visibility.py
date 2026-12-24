"""A value set at runtime must be the value every surface reports.

`JobConfigView` has three layers, and `get()` consults them in this order:

    1. the in-memory override layer (`config.set(...)`)
    2. the resolution chain (env -> file -> remote -> default)
    3. the caller's fallback

`resolve_job_fields` — the seam that exists so displays cannot disagree with
the run — used to reach past the view for `config_view._chain` and read layer 2
directly. So a value deposited through `config.set()` was what the run used and
*not* what `info --job` or `builtin env` showed: the one seam written to stop
displays lying had the lie built into it.

The gap: nothing tested the seam against a view with a non-empty override
layer. Every fixture went straight from environment to chain, which is the
one path where reaching past the view happens to give the right answer.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from functualize._config.chain import ResolutionChain
from functualize._config.job_config import JobConfigView, resolve_job_config
from functualize._config.resolved_field import resolve_job_fields
from functualize._config.sources import DefaultSource, EnvSource


class SyncConfig(BaseModel):
    api_url: str = Field(default="https://default.example.com")
    region: str = Field(default="us-east-1")


@pytest.fixture()
def view() -> JobConfigView:
    """A view over a real chain, scoped to the `sync` section."""
    chain = ResolutionChain([EnvSource(), DefaultSource({})])
    return JobConfigView(resolution_chain=chain, default_section_prefix="sync")


def _by_name(fields):
    return {f.name: f for f in fields}


class TestTheOverrideLayerIsVisible:
    def test_an_override_is_reported_with_its_value(self, view):
        view.set("api_url", "https://set-at-runtime.example.com")

        field = _by_name(resolve_job_fields(SyncConfig, "sync", view))["api_url"]

        assert field.value == "https://set-at-runtime.example.com", (
            "the resolution seam does not see the override layer, so every "
            "surface reports a value the run will not use"
        )

    def test_an_override_is_reported_as_an_override(self, view):
        """Reporting the right value under the wrong provenance is half a lie."""
        view.set("api_url", "https://set-at-runtime.example.com")

        field = _by_name(resolve_job_fields(SyncConfig, "sync", view))["api_url"]

        assert field.source == "override"
        assert field.is_set

    def test_an_override_outranks_the_environment(self, view, monkeypatch):
        """It outranks env for the run, so it must outrank env for the display."""
        monkeypatch.setenv("SYNC_REGION", "eu-west-1")
        view.set("region", "ap-south-1")

        field = _by_name(resolve_job_fields(SyncConfig, "sync", view))["region"]

        assert field.value == "ap-south-1"

    def test_the_display_agrees_with_what_the_run_receives(self, view):
        """The property the seam exists for, asserted directly."""
        view.set("api_url", "https://set-at-runtime.example.com")

        reported = _by_name(resolve_job_fields(SyncConfig, "sync", view))["api_url"]
        received = resolve_job_config(SyncConfig, "sync", view, cli_values={})

        assert reported.value == received.api_url


class TestWithoutAnOverrideNothingChanges:
    def test_the_chain_still_answers(self, view, monkeypatch):
        """Guard the guard: the override layer must not shadow normal lookups."""
        monkeypatch.setenv("SYNC_REGION", "eu-west-1")

        field = _by_name(resolve_job_fields(SyncConfig, "sync", view))["region"]

        assert field.value == "eu-west-1"
        assert field.source == "env"

    def test_a_model_default_still_answers(self, view):
        field = _by_name(resolve_job_fields(SyncConfig, "sync", view))["api_url"]

        assert field.value == "https://default.example.com"
        assert field.source == "default"


class TestSourcePresenceAndProvenance:
    """Task 3.1: explicit None/falsy/invalid values stay present with exact provenance."""

    def test_explicit_falsy_and_null_cli_values_stay_present(
        self, view: JobConfigView, monkeypatch: pytest.MonkeyPatch
    ) -> None:

        class PresenceConfig(BaseModel):
            note: str | None = "default-note"
            flag: bool = True
            count: int = 5
            label: str = "default-label"
            items: list[str] = ["x"]
            meta: dict[str, int] = {"a": 1}
            req: str

        monkeypatch.setenv("SYNC_NOTE", "env-note")
        monkeypatch.setenv("SYNC_FLAG", "true")
        monkeypatch.setenv("SYNC_COUNT", "9")
        monkeypatch.setenv("SYNC_LABEL", "env-label")
        monkeypatch.setenv("SYNC_REQ", "env-req")

        fields = _by_name(
            resolve_job_fields(
                PresenceConfig,
                "sync",
                view,
                cli_values={
                    "note": None,
                    "flag": False,
                    "count": 0,
                    "label": "",
                    "items": [],
                    "meta": {},
                },
            )
        )

        assert fields["note"].source == "cli"
        assert fields["note"].value is None
        assert fields["note"].is_set is True
        assert fields["note"].is_missing_required is False

        assert (fields["flag"].source, fields["flag"].value) == ("cli", False)
        assert (fields["count"].source, fields["count"].value) == ("cli", 0)
        assert (fields["label"].source, fields["label"].value) == ("cli", "")
        assert (fields["items"].source, fields["items"].value) == ("cli", [])
        assert (fields["meta"].source, fields["meta"].value) == ("cli", {})
        assert (fields["req"].source, fields["req"].value) == ("env", "env-req")

    def test_explicit_null_override_outranks_env_and_default(
        self, view: JobConfigView, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class NullableConfig(BaseModel):
            note: str | None = "default-note"

        monkeypatch.setenv("SYNC_NOTE", "env-note")
        view.set("note", None)

        field = _by_name(resolve_job_fields(NullableConfig, "sync", view))["note"]
        assert field.source == "override"
        assert field.value is None
        assert field.is_set is True
        assert field.is_missing_required is False

    def test_explicit_null_default_distinct_from_required_unset(
        self, view: JobConfigView
    ) -> None:
        class DefaultConfig(BaseModel):
            note: str | None = None
            req: str

        fields = _by_name(resolve_job_fields(DefaultConfig, "sync", view))
        assert fields["note"].source == "default"
        assert fields["note"].origin == "model default"
        assert fields["note"].value is None
        assert fields["note"].is_set is True
        assert fields["note"].is_missing_required is False

        assert fields["req"].source == "unset"
        assert fields["req"].value is None
        assert fields["req"].is_set is False
        assert fields["req"].is_missing_required is True

    def test_invalid_explicit_value_never_becomes_unset_omission(
        self, view: JobConfigView, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from typing import Annotated

        from functualize.job import PromptIfMissing

        class TypedConfig(BaseModel):
            count: int
            prompted: Annotated[int, PromptIfMissing()]

        monkeypatch.setenv("SYNC_COUNT", "not-an-int")
        fields = _by_name(
            resolve_job_fields(
                TypedConfig, "sync", view, cli_values={"prompted": "still-bad"}
            )
        )
        assert TypedConfig(count=1, prompted=2).prompted == 2
        assert fields["count"].source == "env"
        assert fields["count"].value == "not-an-int"
        assert fields["count"].is_set is True
        assert fields["count"].is_missing_required is False

        assert fields["prompted"].source == "cli"
        assert fields["prompted"].value == "still-bad"
        assert fields["prompted"].is_set is True
        assert fields["prompted"].is_missing_required is False

    def test_one_source_read_per_non_cli_field(
        self, view: JobConfigView, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: dict[str, int] = {}
        original = view.resolve_with_source

        def _spy(key: str, section: str | None = None, **declared: bool):
            calls[key] = calls.get(key, 0) + 1
            return original(key, section, **declared)

        monkeypatch.setattr(view, "resolve_with_source", _spy)
        resolve_job_fields(
            SyncConfig, "sync", view, cli_values={"api_url": "https://cli.example.com"}
        )
        assert calls.get("api_url", 0) == 0
        assert calls == {"region": 1}

    def test_group_scope_preserves_secret_and_env_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.types import Secret  # noqa: TC001

        class GroupSecretConfig(BaseModel):
            token: Secret[str]

        monkeypatch.setenv("DEPLOY_WEB__TOKEN", "s3cr3t")
        chain = ResolutionChain([EnvSource(), DefaultSource({})])
        view = JobConfigView(
            resolution_chain=chain, default_section_prefix="deploy.web", scope="group"
        )
        field = _by_name(
            resolve_job_fields(GroupSecretConfig, "deploy.web", view, scope="group")
        )["token"]
        assert field.env_name == "DEPLOY_WEB__TOKEN"
        assert field.secret is True
        assert field.source == "env"
