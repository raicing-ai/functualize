"""The vault journey, as the user meets it (plugin test standard K-C3, S4, L6, L7, B4).

declare a ``[[vault_secret]]`` → ``func builtin vault sync`` → the job reads the
value → a second run, with the provider unreachable, still reads it.

One test per cell of the core cross-product:

========  =====================================================
source    ``bwpm`` (fake ``bw``; real Vaultwarden when configured) · ``bws`` (fake SDK)
key       ``FUNCTUALIZE_VAULT_KEY`` · the OS keyring (``FakeKeyring``)
door      ``func`` (a child, CWD discovery) · ``FunctualizeApp`` (in-process)
cache     cold (no discovery cache) · warm (a cache from the previous boot)
========  =====================================================

Every cell asserts the exact value arrived on both runs (by digest — the job
never prints it), that the second run spawned no ``bw`` and opened no internet
connection, and that no secret, session or token appears in any output or in
any file the runs could write.
"""

from __future__ import annotations

import contextlib
import json
import uuid
from typing import TYPE_CHECKING, Any

import pytest

from functualize.testing import FakeKeyring
from tests._harness.backends import install_bw_shim
from tests._harness.fake_bws import FakeBws, Project, Secret
from tests._harness.project import VAULT_KEY, JourneyProject, Run, digest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_BWS_TOKEN = "0.journey-machine-account.access-token-never-rendered"  # gitleaks:allow
_BWS_ORG = "11111111-2222-3333-4444-555555555555"

#: The ``bws`` key name, distinct from the value sentinel by more than a prefix:
#: the scanner is substring-based, so a key that began with ``JOURNEY-`` would
#: make a value hit indistinguishable from legitimate item metadata.
KEY_SENTINEL = "VKEY-6b3e-journey-never-rendered"  # gitleaks:allow

#: A second job over the same reference, emitting through the explicit stdout
#: channel so ``--emit-format json`` has a document to serialize.
_EMIT_JOB = '''\
"""The same credential, serialized through the explicit stdout channel."""

import hashlib

from pydantic import BaseModel, Field

from functualize.job import RunContext, Stdout
from functualize.job.decorators import job
from functualize.types import Secret


class EmitConfig(BaseModel):
    token: Secret[str] = Field(description="The credential under test")


@job
def emit(config: EmitConfig, rc: RunContext, out: Stdout) -> None:
    value = config.token.get_secret_value().encode()
    out.emit({"digest": hashlib.sha256(value).hexdigest()})
'''


def _secret() -> str:
    return f"JOURNEY-{uuid.uuid4().hex}-secret-never-rendered"


def _login_item(secret: str) -> dict[str, Any]:
    return {
        "name": f"journey-{uuid.uuid4().hex[:10]}",
        "type": 1,
        "notes": None,
        "fields": [],
        "login": {"username": "journey-user", "password": secret, "uris": []},
    }


@pytest.fixture(params=["env", "keyring"])
def key_source(request: Any) -> str:
    return str(request.param)


@pytest.fixture(params=["cold", "warm"])
def cache(request: Any) -> str:
    return str(request.param)


def _keyring(project: JourneyProject, key_source: str) -> FakeKeyring | None:
    if key_source == "env":
        project.with_env_key()
        return None
    keyring = FakeKeyring(project.fakes / "keyring", state="unlocked", key=VAULT_KEY)
    project.use(keyring.env())
    return keyring


def _bwpm_project(tmp_path: Path, backend: Any, secret: str) -> JourneyProject:
    item_id = backend.add_item(_login_item(secret))
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item_id}/password"
    )
    return project.use(backend.env())


def _bws_project(tmp_path: Path, secret: str) -> tuple[JourneyProject, FakeBws]:
    secret_id = str(uuid.uuid4())
    project = JourneyProject.create(tmp_path / "journey", source=f"bws://{secret_id}")
    bws = FakeBws(project.fakes / "bws").add_account(
        _BWS_TOKEN, _BWS_ORG, [Secret(id=secret_id, key=KEY_SENTINEL, value=secret)]
    )
    project.use(bws.env()).use(
        {"BWS_ACCESS_TOKEN": _BWS_TOKEN, "BWS_ORGANIZATION_ID": _BWS_ORG}
    )
    return project, bws


def _through_func(project: JourneyProject, cache: str) -> tuple[Run, Run, Run]:
    if cache == "cold":
        project.forget_cache()
    synced = project.func("builtin", "vault", "sync")
    if cache == "cold":
        project.forget_cache()
    first = project.func("deploy")
    if cache == "cold":
        project.forget_cache()
    else:
        assert project.cache_is_warm(), "a warm cell must boot from a discovery cache"
    second = project.func("deploy", blocked=True)
    return synced, first, second


@contextlib.contextmanager
def _active(keyring: FakeKeyring | None) -> Iterator[None]:
    if keyring is None:
        yield
    else:
        with keyring.activate():
            yield


def _through_app(
    project: JourneyProject,
    cache: str,
    keyring: FakeKeyring | None,
    monkeypatch: pytest.MonkeyPatch,
    fake_sdk: FakeBws | None = None,
) -> tuple[Run, Run, Run]:
    sdk = fake_sdk.activate() if fake_sdk is not None else contextlib.nullcontext()
    with project.in_process(monkeypatch), _active(keyring), sdk:
        if cache == "cold":
            project.forget_cache()
        report = project.app_sync()
        synced = Run(0 if report.ok else 1, repr(report.synced), repr(report.failed))
        if cache == "cold":
            project.forget_cache()
        first = project.app_run()
    sdk = fake_sdk.activate() if fake_sdk is not None else contextlib.nullcontext()
    with project.in_process(monkeypatch, blocked=True), _active(keyring), sdk:
        if cache == "cold":
            project.forget_cache()
        else:
            assert project.cache_is_warm(), (
                "a warm cell must boot from a discovery cache"
            )
        second = project.app_run()
    return synced, first, second


def _assert_journey(
    project: JourneyProject,
    runs: tuple[Run, Run, Run],
    secret: str,
    sentinels: dict[str, str],
) -> None:
    synced, first, second = runs
    assert synced.returncode == 0, f"sync failed: {synced.stdout} {synced.stderr}"
    assert first.received() == digest(secret), f"first run: {first.stderr[-800:]}"
    assert second.received() == digest(secret), f"blocked run: {second.stderr[-800:]}"
    assert project.provider_touches() == [], "the second run reached the provider"
    assert project.leaks({"secret": secret, **sentinels}, *runs) == []


@pytest.mark.parametrize("door", ["func", "app"])
def test_bwpm_journey(
    door: str,
    key_source: str,
    cache: str,
    bwpm_backend: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _secret()
    project = _bwpm_project(tmp_path, bwpm_backend, secret)
    keyring = _keyring(project, key_source)

    if door == "func":
        runs = _through_func(project, cache)
    else:
        runs = _through_app(project, cache, keyring, monkeypatch)

    session = project.env.get("BW_SESSION", "")
    _assert_journey(project, runs, secret, {"session": session})
    if keyring is not None:
        assert "unlock" not in keyring.calls(), "a run asked the keyring to unlock"


@pytest.mark.parametrize("door", ["func", "app"])
def test_bws_journey(
    door: str,
    key_source: str,
    cache: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _secret()
    project, bws = _bws_project(tmp_path, secret)
    keyring = _keyring(project, key_source)

    if door == "func":
        runs = _through_func(project, cache)
    else:
        runs = _through_app(project, cache, keyring, monkeypatch, fake_sdk=bws)

    _assert_journey(project, runs, secret, {"token": _BWS_TOKEN})
    fetches = [c for c in bws.calls() if c["call"] in ("get", "list")]
    assert len(fetches) == 1, f"one sync, one fetch — not {fetches}"


# --- the surfaces AC-19 names -------------------------------------------------


def _emit_project(
    tmp_path: Path, source: str, backend_env: dict[str, str]
) -> JourneyProject:
    """A project declaring the same reference twice: for the digest job and for
    the ``out.emit`` job, so both report the value they actually received."""
    project = JourneyProject.create(
        tmp_path / "journey",
        source=source,
        extra_toml=(
            f'\n[[vault_secret]]\njob = "emit"\nfield = "token"\nsource = "{source}"\n'
        ),
    )
    (project.project / "jobs" / "emit.py").write_text(_EMIT_JOB)
    return project.use(backend_env).with_env_key()


def _surface_runs(project: JourneyProject) -> list[Run]:
    """Every output surface AC-19 names beyond the three journey runs, each a
    real ``func`` process: the two commands a user inspects a vault with, the
    sync report in its machine form, and a job whose stdout is JSON."""
    return [
        project.func("builtin", "vault", "status"),
        project.func("builtin", "vault", "status", "--json"),
        project.func("builtin", "vault", "list"),
        project.func("builtin", "vault", "list", "--json"),
        project.func("builtin", "vault", "sync", "--json"),
        project.func("--emit-format", "json", "emit"),
    ]


def _assert_surfaces(
    project: JourneyProject, secret: str, sentinels: dict[str, str]
) -> None:
    """Absence on each surface, each paired with the value's arrival."""
    synced = project.func("builtin", "vault", "sync")
    assert synced.returncode == 0, f"sync failed: {synced.stdout} {synced.stderr}"
    runs = _surface_runs(project)

    for run in runs:
        assert run.returncode == 0, f"{run.stdout} {run.stderr[-800:]}"
    report = json.loads(runs[4].stdout)
    assert report["ok"] is True and report["failed"] == [], runs[4].stdout
    assert [entry["target"] for entry in report["synced"]] == ["deploy", "emit"]
    assert json.loads(runs[5].stdout)["digest"] == digest(secret), runs[5].stdout
    assert project.func("deploy").received() == digest(secret)
    assert project.leaks({"value": secret, **sentinels}, synced, *runs) == []


def test_bwpm_surfaces_never_show_the_value_or_the_session(
    bwpm_backend: Any, tmp_path: Path
) -> None:
    """AC-19 for ``bwpm``: the value and the session stay out of every surface
    the criterion names, and the job still received the exact value."""
    secret = _secret()
    item_id = bwpm_backend.add_item(_login_item(secret))
    project = _emit_project(tmp_path, f"bwpm://{item_id}/password", bwpm_backend.env())
    session = project.env.get("BW_SESSION", "")
    assert session, "the fake backend must supply a sentinel session"

    _assert_surfaces(project, secret, {"session": session})


def test_bws_surfaces_never_show_the_value_or_the_token(tmp_path: Path) -> None:
    """AC-19 for ``bws``: the value and the access token stay out of every
    surface the criterion names, and the job still received the exact value."""
    secret = _secret()
    secret_id = str(uuid.uuid4())
    bws = FakeBws(tmp_path / "bws").add_account(
        _BWS_TOKEN, _BWS_ORG, [Secret(id=secret_id, key=KEY_SENTINEL, value=secret)]
    )
    with bws.activate():
        project = _emit_project(tmp_path, f"bws://{secret_id}", bws.env()).use(
            {"BWS_ACCESS_TOKEN": _BWS_TOKEN, "BWS_ORGANIZATION_ID": _BWS_ORG}
        )
        _assert_surfaces(project, secret, {"token": _BWS_TOKEN})


# --- grammar revision 2 public-entry witnesses -------------------------------


def _assert_sync_refused(
    project: JourneyProject, expected_error: str, sentinels: dict[str, str]
) -> None:
    refused = project.func("builtin", "vault", "sync")
    assert refused.returncode != 0, (
        f"expected refusal: {refused.stdout} {refused.stderr}"
    )
    combined = refused.stdout + refused.stderr
    assert expected_error in combined, f"missing {expected_error!r} in: {combined}"
    assert project.leaks(sentinels, refused) == []


def test_bwpm_scoped_name_and_and_filtering_journey(tmp_path: Path) -> None:
    org_a, org_b = str(uuid.uuid4()), str(uuid.uuid4())
    col_a, col_b = str(uuid.uuid4()), str(uuid.uuid4())
    secret_a, secret_b, secret_personal = _secret(), _secret(), _secret()
    shim = install_bw_shim(
        tmp_path / "bw",
        session=f"BWPM-JOURNEY-{uuid.uuid4().hex}",
        items=[
            {
                **_login_item(secret_a),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": org_a,
                "collectionIds": [col_a],
            },
            {
                **_login_item(secret_b),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": org_b,
                "collectionIds": [col_b],
            },
            {
                **_login_item(secret_personal),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": None,
                "collectionIds": [],
            },
        ],
        organizations=[
            {"id": org_a, "name": "Acme"},
            {"id": org_b, "name": "Beta"},
        ],
        collections=[
            {"id": col_a, "name": "Team/Dev", "organizationId": org_a},
            {"id": col_b, "name": "Team/Dev", "organizationId": org_b},
        ],
    )
    matched = (
        JourneyProject.create(
            tmp_path / "matched",
            source="bwpm://shared-token/password?collection=Team%2FDev&organization=Acme",
        )
        .use(shim.env())
        .with_env_key()
    )
    runs = _through_func(matched, "cold")
    _assert_journey(
        matched,
        runs,
        secret_a,
        {"other": secret_b, "personal": secret_personal, "session": shim.session or ""},
    )

    mismatched = (
        JourneyProject.create(
            tmp_path / "mismatched",
            source=f"bwpm://shared-token/password?collection={col_b}&organization={org_a}",
        )
        .use(shim.env())
        .with_env_key()
    )
    _assert_sync_refused(
        mismatched,
        "ItemNotFoundError",
        {"secret_a": secret_a, "secret_b": secret_b, "session": shim.session or ""},
    )


def test_bwpm_vault_personal_and_encoded_field_journey(tmp_path: Path) -> None:
    org_id, col_id = str(uuid.uuid4()), str(uuid.uuid4())
    secret_org, secret_personal = _secret(), _secret()
    shim = install_bw_shim(
        tmp_path / "bw",
        session=f"BWPM-JOURNEY-{uuid.uuid4().hex}",
        items=[
            {
                **_login_item(secret_org),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": org_id,
                "collectionIds": [col_id],
            },
            {
                **_login_item(secret_personal),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": None,
                "collectionIds": [],
            },
        ],
    )
    personal = (
        JourneyProject.create(
            tmp_path / "personal",
            source="bwpm://shared-token/password?vault=personal",
        )
        .use(shim.env())
        .with_env_key()
    )
    _assert_journey(
        personal,
        _through_func(personal, "cold"),
        secret_personal,
        {"org": secret_org, "session": shim.session or ""},
    )

    encoded_field = (
        JourneyProject.create(
            tmp_path / "encoded-field",
            source="bwpm://shared-token/%70assword?vault=personal",
        )
        .use(shim.env())
        .with_env_key()
    )
    _assert_journey(
        encoded_field,
        _through_func(encoded_field, "cold"),
        secret_personal,
        {"org": secret_org, "session": shim.session or ""},
    )

    double_encoded = (
        JourneyProject.create(
            tmp_path / "double-encoded",
            source="bwpm://shared-token/%2570assword?vault=personal",
        )
        .use(shim.env())
        .with_env_key()
    )
    _assert_sync_refused(
        double_encoded,
        "InvalidReferenceError",
        {"secret": secret_personal, "session": shim.session or ""},
    )


def test_bwpm_padded_collection_name_journey(tmp_path: Path) -> None:
    org_id = str(uuid.uuid4())
    unpadded_col, padded_col = str(uuid.uuid4()), str(uuid.uuid4())
    secret_unpadded, secret_padded = _secret(), _secret()
    shim = install_bw_shim(
        tmp_path / "bw",
        session=f"BWPM-JOURNEY-{uuid.uuid4().hex}",
        items=[
            {
                **_login_item(secret_unpadded),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": org_id,
                "collectionIds": [unpadded_col],
            },
            {
                **_login_item(secret_padded),
                "id": str(uuid.uuid4()),
                "name": "shared-token",
                "organizationId": org_id,
                "collectionIds": [padded_col],
            },
        ],
        organizations=[{"id": org_id, "name": "Acme"}],
        collections=[
            {"id": unpadded_col, "name": "Team", "organizationId": org_id},
            {"id": padded_col, "name": " Team ", "organizationId": org_id},
        ],
    )
    project = (
        JourneyProject.create(
            tmp_path / "padded-col",
            source="bwpm://shared-token/password?collection=%20Team%20",
        )
        .use(shim.env())
        .with_env_key()
    )
    _assert_journey(
        project,
        _through_func(project, "cold"),
        secret_padded,
        {"unpadded": secret_unpadded, "session": shim.session or ""},
    )


def test_bws_named_padded_and_duplicate_project_journey(tmp_path: Path) -> None:
    proj_named, proj_ops, proj_ops_padded = (
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        str(uuid.uuid4()),
    )
    proj_dup_a, proj_dup_b = str(uuid.uuid4()), str(uuid.uuid4())
    secret_named, secret_unpadded, secret_padded = _secret(), _secret(), _secret()
    bws = FakeBws(tmp_path / "bws").add_account(
        _BWS_TOKEN,
        _BWS_ORG,
        secrets=[
            Secret(
                id=str(uuid.uuid4()),
                key=KEY_SENTINEL,
                value=secret_named,
                project_ids=(proj_named,),
            ),
            Secret(
                id=str(uuid.uuid4()),
                key=KEY_SENTINEL,
                value=secret_unpadded,
                project_ids=(proj_ops,),
            ),
            Secret(
                id=str(uuid.uuid4()),
                key=KEY_SENTINEL,
                value=secret_padded,
                project_ids=(proj_ops_padded,),
            ),
        ],
        projects=[
            Project(id=proj_named, name="Team/Prod"),
            Project(id=proj_ops, name="Ops"),
            Project(id=proj_ops_padded, name=" Ops "),
            Project(id=proj_dup_a, name="Shared"),
            Project(id=proj_dup_b, name="Shared"),
        ],
    )
    env = {
        **bws.env(),
        "BWS_ACCESS_TOKEN": _BWS_TOKEN,
        "BWS_ORGANIZATION_ID": _BWS_ORG,
    }

    named = (
        JourneyProject.create(
            tmp_path / "named",
            source=f"bws://{KEY_SENTINEL}?project=Team%2FProd",
        )
        .use(env)
        .with_env_key()
    )
    _assert_journey(
        named,
        _through_func(named, "cold"),
        secret_named,
        {"unpadded": secret_unpadded, "padded": secret_padded, "token": _BWS_TOKEN},
    )

    padded = (
        JourneyProject.create(
            tmp_path / "padded-proj",
            source=f"bws://{KEY_SENTINEL}?project=%20Ops%20",
        )
        .use(env)
        .with_env_key()
    )
    _assert_journey(
        padded,
        _through_func(padded, "cold"),
        secret_padded,
        {"unpadded": secret_unpadded, "named": secret_named, "token": _BWS_TOKEN},
    )

    duplicate = (
        JourneyProject.create(
            tmp_path / "duplicate-proj",
            source=f"bws://{KEY_SENTINEL}?project=Shared",
        )
        .use(env)
        .with_env_key()
    )
    _assert_sync_refused(
        duplicate,
        "AmbiguousKeyError",
        {"named": secret_named, "padded": secret_padded, "token": _BWS_TOKEN},
    )
