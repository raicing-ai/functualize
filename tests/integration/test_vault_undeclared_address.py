"""One secret per address, for a job that decides the address while it runs.

Everything goes through ``func`` in a child process: the store command and the
job that reads the entry are separate runs, as they are for a user.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_JOBS = """
from pydantic import Field

from functualize.app.vault import VaultEntryMissingError
from functualize.job import GroupOptions, Vault, job
from functualize.types import Secret


class CloudOptions(GroupOptions, group="cloud_dev.d1"):
    api_token: Secret[str] = Field(default="")
    region: str = "eu"


@job(group="cloud_dev.d1")
def show(options: CloudOptions) -> None:
    print(options.region, len(options.api_token.get_secret_value() or ""))


@job
def read(vault: Vault, address: str) -> None:
    try:
        print("length", len(vault.read(address, "api_token").get_secret_value()))
    except VaultEntryMissingError:
        print("missing")
"""


class _Func:
    def __init__(self, root: Path) -> None:
        self.cwd = root / "project"
        (self.cwd / "jobs").mkdir(parents=True)
        (self.cwd / "jobs" / "cloud.py").write_text(_JOBS)
        (self.cwd / "pyproject.toml").write_text(
            '[project]\nname = "p"\nversion = "0"\n'
            '[tool.functualize]\njobs_directories = ["jobs"]\n'
        )
        self.env = {
            **os.environ,
            "HOME": str(root / "home"),
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_STATE_HOME": str(root / "state"),
            "FUNCTUALIZE_VAULT_KEY": "ab" * 32,
            "FUNCTUALIZE_ENV": "dev",
        }

    def __call__(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        done = subprocess.run(
            [str(Path(sys.executable).parent / "func"), *args],
            cwd=self.cwd,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout, done.stderr

    def put(self, address: str, value: str, *flags: str) -> tuple[int, str, str]:
        target = ("--group", address, "--field", "api_token")
        return self("builtin", "vault", "put", *target, "--stdin", *flags, stdin=value)


@pytest.fixture
def func(tmp_path: Path) -> _Func:
    return _Func(tmp_path)


def test_two_addresses_in_one_environment_hold_two_secrets(func: _Func) -> None:
    for address, value in (
        ("cloud_dev.kv.main", "four"),
        ("cloud_dev.kv.logs", "six666"),
    ):
        code, _, err = func.put(address, value, "--undeclared")
        assert code == 0, err

    assert "length 4" in func("read", "cloud_dev.kv.main")[1]
    assert "length 6" in func("read", "cloud_dev.kv.logs")[1]
    # The stored spelling is the canonical one, and it reads the same entry.
    assert "length 4" in func("read", "cloud-dev.kv.main")[1]
    assert "missing" in func("read", "cloud_dev.kv.other")[1]


def test_without_the_flag_the_address_is_refused_and_the_flag_is_named(
    func: _Func,
) -> None:
    code, _, err = func.put("cloud_dev.kv.main", "never-stored")

    assert code == 2
    assert "--undeclared" in err
    assert "never-stored" not in err
    assert "missing" in func("read", "cloud_dev.kv.main")[1]


def test_an_underscore_group_has_its_flags_and_its_vault_entry(func: _Func) -> None:
    """Twice, because the second run answers from the discovery cache."""
    code, _, err = func.put("cloud_dev.d1", "seven77")
    assert code == 0, err

    for _ in range(2):
        code, out, err = func("cloud-dev", "d1", "--region", "us", "show")
        assert (code, out.strip()) == (0, "us 7"), err


def test_an_undeclared_entry_can_be_removed_by_either_spelling(func: _Func) -> None:
    assert func.put("cloud_dev.kv.main", "four", "--undeclared")[0] == 0

    target = ("--group", "cloud_dev.kv.main", "--field", "api-token")
    code, out, err = func("builtin", "vault", "remove", *target, "--yes")

    assert code == 0, err
    assert "Removed" in out
    assert "missing" in func("read", "cloud_dev.kv.main")[1]


@pytest.mark.parametrize(
    ("address", "field"), [("a\uff0e\uff0eb", "api_token"), ("cloud_dev.kv", " ")]
)
def test_a_malformed_name_is_refused_before_the_value_is_read(
    func: _Func, address: str, field: str
) -> None:
    """No input option is given, so asking for the value first would say so."""
    target = ("--group", address, "--field", field, "--undeclared")
    code, _, err = func("builtin", "vault", "put", *target)

    assert code == 2
    assert "empty segment" in err or "field name is required" in err
    assert "Traceback" not in err
    assert "pass --undeclared" not in err


def test_the_shared_entry_of_a_deleted_job_is_removed_under_base(
    func: _Func,
) -> None:
    gone = func.cwd / "jobs" / "gone.py"
    gone.write_text(
        "from pydantic import BaseModel\n\n"
        "from functualize.job import job\nfrom functualize.types import Secret\n\n\n"
        "class Config(BaseModel):\n    x: Secret[str]\n\n\n"
        "@job\ndef gone(config: Config) -> None: ...\n"
    )
    target = ("--job", "gone", "--field", "x")
    func.env["FUNCTUALIZE_ENV"] = "base"
    code, _, err = func("builtin", "vault", "put", *target, "--stdin", stdin="v")
    assert code == 0, err
    gone.unlink()

    remove = ("builtin", "vault", "remove", *target, "--yes")
    func.env["FUNCTUALIZE_ENV"] = "dev"
    assert "Nothing stored" in func(*remove)[1]
    func.env["FUNCTUALIZE_ENV"] = "base"
    assert "Removed" in func(*remove)[1]


@pytest.mark.parametrize("group", ["___", "_"])
def test_a_group_name_without_letters_keeps_its_options(
    func: _Func, group: str
) -> None:
    """Such a name has no canonical form, so it stays as it was written."""
    (func.cwd / "jobs" / "cloud.py").write_text(
        "from functualize.job import GroupOptions, job\n\n\n"
        f'class Options(GroupOptions, group="{group}"):\n    value: str = "kept"\n\n\n'
        f'@job(group="{group}")\ndef t(o: Options) -> None:\n    print(o.value)\n'
    )
    for _ in range(2):  # cold, then from the discovery cache
        code, out, err = func(".t")
        assert (code, out.strip()) == (0, "kept"), err


@pytest.mark.parametrize("command", [("remove", "--yes"), ("inspect",)])
def test_a_group_name_with_nothing_in_it_is_simply_not_stored(
    func: _Func, command: tuple[str, ...]
) -> None:
    target = ("--group", "___", "--field", "api_token")
    code, out, err = func("builtin", "vault", *command, *target)

    assert code == 0, err
    assert "Nothing stored" in out or "Stored:     no" in out
    assert "Traceback" not in err


def test_a_wrong_key_at_an_undeclared_address_is_an_error_not_a_miss(
    func: _Func,
) -> None:
    assert func.put("cloud_dev.kv.main", "never-shown", "--undeclared")[0] == 0
    func.env["FUNCTUALIZE_VAULT_KEY"] = "cd" * 32

    code, out, err = func("read", "cloud_dev.kv.main")

    assert code != 0
    assert "missing" not in out
    assert "never-shown" not in out + err
