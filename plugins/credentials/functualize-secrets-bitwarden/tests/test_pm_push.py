"""Password Manager push through the provider port and the installed CLI."""

from __future__ import annotations

import base64
import json
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from functualize_secrets_bitwarden import PasswordManagerProvider
from functualize_secrets_bitwarden._pm_client import BwValueNotComparableError

from tests._harness.backends import install_bw_shim
from tests._harness.project import JourneyProject
from tests.conftest import ITEM_ID, OTHER_ITEM_ID, PASSWORD_VALUE, SESSION_KEY, pm_item

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests._harness.backends import BwShim

_LOCAL = "fixture-local-value-that-must-not-be-printed-214d"


@pytest.mark.parametrize(
    ("field", "path"),
    [
        ("password", ("login", "password")),
        ("username", ("login", "username")),
        ("totp", ("login", "totp")),
        ("notes", ("notes",)),
        ("uri", ("login", "uris", 0, "uri")),
        ("field:api-key", ("fields", 0, "value")),
    ],
)
def test_store_edits_only_the_addressed_field_using_stdin(
    bw_shim: Callable[..., BwShim], field: str, path: tuple[str | int, ...]
) -> None:
    item = pm_item()
    expected = deepcopy(item)
    target: Any = expected
    for key in path[:-1]:
        target = target[key]
    original = target[path[-1]]
    target[path[-1]] = _LOCAL
    shim = bw_shim(items=[item], session=SESSION_KEY)
    provider = PasswordManagerProvider()

    assert provider.current(f"{ITEM_ID}/{field}") == original
    provider.store(f"{ITEM_ID}/{field}", _LOCAL)
    assert provider.current(f"{ITEM_ID}/{field}") == _LOCAL

    state = json.loads((shim.state_dir / "items.json").read_bytes())
    assert state == {"by_id": {ITEM_ID: expected}, "list": [expected]}
    assert [call["argv"][1] for call in shim.invocations[:3]] == [
        "status",
        "sync",
        "get",
    ]
    assert [call["argv"] for call in shim.invocations if call["argv"][1] == "edit"] == [
        ["--nointeraction", "edit", "item", ITEM_ID, "--raw"]
    ]
    assert all(call["session_env"] for call in shim.invocations)
    argv = repr(shim.invocations)
    for marker in (
        SESSION_KEY,
        PASSWORD_VALUE,
        _LOCAL,
        base64.b64encode(_LOCAL.encode()).decode(),
    ):
        assert marker not in argv


def test_personal_write_uses_only_the_personal_item(
    bw_shim: Callable[..., BwShim],
) -> None:
    personal = pm_item()
    team = pm_item(id=OTHER_ITEM_ID, organizationId=OTHER_ITEM_ID)
    shim = bw_shim(items=[team, personal])
    ref = "deploy-token/field:personal-note?vault=personal"
    provider = PasswordManagerProvider()

    assert provider.current(ref) is None
    provider.store(ref, _LOCAL)
    assert provider.current(ref) == _LOCAL
    state = json.loads((shim.state_dir / "items.json").read_bytes())["by_id"]
    assert state[OTHER_ITEM_ID] == team
    assert state[ITEM_ID]["fields"] == [
        *personal["fields"],
        {"name": "personal-note", "value": _LOCAL, "type": 1},
    ]


def test_current_destination_pins_the_item_and_escapes_the_custom_field(
    bw_shim: Callable[..., BwShim],
) -> None:
    personal = pm_item(fields=[{"name": "api/team%?+", "value": "original", "type": 1}])
    team = pm_item(id=OTHER_ITEM_ID, organizationId=OTHER_ITEM_ID)
    bw_shim(items=[team, personal])
    provider = PasswordManagerProvider()

    reference, value = provider.current_destination(
        "deploy-token/field:api/team%25%3F+?vault=personal"
    )
    assert (reference, value) == (f"{ITEM_ID}/field:api%2Fteam%25%3F%2B", "original")
    assert provider.current_destination(f"{ITEM_ID}/field:api/team%25%3F+") == (
        reference,
        value,
    )
    provider.store(reference, _LOCAL)
    assert provider.fetch(reference) == _LOCAL


@pytest.mark.parametrize("outcome", ["refused", "conflict", "missing", "failed"])
def test_failed_backend_edit_keeps_remote_store_local_vault_and_config(
    tmp_path: Path, outcome: str
) -> None:
    project = JourneyProject.create(tmp_path, source=f"bwpm://{ITEM_ID}/password")
    shim = install_bw_shim(
        project.fakes, items=[pm_item()], session=SESSION_KEY, edit_outcome=outcome
    )
    project.use(shim.env()).use({"FUNCTUALIZE_ENV": "base"}).with_env_key()
    target = ("--job", "deploy", "--field", "token")
    value_file = tmp_path / "input-value"
    value_file.write_text(_LOCAL)
    put = project.func("builtin", "vault", "put", *target, "--file", str(value_file))
    assert put.returncode == 0, put.stderr
    listing = project.func("builtin", "vault", "list", "--json")
    vault_path = Path(json.loads(listing.stdout)["path"])
    paths = (
        shim.state_dir / "items.json",
        vault_path,
        project.project / "config.base.toml",
    )
    before = [path.read_bytes() for path in paths]

    pushed = project.func("builtin", "vault", "push", *target, "--replace", "--json")

    assert pushed.returncode == 1, pushed.stderr
    report = json.loads(pushed.stdout)
    assert [result["outcome"] for result in report["results"]] == [outcome]
    assert [path.read_bytes() for path in paths] == before
    assert [call["argv"][1] for call in shim.invocations].count("edit") == 1
    assert (
        project.leaks(
            {"local": _LOCAL, "remote": PASSWORD_VALUE, "session": SESSION_KEY}, pushed
        )
        == []
    )


def test_a_missing_item_is_reported_without_encode_or_edit(
    bw_shim: Callable[..., BwShim],
) -> None:
    from functualize_secrets_bitwarden import ItemNotFoundError

    shim = bw_shim(items=[])
    with pytest.raises(ItemNotFoundError) as caught:
        PasswordManagerProvider().current(f"{ITEM_ID}/notes")
    assert caught.value.vault_write_outcome == "missing"
    assert [call["argv"][1] for call in shim.invocations] == ["status", "sync", "get"]


@pytest.mark.parametrize("field", ["password", "totp", "field:api-key"])
def test_a_masked_organization_field_is_not_treated_as_empty(
    bw_shim: Callable[..., BwShim], field: str
) -> None:
    item = pm_item(organizationId=OTHER_ITEM_ID)
    item["login"].update(password=None, totp=None)
    item["fields"][0]["value"] = None
    shim = bw_shim(items=[item])
    with pytest.raises(BwValueNotComparableError):
        PasswordManagerProvider().current(f"{ITEM_ID}/{field}")
    assert [call["argv"][1] for call in shim.invocations] == ["status", "sync", "get"]
