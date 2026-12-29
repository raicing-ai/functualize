"""Every in-process path that fills a field asks the vault only for a secret one.

The companion of `tests/integration/test_vault_fills_only_secret_fields.py`,
for the paths a child process cannot show directly: runtime jobs, plugin
config, the terminal UI's panels, and the resolution chain itself.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from typing import Annotated, Any

import pytest
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, WithJsonSchema

import functualize
from functualize._app.state import AppState
from functualize._cli.vault_cmd import vault_app
from functualize._config.chain import ResolutionChain
from functualize._config.job_config import (
    JobConfigView,
    coerce_value,
    resolve_job_config,
)
from functualize._config.resolved_field import resolve_job_fields
from functualize._config.sources import CliSource
from functualize._config.vault import SecretsVault, VaultOrigin
from functualize._config.vault_key_resolver import resolve_vault_key
from functualize._config.vault_keys import ENV_VAR, generate_key
from functualize._config.vault_paths import vault_path_for_project
from functualize._primitives.vault_identity import VaultIdentity
from functualize._types.redaction import is_secret_field
from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for
from functualize.types import Secret

STORED = "stored-value-never-printed"


class PlainModel(BaseModel):
    token: str = "plain-default"


class SecretModel(BaseModel):
    token: Secret[str] = Field(default=Secret("secret-default"))


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    (root / "jobs").mkdir()
    for name in ("HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.setenv(ENV_VAR, generate_key())
    monkeypatch.chdir(root)
    AppState.reset()
    yield root
    AppState.reset()


def _store(
    scope: Any, target: str, field: str = "token", environment: str | None = None
) -> None:
    key = resolve_vault_key("p").key
    assert key is not None
    SecretsVault(vault_path_for_project()).put(
        VaultIdentity(scope, target, field, environment).encode(),
        STORED,
        encryption_key=key,
        origin=VaultOrigin.DIRECT,
    )


def _chain() -> ResolutionChain:
    chain = FunctualizeApp(name="p").resolution_chain()
    assert any(source.source_id == "vault" for source in chain.sources)
    return chain


def _view(scope: Any = "group") -> JobConfigView:
    return JobConfigView(_chain(), "pg", scope=scope)


def test_two_models_at_one_address_are_each_judged_by_their_own_field() -> None:
    _store("group", "pg")
    view = _view()

    plain = resolve_job_config(PlainModel, "pg", view, {})
    secret = resolve_job_config(SecretModel, "pg", view, {})

    assert plain.token == "plain-default"
    assert secret.token.get_secret_value() == STORED


def test_get_never_asks_the_vault_and_get_model_asks_for_secrets_only() -> None:
    _store("group", "pg")
    view = _view()

    assert view.get("token") is None
    assert view.get("token", section="pg.child") is None
    assert view.get_model(PlainModel).token == "plain-default"
    assert view.get_model(SecretModel).token.get_secret_value() == STORED


@pytest.mark.parametrize(
    ("model", "expected"), [(PlainModel, "plain-default"), (SecretModel, STORED)]
)
def test_a_job_registered_at_runtime(model: type[BaseModel], expected: str) -> None:
    _store("job", "live")
    seen: list[str] = []

    def live(config) -> None:  # type: ignore[no-untyped-def]
        value = config.token
        seen.append(value.get_secret_value() if isinstance(value, Secret) else value)

    live.__annotations__["config"] = model
    app = FunctualizeApp(name="p")
    app.register_dynamic_job("live", live, config_class=model)
    app.execute(request_for("live"))

    assert seen == [expected]


def test_plugin_config_reads_secrets_only(caplog: pytest.LogCaptureFixture) -> None:
    _store("job", "notifier")
    app = FunctualizeApp(name="p")

    with caplog.at_level(logging.WARNING):
        plain = app.configuration.resolve_model("notifier", PlainModel)
        secret = app.configuration.resolve_model("notifier", SecretModel)

    assert plain.token == "plain-default"  # type: ignore[attr-defined]
    assert secret.token.get_secret_value() == STORED  # type: ignore[attr-defined]
    assert "The vault's value for 'notifier.token' was not used" in caplog.text
    assert STORED not in caplog.text


def test_a_skipped_value_is_not_an_alternative_either(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _store("job", "web")
    monkeypatch.setenv("WEB_TOKEN", "from-env")
    chain = _chain()

    for ask in (chain.resolve, chain.introspect):
        resolved = ask("token", "web")
        assert (resolved.value, resolved.alternatives) == ("from-env", [])
        assert ask("token", "web", secret=True).value == STORED


def test_a_section_leaves_out_names_only_the_vault_knows(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _store("job", "web")
    chain = _chain()

    with caplog.at_level(logging.WARNING):
        assert "token" not in chain.resolve_section("web")
    assert caplog.text == "", "nobody asked for it, so there is nothing to warn about"
    assert "token" not in chain.resolve_section("web", fields={"token": False})
    found = chain.resolve_section("web", fields={"token": True, "absent": True})
    assert {name: item.value for name, item in found.items()} == {"token": STORED}


def test_the_warning_comes_once_per_address_and_never_asks_for_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _store("group", "pg")
    chain = _chain()
    vault = next(s for s in chain.sources if s.source_id == "vault")
    view = JobConfigView(chain, "pg.child", scope="group")

    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            view.get("token")
            view.get("unstored")

    assert caplog.text.count("The vault's value for 'group pg.token' was not used") == 1
    assert "'group pg.child.token' was looked up by name" in caplog.text
    assert vault._lookup_result is None  # type: ignore[attr-defined]


_JOBS = """
from pydantic import BaseModel, Field

from functualize.job import GroupOptions, job
from functualize.types import Secret


class Outer(GroupOptions, group="deploy"):
    key: {0} = Field(default="")


class Config(BaseModel):
    token: {0} = Field(default="")


@job(group="deploy")
def web(config: Config, options: Outer) -> None:
    pass


@job
def solo(config: Config) -> None:
    pass
"""


@pytest.mark.parametrize(
    ("annotation", "filled"),
    [("str", False), ("Secret[str]", True), ("Secret[str] | None", True)],
)
async def test_the_terminal_panels_show_a_stored_value_only_for_a_secret_field(
    project: Path, annotation: str, filled: bool
) -> None:
    from functualize._cli.tui.app import FunctualizeInlineTUI
    from functualize._cli.tui.chain_resolution import (
        build_command_panels,
        build_group_field_defs,
    )

    (project / "jobs" / "deploy.py").write_text(_JOBS.format(annotation))
    _store("group", "deploy", "key")
    _store("job", "solo")
    app = FunctualizeApp(name="p", job_sources=JobSources(directories=["jobs"]))
    app.get_jobs()
    tui = FunctualizeInlineTUI(app)

    [group_field] = build_group_field_defs(tui, "deploy.web", {})
    assert (group_field.value == STORED) is filled
    assert group_field.secret is filled

    async with tui.run_test(size=(120, 40)) as pilot:
        tui._smart_bar.value = "solo"
        await pilot.pause()
        fields = build_command_panels(tui)[0][1].fields
        pending = tui._build_pending_execution("solo")

    [token] = [f for f in fields if f.name == "token"]
    assert token.secret is filled
    assert any(entry.value == STORED for entry in token.chain) is filled
    assert (pending.resolved_values["token"].value == STORED) is filled


@pytest.mark.parametrize(
    ("annotation", "secret"),
    [
        (Secret[str], True),
        (Secret[str] | None, True),
        (Secret[str] | str, False),
        (str | None, False),
    ],
)
def test_which_declarations_count_as_secret(annotation: Any, secret: bool) -> None:
    model = type(
        "Model", (BaseModel,), {"__annotations__": {"f": annotation}, "f": None}
    )
    assert is_secret_field(model.model_fields["f"]) is secret


_NOT_A_CHAIN = {
    "_app/boot.py:VersionResolver.resolve",
    "_cli/tui/dynamic_input_bar.py:self._registry.resolve",
    "_cli/tui/smart_bar_autocomplete.py:self.input_modes.resolve",
    "_config/sources.py:self._path_resolver.resolve",
    "_engine/agent_step.py:self.resolve",
    "_engine/capabilities/runcontext.py:self._di_registry.resolve",
    "_engine/executor.py:self._di_registry.resolve",
    "_engine/job_graph.py:self.resolve",
    "_engine/job_middleware.py:di_registry.resolve",
    "_engine/middleware.py:di_registry.resolve",
    "_engine/notify.py:self.resolve",
    "_engine/workflow_validation.py:resolve",
    "_gate/_registry.py:resolver.resolve",
    "ui/_prompt_widgets.py:self.resolve",
}
"""Calls that share the method's name and look up something else."""

_PLAIN_SETTINGS = {
    ("strict_hierarchy_validation", "general"),
    ("max_invoke_depth", "general"),
    ("url", "runtime_store"),
}
"""Lookups of framework settings that no vault entry may answer."""

_SAYS = {
    "resolve": "secret",
    "introspect": "secret",
    "resolve_with_source": "secret",
    "resolve_section": "fields",
}


def _unmarked_lookups(source: str, name: str) -> list[str]:
    """Every config lookup in ``source`` that leaves out what it is filling.

    By method name, whatever the receiver is called: a new call that is not a
    config lookup has to be listed above, which is the point of looking.
    """
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and (node.args or node.keywords)):
            continue
        call = ast.unparse(node.func)
        wanted = _SAYS.get(call.rpartition(".")[2])
        setting = tuple(ast.literal_eval(a) for a in node.args if _is_text(a))
        if (
            wanted
            and wanted not in {kw.arg for kw in node.keywords}
            and f"{name}:{call}" not in _NOT_A_CHAIN
            and setting not in _PLAIN_SETTINGS
        ):
            found.append(f"{name}:{node.lineno}: {call}")
    return found


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def test_every_config_lookup_says_whether_the_field_is_secret() -> None:
    """Leaving it out is safe, but then a real secret quietly stops arriving."""
    root = Path(functualize.__file__).parent
    assert [
        found
        for path in sorted(root.rglob("*.py"))
        for found in _unmarked_lookups(
            path.read_text(encoding="utf-8"), path.relative_to(root).as_posix()
        )
    ] == []


@pytest.mark.parametrize(
    "call",
    [
        'chain.resolve("token", "web")',
        'anything.resolve(key, section, scope="job")',
        'resolve("token", "web")',
        "source_order.resolve_section(section)",
        "view.resolve_with_source(name)",
        'chain.resolve(key="token", section="web")',
        "chain.resolve(**asked)",
    ],
)
def test_an_unmarked_lookup_is_found_whatever_it_is_called_on(call: str) -> None:
    assert len(_unmarked_lookups(call, "new.py")) == 1


def _sets_secret(schema: dict[str, Any]) -> None:
    schema["secret"] = True


def _adds_an_example(schema: dict[str, Any]) -> None:
    schema["example"] = schema["type"]


class Marking:
    """An annotation that writes the marker while the core schema is built."""

    def __get_pydantic_core_schema__(self, source: Any, handler: Any) -> Any:
        schema = handler(source)
        schema["metadata"] = {"pydantic_js_extra": {"secret": True}}
        return schema


class Foreign:
    """A type pydantic knows nothing about."""


class Declarations(BaseModel):
    """Each way to declare a field; the name says whether it is secret."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    secret_plain: Secret[str]
    secret_optional: Secret[str] | None = None
    secret_alias: Secret[str] | None = Field(None, validation_alias="one")
    secret_choices: Secret[str] | None = Field(
        None, validation_alias=AliasChoices("two", "three")
    )
    secret_marked: str = Field("", json_schema_extra={"secret": True})
    secret_function: str = Field("", json_schema_extra=_sets_secret)
    secret_schema: Annotated[
        str, WithJsonSchema({"type": "string", "secret": True})
    ] = ""
    secret_schema_and_extra: Annotated[
        str, WithJsonSchema({"type": "string", "secret": True})
    ] = Field("", json_schema_extra={"example": "x"})
    secret_core_schema: Annotated[str, Marking()] = ""
    secret_foreign: Annotated[
        Foreign | None, WithJsonSchema({"type": "string", "secret": True})
    ] = None
    open_text: str = ""
    open_alias: str | None = Field(None, validation_alias="four")
    open_function: str = Field("", json_schema_extra=_adds_an_example)
    open_either: Secret[str] | str = ""


def test_a_running_job_and_the_discovery_cache_agree_on_what_is_secret() -> None:
    from functualize._discovery.schema_extractor import extract_field_descriptors

    fields = Declarations.model_fields
    cached = [d.secret for d in extract_field_descriptors(Declarations)]
    running = [is_secret_field(info) for info in fields.values()]

    assert dict(zip(fields, running, strict=True)) == {
        name: name.startswith("secret") for name in fields
    }
    assert cached == running


class OptionalSecret(BaseModel):
    token: Secret[str] | None = None


def test_an_optional_secret_stays_wrapped_on_its_way_to_the_job() -> None:
    _store("group", "pg")

    [shown] = resolve_job_fields(OptionalSecret, "pg", _view(), scope="group")
    assert isinstance(shown.value, Secret)
    assert STORED not in repr(shown)
    annotated = Annotated[Secret[str], "note"] | None
    outside = Annotated[Secret[str] | None, "note"]
    for annotation in (Secret[str] | None, annotated, outside):
        assert isinstance(coerce_value(STORED, annotation), Secret)
        assert coerce_value("", annotation) is None


def test_no_warning_when_a_stronger_source_had_already_answered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _store("job", "web")
    vault = next(s for s in _chain().sources if s.source_id == "vault")
    typed = CliSource({"web.token": "typed"})

    with caplog.at_level(logging.WARNING):
        value = ResolutionChain([typed, vault]).resolve("token", "web", secret=False)
        assert (value.value, caplog.text) == ("typed", "")
        ResolutionChain([vault, typed]).resolve("token", "web", secret=False)
    assert "The vault's value for 'web.token' was not used" in caplog.text


def test_inspect_says_how_an_entry_differs_from_what_is_declared(project: Path) -> None:
    from functualize.app.vault import WinningSource, vault_inspect

    (project / "jobs" / "pg.py").write_text(_CLASS_JOB)
    app = FunctualizeApp(name="p", job_sources=JobSources(directories=["jobs"]))
    environment = app.configuration.active_environment()
    cases = {
        VaultIdentity("group", "pg", "token"): None,
        VaultIdentity("group", "nobody.declares", "token"): "no_declared_field",
        VaultIdentity("job", "shell", "sudo_password"): None,
        VaultIdentity("group", "pg", "port"): "plain_field",
        VaultIdentity("job", "pg.show", "token"): "group_field",
        VaultIdentity("job", "removed", "token"): "no_declared_field",
        VaultIdentity("group", "pg", "token", "elsewhere"): "other_environment",
        VaultIdentity("group", "pg", "token", environment): None,
    }
    for identity in cases:
        _store(identity.scope, identity.target, identity.field, identity.environment)

    for identity, reason in cases.items():
        report = vault_inspect(app, identity)
        assert report.exists, identity
        assert report.mismatch == reason, identity
        assert report.winning_source is (
            WinningSource.UNKNOWN if reason else WinningSource.VAULT
        )


def test_inspect_never_calls_an_entry_that_code_reads_unused(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Deleting a secret on the word of `inspect` must not break a job."""
    _store("job", "notifier")
    app = FunctualizeApp(name="p")
    plugin = app.configuration.resolve_model("notifier", SecretModel)
    view = JobConfigView(app.resolution_chain(), "elsewhere")
    by_section = view.get_model(SecretModel, section="notifier")
    for read in (plugin, by_section):
        assert read.token.get_secret_value() == STORED  # type: ignore[attr-defined]

    vault_app.main(
        ["inspect", "--job", "notifier", "--field", "token"],
        obj={"app": app},
        standalone_mode=False,
    )
    out = capsys.readouterr().out

    assert "no declared field matches this entry; code may still read it" in out
    assert "Would win" not in out


_CLASS_JOB = """
from pydantic import BaseModel

from functualize.job import job
from functualize.types import Secret


@job(group="pg")
class Pg(BaseModel):
    token: Secret[str] = Secret("")
    port: str = "5432"

    def show(self) -> None:
        pass
"""


def test_a_synced_secret_does_not_reach_a_plain_field_below_it(
    project: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from functualize._config.registry import ProviderRegistry
    from functualize.app.presets import remote_first
    from functualize.app.utils import vault_sync

    class Provider:
        def identifier(self) -> str:
            return "fake-sm"

        def is_ready(self) -> bool:
            return True

        def fetch(self, reference: str) -> str:
            return STORED

    monkeypatch.setattr(
        ProviderRegistry,
        "_discover_remote_entry_points",
        lambda self: self.register_remote_provider(Provider()),
    )
    (project / "jobs" / "deploy.py").write_text(_JOBS.format("Secret[str]"))
    (project / "config.base.toml").write_text(
        '[[vault_secret]]\ngroup = "deploy"\nfield = "key"\nsource = "fake-sm://x"\n'
    )
    app = FunctualizeApp(
        name="p",
        config_sources=remote_first(),
        job_sources=JobSources(directories=["jobs"]),
    )
    assert vault_sync(app, cwd=project).failed == ()
    app.refresh()
    view = JobConfigView(app.resolution_chain(), "deploy.web", scope="group")

    class Plain(BaseModel):
        key: str = "plain-default"

    class Marked(BaseModel):
        key: Secret[str] = Secret("")

    with caplog.at_level(logging.WARNING):
        assert resolve_job_config(Plain, "deploy.web", view, {}).key == "plain-default"
    assert "The vault's value for 'group deploy.key' was not used" in caplog.text
    marked = resolve_job_config(Marked, "deploy.web", view, {})
    assert marked.key.get_secret_value() == STORED


async def test_the_terminal_lists_no_stored_value_beside_the_one_that_won(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize._cli.tui.app import FunctualizeInlineTUI
    from functualize._cli.tui.chain_resolution import build_command_panels

    (project / "jobs" / "deploy.py").write_text(_JOBS.format("str"))
    (project / "config.base.toml").write_text('[solo]\ntoken = "from-file"\n')
    monkeypatch.setenv("SOLO_TOKEN", "from-env")
    _store("job", "solo")
    app = FunctualizeApp(name="p", job_sources=JobSources(directories=["jobs"]))
    app.get_jobs()
    tui = FunctualizeInlineTUI(app)

    async with tui.run_test(size=(120, 40)) as pilot:
        tui._smart_bar.value = "solo"
        await pilot.pause()
        fields = build_command_panels(tui)[0][1].fields

    [token] = [f for f in fields if f.name == "token"]
    values = [entry.value for entry in token.chain]
    assert "from-env" in values
    assert STORED not in values
