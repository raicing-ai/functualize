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
import uuid
from typing import TYPE_CHECKING, Any

import pytest

from functualize.testing import FakeKeyring
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import VAULT_KEY, JourneyProject, Run, digest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_BWS_TOKEN = "0.journey-machine-account.access-token-never-rendered"  # gitleaks:allow
_BWS_ORG = "11111111-2222-3333-4444-555555555555"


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
        _BWS_TOKEN, _BWS_ORG, [Secret(id=secret_id, key="JOURNEY_KEY", value=secret)]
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
