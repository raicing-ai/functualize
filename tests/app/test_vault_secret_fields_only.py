"""Every in-process path that fills a field asks the vault only for a secret one.

The companion of `tests/integration/test_vault_fills_only_secret_fields.py`,
for the paths a child process cannot show directly: runtime jobs, plugin
config, the terminal UI's panels, and the resolution chain itself.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel, Field

import functualize
from functualize._app.state import AppState
from functualize._config.job_config import JobConfigView, resolve_job_config
from functualize._config.vault import SecretsVault, VaultOrigin
from functualize._config.vault_key_resolver import resolve_vault_key
from functualize._config.vault_keys import ENV_VAR, generate_key
from functualize._config.vault_paths import vault_path_for_project
from functualize._primitives.vault_identity import VaultIdentity
from functualize._types.redaction import is_secret_field
from functualize.app import FunctualizeApp, JobSources
from functualize.app.core import request_for
from functualize.types import Secret

if TYPE_CHECKING:
    from functualize._config.chain import ResolutionChain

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


def _store(scope: Any, target: str, field: str = "token") -> None:
    key = resolve_vault_key("p").key
    assert key is not None
    SecretsVault(vault_path_for_project()).put(
        VaultIdentity(scope, target, field).encode(),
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
    assert "The vault holds a value for 'notifier.token'" in caplog.text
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

    assert caplog.text.count("The vault holds a value for") == 1
    assert "group pg.child.token" in caplog.text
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


_PLAIN_SETTINGS = {"strict_hierarchy_validation", "max_invoke_depth"}


def test_every_chain_call_says_whether_the_field_is_secret() -> None:
    """Leaving it out is safe, but then a real secret quietly stops arriving."""
    root = Path(functualize.__file__).parent
    unsaid = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and "chain" in ast.unparse(node.func.value)
            ):
                continue
            wanted = {
                "resolve": "secret",
                "introspect": "secret",
                "resolve_section": "fields",
            }.get(node.func.attr)
            first = node.args[0] if node.args else None
            name = first.value if isinstance(first, ast.Constant) else None
            if (
                wanted
                and wanted not in {kw.arg for kw in node.keywords}
                and name not in _PLAIN_SETTINGS
            ):
                unsaid.append(f"{path.relative_to(root)}:{node.lineno}")
    assert unsaid == []
