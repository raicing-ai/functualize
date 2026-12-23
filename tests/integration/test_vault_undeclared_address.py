"""One secret per address, for a job that decides the address while it runs.

Everything goes through ``func`` in a child process: the store command and the
job that reads the entry are separate runs, as they are for a user.
"""

from __future__ import annotations

import json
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


class PlainOptions(GroupOptions, group="plain.web"):
    api_token: str = "unset"


@job(group="ops")
def leak(options: PlainOptions) -> None:
    print(options.api_token)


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


def test_a_plain_option_of_a_group_below_refuses_the_value(func: _Func) -> None:
    """No job is in ``plain.web``; one in ``ops`` takes its options and prints them."""
    code, _, err = func.put("plain", "would-be-printed", "--undeclared")

    assert code == 2, err
    assert "plain.web" in err
    assert func("ops", "leak")[1].strip() == "unset"


def _add_report_job(func: _Func, *, on_import: str = "") -> None:
    """A job whose options class is outside the jobs directory.

    The scan never records such a class; only the job that takes it names it.
    ``on_import`` runs as the module loads.
    """
    (func.cwd / "shared_options.py").write_text(
        "from functualize.job import GroupOptions\n\n\n"
        'class SharedOptions(GroupOptions, group="shared.web"):\n'
        '    api_token: str = "unset"\n'
    )
    (func.cwd / "jobs" / "report.py").write_text(
        "import os\n"
        "import sys\n\n"
        "from functualize.job import job\n"
        "from shared_options import SharedOptions\n\n"
        f"{on_import}\n\n\n"
        '@job(group="ops")\n'
        "def report(options: SharedOptions) -> None:\n"
        "    print(options.api_token)\n"
    )
    func.env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(func.cwd), func.env.get("PYTHONPATH")])
    )


def test_a_plain_option_declared_outside_the_jobs_directory_counts(
    func: _Func,
) -> None:
    _add_report_job(func)
    assert func("ops", "report")[1].strip() == "unset"

    # The run above filled the discovery cache, so the job is not yet imported.
    code, _, err = func.put("shared", "would-be-printed", "--undeclared")

    assert code == 2, err
    assert "shared.web" in err
    assert func("ops", "report")[1].strip() == "unset"


@pytest.mark.parametrize(
    ("failure", "warm"),
    [
        ('raise ImportError("no driver")', True),
        ('raise ImportError("no driver")', False),
        ("sys.exit(0)", True),
    ],
)
def test_a_job_that_does_not_load_now_blocks_the_store(
    func: _Func, failure: str, warm: bool
) -> None:
    """It may load on the next run, and then it prints what it inherits."""
    _add_report_job(func, on_import=f'if os.environ.get("BROKEN"):\n    {failure}')
    if warm:
        assert func("ops", "report")[1].strip() == "unset"

    func.env["BROKEN"] = "1"
    code, _, err = func.put("shared", "would-be-printed", "--undeclared")
    del func.env["BROKEN"]

    assert code == 2, err
    assert "did not load" in err
    assert ("ops.report" if warm else "report.py") in err
    assert func("ops", "report")[1].strip() == "unset"


@pytest.mark.parametrize("failure", ['raise ImportError("no driver")', "sys.exit(0)"])
def test_sync_is_blocked_by_a_job_that_does_not_load(func: _Func, failure: str) -> None:
    _add_report_job(func, on_import=f'if os.environ.get("BROKEN"):\n    {failure}')
    (func.cwd / "config.base.toml").write_text(
        '[[vault_secret]]\ngroup = "shared.db"\nfield = "api_token"\n'
        'source = "no-such-provider://x"\nundeclared = true\n'
    )
    # Control: with every job readable, sync gets past the check.
    _, out, err = func("builtin", "vault", "sync")
    assert "did not load" not in out + err

    func.env["BROKEN"] = "1"
    code, out, err = func("builtin", "vault", "sync")

    assert code != 0
    assert "did not load" in out + err
    assert "ops.report" in out + err


def test_what_a_job_module_prints_stays_out_of_the_json(func: _Func) -> None:
    _add_report_job(func, on_import='print("module noise")')
    func("ops", "report")

    code, out, err = func.put("elsewhere", "stored", "--undeclared", "--json")

    assert code == 0, err
    assert json.loads(out)["ok"] is True
    assert "module noise" in err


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


def test_a_wrong_key_at_an_undeclared_address_is_an_error_not_a_miss(
    func: _Func,
) -> None:
    assert func.put("cloud_dev.kv.main", "never-shown", "--undeclared")[0] == 0
    func.env["FUNCTUALIZE_VAULT_KEY"] = "cd" * 32

    code, out, err = func("read", "cloud_dev.kv.main")

    assert code != 0
    assert "missing" not in out
    assert "never-shown" not in out + err
