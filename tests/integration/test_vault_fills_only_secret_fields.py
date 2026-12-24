"""The vault fills only a field declared secret, whichever job asks for it.

A stored secret has to end up in something that masks it. A plain field prints,
so the vault passes it over and says so. The decision belongs to the field being
filled at that moment: nothing about other jobs, or about what could be loaded
when the secret was stored, takes part in it.

Everything goes through ``func`` in child processes, as it does for a user: the
store command and the job that asks for the value are separate runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

STORED = "stored-value-never-printed"

_IMPORTS = """
from pydantic import BaseModel, Field

from functualize.job import GroupOptions, RunContext, Vault, job
from functualize.types import Secret
"""

_PARENT = """
class ParentOptions(GroupOptions, group="a"):
    key: Secret[str] = Field(default="")


@job(group="a")
def parent(options: ParentOptions) -> None:
    print("parent", len(options.key.get_secret_value()), options.key)
"""

_READ = """
@job
def read(vault: Vault, address: str) -> None:
    value = vault.read(address, "key")
    print("read", len(value.get_secret_value()), value)
"""

_LEAK = """
class PlainOptions(GroupOptions, group="a.b"):
    key: str = "plain-default"


@job(group="ops")
def leak(options: PlainOptions) -> None:
    print("leak", options.key)
"""


class _Func:
    undeclared = False

    def __init__(self, root: Path) -> None:
        self.cwd = root / "project"
        (self.cwd / "jobs").mkdir(parents=True)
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
            "PYTHONDONTWRITEBYTECODE": "1",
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

    def jobs(self, name: str, *source: str) -> Path:
        path = self.cwd / "jobs" / f"{name}.py"
        path.write_text(_IMPORTS + "".join(source))
        return path

    def importable(self, directory: Path) -> None:
        self.env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(directory), self.env.get("PYTHONPATH")])
        )

    def store(self) -> None:
        """Store ``key`` at group ``a``, declared by a secret option or by nothing."""
        self.jobs("parent", "" if self.undeclared else _PARENT, _READ)
        flags = ("--undeclared",) if self.undeclared else ()
        self.put("--group", "a", "--field", "key", *flags)

    def shows_it_is_stored(self) -> None:
        ask = ("read", "a") if self.undeclared else ("a", "parent")
        assert " 26 •••" in self(*ask)[1]

    def put(self, *target: str) -> None:
        put = ("builtin", "vault", "put", *target, "--stdin")
        code, out, err = self(*put, stdin=STORED)
        # The words too: a job file that exits on import ends any command with 0.
        assert (code, out.startswith("Stored")) == (0, True), err


@pytest.fixture
def func(tmp_path: Path) -> _Func:
    return _Func(tmp_path)


@pytest.fixture
def stored(func: _Func) -> _Func:
    """A project whose group ``a`` holds a secret ``key``."""
    func.store()
    return func


@pytest.fixture(params=["declared", "undeclared"])
def either(func: _Func, request: pytest.FixtureRequest) -> _Func:
    """Nothing stored yet; group ``a`` will hold the key in one of the two ways."""
    func.undeclared = request.param == "undeclared"
    return func


def _leaks_nothing(func: _Func, *args: str, expect: str = "leak plain-default") -> str:
    code, out, err = func(*args)
    assert STORED not in out + err
    assert code == 0, err
    assert expect in out
    return err


# --- a plain field, in every place a job can hide -----------------------------


def test_a_plain_option_below_a_stored_secret_keeps_its_own_value(
    either: _Func,
) -> None:
    either.store()
    either.jobs("leak", _LEAK)

    err = _leaks_nothing(either, "ops", "leak")
    assert err.count("The vault's value for 'group a.key' was not used") == 1
    assert "'group a.b.key' is not marked secret" in err

    (either.cwd / "config.base.toml").write_text('[a.b]\nkey = "from-file"\n')
    _leaks_nothing(either, "ops", "leak", expect="leak from-file")
    either.shows_it_is_stored()


def test_a_plain_option_added_after_the_secret_was_stored(either: _Func) -> None:
    either.store()
    either.shows_it_is_stored()
    either.jobs("leak", _LEAK)

    _leaks_nothing(either, "ops", "leak")


def test_a_plain_option_of_a_job_hidden_by_another_of_the_same_name(
    either: _Func,
) -> None:
    shadow = '\n@job(group="ops")\ndef leak() -> None:\n    print("leak shadow")\n'
    files = [either.jobs("one", _LEAK), either.jobs("two", shadow)]
    either.store()

    _leaks_nothing(either, "ops", "leak", expect="leak ")
    # Whichever hid the other, the plain one is the only one left now.
    files[1].unlink()
    _leaks_nothing(either, "ops", "leak")


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(b'raise ImportError("no driver")\n', id="import-error"),
        pytest.param(b"import sys\nsys.exit(0)\n", id="sys-exit"),
        pytest.param(b'NAME = "\xff\xfe"\n', id="bad-encoding"),
        pytest.param(
            b"from functualize.job import job\n\n"
            b'@job(group="ops")\ndef leak(options: "NotDefined") -> None:\n    pass\n',
            id="unresolvable-hint",
        ),
    ],
)
@pytest.mark.parametrize("warm", [True, False])
def test_a_plain_option_of_a_job_that_did_not_load_when_storing(
    either: _Func, broken: bytes, warm: bool
) -> None:
    leak = either.cwd / "jobs" / "leak.py"
    if warm:
        either.jobs("leak", _LEAK)
        _leaks_nothing(either, "ops", "leak")
    exits = b"sys.exit" in broken
    if exits:
        # Loading an exiting file ends the store command, so store first.
        either.store()
    leak.write_bytes(broken)
    if not exits:
        either.store()
    _, out, err = either("builtin", "vault", "list")
    assert STORED not in out + err

    either.jobs("leak", _LEAK)
    _leaks_nothing(either, "ops", "leak")


def test_a_plain_option_of_an_installed_job_that_loads_only_later(
    either: _Func, tmp_path: Path
) -> None:
    site = tmp_path / "site"
    info = site / "leaky-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: leaky\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text(
        "[functualize.jobs]\nleak = leaky_jobs:leak\n"
    )
    module = site / "leaky_jobs.py"
    module.write_text('raise ImportError("no driver")\n')
    either.importable(site)
    either.store()

    module.write_text(_IMPORTS + _LEAK.replace('@job(group="ops")', "@job"))
    _leaks_nothing(either, "leak")


def test_a_plain_option_declared_later_at_an_undeclared_address(func: _Func) -> None:
    func.undeclared = True
    func.store()
    func.jobs("leak", _LEAK.replace('"a.b"', '"a"'))

    err = _leaks_nothing(func, "ops", "leak")
    assert err.count("The vault's value for 'group a.key' was not used") == 1
    func.shows_it_is_stored()

    target = ("--group", "a", "--field", "key", "--undeclared", "--stdin")
    code, _, err = func("builtin", "vault", "put", *target, stdin=STORED)
    assert code == 2
    assert "is not secret" in err


# --- a job's own field --------------------------------------------------------


def _own(annotation: str, body: str, default: str = '""') -> str:
    return (
        f"\nclass Config(BaseModel):\n    token: {annotation} = Field({default})\n\n\n"
        f"@job\ndef own(config: Config, rc: RunContext) -> None:\n    {body}\n"
    )


def test_a_field_that_stopped_being_secret_is_no_longer_filled(func: _Func) -> None:
    func.jobs("own", _own("Secret[str]", 'print("own", config.token)'))
    func.put("--job", "own", "--field", "token")
    assert "own •••" in func("own")[1]

    func.jobs("own", _own("str", 'print("own", config.token)', '"plain-default"'))
    _leaks_nothing(func, "own", expect="own plain-default")
    _leaks_nothing(func, "builtin", "env", "own", expect="OWN_TOKEN=plain-default")
    _leaks_nothing(func, "builtin", "info", "--job", "own", expect="Runtime")

    target = ("--job", "own", "--field", "token")
    _, out, _ = func("builtin", "vault", "inspect", *target, "--json")
    report = json.loads(out)
    assert (report["mismatch"], report["winning_source"]) == (
        "plain_field",
        "unknown",
    )
    shown = func("builtin", "vault", "inspect", *target)[1]
    assert "the declared field is not marked secret; code may still read it" in shown


def test_a_required_plain_field_is_missing_rather_than_filled(func: _Func) -> None:
    func.jobs("own", _own("Secret[str]", 'print("own", config.token)'))
    func.put("--job", "own", "--field", "token")
    func.jobs("own", _own("str", 'print("own", config.token)', "..."))

    code, out, err = func("own")

    assert code != 0
    assert STORED not in out + err
    assert "The vault's value for 'own.token' was not used" in err


@pytest.mark.parametrize("section", ["", ', section="own"'])
def test_config_get_never_returns_a_stored_secret(func: _Func, section: str) -> None:
    """The name alone does not say it is secret, and the string would print."""
    get = f'rc.config.get("token", default="nothing"{section})'
    func.jobs("own", _own("Secret[str]", f'print("own", config.token, {get})'))
    func.put("--job", "own", "--field", "token")

    err = _leaks_nothing(func, "own", expect="own ••• nothing")
    assert "'own.token' was looked up by name" in err
    assert "Vault.read" in err
    assert "declare that field" not in err


def test_config_get_never_returns_another_jobs_secret(func: _Func) -> None:
    func.jobs("own", _own("Secret[str]", 'print("own", config.token)'))
    func.jobs(
        "other",
        "\n@job\ndef other(rc: RunContext) -> None:\n"
        '    print("other", rc.config.get("token", "nothing", section="own"))\n',
    )
    func.put("--job", "own", "--field", "token")

    _leaks_nothing(func, "other", expect="other nothing")


def test_config_get_model_fills_the_secret_fields(func: _Func) -> None:
    func.jobs(
        "own",
        _own("Secret[str]", 'print("own", rc.config.get_model(Config).token)'),
    )
    func.put("--job", "own", "--field", "token")

    _leaks_nothing(func, "own", expect="own •••")


def test_an_optional_secret_can_be_stored_and_is_masked(func: _Func) -> None:
    body = 'print("own", config.token, len(config.token.get_secret_value()))'
    func.jobs("own", _own("Secret[str] | None", body, "None"))
    func.put("--job", "own", "--field", "token")

    for _ in range(2):  # cold, then from the discovery cache
        _leaks_nothing(func, "own", expect="own ••• 26")


# --- what stays as it was -----------------------------------------------------


def test_a_class_job_field_is_filled_only_when_it_is_secret(func: _Func) -> None:
    source = (
        '\n@job(group="pg")\nclass Pg(BaseModel):\n'
        '    token: {0} = Field("plain-default")\n\n'
        "    def show(self) -> None:\n"
        '        print("show", self.token)\n'
    )
    func.jobs("pg", source.format("Secret[str]"))
    func.put("--group", "pg", "--field", "token")
    _leaks_nothing(func, "pg", "show", expect="show •••")
    func.jobs("pg", source.format("str"))

    err = _leaks_nothing(func, "pg", "show", expect="show plain-default")
    assert "The vault's value for 'group pg.token' was not used" in err


def test_an_explicit_read_still_answers_with_a_masked_value(stored: _Func) -> None:
    assert "read 26 •••" in stored("read", "a.b")[1]


def test_without_a_key_a_plain_field_runs_and_a_secret_one_refuses(
    stored: _Func,
) -> None:
    stored.jobs("leak", _LEAK)
    stored.env["FUNCTUALIZE_VAULT_KEY"] = "cd" * 32  # not this vault's key

    _leaks_nothing(stored, "ops", "leak")
    code, out, err = stored("a", "parent")
    assert code != 0
    assert "Refusing" in out + err

    del stored.env["FUNCTUALIZE_VAULT_KEY"]
    _leaks_nothing(stored, "ops", "leak")
    assert stored("a", "parent")[0] != 0
