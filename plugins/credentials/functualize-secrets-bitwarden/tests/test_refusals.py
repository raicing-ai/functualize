"""Every documented refusal, end to end (plugin test standard B2, K-C4, K-C5).

Each state is set up, then ``func builtin vault sync`` runs as a user runs it.
The user-visible contract is asserted, not the exception alone:

- the report line names the secret and ``<provider>: <ExceptionClass> during
  fetch`` (core deliberately reports the class, never provider text, which may
  carry credentials) — the README's remedy table is keyed by that class;
- the exit code is ``REFUSED``;
- no traceback reaches the user;
- no secret, session or token appears in any output or file.

Plus identity: a token changed within one process answers from the new
account, never the old one's cached client.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from functualize.app.utils import ExitCode
from tests._harness.backends import install_bw_shim
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import JourneyProject
from tests.conftest import SESSION_KEY

_ORG = "11111111-2222-3333-4444-555555555555"
_TOKEN = "0.refusals.machine-account-token-never-rendered"  # gitleaks:allow
_VALUE = "REFUSAL-value-7f3a-never-rendered"  # gitleaks:allow


def _item(name: str, **login: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "type": 1,
        "fields": login.pop("fields", []),
        "login": {"username": "u", "password": _VALUE, "uris": [], **login},
    }


def _sync(project: JourneyProject) -> Any:
    return project.func("builtin", "vault", "sync")


def _assert_refused(project: JourneyProject, run: Any, expected: str) -> None:
    assert run.returncode == ExitCode.REFUSED, run.stdout + run.stderr
    assert expected in run.stderr, run.stderr[-800:]
    assert "Traceback" not in run.stdout + run.stderr
    sentinels = {"value": _VALUE, "session": SESSION_KEY, "token": _TOKEN}
    assert project.leaks(sentinels, run) == []


# --- bwpm ---------------------------------------------------------------------

_SAME = "refusal-twin"


def _bwpm_case(case: str, root: Path) -> tuple[str, dict[str, Any]]:
    """(reference, shim options) for one bwpm state."""
    plain = _item("refusal-plain")
    if case == "binary_missing":
        return f"{plain['id']}/password", {"items": [plain]}
    if case == "not_logged_in":
        return f"{plain['id']}/password", {"items": [plain], "state": "unauthenticated"}
    if case == "locked":
        return f"{plain['id']}/password", {"items": [plain], "state": "locked"}
    if case == "item_not_found":
        return f"{uuid.uuid4()}/password", {"items": [plain]}
    if case == "ambiguous_item":
        return f"{_SAME}/password", {"items": [_item(_SAME), _item(_SAME)]}
    if case == "field_missing":
        return f"{plain['id']}/totp", {"items": [plain]}
    if case == "duplicate_custom_field":
        twice = [
            {"name": "api-key", "value": "a", "type": 1},
            {"name": "api-key", "value": "b", "type": 1},
        ]
        item = _item("refusal-dup", fields=twice)
        return f"{item['id']}/field:api-key", {"items": [item]}
    if case == "bw_fails":
        return f"{plain['id']}/password", {
            "items": [plain],
            "get_stderr": "bw: unexpected failure",
        }
    raise AssertionError(case)


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("binary_missing", "BwBinaryMissingError"),
        ("not_logged_in", "BwNotLoggedInError"),
        ("locked", "BwSessionLockedError"),
        ("item_not_found", "ItemNotFoundError"),
        ("ambiguous_item", "AmbiguousItemError"),
        ("field_missing", "FieldNotFoundError"),
        ("duplicate_custom_field", "AmbiguousFieldError"),
        ("bw_fails", "BwCommandError"),
    ],
)
def test_bwpm_refuses_each_state_by_name(case: str, error: str, tmp_path: Path) -> None:
    reference, options = _bwpm_case(case, tmp_path)
    project = JourneyProject.create(tmp_path / "journey", source=f"bwpm://{reference}")
    shim = install_bw_shim(project.fakes / "bw", session=SESSION_KEY, **options)
    project.use(shim.env()).with_env_key()
    if case == "binary_missing":
        # Only the interpreter's own bin: no `bw` anywhere on PATH.
        project.env["PATH"] = os.pathsep.join(
            (str(Path(sys.executable).parent), "/usr/bin", "/bin")
        )

    run = _sync(project)

    _assert_refused(project, run, f"bwpm: {error} during fetch")


def test_bw_timing_out_is_refused_without_rendering_what_it_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``TimeoutExpired`` carries the child's stdout — which may hold item values."""
    import subprocess

    from functualize_secrets_bitwarden import (
        BwCommandError,
        PasswordManagerProvider,
        _pm_client,
    )

    def hang(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(
            cmd=args[0], timeout=0.1, output=_VALUE, stderr=SESSION_KEY
        )

    monkeypatch.setattr(_pm_client.subprocess, "run", hang)
    monkeypatch.setattr(_pm_client.shutil, "which", lambda name: "/usr/bin/bw")

    with pytest.raises(BwCommandError, match="timed out") as raised:
        PasswordManagerProvider().fetch(f"{uuid.uuid4()}/password")

    rendered = f"{raised.value!s} {raised.value!r} {raised.value.__cause__!r} {raised.value.__context__!r}"
    assert _VALUE not in rendered
    assert SESSION_KEY not in rendered


# --- bws ----------------------------------------------------------------------


def _bws(
    tmp_path: Path, secrets: list[Secret], source: str, *, raises: bool = True
) -> tuple[JourneyProject, FakeBws]:
    project = JourneyProject.create(tmp_path / "journey", source=f"bws://{source}")
    bws = FakeBws(project.fakes / "bws", raises=raises)
    bws.add_account(_TOKEN, _ORG, secrets)
    project.use(bws.env()).with_env_key()
    return project, bws


def test_bws_without_a_token_is_not_ready(tmp_path: Path) -> None:
    project, _ = _bws(tmp_path, [], str(uuid.uuid4()))

    _assert_refused(project, _sync(project), "bws: not ready")


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("token_rejected", "BitwardenAuthError"),
        ("no_organization", "MissingOrganizationError"),
        ("wrong_organization", "BitwardenRequestError"),
        ("ambiguous_key", "AmbiguousKeyError"),
        ("key_not_found", "SecretNotFoundError"),
        ("id_not_found", "BitwardenRequestError"),
    ],
)
@pytest.mark.parametrize("raises", [True, False], ids=["sdk-raises", "sdk-reports"])
def test_bws_refuses_each_state_by_name(
    case: str, error: str, raises: bool, tmp_path: Path
) -> None:
    """Each state, in both of the SDK's failure shapes: 2.x raises a bare
    ``Exception``; earlier releases reported ``success=False``. Either way the
    report names this plugin's class, never ``Exception``."""
    one = Secret(str(uuid.uuid4()), "DB_PASSWORD", _VALUE)
    twin = Secret(str(uuid.uuid4()), "DB_PASSWORD", _VALUE)
    source, secrets, env = {
        "token_rejected": (one.id, [one], {"BWS_ACCESS_TOKEN": "0.someone.else"}),
        "no_organization": ("DB_PASSWORD", [one], {}),
        "wrong_organization": (
            f"DB_PASSWORD?organization={uuid.uuid4()}",
            [one],
            {"BWS_ORGANIZATION_ID": _ORG},
        ),
        "ambiguous_key": ("DB_PASSWORD", [one, twin], {"BWS_ORGANIZATION_ID": _ORG}),
        "key_not_found": ("NOPE", [one], {"BWS_ORGANIZATION_ID": _ORG}),
        "id_not_found": (str(uuid.uuid4()), [one], {}),
    }[case]
    project, _ = _bws(tmp_path, secrets, source, raises=raises)
    project.use({"BWS_ACCESS_TOKEN": _TOKEN, **env})

    run = _sync(project)

    _assert_refused(project, run, f"bws: {error} during fetch")
    assert "bws: Exception during fetch" not in run.stderr


def test_a_token_changed_in_one_process_answers_from_the_new_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One app, one provider instance, two tokens: never the first account's
    cached client for the second token (AC-35)."""
    from functualize.app.utils import vault_sync

    secret_id = str(uuid.uuid4())
    first, second = "ACCOUNT-A-value-never-rendered", "ACCOUNT-B-value-never-rendered"
    project, bws = _bws(tmp_path, [Secret(secret_id, "K", first)], secret_id)
    bws.add_account("0.account.b", _ORG, [Secret(secret_id, "K", second)])
    project.use({"BWS_ACCESS_TOKEN": _TOKEN})

    with project.in_process(monkeypatch), bws.activate():
        app = project.app()
        assert vault_sync(app, cwd=project.project).ok
        before = project.app_run()
        monkeypatch.setenv("BWS_ACCESS_TOKEN", "0.account.b")
        assert vault_sync(app, cwd=project.project).ok
        after = project.app_run()

    from tests._harness.project import digest

    assert before.received() == digest(first)
    assert after.received() == digest(second)
    logins = [c["token"] for c in bws.calls() if c["call"] == "login"]
    assert len(set(logins)) == 2, "the second token never logged in"


# --- the states only a real `bw` can show honestly ------------------------------


def test_a_locked_vaultwarden_session_is_refused_by_name(
    vaultwarden: Any, tmp_path: Path
) -> None:
    vaultwarden.unlock()
    item_id = vaultwarden.add_item(
        {
            "name": f"refusal-{uuid.uuid4().hex[:8]}",
            "type": 1,
            "login": {"password": _VALUE, "uris": []},
        }
    )
    try:
        project = JourneyProject.create(
            tmp_path / "journey", source=f"bwpm://{item_id}/password"
        )
        project.use(vaultwarden.env()).with_env_key()
        vaultwarden.lock()

        run = _sync(project)
    finally:
        vaultwarden.unlock()
        vaultwarden.delete_item(item_id)

    _assert_refused(project, run, "bwpm: BwSessionLockedError during fetch")
    assert vaultwarden.session not in run.stdout + run.stderr


def test_bw_pointed_at_another_server_is_refused_as_not_logged_in(
    vaultwarden: Any, tmp_path: Path
) -> None:
    """A ``bw`` profile configured for a server it never signed in to — what an
    operator gets after ``bw config server`` to the wrong host."""
    elsewhere = tmp_path / "bw-elsewhere"
    elsewhere.mkdir()
    configured = vaultwarden.bw(
        "config",
        "server",
        "https://localhost:9",
        BITWARDENCLI_APPDATA_DIR=str(elsewhere),
    )
    assert configured.returncode == 0, configured.stderr
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{uuid.uuid4()}/password"
    )
    project.use(
        {**vaultwarden.env(), "BITWARDENCLI_APPDATA_DIR": str(elsewhere)}
    ).with_env_key()
    project.env.pop("BW_SESSION", None)

    _assert_refused(project, _sync(project), "bwpm: BwNotLoggedInError during fetch")
