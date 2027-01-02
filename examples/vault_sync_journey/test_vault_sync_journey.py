"""End-to-end two-developer push, sync, and rotation journey (AC-18)."""

from __future__ import annotations

import hashlib
import json
import os
import runpy
import shutil
import sqlite3
import subprocess
import sys
import time
import tomllib
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
HARNESS_PATH = (
    REPO_ROOT
    / "plugins/credentials/functualize-secrets-bitwarden/tests/_harness/backends.py"
)

_ORG_ID = "11111111-1111-4111-8111-111111111111"
_COLL_ID = "22222222-2222-4222-8222-222222222222"
_KEY_DEV_B = "aa" * 32
_KEY_DEV_A = "bb" * 32
_MARKER_V1 = "AC18-INITIAL-SECRET-VALUE-991122"  # gitleaks:allow
_MARKER_V2 = "AC18-ROTATED-SECRET-VALUE-883344"  # gitleaks:allow
_SESSION_MARKER = "AC18-BW-SESSION-TOKEN-556677"  # gitleaks:allow
_ALL_MARKERS = (_MARKER_V1, _MARKER_V2, _SESSION_MARKER)


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def _copy_example(dest: Path) -> Path:
    shutil.copytree(HERE / "jobs", dest / "jobs")
    for name in ("pyproject.toml", "config.base.toml"):
        shutil.copy(HERE / name, dest / name)
    (dest / ".functualize").mkdir(parents=True, exist_ok=True)
    return dest


def _run_func(
    cwd: Path,
    args: list[str],
    *,
    xdg_data_home: Path,
    vault_key_hex: str,
    bw_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(xdg_data_home.parent),
        "XDG_DATA_HOME": str(xdg_data_home),
        "FUNCTUALIZE_ENV": "dev",
        "FUNCTUALIZE_VAULT_KEY": vault_key_hex,
    }
    if bw_env is not None:
        env.update(bw_env)
    return subprocess.run(
        [sys.executable, "-m", "functualize", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _vault_audit_rows(vault_path: Path) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(vault_path)) as conn:
        return list(
            conn.execute(
                "SELECT ts, key, provider, action, outcome FROM audit_log"
            ).fetchall()
        )


def test_two_developer_push_sync_and_rotation_journey(tmp_path: Path) -> None:
    harness = runpy.run_path(str(HARNESS_PATH))
    shim = harness["install_bw_shim"](
        tmp_path / "fake-bw",
        organizations=[{"id": _ORG_ID, "name": "Acme"}],
        collections=[{"id": _COLL_ID, "organizationId": _ORG_ID, "name": "Ops"}],
        items=[],
        session=_SESSION_MARKER,
    )
    bw_env = shim.env()

    dev_b = _copy_example(tmp_path / "dev_b")
    dev_a = _copy_example(tmp_path / "dev_a")
    xdg_b = tmp_path / "home_b" / "data"
    xdg_a = tmp_path / "home_a" / "data"
    xdg_b.mkdir(parents=True)
    xdg_a.mkdir(parents=True)

    captured: list[subprocess.CompletedProcess[str]] = []

    def run_b(
        args: list[str], *, with_bw: bool = False
    ) -> subprocess.CompletedProcess[str]:
        proc = _run_func(
            dev_b,
            args,
            xdg_data_home=xdg_b,
            vault_key_hex=_KEY_DEV_B,
            bw_env=bw_env if with_bw else None,
        )
        captured.append(proc)
        return proc

    def run_a(
        args: list[str], *, with_bw: bool = False
    ) -> subprocess.CompletedProcess[str]:
        proc = _run_func(
            dev_a,
            args,
            xdg_data_home=xdg_a,
            vault_key_hex=_KEY_DEV_A,
            bw_env=bw_env if with_bw else None,
        )
        captured.append(proc)
        return proc

    # 1. Dev B stores v1 locally and pushes to the shared Ops collection.
    v1_file = tmp_path / "token-v1"
    v1_file.write_text(_MARKER_V1, encoding="utf-8")
    put_v1 = run_b(
        [
            "builtin",
            "vault",
            "put",
            "--group",
            "deploy",
            "--field",
            "token",
            "--file",
            str(v1_file),
        ]
    )
    assert put_v1.returncode == 0, (put_v1.stdout, put_v1.stderr)

    push_v1 = run_b(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--to",
            "bwpm://deploy-token/password?collection=Ops",
            "--json",
        ],
        with_bw=True,
    )
    assert push_v1.returncode == 0, (push_v1.stdout, push_v1.stderr)
    push_v1_data = json.loads(push_v1.stdout)
    assert push_v1_data["ok"] is True
    [push_v1_res] = push_v1_data["results"]
    assert push_v1_res["outcome"] == "pushed"
    assert push_v1_res["adopted"] is True
    assert push_v1_res["declaration_written"] is True
    declared_source = push_v1_res["destination"]
    assert declared_source.startswith("bwpm://") and declared_source.endswith(
        "/password"
    )
    dev_b_config = (dev_b / "config.dev.toml").read_text(encoding="utf-8")
    parsed_cfg = tomllib.loads(dev_b_config)
    assert parsed_cfg["vault_secret"][0]["source"] == declared_source

    # 2. Dev A pulls the declaration, syncs once, and runs offline without BW_SESSION.
    shutil.copy(dev_b / "config.dev.toml", dev_a / "config.dev.toml")
    sync_a1 = run_a(["builtin", "vault", "sync"], with_bw=True)
    assert sync_a1.returncode == 0, (sync_a1.stdout, sync_a1.stderr)

    list_a1 = run_a(["builtin", "vault", "list", "--json"])
    assert list_a1.returncode == 0, (list_a1.stdout, list_a1.stderr)
    list_a1_data = json.loads(list_a1.stdout)
    vault_a_path = Path(list_a1_data["path"])
    [entry_a1] = list_a1_data["entries"]
    synced_at_before = entry_a1["synced_at"]
    assert synced_at_before is not None

    deploy_a1 = run_a(["deploy", "run"])
    assert deploy_a1.returncode == 0, (deploy_a1.stdout, deploy_a1.stderr)
    assert f"deploy: token fingerprint {_fingerprint(_MARKER_V1)}" in deploy_a1.stdout

    # 3. Rotate at issuer: Dev B removes old synced copy, puts v2, confirms refusal
    # without --replace, then pushes with --replace.
    time.sleep(0.05)
    v2_file = tmp_path / "token-v2"
    v2_file.write_text(_MARKER_V2, encoding="utf-8")
    rem_b = run_b(
        ["builtin", "vault", "remove", "--group", "deploy", "--field", "token", "--yes"]
    )
    assert rem_b.returncode == 0, (rem_b.stdout, rem_b.stderr)
    put_v2 = run_b(
        [
            "builtin",
            "vault",
            "put",
            "--group",
            "deploy",
            "--field",
            "token",
            "--file",
            str(v2_file),
        ]
    )
    assert put_v2.returncode == 0, (put_v2.stdout, put_v2.stderr)

    differs_b = run_b(
        ["builtin", "vault", "push", "--group", "deploy", "--field", "token", "--json"],
        with_bw=True,
    )
    assert differs_b.returncode == 1, (differs_b.stdout, differs_b.stderr)
    differs_data = json.loads(differs_b.stdout)
    assert differs_data["results"][0]["outcome"] == "differs"

    push_v2 = run_b(
        [
            "builtin",
            "vault",
            "push",
            "--group",
            "deploy",
            "--field",
            "token",
            "--replace",
            "--json",
        ],
        with_bw=True,
    )
    assert push_v2.returncode == 0, (push_v2.stdout, push_v2.stderr)
    push_v2_data = json.loads(push_v2.stdout)
    assert push_v2_data["ok"] is True
    [push_v2_res] = push_v2_data["results"]
    assert push_v2_res["outcome"] == "replaced"
    assert push_v2_res["remote_outcome"] == "replaced"
    assert push_v2_res["adopted"] is True

    list_b = run_b(["builtin", "vault", "list", "--json"])
    assert list_b.returncode == 0, (list_b.stdout, list_b.stderr)
    list_b_data = json.loads(list_b.stdout)
    vault_b_path = Path(list_b_data["path"])
    pushed_at = list_b_data["entries"][0]["synced_at"]
    assert pushed_at > synced_at_before

    # 4. Before syncing, Dev A's vault list shows synced_at older than the push.
    list_a_stale_json = run_a(["builtin", "vault", "list", "--json"])
    assert list_a_stale_json.returncode == 0
    stale_synced_at = json.loads(list_a_stale_json.stdout)["entries"][0]["synced_at"]
    assert stale_synced_at == synced_at_before
    assert stale_synced_at < pushed_at

    list_a_stale_human = run_a(["builtin", "vault", "list"])
    assert list_a_stale_human.returncode == 0
    assert (
        datetime.fromisoformat(stale_synced_at).isoformat(timespec="seconds")
        in list_a_stale_human.stdout
    )
    assert declared_source in list_a_stale_human.stdout

    # 5. Dev A syncs again, sees updated synced_at, and runs with v2 offline.
    sync_a2 = run_a(["builtin", "vault", "sync"], with_bw=True)
    assert sync_a2.returncode == 0, (sync_a2.stdout, sync_a2.stderr)

    list_a2 = run_a(["builtin", "vault", "list", "--json"])
    assert list_a2.returncode == 0
    synced_at_after = json.loads(list_a2.stdout)["entries"][0]["synced_at"]
    assert synced_at_after > synced_at_before
    assert synced_at_after >= pushed_at

    deploy_a2 = run_a(["deploy", "run"])
    assert deploy_a2.returncode == 0, (deploy_a2.stdout, deploy_a2.stderr)
    assert f"deploy: token fingerprint {_fingerprint(_MARKER_V2)}" in deploy_a2.stdout

    # 6. Zero-leak verification across all outputs, config, argv, and audit logs.
    for proc in captured:
        combined = proc.stdout + proc.stderr
        for marker in _ALL_MARKERS:
            assert marker not in combined
    for marker in _ALL_MARKERS:
        assert marker not in dev_b_config
    for inv in shim.invocations:
        argv_text = " ".join(inv["argv"])
        for marker in _ALL_MARKERS:
            assert marker not in argv_text
    for vault_path in (vault_b_path, vault_a_path):
        audit_text = repr(_vault_audit_rows(vault_path))
        for marker in _ALL_MARKERS:
            assert marker not in audit_text


def test_journey_readme_documents_commands() -> None:
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    for expected in (
        "vault push",
        "vault sync",
        "vault list",
        "--replace",
        'BW_SESSION="$(bw unlock --raw)"',
        "never\n`export BW_SESSION`",
    ):
        assert expected in readme
