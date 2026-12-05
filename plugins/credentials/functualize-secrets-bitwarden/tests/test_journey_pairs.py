"""The journey's other dimensions, each against the core path rather than in product.

``test_journey.py`` runs the core cross-product. These cover the rest of the
matrix one dimension at a time, through ``func``, against the same harness:

- every ``bwpm`` field, an item addressed by uuid and by name (Vaultwarden too);
- group-, job- and environment-scoped declarations;
- ``func`` single-file mode;
- the vault key's other states: a locked keyring, no keyring extra, a wrong key;
- the ``BWS_*`` endpoints reaching the SDK, and ``BW_SESSION`` never on argv.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from functualize.testing import FakeKeyring
from tests._harness.backends import install_bw_shim
from tests._harness.fake_bws import FakeBws, Secret
from tests._harness.project import VAULT_KEY, JourneyProject, digest
from tests.conftest import SESSION_KEY

if TYPE_CHECKING:
    from pathlib import Path

_FIELDS_JOB = '''\
"""Every bwpm field the grammar names, plus an item addressed by name."""

import hashlib

from pydantic import BaseModel, Field

from functualize.job.decorators import job
from functualize.types import Secret


class FieldsConfig(BaseModel):
    password: Secret[str] = Field(description="x")
    username: Secret[str] = Field(description="x")
    uri: Secret[str] = Field(description="x")
    notes: Secret[str] = Field(description="x")
    custom: Secret[str] = Field(description="x")
    totp: Secret[str] = Field(description="x")
    by_name: Secret[str] = Field(description="x")


@job
def fields(config: FieldsConfig) -> None:
    for name in FieldsConfig.model_fields:
        value = getattr(config, name).get_secret_value().encode()
        print(f"digest:{name}:" + hashlib.sha256(value).hexdigest())
'''

_GROUP_JOB = '''\
"""A group-scoped secret: the group declares it, a job in the group receives it."""

import hashlib

from pydantic import Field

from functualize.job import GroupOptions
from functualize.job.decorators import job
from functualize.types import Secret

JOB_GROUP = "ops"


class OpsOptions(GroupOptions, group="ops"):
    api_token: Secret[str] = Field(default="", description="The group's credential")


@job
def status(options: OpsOptions) -> None:
    value = options.api_token.get_secret_value().encode()
    print("digest:group:" + hashlib.sha256(value).hexdigest())
'''


def _value(label: str) -> str:
    return f"PAIR-{label}-{uuid.uuid4().hex}-never-rendered"


def _digests(stdout: str) -> dict[str, str]:
    found = {}
    for line in stdout.splitlines():
        if line.startswith("digest:"):
            _, name, hexdigest = line.split(":", 2)
            found[name] = hexdigest
    return found


def _declare(job: str, field: str, source: str, *, group: bool = False) -> str:
    scope = f'group = "{job}"' if group else f'job = "{job}"'
    return f'\n[[vault_secret]]\n{scope}\nfield = "{field}"\nsource = "{source}"\n'


def test_every_bwpm_field_and_both_item_spellings(
    bwpm_backend: Any, tmp_path: Path
) -> None:
    values = {
        name: _value(name)
        for name in ("password", "username", "uri", "notes", "custom", "totp")
    }
    values["totp"] = (
        f"otpauth://totp/pairs:fixture?secret={uuid.uuid4().hex[:16].upper()}"
    )
    values["uri"] = f"https://{uuid.uuid4().hex[:12]}.pairs.example.test"
    name = f"pairs-{uuid.uuid4().hex[:10]}"
    item_id = bwpm_backend.add_item(
        {
            "name": name,
            "type": 1,
            "notes": values["notes"],
            "fields": [{"name": "api-key", "value": values["custom"], "type": 1}],
            "login": {
                "username": values["username"],
                "password": values["password"],
                "totp": values["totp"],
                "uris": [{"uri": values["uri"]}],
            },
        }
    )
    slots = {
        "password": "password",
        "username": "username",
        "uri": "uri",
        "notes": "notes",
        "custom": "field:api-key",
        "totp": "totp",
    }
    project = JourneyProject.create(tmp_path / "journey", source="unused://x")
    (project.project / "jobs" / "deploy.py").unlink()
    (project.project / "jobs" / "fields.py").write_text(_FIELDS_JOB)
    (project.project / "config.base.toml").write_text(
        "".join(
            _declare("fields", f, f"bwpm://{item_id}/{slot}")
            for f, slot in slots.items()
        )
        + _declare("fields", "by_name", f"bwpm://{name}/password")
    )
    project.use(bwpm_backend.env()).with_env_key()

    synced = project.func("builtin", "vault", "sync")
    run = project.func("fields", blocked=True)

    assert synced.returncode == 0, synced.stdout + synced.stderr
    expected = {f: digest(v) for f, v in values.items()}
    expected["by_name"] = digest(values["password"])
    assert _digests(run.stdout) == expected, run.stderr[-800:]
    assert project.provider_touches() == []
    assert (
        project.leaks({k: v for k, v in values.items() if k != "uri"}, synced, run)
        == []
    )


@pytest.fixture
def fake_bw(tmp_path: Path) -> Any:
    return install_bw_shim(tmp_path / "fake-bw", session=SESSION_KEY)


def _job_item(backend: Any, secret: str) -> str:
    return str(
        backend.add_item(
            {
                "name": f"pairs-{uuid.uuid4().hex[:10]}",
                "type": 1,
                "login": {"username": "u", "password": secret, "uris": []},
            }
        )
    )


def test_a_group_scoped_declaration_reaches_a_job_in_the_group(
    fake_bw: Any, tmp_path: Path
) -> None:
    secret = _value("group")
    item_id = _job_item(fake_bw, secret)
    project = JourneyProject.create(tmp_path / "journey", source="unused://x")
    (project.project / "jobs" / "ops.py").write_text(_GROUP_JOB)
    (project.project / "config.base.toml").write_text(
        _declare("ops", "api_token", f"bwpm://{item_id}/password", group=True)
    )
    project.use(fake_bw.env()).with_env_key()

    synced = project.func("builtin", "vault", "sync")
    run = project.func("ops", "status", blocked=True)

    assert synced.returncode == 0, synced.stdout + synced.stderr
    assert _digests(run.stdout) == {"group": digest(secret)}, run.stderr[-800:]
    assert project.provider_touches() == []


def test_an_environment_overlay_declaration_wins_in_its_environment(
    fake_bw: Any, tmp_path: Path
) -> None:
    base, prod = _value("base"), _value("prod")
    base_id, prod_id = _job_item(fake_bw, base), _job_item(fake_bw, prod)
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{base_id}/password"
    )
    (project.project / "config.prod.toml").write_text(
        _declare("deploy", "token", f"bwpm://{prod_id}/password")
    )
    project.use(fake_bw.env()).with_env_key()

    assert project.func("builtin", "vault", "sync").returncode == 0
    project.use({"FUNCTUALIZE_ENV": "prod"})
    synced_prod = project.func("builtin", "vault", "sync")
    in_prod = project.func("deploy", blocked=True)
    project.env.pop("FUNCTUALIZE_ENV")
    in_base = project.func("deploy", blocked=True)

    assert synced_prod.returncode == 0, synced_prod.stdout + synced_prod.stderr
    assert in_prod.received() == digest(prod), in_prod.stderr[-800:]
    assert in_base.received() == digest(base), in_base.stderr[-800:]
    assert project.provider_touches() == []


@pytest.mark.xfail(
    strict=True,
    reason=(
        "core: single-file mode names the job `<file stem>.<job>` (here "
        "`deploy.deploy`), so a secret synced for job `deploy` in project mode is "
        "a different vault identity and the run cannot find it; it then tries to "
        "prompt with no terminal. Not this plugin's behaviour: recorded here so "
        "the day core aligns the two doors, this turns into a pass and the "
        "marker must go."
    ),
)
def test_single_file_mode_reads_the_synced_value(fake_bw: Any, tmp_path: Path) -> None:
    secret = _value("single")
    item_id = _job_item(fake_bw, secret)
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item_id}/password"
    )
    project.use(fake_bw.env()).with_env_key()

    assert project.func("builtin", "vault", "sync").returncode == 0
    run = project.func(
        "deploy", blocked=True, script=project.project / "jobs" / "deploy.py"
    )

    assert run.received() == digest(secret), run.stdout + run.stderr[-800:]
    assert project.provider_touches() == []


@pytest.mark.parametrize(
    ("setup", "says"),
    [
        ("locked", "keyring is locked"),
        ("no_extra", "no OS keyring is reachable"),
        ("wrong_key", "does not open this vault"),
    ],
)
def test_a_run_whose_key_cannot_open_the_vault_refuses_and_names_the_way_out(
    setup: str, says: str, fake_bw: Any, tmp_path: Path
) -> None:
    secret = _value("key")
    item_id = _job_item(fake_bw, secret)
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item_id}/password"
    )
    project.use(fake_bw.env()).with_env_key()
    assert project.func("builtin", "vault", "sync").returncode == 0
    del project.env["FUNCTUALIZE_VAULT_KEY"]
    keyring = None
    if setup == "locked":
        keyring = FakeKeyring(project.fakes / "keyring", state="locked", key=VAULT_KEY)
        project.use(keyring.env())
    elif setup == "no_extra":
        shadow = project.fakes / "no-keyring"
        shadow.mkdir()
        (shadow / "keyring.py").write_text(
            "raise ImportError('keyring is not installed')\n"
        )
        project.use({"PYTHONPATH": str(shadow)})
    else:
        project.with_env_key().use({"FUNCTUALIZE_VAULT_KEY": "d4" * 32})

    run = project.func("deploy", blocked=True)

    assert run.returncode != 0
    assert run.received() is None
    assert says in run.stderr, run.stderr[-800:]
    assert "Traceback" not in run.stderr
    assert project.leaks({"secret": secret}, run) == []
    if keyring is not None:
        assert "unlock" not in keyring.calls()


def test_the_bws_endpoints_reach_the_sdk_through_func(tmp_path: Path) -> None:
    secret_id, value = str(uuid.uuid4()), _value("bws")
    project = JourneyProject.create(tmp_path / "journey", source=f"bws://{secret_id}")
    token = "0.pairs.endpoint-token-never-rendered"  # gitleaks:allow
    bws = FakeBws(project.fakes / "bws").add_account(
        token, "11111111-2222-3333-4444-555555555555", [Secret(secret_id, "K", value)]
    )
    project.use(bws.env()).with_env_key().use(
        {
            "BWS_ACCESS_TOKEN": token,
            "BWS_API_URL": "https://bitwarden.pairs.example.test/api",
            "BWS_IDENTITY_URL": "https://bitwarden.pairs.example.test/identity",
        }
    )

    synced = project.func("builtin", "vault", "sync")

    assert synced.returncode == 0, synced.stdout + synced.stderr
    settings = next(c for c in bws.calls() if c["call"] == "settings")
    assert settings["apiUrl"] == "https://bitwarden.pairs.example.test/api"
    assert settings["identityUrl"] == "https://bitwarden.pairs.example.test/identity"
    assert project.leaks({"token": token, "secret": value}, synced) == []


def test_the_session_reaches_bw_only_through_the_environment(
    fake_bw: Any, tmp_path: Path
) -> None:
    item_id = _job_item(fake_bw, _value("argv"))
    project = JourneyProject.create(
        tmp_path / "journey", source=f"bwpm://{item_id}/password"
    )
    project.use(fake_bw.env()).with_env_key()

    assert project.func("builtin", "vault", "sync").returncode == 0

    calls = fake_bw.invocations
    assert calls, "sync never spawned bw"
    assert all(call["session_env"] for call in calls)
    assert not any(SESSION_KEY in " ".join(call["argv"]) for call in calls)
    assert not any("--session" in call["argv"] for call in calls)
