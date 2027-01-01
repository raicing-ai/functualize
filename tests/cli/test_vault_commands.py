"""V6 — the `builtin vault` family (ADR-016).

Until this landed, every piece of the remote layer worked and none of it was
reachable: the chain was wired, three provider plugins were installed, and
nothing ever *filled* the vault, so every declared remote value fell through
with the 3.2 warning. `sync` is what makes the feature exist.

The governing constraint is ADR-008, and it is met structurally rather than by
care. `list` and `status` are never handed a decrypted value — they read the
cleartext metadata columns, which is also what lets them answer on a machine
with no key. `sync` writes values and returns none. So the surfaces cannot
render a secret, rather than being trusted not to.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click
import pytest
from click.testing import CliRunner, Result
from pydantic import BaseModel

import functualize._cli.vault_cmd  # noqa: F401 - source-scanned below
from functualize._app.state import AppState
from functualize._cli.builtins import (
    BUILTIN_COMMANDS,
    register_builtin_commands,
)
from functualize._config.registry import ProviderRegistry
from functualize._config.vault import KEY_BYTES, SecretsVault, VaultOrigin
from functualize.app import JobSources
from functualize.app.core import FunctualizeApp, request_for
from functualize.app.presets import remote_first
from functualize.app.utils import ExitCode, vault_location
from functualize.app.vault import VaultIdentity
from functualize.types import Secret  # noqa: TC001 - pydantic resolves it at run time

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

_KEY = b"\x2b" * KEY_BYTES
_KEY_HEX = _KEY.hex()
_JOB_TOKEN = VaultIdentity("job", "deploy", "api_token")
_GROUP_TOKEN = VaultIdentity("group", "deploy", "api_token")
_ACTIVE_JOB_TOKEN = VaultIdentity("job", "deploy", "api_token", "dev")
_ACTIVE_GROUP_TOKEN = VaultIdentity("group", "deploy", "api_token", "dev")


class _GroupedConfig(BaseModel):
    api_token: Secret[str]


#: If this appears in any surface's output, a secret was rendered. Long and
#: distinctive on purpose: a short value can satisfy a leak assertion by
#: coincidence.
_CONSPICUOUS = "PLAINTEXT-91c40de2-must-never-be-printed"  # gitleaks:allow

_CONFIG = """
[report]
username = "app"
endpoint = "https://api.example.com"

[[vault_secret]]
job = "report"
field = "password"
source = "fake-sm://prod/db-password"
"""

_JOB = """
from pydantic import BaseModel
from functualize.job import GroupOptions
from functualize.job.decorators import job
from functualize.types import Secret

class ReportOptions(GroupOptions, group="report"):
    token: Secret[str] = Secret("fallback")

class ReportConfig(BaseModel):
    password: Secret[str] = Secret("fallback")
    key: Secret[str] = Secret("fallback")
    first: Secret[str] = Secret("fallback")
    second: Secret[str] = Secret("fallback")

@job
def report(config: ReportConfig, options: ReportOptions) -> str:
    return "ok"
"""


class _FakeProvider:
    """Stands in for `functualize-secrets-aws`, registered where entry points would put
    it so these tests do not depend on which plugins happen to be installed."""

    def __init__(
        self,
        identifier: str = "fake-sm",
        *,
        ready: bool = True,
        raises: Exception | None = None,
        value: str = _CONSPICUOUS,
    ) -> None:
        self._identifier = identifier
        self._ready = ready
        self._raises = raises
        self._value = value
        self.fetched: list[str] = []

    def identifier(self) -> str:
        return self._identifier

    def is_ready(self) -> bool:
        return self._ready

    def fetch(self, reference: str) -> str:
        self.fetched.append(reference)
        if self._raises is not None:
            raise self._raises
        return self._value


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    """An isolated project with its own XDG data dir and a vault key."""
    root = tmp_path / "project"
    (root / ".functualize").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY_HEX)
    monkeypatch.delenv("FUNCTUALIZE_VAULT_MAX_AGE", raising=False)
    monkeypatch.chdir(root)
    (root / "config.dev.toml").write_text(_CONFIG)
    (root / "jobs").mkdir(exist_ok=True)
    (root / "jobs" / "report.py").write_text(_JOB)
    AppState.reset()
    yield root
    AppState.reset()


@pytest.fixture
def register(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[_FakeProvider]]:
    """Install fake providers where the entry-point scan would find them."""

    def _install(*providers: _FakeProvider) -> list[_FakeProvider]:
        chosen = list(providers) or [_FakeProvider()]

        def _discover(self: ProviderRegistry) -> None:
            for provider in chosen:
                self.register_remote_provider(provider)

        monkeypatch.setattr(
            ProviderRegistry, "_discover_remote_entry_points", _discover
        )
        return chosen

    return _install


def _cli() -> click.Group:
    group = click.Group(name="func")
    register_builtin_commands(group)
    return group


def _app() -> FunctualizeApp:
    return FunctualizeApp(
        "vaulttest",
        config_sources=remote_first(),
        job_sources=JobSources(directories=[str(Path.cwd() / "jobs")], lazy=False),
    )


def _run(args: list[str], *, app: Any = None, stdin: str | None = None) -> Result:
    return CliRunner().invoke(
        _cli(),
        ["builtin", "vault", *args],
        obj={"app": app} if app else {},
        input=stdin,
    )


def _seed_vault(**entries: str) -> Path:
    """Write straight to the store, so `list`/`status` tests need no sync."""
    path = vault_location()
    vault = SecretsVault(path)
    for key, annotation in entries.items():
        vault.put(
            key.replace("__", "."),
            _CONSPICUOUS,
            annotation=annotation,
            provider="fake-sm",
            encryption_key=_KEY,
        )
    return path


class _PretendTerminal:
    """A stand-in for the `sys` module the key resolver reads.

    It consults `sys.stdin.isatty() and sys.stdout.isatty()` to decide whether
    a provider that needs a terminal may be consulted at all, and under
    `CliRunner` neither is a tty. Tests that need the *access mode* to be the
    thing doing the work substitute this.
    """

    class _Tty:
        @staticmethod
        def isatty() -> bool:
            return True

    stdin = _Tty()
    stdout = _Tty()


class _Keyring:
    """A keyring-shaped key provider: needs no terminal, may probe, counts reads."""

    def __init__(
        self,
        *,
        key: bytes | None = None,
        locked: bool = False,
        available: bool = True,
        delay: float = 0.0,
        probe: Any = None,
    ) -> None:
        self._key = key
        self._locked = locked
        self._available = available
        self._delay = delay
        self._probe = probe
        self.get_key_calls = 0
        if probe is not None:
            self.probe = lambda: self._probe

    def identifier(self) -> str:
        return "keychain"

    def interactive(self) -> bool:
        return False

    def is_available(self) -> bool:
        return self._available

    def get_key(self, project_id: str) -> bytes | None:
        import time

        from functualize._config.vault import KeyringLockedError

        self.get_key_calls += 1
        if self._delay:
            time.sleep(self._delay)
        if self._locked:
            msg = "locked"
            raise KeyringLockedError(msg)
        return self._key


def _only_keyring(monkeypatch: pytest.MonkeyPatch, fake: _Keyring) -> _Keyring:
    """Make `fake` the only provider the key resolver sees."""
    monkeypatch.setattr(
        "functualize._config.vault_key_resolver.default_providers", lambda: (fake,)
    )
    return fake


def _backdate(path: Path, delta: timedelta) -> None:
    stamp = (datetime.now(UTC) - delta).isoformat()
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("UPDATE secrets SET synced_at = ?", (stamp,))
    conn.close()


# ---------------------------------------------------------------------------
# The family is declared, not just mounted
# ---------------------------------------------------------------------------


class TestTheFamilyIsRegistered:
    def test_vault_is_a_builtin_child(self) -> None:
        assert "vault" in {command.name for command in BUILTIN_COMMANDS}

    def test_every_declared_subcommand_exists(self) -> None:
        """Derived from the table, so declaring a subcommand and forgetting to
        build it fails here rather than at a user's terminal."""
        declared = next(c for c in BUILTIN_COMMANDS if c.name == "vault")
        group = _cli().commands["builtin"].commands["vault"]  # type: ignore[attr-defined]
        assert set(declared.subcommand_map) == set(group.commands)

    def test_it_requires_a_subcommand(self) -> None:
        declared = next(c for c in BUILTIN_COMMANDS if c.name == "vault")
        assert declared.requires_subcommand is True

    def test_nothing_here_takes_the_terminal(self) -> None:
        """`keygen` writes to stdout so it can be piped, and the interactive
        key provider is the OS keychain, which prompts outside this process."""
        declared = next(c for c in BUILTIN_COMMANDS if c.name == "vault")
        assert declared.terminal_subcommands == ()

    def test_the_documented_names(self) -> None:
        """The vault commands include push and all previously supported names.

        Written as two assertions rather than one set so the compatibility
        claim is legible: this feature is additive, and no existing subcommand
        was renamed or dropped (spec §14.5). The three `vault-remote-
        redemption` verbs (share/redeem/show) extend the same group.
        """
        declared = next(c for c in BUILTIN_COMMANDS if c.name == "vault")
        names = set(declared.subcommand_map)

        assert {"sync", "list", "status", "clear", "keygen"} <= names
        assert names == {
            "init",
            "put",
            "inspect",
            "remove",
            "sync",
            "push",
            "list",
            "status",
            "clear",
            "keygen",
            "unlock",
            "share",
            "redeem",
            "show",
        }


# ---------------------------------------------------------------------------
# keygen
# ---------------------------------------------------------------------------


class TestKeygen:
    def test_it_prints_a_64_character_hex_key(self) -> None:
        result = _run(["keygen"])
        assert result.exit_code == 0
        assert re.fullmatch(r"[0-9a-f]{64}", result.output.strip())

    def test_that_is_32_bytes(self) -> None:
        assert len(bytes.fromhex(_run(["keygen"]).output.strip())) == KEY_BYTES

    def test_each_call_is_different(self) -> None:
        assert _run(["keygen"]).output != _run(["keygen"]).output

    def test_nothing_but_the_key_is_printed(self) -> None:
        """It has to be pipeable — `export FUNCTUALIZE_VAULT_KEY=$(… keygen)`
        breaks the moment a friendly banner joins it."""
        assert len(_run(["keygen"]).output.strip().splitlines()) == 1

    def test_the_key_it_prints_actually_opens_a_vault(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A generator that emits a well-shaped key the store rejects would
        pass every test above."""
        generated = _run(["keygen"]).output.strip()
        path = vault_location()
        vault = SecretsVault(path)
        vault.put(
            "a.b",
            "value",
            annotation="fake-sm://x",
            provider="fake-sm",
            encryption_key=bytes.fromhex(generated),
        )
        assert vault.get("a.b", encryption_key=bytes.fromhex(generated)) == "value"

    def test_it_needs_no_project_and_no_app(self) -> None:
        assert _run(["keygen"], app=None).exit_code == 0


# ---------------------------------------------------------------------------
# list — the acceptance criterion
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("project")
class TestList:
    def test_an_empty_vault_says_so_and_names_the_fix(self) -> None:
        result = _run(["list"])
        assert result.exit_code == 0
        assert "vault sync" in result.output

    def test_it_renders_the_key_provider_and_timestamp(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db-password")
        result = _run(["list"])
        assert "report.password" in result.output
        assert "fake-sm" in result.output
        assert str(datetime.now(UTC).year) in result.output

    def test_no_value_appears_in_the_text_output(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db-password")
        assert _CONSPICUOUS not in _run(["list"]).output

    def test_json_renders_names_providers_and_synced_at(self) -> None:
        """The acceptance criterion's first half."""
        _seed_vault(
            report__password="fake-sm://prod/db-password",
            report__token="fake-sm://prod/token",
        )
        payload = json.loads(_run(["list", "--json"]).output)
        entries = {e["key"]: e for e in payload["entries"]}
        assert set(entries) == {"report.password", "report.token"}
        for entry in entries.values():
            assert entry["provider"] == "fake-sm"
            assert entry["annotation"].startswith("fake-sm://")
            datetime.fromisoformat(entry["synced_at"])

    def test_no_value_appears_anywhere_in_the_json_payload(self) -> None:
        """The acceptance criterion's second half, asserted against the *whole*
        serialised document rather than field by field — a leak that arrives
        through a field nobody thought to check is exactly the kind this must
        catch."""
        _seed_vault(report__password="fake-sm://prod/db-password")
        raw = _run(["list", "--json"]).output
        assert _CONSPICUOUS not in raw
        assert "value" not in json.loads(raw)["entries"][0]

    def test_the_json_names_the_vault_file(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db")
        assert json.loads(_run(["list", "--json"]).output)["path"].endswith("vault.db")

    def test_it_works_with_no_key_at_all(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The headline reason the metadata columns are cleartext: a machine
        that cannot open the vault can still be told what is in it."""
        _seed_vault(report__password="fake-sm://prod/db-password")
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        result = _run(["list"])
        assert result.exit_code == 0
        assert "report.password" in result.output

    def test_it_needs_no_app(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db")
        assert _run(["list"], app=None).exit_code == 0

    def test_it_is_ordered_by_key(self) -> None:
        _seed_vault(
            z__last="fake-sm://z", a__first="fake-sm://a", m__middle="fake-sm://m"
        )
        keys = [
            e["key"] for e in json.loads(_run(["list", "--json"]).output)["entries"]
        ]
        assert keys == sorted(keys)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("project")
class TestStatus:
    def test_a_project_that_never_synced(self) -> None:
        result = _run(["status"])
        assert result.exit_code == 0
        assert "Exists:       no" in result.output
        assert "never" in result.output

    def test_it_names_the_key_provider_in_use(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db")
        assert "env" in _run(["status"]).output

    def test_it_says_when_no_key_is_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _seed_vault(report__password="fake-sm://prod/db")
        assert "(none available)" in _run(["status"]).output

    def test_it_counts_the_entries(self) -> None:
        _seed_vault(a__one="fake-sm://a", b__two="fake-sm://b")
        assert "Entries:      2" in _run(["status"]).output

    def test_a_stale_vault_is_marked_and_says_what_to_do(self) -> None:
        path = _seed_vault(report__password="fake-sm://prod/db")
        _backdate(path, timedelta(days=3))
        output = _run(["status"]).output
        assert "stale" in output
        assert "vault sync" in output

    def test_a_fresh_vault_is_not_marked(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db")
        assert "stale" not in _run(["status"]).output

    def test_json_carries_the_report(self) -> None:
        path = _seed_vault(report__password="fake-sm://prod/db")
        _backdate(path, timedelta(days=3))
        payload = json.loads(_run(["status", "--json"]).output)
        assert payload["exists"] is True
        assert payload["entries"] == 1
        assert payload["key_provider"] == "env"
        assert payload["stale"] is True
        assert payload["age_seconds"] >= 3 * 86400
        assert payload["max_age_seconds"] == 86400

    def test_no_value_appears_in_either_rendering(self) -> None:
        _seed_vault(report__password="fake-sm://prod/db")
        assert _CONSPICUOUS not in _run(["status"]).output
        assert _CONSPICUOUS not in _run(["status", "--json"]).output

    def test_it_answers_without_an_app(self) -> None:
        """The moment you most want to ask 'what is in my vault?' is when the
        app will not boot."""
        _seed_vault(report__password="fake-sm://prod/db")
        result = _run(["status"], app=None)
        assert result.exit_code == 0
        assert "Entries:      1" in result.output

    def test_with_an_app_it_names_the_registered_providers(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register(_FakeProvider("fake-sm"), _FakeProvider("fake-ssm"))
        result = _run(["status"], app=_app())
        assert "fake-sm" in result.output
        assert "fake-ssm" in result.output

    def test_the_app_threshold_reaches_the_report(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        app = FunctualizeApp("vaulttest", config_sources=remote_first(max_age="30d"))
        payload = json.loads(_run(["status", "--json"], app=app).output)
        assert payload["max_age_seconds"] == 30 * 86400

    def test_it_never_consults_an_interactive_key_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A status command that can raise a keychain prompt is a status
        command that can hang a script.

        The terminal is **forced on** for this test, and that is the whole
        point: without it the test was vacuous. `CliRunner` supplies a stdin
        that is not a tty, so the resolver's terminal rule alone already
        declines a provider that needs one. Pretending to be a terminal is what
        makes `status`'s silent access the only thing standing between it and a
        prompt.
        """
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        calls: list[str] = []

        class _Prompting:
            def identifier(self) -> str:
                return "prompting"

            def interactive(self) -> bool:
                return True

            def is_available(self) -> bool:
                return True

            def get_key(self, project_id: str) -> bytes:
                calls.append(project_id)
                return _KEY

        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.default_providers",
            lambda: (_Prompting(),),
        )
        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.sys", _PretendTerminal()
        )
        _run(["status"])
        assert calls == []

    def test_the_forced_terminal_really_would_reach_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The control for the test above. If pretending to be a terminal did
        not actually enable interactive resolution, the assertion there would
        be vacuous again for a new reason."""
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        calls: list[str] = []

        class _Prompting:
            def identifier(self) -> str:
                return "prompting"

            def interactive(self) -> bool:
                return True

            def is_available(self) -> bool:
                return True

            def get_key(self, project_id: str) -> bytes:
                calls.append(project_id)
                return _KEY

        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.default_providers",
            lambda: (_Prompting(),),
        )
        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.sys", _PretendTerminal()
        )
        from functualize._config.vault_key_resolver import KeyStatus, resolve_vault_key

        assert resolve_vault_key("project").status is KeyStatus.FOUND
        assert calls == ["project"]

    def test_a_locked_keyring_is_reported_and_never_opened(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A8 at the CLI: `locked`, said — the keyring is not asked for the key."""
        from functualize.plugin import KeyAvailability

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _seed_vault(report__password="fake-sm://prod/db")
        fake = _Keyring(probe=KeyAvailability.LOCKED)
        _only_keyring(monkeypatch, fake)

        assert "Key state:    locked" in _run(["status"]).output
        assert json.loads(_run(["status", "--json"]).output)["key_state"] == "locked"
        assert fake.get_key_calls == 0

    def test_an_unlocked_keyring_is_read_silently(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.plugin import KeyAvailability

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _seed_vault(report__password="fake-sm://prod/db")
        _only_keyring(monkeypatch, _Keyring(probe=KeyAvailability.UNLOCKED, key=_KEY))

        payload = json.loads(_run(["status", "--json"]).output)
        assert payload["key_state"] == "available"
        assert payload["key_provider"] == "keychain"

    def test_a_backend_that_cannot_say_is_unknown(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _seed_vault(report__password="fake-sm://prod/db")
        fake = _Keyring(key=_KEY)
        _only_keyring(monkeypatch, fake)

        assert "Key state:    unknown" in _run(["status"]).output
        assert fake.get_key_calls == 0


# ---------------------------------------------------------------------------
# clear
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("project")
class TestClear:
    def test_it_asks_first(self) -> None:
        path = _seed_vault(report__password="fake-sm://prod/db")
        result = _run(["clear"], stdin="n\n")
        assert result.exit_code == 0
        assert path.exists()
        assert "Left alone" in result.output

    def test_confirming_deletes_it(self) -> None:
        path = _seed_vault(report__password="fake-sm://prod/db")
        result = _run(["clear"], stdin="y\n")
        assert result.exit_code == 0
        assert not path.exists()

    def test_yes_skips_the_prompt(self) -> None:
        path = _seed_vault(report__password="fake-sm://prod/db")
        result = _run(["clear", "--yes"])
        assert result.exit_code == 0
        assert not path.exists()

    def test_the_default_answer_is_no(self) -> None:
        """A bare newline must not delete the vault."""
        path = _seed_vault(report__password="fake-sm://prod/db")
        _run(["clear"], stdin="\n")
        assert path.exists()

    def test_the_wal_sidecars_go_too(self) -> None:
        """A `-wal` left behind holds the rows the main file was checkpointed
        from; deleting only `vault.db` leaves the secrets on disk."""
        path = _seed_vault(report__password="fake-sm://prod/db")
        # A live or crashed writer is what leaves the sidecars behind now that
        # the store closes its connections, so hold one open across the clear
        # — the state under test has to exist before it can be asserted on.
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE IF NOT EXISTS keepalive (x)")
        writer.commit()
        sidecars = [path.with_name(path.name + s) for s in ("-wal", "-shm")]
        assert any(s.exists() for s in sidecars), "no sidecar to test against"
        _run(["clear", "--yes"])
        assert not any(s.exists() for s in sidecars)
        writer.close()

    def test_no_vault_is_not_an_error(self) -> None:
        result = _run(["clear", "--yes"])
        assert result.exit_code == 0
        assert "No vault to clear" in result.output


# ---------------------------------------------------------------------------
# sync — the command that makes the feature exist
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("project")
class TestSync:
    def test_group_and_job_blocks_store_distinct_scoped_entries(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        provider = register()[0]
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\ngroup = "report"\nfield = "token"\nsource = "fake-sm://group"\n'
            '[[vault_secret]]\njob = "report"\nfield = "password"\nsource = "fake-sm://job"\n'
        )
        result = _run(["sync", "--json"], app=_app())
        assert result.exit_code == 0, result.output
        assert provider.fetched == ["group", "job"]
        payload = json.loads(result.output)
        assert {(e["scope"], e["target"], e["field"]) for e in payload["synced"]} == {
            ("group", "report", "token"),
            ("job", "report", "password"),
        }
        assert {e.key for e in SecretsVault(vault_location()).list_entries()} == {
            VaultIdentity("group", "report", "token", "dev").encode(),
            VaultIdentity("job", "report", "password", "dev").encode(),
        }

    def test_base_and_overlay_are_distinct_before_any_fetch(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        provider = register()[0]
        block = (
            '[[vault_secret]]\njob = "report"\nfield = "password"\n'
            'source = "fake-sm://a"\n'
        )
        (project / "config.dev.toml").write_text(block)
        (project / "config.base.toml").write_text(block)
        result = _run(["sync"], app=_app())
        assert result.exit_code == ExitCode.OK
        assert provider.fetched == ["a", "a"]

    def test_invalid_target_refuses_before_any_fetch(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        provider = register()[0]
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "unknown"\n'
            'source = "fake-sm://a"\n'
        )
        result = _run(["sync"], app=_app())
        assert result.exit_code == ExitCode.REFUSED
        assert "unknown" in result.output
        assert provider.fetched == []

    def test_inline_secret_below_environment_is_refused_without_fetch(
        self,
        project: Path,
        monkeypatch: pytest.MonkeyPatch,
        register: Callable[..., list[_FakeProvider]],
    ) -> None:
        provider = register()[0]
        monkeypatch.setenv("REPORT_PASSWORD", "environment-credential")
        (project / "config.dev.toml").write_text(
            '[report]\npassword = "fake-sm://old"\n'
            '[[vault_secret]]\njob = "report"\nfield = "key"\n'
            'source = "fake-sm://new"\n'
        )
        result = _run(["sync"], app=_app())
        assert result.exit_code == ExitCode.REFUSED
        assert "[[vault_secret]]" in result.output
        assert provider.fetched == []

    def test_job_run_refuses_inline_secret_below_environment(
        self,
        project: Path,
        monkeypatch: pytest.MonkeyPatch,
        register: Callable[..., list[_FakeProvider]],
    ) -> None:
        register()
        monkeypatch.setenv("REPORT_PASSWORD", "environment-credential")
        (project / "config.dev.toml").write_text(
            '[report]\npassword = "fake-sm://old"\n'
        )
        with pytest.raises(ValueError, match=r"\[\[vault_secret\]\]"):
            _app().execute(request_for("report"))

    def test_cli_refuses_inline_secret_below_environment_without_fetch(
        self,
        project: Path,
        monkeypatch: pytest.MonkeyPatch,
        register: Callable[..., list[_FakeProvider]],
    ) -> None:
        from functualize.app.adapters import CliAdapter

        provider = register()[0]
        monkeypatch.setenv("REPORT_PASSWORD", "environment-credential")
        (project / "config.dev.toml").write_text(
            '[report]\npassword = "fake-sm://old"\n'
        )
        adapter = CliAdapter()
        adapter(_app())
        result = CliRunner().invoke(adapter.cli_command, ["report"], input="unused\n")

        assert result.exit_code == ExitCode.REFUSED, result.output
        assert "[[vault_secret]]" in result.output
        assert "fake-sm://old" not in result.output
        assert "environment-credential" not in result.output
        assert provider.fetched == []

    def test_it_fetches_a_declared_annotation_and_stores_it(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        providers = register()
        result = _run(["sync"], app=_app())

        assert result.exit_code == 0
        assert providers[0].fetched == ["prod/db-password"]
        assert (
            SecretsVault(vault_location()).get(
                VaultIdentity("job", "report", "password", "dev").encode(),
                encryption_key=_KEY,
            )
            == _CONSPICUOUS
        )

    def test_the_reference_reaches_the_provider_untouched(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """Core must stay opaque to the reference — that opacity is what makes
        the AWS provider's `?profile=` and role ARNs possible."""
        providers = register()
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "key"\nsource = "fake-sm://p/db?role=arn:aws:iam::1:role/D&region=eu-west-1"\n'
        )
        _run(["sync"], app=_app())
        assert providers[0].fetched == [
            "p/db?role=arn:aws:iam::1:role/D&region=eu-west-1"
        ]

    def test_an_ordinary_url_is_not_synced(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """`https://api.example.com` is annotation-*shaped*. Syncing it would
        make every URL in a config file a credential lookup."""
        register()
        _run(["sync"], app=_app())
        stored = {e.key for e in SecretsVault(vault_location()).list_entries()}
        assert stored == {VaultIdentity("job", "report", "password", "dev").encode()}

    def test_a_literal_is_not_synced(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        _run(["sync"], app=_app())
        assert VaultIdentity("job", "report", "username").encode() not in {
            e.key for e in SecretsVault(vault_location()).list_entries()
        }

    def test_an_annotation_in_an_environment_variable_is_not_synced(
        self,
        monkeypatch: pytest.MonkeyPatch,
        register: Callable[..., list[_FakeProvider]],
    ) -> None:
        """Files only, deliberately. The vault sits *above* Env in the chain
        `remote_first()` builds, so syncing an env-declared annotation would
        make the vault answer instead — and re-exporting the variable would
        silently stop changing anything. A file annotation has no such
        surprise: the file is below Env either way."""
        register()
        monkeypatch.setenv("FUNCTUALIZE_REPORT_TOKEN", "fake-sm://prod/token")
        _run(["sync"], app=_app())
        stored = {e.key for e in SecretsVault(vault_location()).list_entries()}
        assert VaultIdentity("job", "report", "token").encode() not in stored

    def test_it_records_the_annotation_and_the_provider_that_answered(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        _run(["sync"], app=_app())
        entry = SecretsVault(vault_location()).list_entries()[0]
        assert entry.annotation == "fake-sm://prod/db-password"
        assert entry.provider == "fake-sm"

    def test_it_reports_what_it_did(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        output = _run(["sync"], app=_app()).output
        assert "--job report --field password (dev)" in output
        assert "1 synced" in output

    def test_no_value_reaches_the_output(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        result = _run(["sync"], app=_app())
        assert _CONSPICUOUS not in result.output

    def test_no_value_reaches_the_json_output(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        result = _run(["sync", "--json"], app=_app())
        assert _CONSPICUOUS not in result.output
        payload = json.loads(result.output)
        assert payload["synced"] == [
            {
                "scope": "job",
                "target": "report",
                "field": "password",
                "environment": "dev",
                "provider": "fake-sm",
            }
        ]
        assert payload["ok"] is True

    def test_re_syncing_refreshes_the_timestamp(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        _run(["sync"], app=_app())
        _backdate(vault_location(), timedelta(days=5))
        _run(["sync"], app=_app())
        age = SecretsVault(vault_location()).age()
        assert age is not None
        assert age < timedelta(minutes=1)


@pytest.mark.usefixtures("project")
class TestWhatSyncLeavesOnDisk:
    """Acceptance A4, end to end: fetch through a provider, then read the bytes.

    `test_vault_store.py` already asserts this for a direct `put`, which proves
    the *store* encrypts. It cannot prove that the command wired to fill the
    store uses it — a `sync` that wrote a plaintext sidecar, or logged the
    value, or left it in the audit table, passes every one of those tests. The
    only assertion that covers the whole path reads what is actually on disk
    after running the command.
    """

    def _files(self) -> list[Path]:
        path = vault_location()
        return [
            p
            for p in path.parent.iterdir()
            if p.is_file() and p.name.startswith(path.name)
        ]

    def test_the_value_is_in_none_of_the_files_sync_writes(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """Every file, not just `vault.db`. In WAL mode a fresh write lands in
        the `-wal` sidecar and the main database can still be empty — the
        mistake 2.1 caught by sabotage, and it would be just as invisible
        here."""
        register()
        _run(["sync"], app=_app())

        files = self._files()
        assert files, "sync wrote nothing to assert against"
        assert any(f.stat().st_size > 0 for f in files), "every file was empty"
        for path in files:
            assert _CONSPICUOUS.encode() not in path.read_bytes(), path.name

    def test_the_annotation_is_on_disk_in_clear_which_is_the_point(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """The control. Without it, a `sync` that stored nothing at all would
        satisfy the assertion above."""
        register()
        _run(["sync"], app=_app())
        blob = b"".join(p.read_bytes() for p in self._files())
        assert b"aws-sm://prod/db-password" not in blob
        assert b"fake-sm://prod/db-password" in blob

    def test_the_audit_table_holds_no_value_either(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """`sync` writes an audit row per stored key. ADR-016 says that table
        never holds a value; this is the first path that actually fills it."""
        register()
        _run(["sync"], app=_app())
        records = list(SecretsVault(vault_location()).audit_records())
        assert records, "sync recorded no audit row"
        assert all(_CONSPICUOUS not in str(row) for row in records)

    def test_it_decrypts_back_to_what_the_provider_returned(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """Encrypted is not enough — it has to be the right value."""
        register()
        _run(["sync"], app=_app())
        assert (
            SecretsVault(vault_location()).get(
                VaultIdentity("job", "report", "password", "dev").encode(),
                encryption_key=_KEY,
            )
            == _CONSPICUOUS
        )


@pytest.mark.usefixtures("project")
class TestSyncFailures:
    def test_direct_entry_conflict_is_reported_without_fetch(
        self, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        provider = register()[0]
        identity = VaultIdentity("job", "report", "password", "dev")
        SecretsVault(vault_location()).put(
            identity.encode(),
            "direct-value",
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
        )
        result = _run(["sync", "--json"], app=_app())
        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.output)["failed"] == [
            {
                "scope": "job",
                "target": "report",
                "field": "password",
                "environment": "dev",
                "reason": "direct entry already exists; remove it before syncing",
            }
        ]
        assert provider.fetched == []
        assert "direct-value" not in result.output

    def test_an_unregistered_provider_is_reported_and_fails_the_command(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "key"\nsource = "nope-sm://somewhere"\n'
        )
        result = _run(["sync"], app=_app())
        assert result.exit_code == ExitCode.REFUSED
        assert "nope-sm" in result.output

    def test_a_provider_error_is_collected_not_raised(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register(_FakeProvider(raises=RuntimeError("access denied")))
        result = _run(["sync"], app=_app())
        assert result.exit_code == ExitCode.REFUSED
        assert "RuntimeError during fetch" in result.output
        assert "access denied" not in result.output

    def test_one_failure_does_not_abandon_the_others(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """The whole reason failures are collected: an unreachable provider
        must not cost the twelve secrets that would have synced fine."""
        register(
            _FakeProvider("good-sm", value="ok"),
            _FakeProvider("bad-sm", raises=RuntimeError("boom")),
        )
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "first"\nsource = "bad-sm://a"\n[[vault_secret]]\njob = "report"\nfield = "second"\nsource = "good-sm://b"\n'
        )
        result = _run(["sync"], app=_app())
        stored = {e.key for e in SecretsVault(vault_location()).list_entries()}
        assert stored == {VaultIdentity("job", "report", "second", "dev").encode()}
        assert result.exit_code == ExitCode.REFUSED

    def test_a_provider_that_is_not_ready_says_why(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register(_FakeProvider(ready=False))
        result = _run(["sync"], app=_app())
        assert "not ready" in result.output
        assert "credentials" in result.output

    def test_a_provider_that_is_not_ready_is_never_fetched_from(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        providers = register(_FakeProvider(ready=False))
        _run(["sync"], app=_app())
        assert providers[0].fetched == []

    def test_a_fallback_chain_moves_on_after_a_failure(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        providers = register(
            _FakeProvider("first-sm", raises=RuntimeError("nope")),
            _FakeProvider("second-sm", value="from-second"),
        )
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "key"\nsource = "first-sm://a | second-sm://b"\n'
        )
        result = _run(["sync"], app=_app())

        assert result.exit_code == 0
        assert providers[1].fetched == ["b"]
        assert (
            SecretsVault(vault_location()).get(
                VaultIdentity("job", "report", "key", "dev").encode(),
                encryption_key=_KEY,
            )
            == "from-second"
        )

    def test_an_exhausted_chain_reports_every_reason(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """'It did not work' with only the last why makes the first provider
        look innocent."""
        register(
            _FakeProvider("first-sm", raises=RuntimeError("first-reason")),
            _FakeProvider("second-sm", raises=RuntimeError("second-reason")),
        )
        (project / "config.dev.toml").write_text(
            '[[vault_secret]]\njob = "report"\nfield = "key"\nsource = "first-sm://a | second-sm://b"\n'
        )
        output = _run(["sync"], app=_app()).output
        assert "first-sm: RuntimeError during fetch" in output
        assert "second-sm: RuntimeError during fetch" in output
        assert "first-reason" not in output
        assert "second-reason" not in output

    def test_no_key_refuses_rather_than_pretending(
        self,
        monkeypatch: pytest.MonkeyPatch,
        register: Callable[..., list[_FakeProvider]],
    ) -> None:
        """With no key there is nothing to write into, and reporting a
        successful sync would leave an operator believing one happened."""
        register()
        app = _app()
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.default_providers", lambda: ()
        )
        result = _run(["sync"], app=app)

        assert result.exit_code == ExitCode.REFUSED
        assert "keygen" in result.output
        assert not vault_location().exists()

    def test_no_app_is_a_usage_error(self) -> None:
        result = _run(["sync"], app=None)
        assert result.exit_code == ExitCode.USAGE
        assert "app context" in result.output

    def test_nothing_declared_is_not_a_failure(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        register()
        (project / "config.dev.toml").write_text('[report]\nusername = "app"\n')
        result = _run(["sync"], app=_app())
        assert result.exit_code == 0
        assert "Nothing to sync" in result.output

    def test_nothing_declared_writes_no_vault(
        self, project: Path, register: Callable[..., list[_FakeProvider]]
    ) -> None:
        """A sync that stored nothing must not leave an empty file behind, or
        `status` reports a vault that exists and holds nothing."""
        register()
        (project / "config.dev.toml").write_text('[report]\nusername = "app"\n')
        _run(["sync"], app=_app())
        assert not vault_location().exists()


_LOCAL_JOB = '''
from pydantic import BaseModel, Field

from functualize.job import GroupOptions, RunContext
from functualize.job.decorators import job
from functualize.types import Secret


class DeployOptions(GroupOptions, group="deploy"):
    api_token: Secret[str] = Field(default="", description="Group credential")
    region: str = Field(default="eu-west-1")


class DeployConfig(BaseModel):
    region: str = Field(default="eu-west-1")
    api_token: Secret[str] = Field(description="Required credential")


@job
def deploy(
    config: DeployConfig, options: DeployOptions, rc: RunContext
) -> str:
    """Deploy something."""
    return "deployed"
'''


@pytest.fixture
def local_app(project: Path) -> FunctualizeApp:
    """An ordinary discovery-mode app — no remote provider anywhere."""
    from functualize.app import JobSources

    jobs = project / "jobs"
    jobs.mkdir(exist_ok=True)
    (jobs / "deploy.py").write_text(_LOCAL_JOB)
    return FunctualizeApp(
        "vaulttest", job_sources=JobSources(directories=[str(jobs)], lazy=False)
    )


class TestInitCommand:
    def test_env_source_reports_that_nothing_was_written(self, project: Path) -> None:
        """A generic "initialized" would read as "a key was created"."""
        result = _run(["init", "--key-source", "env"])

        assert result.exit_code == ExitCode.OK
        assert "Nothing was written" in result.stdout
        assert not vault_location().exists()

    def test_json_carries_the_scope_and_never_a_key(self, project: Path) -> None:
        result = _run(["init", "--key-source", "env", "--json"])
        payload = json.loads(result.stdout)

        assert payload == {
            "ok": True,
            "key_scope": "user",
            "key_provider": "env",
            "created": False,
        }
        assert _KEY_HEX not in result.stdout

    def test_an_unknown_source_is_a_stable_reason(self, project: Path) -> None:
        result = _run(["init", "--key-source", "nope", "--json"])

        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.stdout)["reason"] == "unknown_key_source"


class _NeverUnlocks:
    """A keyring adapter that fails the test the moment anything asks it to unlock."""

    name = "test"

    def __init__(self, *, locked: bool) -> None:
        self.locked = locked
        self.secret: str | None = None
        self.unlock_calls = 0

    def read_silent(self) -> Any:
        from functualize._config.vault_keyring import AdapterOutcome, AdapterRead

        if self.locked:
            return AdapterRead(AdapterOutcome.LOCKED)
        if self.secret is None:
            return AdapterRead(AdapterOutcome.NOT_STORED)
        return AdapterRead(AdapterOutcome.FOUND, secret=self.secret)

    def state(self) -> Any:
        from functualize._types.enums import KeyAvailability

        return KeyAvailability.LOCKED if self.locked else KeyAvailability.UNLOCKED

    def store_silent(self, secret: str) -> Any:
        from functualize._config.vault_keyring import AdapterOutcome

        if self.locked:
            return AdapterOutcome.LOCKED
        self.secret = secret
        return AdapterOutcome.FOUND

    def unlock(self) -> Any:
        self.unlock_calls += 1
        msg = "only `func builtin vault unlock` may ask a keyring to unlock"
        raise AssertionError(msg)


class TestInitNeverPrompts:
    """Spec B4': `vault init` is not `vault unlock`. Through the real CLI, the
    real `vault_init` and the real keychain provider, down to an adapter that
    fails on any `unlock()` call."""

    @pytest.fixture
    def adapter(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> Callable[..., _NeverUnlocks]:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        monkeypatch.setattr(
            "functualize._config.vault_keys.KeychainKeyProvider.is_available",
            lambda self: True,
        )

        def _install(*, locked: bool) -> _NeverUnlocks:
            chosen = _NeverUnlocks(locked=locked)
            monkeypatch.setattr(
                "functualize._config.vault_keyring.select_adapter",
                lambda *args, **kwargs: chosen,
            )
            return chosen

        return _install

    def test_a_locked_keyring_is_refused_and_points_at_vault_unlock(
        self, adapter: Callable[..., _NeverUnlocks]
    ) -> None:
        keyring = adapter(locked=True)

        result = _run(["init", "--key-source", "keychain", "--json"])

        assert keyring.unlock_calls == 0
        assert result.exit_code == ExitCode.REFUSED
        payload = json.loads(result.stdout)
        assert payload["reason"] == "key_locked"
        assert "func builtin vault unlock" in payload["message"]
        assert keyring.secret is None

    def test_an_unlocked_keyring_gets_a_key_without_a_prompt(
        self, adapter: Callable[..., _NeverUnlocks]
    ) -> None:
        keyring = adapter(locked=False)

        result = _run(["init", "--key-source", "keychain", "--json"])

        assert keyring.unlock_calls == 0
        assert result.exit_code == ExitCode.OK
        assert json.loads(result.stdout)["created"] is True
        assert keyring.secret is not None
        assert keyring.secret not in result.stdout


class TestPutCommand:
    def test_it_stores_from_stdin(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.OK
        entry = SecretsVault(vault_location()).list_entries()[0]
        assert entry.key == _ACTIVE_JOB_TOKEN.encode()
        assert _CONSPICUOUS not in result.stdout

    def test_stdin_strips_exactly_one_trailing_newline(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """`echo secret | ...` must not store a trailing newline, and a value
        that genuinely ends in one must not lose two."""
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS + "\n\n",
        )

        stored = SecretsVault(vault_location()).get(
            _ACTIVE_JOB_TOKEN.encode(), encryption_key=_KEY
        )
        assert stored == _CONSPICUOUS + "\n"

    def test_a_non_tty_without_an_input_option_refuses_and_does_not_hang(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """The refusal that matters: reading stdin implicitly would make this
        block forever inside a pipeline nobody is feeding."""
        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--json"], app=local_app
        )

        assert result.exit_code == ExitCode.USAGE
        assert json.loads(result.stdout)["reason"] == "input_source_required"

    def test_an_empty_value_is_refused(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin", "--json"],
            app=local_app,
            stdin="",
        )

        assert json.loads(result.stdout)["reason"] == "empty_value"

    def test_a_plain_field_is_refused_before_input_is_read(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["put", "--job", "deploy", "--field", "region", "--stdin", "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.USAGE
        assert json.loads(result.stdout)["reason"] == "field_not_secret"
        assert not vault_location().exists()

    def test_the_path_is_checked_before_the_input_is_touched(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """Ordering, asserted by which of two failures wins.

        Found by sabotage: the previous test claimed "before input is read" but
        only asserted that no vault file appeared — true whichever order the
        two steps run in, so it passed with the validation moved *after* the
        read. The ordering is the whole point at a TTY, where reading first
        means the user types their secret and only then learns the path was
        wrong.

        Here both steps would fail: the field is not secret, and the file does
        not exist. Whichever error comes back names which step ran first.
        """
        result = _run(
            [
                "put",
                "--job",
                "deploy",
                "--field",
                "region",
                "--file",
                "/nonexistent/secret.txt",
                "--json",
            ],
            app=local_app,
        )

        assert json.loads(result.stdout)["reason"] == "field_not_secret", (
            "the input was read before the path was validated"
        )

    def test_a_second_write_needs_replace(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin="first",
        )
        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin", "--json"],
            app=local_app,
            stdin="second",
        )

        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.stdout)["reason"] == "entry_exists"

    def test_conflicting_input_options_are_refused(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            [
                "put",
                "--job",
                "deploy",
                "--field",
                "api_token",
                "--stdin",
                "--file",
                "x",
                "--json",
            ],
            app=local_app,
            stdin="v",
        )

        assert json.loads(result.stdout)["reason"] == "conflicting_input_sources"


class TestInspectCommand:
    def test_it_reports_metadata_and_no_value(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        result = _run(
            ["inspect", "--job", "deploy", "--field", "api_token", "--json"],
            app=local_app,
        )
        payload = json.loads(result.stdout)

        assert payload["exists"] is True
        assert payload["origin"] == "direct"
        assert payload["readability"] == "readable"
        assert _CONSPICUOUS not in result.stdout

    def test_an_ineligible_path_is_explained(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["inspect", "--job", "deploy", "--field", "region", "--json"], app=local_app
        )

        assert json.loads(result.stdout)["eligible"] is False


class TestRemoveCommand:
    def test_it_removes_and_warns_for_a_direct_entry(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        result = _run(
            ["remove", "--job", "deploy", "--field", "api_token", "--yes", "--json"],
            app=local_app,
        )
        payload = json.loads(result.stdout)

        assert payload["removed"] is True
        assert payload["warning"]
        assert SecretsVault(vault_location()).list_entries() == []

    def test_a_missing_entry_is_success(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["remove", "--job", "deploy", "--field", "api_token", "--yes", "--json"],
            app=local_app,
        )

        assert result.exit_code == ExitCode.OK
        assert json.loads(result.stdout)["removed"] is False

    def test_a_non_tty_requires_yes(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        result = _run(
            ["remove", "--job", "deploy", "--field", "api_token", "--json"],
            app=local_app,
        )

        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.stdout)["reason"] == "confirmation_required"


class TestTheAppContextMessage:
    def test_it_names_the_command_that_needed_an_app(self, project: Path) -> None:
        """It used to say `vault sync` for every command here, so a `put` user
        was told to check something they had not run."""
        result = _run(["put", "--job", "deploy", "--field", "api_token"])

        assert result.exit_code == ExitCode.USAGE
        assert "vault put" in result.output


class TestOriginAwareListing:
    def test_list_renders_a_mixed_store_without_raising(
        self, project: Path, local_app: FunctualizeApp, register: Any
    ) -> None:
        """The renderer used to assume provider and synced_at were present.

        It measured `len(entry.provider)` and called
        `entry.synced_at.isoformat()`, so the first direct entry would have
        raised — a crash in the command you reach for to find out what is in
        your vault.
        """
        from functualize._config.vault import VaultOrigin

        vault = SecretsVault(vault_location())
        vault.put(
            "report.password",
            _CONSPICUOUS,
            encryption_key=_KEY,
            annotation="fake-sm://prod/db",
            provider="fake-sm",
        )
        vault.put(
            _JOB_TOKEN.encode(),
            _CONSPICUOUS,
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
        )

        result = _run(["list"])

        assert result.exit_code == ExitCode.OK
        assert re.search(r"job\s+deploy\s+api_token\s+base\s+direct", result.stdout)
        assert _CONSPICUOUS not in result.stdout

    def test_list_json_nulls_what_a_direct_entry_lacks(self, project: Path) -> None:
        from functualize._config.vault import VaultOrigin

        SecretsVault(vault_location()).put(
            _JOB_TOKEN.encode(),
            _CONSPICUOUS,
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
        )

        entry = json.loads(_run(["list", "--json"]).stdout)["entries"][0]

        assert entry["origin"] == "direct"
        assert entry["provider"] is None
        assert entry["annotation"] is None
        assert entry["synced_at"] is None
        assert entry["created_at"] is not None

    def test_list_json_keeps_every_pre_existing_field(self, project: Path) -> None:
        """Additive for a synced entry: nothing removed, nothing renamed."""
        SecretsVault(vault_location()).put(
            "report.password",
            _CONSPICUOUS,
            encryption_key=_KEY,
            annotation="fake-sm://prod/db",
            provider="fake-sm",
        )

        entry = json.loads(_run(["list", "--json"]).stdout)["entries"][0]

        assert {"key", "annotation", "provider", "synced_at"} <= set(entry)
        assert entry["provider"] == "fake-sm"


class TestStatusCountsAndKeyState:
    def test_it_counts_the_two_kinds_separately(self, project: Path) -> None:
        from functualize._config.vault import VaultOrigin

        vault = SecretsVault(vault_location())
        vault.put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )
        vault.put(
            _JOB_TOKEN.encode(), "v", encryption_key=_KEY, origin=VaultOrigin.DIRECT
        )

        payload = json.loads(_run(["status", "--json"]).stdout)

        assert payload["direct_entries"] == 1
        assert payload["provider_entries"] == 1
        assert payload["key_matches_store"] is True

    def test_it_reports_a_key_that_does_not_open_the_store(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Nothing could say this before the check value existed."""
        SecretsVault(vault_location()).put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", (b"\x99" * KEY_BYTES).hex())

        result = _run(["status"])

        assert "written with a different key" in result.output
        assert (
            json.loads(_run(["status", "--json"]).stdout)["key_matches_store"] is False
        )


class TestClearIsOriginAware:
    def test_the_confirmation_separates_the_two_kinds(self, project: Path) -> None:
        """Counting them together would put a recoverable value and an
        unrecoverable one behind one number."""
        from functualize._config.vault import VaultOrigin

        vault = SecretsVault(vault_location())
        vault.put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )
        vault.put(
            _JOB_TOKEN.encode(), "v", encryption_key=_KEY, origin=VaultOrigin.DIRECT
        )

        result = CliRunner().invoke(
            _cli(), ["builtin", "vault", "clear"], obj={}, input="n\n"
        )

        assert "1 synced" in result.stdout
        assert "1 direct" in result.stdout
        assert "no upstream copy" in result.stdout
        assert "Left alone" in result.stdout

    def test_json_reports_what_was_cleared(self, project: Path) -> None:
        SecretsVault(vault_location()).put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )

        payload = json.loads(_run(["clear", "--yes", "--json"]).stdout)

        assert payload["cleared"] is True
        assert payload["provider_entries"] == 1
        assert not vault_location().exists()

    def test_it_still_needs_no_key(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        SecretsVault(vault_location()).put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")

        assert _run(["clear", "--yes"]).exit_code == ExitCode.OK


class TestSyncRefusesARotatedKey:
    def test_it_refuses_before_writing_and_names_the_orphans(
        self, project: Path, register: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without this, sync would report ok: true while creating rows that
        can never be read again."""
        register()
        SecretsVault(vault_location()).put(
            "report.legacy",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://old",
            provider="fake-sm",
        )
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", (b"\x77" * KEY_BYTES).hex())

        result = _run(["sync", "--json"], app=_app())
        payload = json.loads(result.stdout)

        assert result.exit_code == ExitCode.REFUSED
        assert payload["reason"] == "key_mismatch"
        assert "report.legacy" in payload["would_orphan"]

    def test_the_store_is_untouched_by_the_refusal(
        self, project: Path, register: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        register()
        SecretsVault(vault_location()).put(
            "report.legacy",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://old",
            provider="fake-sm",
        )
        before = {e.key for e in SecretsVault(vault_location()).list_entries()}
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", (b"\x77" * KEY_BYTES).hex())

        _run(["sync", "--json"], app=_app())

        assert {e.key for e in SecretsVault(vault_location()).list_entries()} == before


class TestTheDeclaredReasonCodesAreReachable:
    """Two codes `contracts.md` declares that nothing asserted until now.

    Found by the verify phase's walk of the declared surface rather than by a
    failing test — which is the point of that walk. A reason code is a promise
    to a script author: it is how they classify a failure without parsing
    prose, so one that is never exercised is a promise nobody has checked.
    """

    def test_provider_entry_conflict_reaches_the_json_envelope(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """`put` over a synced entry. The seam test covers the exception; this
        covers the code a caller actually branches on."""
        SecretsVault(vault_location()).put(
            _ACTIVE_JOB_TOKEN.encode(),
            "from-aws",
            encryption_key=_KEY,
            annotation="fake-sm://prod/token",
            provider="fake-sm",
        )

        result = _run(
            [
                "put",
                "--job",
                "deploy",
                "--field",
                "api_token",
                "--stdin",
                "--replace",
                "--json",
            ],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.stdout)["reason"] == "provider_entry_conflict"

    def test_no_keyring_reaches_the_json_envelope(
        self, project: Path, local_app: FunctualizeApp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`put` with no key available at all — once `key_unavailable`, now the
        outcome it actually was."""
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        monkeypatch.setattr(
            "functualize._config.vault_keys.KeychainKeyProvider.is_available",
            lambda self: False,
        )

        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin", "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.REFUSED
        assert json.loads(result.stdout)["reason"] == "no_keyring"

    def test_every_code_the_cli_can_emit_is_declared(self) -> None:
        """The other direction, so the two cannot drift apart.

        A code emitted but never declared is as bad as one declared but never
        emitted: a caller branching on the documented set silently falls into
        its `else`.
        """
        import re
        from pathlib import Path as _Path

        src = _Path(__file__).resolve().parents[2] / "src" / "functualize"
        emitted = set()
        for module in ("_cli/vault_cmd.py", "app/vault.py", "app/vault_handoff.py"):
            text = (src / module).read_text()
            emitted |= set(re.findall(r'_fail\(\s*"([a-z_]+)"', text))
            emitted |= set(re.findall(r'VaultPathError\(\s*"([a-z_]+)"', text))
            emitted |= set(re.findall(r'VaultKeySourceError\(\s*"([a-z_]+)"', text))

        declared = {
            "unknown_key_source",
            "key_source_unavailable",
            "key_source_not_initializable",
            "scope_required",
            "dotted_job",
            "unknown_group",
            "unknown_job",
            "unknown_field",
            "field_not_secret",
            "field_not_config_model",
            "undeclared_job",
            "malformed_group",
            "short_job_name",
            "input_source_required",
            "conflicting_input_sources",
            "invalid_utf8",
            "empty_value",
            "entry_exists",
            "provider_entry_conflict",
            "key_locked",
            "no_keyring",
            "key_not_stored",
            "key_unverified",
            "cancelled",
            "no_prompt",
            "unlock_abandoned",
            "confirmation_required",
            "key_mismatch",
            "vault_format_unsupported",
            # Push-specific usage and planning failures.
            "field_or_all_required",
            "invalid_declaration",
            "vault_error",
            # The remote-sharing verbs (vault-remote-redemption): literal
            # `_fail` codes in `vault_cmd`, selector and plaintext-read codes in
            # `vault_handoff` / `app.vault`. The wire's own codes (`gone`,
            # `not_found`, `open_failed`, …) and the handoff's VaultRedeemError
            # codes arrive through `_remote_fail`'s dynamic reason, not this
            # table.
            "conflicting_options",
            "no_selection",
            "dotenv_unwritable",
            # The `--dotenv` refusal: the value holds `${`, which the reader
            # substitutes, so the entry is left out and the run exits 3.
            "dotenv_interpolated",
            "bad_selector",
            "not_stored",
        }

        assert emitted <= declared, f"emitted but undeclared: {emitted - declared}"

    def test_put_json_success_matches_the_declared_payload(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """contracts.md §2.2's success object, field for field.

        Only `put`'s *failure* envelopes were asserted before the verify phase
        walked the declared surface — the shape a script reads on the happy
        path was documented and unchecked.
        """
        result = _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin", "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )
        payload = json.loads(result.stdout)

        assert result.exit_code == ExitCode.OK
        assert set(payload) == {
            "ok",
            "scope",
            "target",
            "field",
            "environment",
            "active_environment",
            "environment_source",
            "origin",
            "created",
            "replaced",
            "updated_at",
        }
        assert payload["ok"] is True
        assert (payload["scope"], payload["target"], payload["field"]) == (
            "job",
            "deploy",
            "api_token",
        )
        assert payload["origin"] == "direct"
        assert payload["created"] is True
        assert payload["replaced"] is False
        assert payload["updated_at"]
        assert _CONSPICUOUS not in result.stdout

    def test_put_json_reports_a_replacement_as_one(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """`created` and `replaced` are the two halves of the same fact, and a
        caller distinguishing "new secret" from "rotated secret" reads them."""
        _run(
            ["put", "--job", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin="first",
        )

        payload = json.loads(
            _run(
                [
                    "put",
                    "--job",
                    "deploy",
                    "--field",
                    "api_token",
                    "--stdin",
                    "--replace",
                    "--json",
                ],
                app=local_app,
                stdin="second",
            ).stdout
        )

        assert payload["created"] is False
        assert payload["replaced"] is True


def _legacy_store() -> Path:
    """A store stamped with the pre-scope schema version, holding one row."""
    path = vault_location()
    SecretsVault(path).put(
        _JOB_TOKEN.encode(),
        _CONSPICUOUS,
        encryption_key=_KEY,
        origin=VaultOrigin.DIRECT,
    )
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("PRAGMA user_version = 1")
    conn.close()
    return path


class TestScopedFlags:
    """`put`, `inspect` and `remove` take a scope, a target and a field."""

    @pytest.mark.parametrize("command", ["put", "inspect", "remove"])
    def test_the_positional_form_is_gone(
        self, project: Path, local_app: FunctualizeApp, command: str
    ) -> None:
        """Even beside valid flags, the old `<job>.<field>` argument is refused."""
        extra = {"put": ["--stdin"], "inspect": [], "remove": ["--yes"]}[command]
        result = _run(
            [
                command,
                "deploy.api_token",
                "--job",
                "deploy",
                "--field",
                "api_token",
                *extra,
            ],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.USAGE
        assert "unexpected extra argument" in result.output
        assert not vault_location().exists()

    @pytest.mark.parametrize("command", ["put", "inspect", "remove"])
    def test_a_field_is_required(
        self, project: Path, local_app: FunctualizeApp, command: str
    ) -> None:
        extra = ["--yes"] if command == "remove" else []
        result = _run([command, "--job", "deploy", *extra], app=local_app)

        assert result.exit_code == ExitCode.USAGE
        assert "--field" in result.output

    @pytest.mark.parametrize("command", ["put", "inspect", "remove"])
    def test_a_scope_is_required(
        self,
        project: Path,
        local_app: FunctualizeApp,
        command: str,
    ) -> None:
        extra = {"put": ["--stdin"], "inspect": [], "remove": ["--yes"]}[command]
        result = _run(
            [command, "--field", "api_token", *extra, "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.USAGE
        assert json.loads(result.stdout)["reason"] == "scope_required"
        assert not vault_location().exists()

    def test_grouped_job_flags_store_inspect_and_remove_one_active_key(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        local_app.register_dynamic_job(
            "deploy.web", lambda config: None, config_class=_GroupedConfig
        )
        flags = ["--group", "deploy", "--job", "web", "--field", "api_token"]

        put = _run(
            ["put", *flags, "--stdin", "--json"], app=local_app, stdin=_CONSPICUOUS
        )
        inspected = _run(["inspect", *flags, "--json"], app=local_app)
        listed = _run(["list", "--json"])
        removed = _run(["remove", *flags, "--yes", "--json"], app=local_app)

        expected = VaultIdentity("job", "deploy.web", "api_token", "dev")
        assert (
            put.exit_code
            == inspected.exit_code
            == listed.exit_code
            == removed.exit_code
            == 0
        )
        assert json.loads(put.stdout)["environment"] == "dev"
        assert json.loads(put.stdout)["environment_source"] == "default"
        assert json.loads(inspected.stdout)["target"] == "deploy.web"
        assert json.loads(inspected.stdout)["exists"] is True
        assert json.loads(listed.stdout)["entries"][0]["key"] == expected.encode()
        assert json.loads(removed.stdout)["removed"] is True
        assert (
            _CONSPICUOUS
            not in put.output + inspected.output + listed.output + removed.output
        )

    def test_explicit_environment_is_named_in_json_and_storage(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FUNCTUALIZE_ENV", "prod")
        app = FunctualizeApp(
            "vaulttest",
            job_sources=JobSources(directories=[str(project / "jobs")], lazy=False),
        )

        result = _run(
            ["put", "--job", "report", "--field", "password", "--stdin", "--json"],
            app=app,
            stdin=_CONSPICUOUS,
        )

        payload = json.loads(result.stdout)
        assert result.exit_code == ExitCode.OK
        assert payload["environment"] == payload["active_environment"] == "prod"
        assert payload["environment_source"] == "FUNCTUALIZE_ENV"
        assert {e.key for e in SecretsVault(vault_location()).list_entries()} == {
            VaultIdentity("job", "report", "password", "prod").encode()
        }

    @pytest.mark.parametrize("command", ["put", "inspect", "remove"])
    def test_dotted_job_is_refused_with_split_spelling(
        self, project: Path, local_app: FunctualizeApp, command: str
    ) -> None:
        extra = {"put": ["--stdin"], "inspect": [], "remove": ["--yes"]}[command]
        result = _run(
            [command, "--job", "deploy.web", "--field", "api_token", *extra, "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.USAGE
        assert json.loads(result.stdout)["reason"] == "dotted_job"
        assert "--group deploy --job web" in result.stdout

    def test_a_group_secret_is_stored_under_its_own_scope(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["put", "--group", "deploy", "--field", "api-token", "--stdin", "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )
        payload = json.loads(result.stdout)

        assert result.exit_code == ExitCode.OK
        assert (payload["scope"], payload["target"], payload["field"]) == (
            "group",
            "deploy",
            "api_token",
        )
        keys = [e.key for e in SecretsVault(vault_location()).list_entries()]
        assert keys == [_ACTIVE_GROUP_TOKEN.encode()]

    def test_group_validation_precedes_reading_input(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """The non-secret group option fails before the missing file is read."""
        result = _run(
            [
                "put",
                "--group",
                "deploy",
                "--field",
                "region",
                "--file",
                "/nonexistent/secret.txt",
                "--json",
            ],
            app=local_app,
        )

        assert json.loads(result.stdout)["reason"] == "field_not_secret"

    def test_an_unknown_group_is_refused_before_reading_input(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        result = _run(
            ["put", "--group", "nope", "--field", "api_token", "--stdin", "--json"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        assert result.exit_code == ExitCode.USAGE
        assert json.loads(result.stdout)["reason"] == "unknown_group"
        assert not vault_location().exists()

    def test_group_and_job_entries_with_the_same_text_stay_distinct(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        group = ["--group", "deploy", "--field", "api_token"]
        job = ["--job", "deploy", "--field", "api_token"]
        _run(["put", *group, "--stdin"], app=local_app, stdin="group-value")
        _run(["put", *job, "--stdin"], app=local_app, stdin=_CONSPICUOUS)

        listed = json.loads(_run(["list", "--json"]).stdout)["entries"]
        assert {(e["scope"], e["target"], e["field"]) for e in listed} == {
            ("group", "deploy", "api_token"),
            ("job", "deploy", "api_token"),
        }

        removed = _run(["remove", *group, "--yes", "--json"], app=local_app)
        assert json.loads(removed.stdout)["scope"] == "group"

        group_report = json.loads(
            _run(["inspect", *group, "--json"], app=local_app).stdout
        )
        job_report = json.loads(_run(["inspect", *job, "--json"], app=local_app).stdout)
        assert group_report["exists"] is False
        assert job_report["exists"] is True
        assert _CONSPICUOUS not in json.dumps([listed, group_report, job_report])

    def test_list_renders_scope_target_and_field_as_columns(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        _run(
            ["put", "--group", "deploy", "--field", "api_token", "--stdin"],
            app=local_app,
            stdin=_CONSPICUOUS,
        )

        result = _run(["list"])

        assert re.search(r"group\s+deploy\s+api_token\s+dev\s+direct", result.stdout)
        assert _CONSPICUOUS not in result.output

    def test_an_orphan_from_a_deleted_job_can_still_be_removed(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        orphan = VaultIdentity("job", "deleted-job", "token", "dev")
        SecretsVault(vault_location()).put(
            orphan.encode(),
            _CONSPICUOUS,
            encryption_key=_KEY,
            origin=VaultOrigin.DIRECT,
        )

        result = _run(
            ["remove", "--job", "deleted-job", "--field", "token", "--yes", "--json"],
            app=local_app,
        )

        assert json.loads(result.stdout)["removed"] is True

    def test_help_shows_the_scoped_form(self) -> None:
        for command in ("put", "inspect", "remove"):
            text = _run([command, "--help"]).output
            assert "--group" in text
            assert "--job" in text
            assert "--field" in text
            assert "<job>.<field>" not in text
            assert "deploy.api_token" not in text


class TestALegacyStore:
    """An old-format store is refused with the recovery command, never mutated."""

    @pytest.mark.parametrize(
        "args",
        [
            ["put", "--job", "deploy", "--field", "api_token", "--stdin", "--json"],
            ["inspect", "--job", "deploy", "--field", "api_token", "--json"],
            ["remove", "--job", "deploy", "--field", "api_token", "--yes", "--json"],
            ["list", "--json"],
            ["status", "--json"],
        ],
        ids=["put", "inspect", "remove", "list", "status"],
    )
    def test_it_is_refused_with_the_clear_instruction(
        self, project: Path, local_app: FunctualizeApp, args: list[str]
    ) -> None:
        path = _legacy_store()
        before = path.read_bytes()

        result = _run(args, app=local_app, stdin="new-value")
        payload = json.loads(result.stdout)

        assert result.exit_code == ExitCode.REFUSED
        assert payload["reason"] == "vault_format_unsupported"
        assert "func builtin vault clear" in payload["message"]
        assert _CONSPICUOUS not in result.output
        assert path.read_bytes() == before

    def test_put_refuses_before_the_value_is_read(
        self, project: Path, local_app: FunctualizeApp
    ) -> None:
        """Ordering, by which of two failures wins: an operator must not type a
        secret only to learn the store cannot take it."""
        _legacy_store()

        result = _run(
            [
                "put",
                "--job",
                "deploy",
                "--field",
                "api_token",
                "--file",
                "/nonexistent/secret.txt",
                "--json",
            ],
            app=local_app,
        )

        assert json.loads(result.stdout)["reason"] == "vault_format_unsupported"

    def test_the_human_message_names_the_recovery_command(self, project: Path) -> None:
        _legacy_store()

        result = _run(["list"])

        assert result.exit_code == ExitCode.REFUSED
        assert "func builtin vault clear" in result.output

    def test_clear_removes_it_without_a_key(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _legacy_store()
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")

        result = _run(["clear", "--yes", "--json"])

        assert result.exit_code == ExitCode.OK
        assert json.loads(result.stdout)["cleared"] is True
        assert not path.exists()

    def test_clear_still_confirms_first(self, project: Path) -> None:
        path = _legacy_store()

        result = CliRunner().invoke(
            _cli(), ["builtin", "vault", "clear"], obj={}, input="n\n"
        )

        assert "old format" in result.stdout
        assert "Left alone" in result.stdout
        assert path.exists()


# ---------------------------------------------------------------------------
# unlock — the foreground door for a locked keyring (spec B4, A7)
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("project")
class TestUnlock:
    def test_it_names_the_provider_and_exits_zero(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _only_keyring(monkeypatch, _Keyring(key=_KEY))

        result = _run(["unlock"])

        assert result.exit_code == 0, result.output
        assert "already unlocked" in result.stdout

    def test_the_key_never_appears_in_any_rendering(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _only_keyring(monkeypatch, _Keyring(key=_KEY))

        human = _run(["unlock"])
        machine = _run(["unlock", "--json"])

        for text in (human.stdout, human.stderr, machine.stdout, machine.stderr):
            assert _KEY_HEX not in text
            assert _KEY_HEX.upper() not in text
        assert json.loads(machine.stdout) == {
            "ok": True,
            "reason": "already_unlocked",
            "provider": "keychain",
        }

    @pytest.mark.parametrize(
        ("fake", "reason", "says"),
        [
            (_Keyring(locked=True), "key_locked", "keyring is locked"),
            (_Keyring(available=False), "no_keyring", "no OS keyring is reachable"),
            (_Keyring(key=None), "key_not_stored", "no vault key is stored"),
        ],
    )
    def test_a_failure_exits_refused_with_its_reason(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fake: _Keyring,
        reason: str,
        says: str,
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _only_keyring(monkeypatch, fake)

        human = _run(["unlock"])
        machine = _run(["unlock", "--json"])

        assert human.exit_code == ExitCode.REFUSED
        assert says in human.stderr
        assert machine.exit_code == ExitCode.REFUSED
        payload = json.loads(machine.stdout)
        assert payload["ok"] is False
        assert payload["reason"] == reason

    def test_the_locked_refusal_offers_nothing_destructive(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _only_keyring(monkeypatch, _Keyring(locked=True))

        stderr = _run(["unlock"]).stderr

        assert "vault remove" not in stderr
        assert "vault clear" not in stderr
        assert "vault sync" not in stderr

    def test_it_applies_no_deadline(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A person is answering the keyring's dialog; the run-path wait is not
        theirs to race."""
        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEYRING_TIMEOUT", "1s")
        _only_keyring(monkeypatch, _Keyring(key=_KEY, delay=1.5))

        assert _run(["unlock"]).exit_code == 0


@pytest.mark.usefixtures("project")
class TestTheDifferentKeyMessage:
    """B3 for `status`: the fixes that keep the secret first, the ones that
    destroy it last and said to destroy it."""

    def _rotated(self, monkeypatch: pytest.MonkeyPatch) -> str:
        from functualize._config.vault import VaultOrigin

        vault = SecretsVault(vault_location())
        vault.put(
            "report.password",
            "v",
            encryption_key=_KEY,
            annotation="fake-sm://x",
            provider="fake-sm",
        )
        vault.put(
            "deploy.api_token", "v", encryption_key=_KEY, origin=VaultOrigin.DIRECT
        )
        monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", (b"\x99" * KEY_BYTES).hex())
        return _run(["status"]).stderr

    def test_remove_and_clear_come_last(self, monkeypatch: pytest.MonkeyPatch) -> None:
        text = self._rotated(monkeypatch)
        assert text.index("FUNCTUALIZE_VAULT_KEY") < text.index("vault sync")
        assert text.index("vault sync") < text.index("vault remove")

    def test_they_are_said_to_destroy_the_only_copy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        text = self._rotated(monkeypatch)
        assert "destroy" in text
        assert "1 typed in by hand have no other copy" in text


def _scripted_keychain(monkeypatch: pytest.MonkeyPatch, unlocked: Any) -> None:
    """The shipped keychain provider, locked, over an adapter whose unlock answers `unlocked`."""
    from functualize._config.vault_keyring import AdapterOutcome, AdapterRead
    from functualize._config.vault_keys import KeychainKeyProvider
    from functualize._types.enums import KeyAvailability

    class _Adapter:
        name = "linux"

        def read_silent(self) -> AdapterRead:
            return AdapterRead(AdapterOutcome.LOCKED)

        def state(self) -> KeyAvailability:
            return KeyAvailability.LOCKED

        def unlock(self) -> AdapterRead:
            return unlocked

    class _Keychain(KeychainKeyProvider):
        def is_available(self) -> bool:
            return True

    keychain = _Keychain(adapter=_Adapter())  # type: ignore[arg-type]
    monkeypatch.setattr(
        "functualize._config.vault_key_resolver.default_providers", lambda: (keychain,)
    )


@pytest.mark.usefixtures("project")
class TestUnlockSaysHowItEnded:
    """A7' — already unlocked, unlocked now, nothing to unlock, cancelled, no prompt."""

    def test_unlocked_now(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from functualize._config.vault_keyring import (
            AdapterOutcome,
            AdapterRead,
            UnlockHow,
        )

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _scripted_keychain(
            monkeypatch,
            AdapterRead(
                AdapterOutcome.FOUND, secret=_KEY_HEX, how=UnlockHow.UNLOCKED_NOW
            ),
        )
        human = _run(["unlock"])
        machine = _run(["unlock", "--json"])
        assert human.exit_code == 0
        assert "Unlocked." in human.stdout
        assert json.loads(machine.stdout)["reason"] == "unlocked"
        assert _KEY_HEX not in human.stdout + machine.stdout

    def test_nothing_to_unlock(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from functualize._config.vault_keyring import (
            AdapterOutcome,
            AdapterRead,
            UnlockHow,
        )

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _scripted_keychain(
            monkeypatch,
            AdapterRead(
                AdapterOutcome.FOUND, secret=_KEY_HEX, how=UnlockHow.NOTHING_TO_UNLOCK
            ),
        )
        result = _run(["unlock"])
        assert result.exit_code == 0
        assert "Nothing to unlock" in result.stdout

    @pytest.mark.parametrize(
        ("how", "reason", "says"),
        [
            ("cancelled", "cancelled", "cancelled in the keyring's dialog"),
            ("no_prompt", "no_prompt", "no unlock dialog appeared"),
        ],
    )
    def test_a_dialog_that_ended_without_a_key_exits_refused(
        self, monkeypatch: pytest.MonkeyPatch, how: str, reason: str, says: str
    ) -> None:
        from functualize._config.vault_keyring import (
            AdapterOutcome,
            AdapterRead,
            UnlockHow,
        )

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _scripted_keychain(
            monkeypatch, AdapterRead(AdapterOutcome.LOCKED, how=UnlockHow(how))
        )
        human = _run(["unlock"])
        machine = _run(["unlock", "--json"])
        assert human.exit_code == ExitCode.REFUSED
        assert says in human.stderr
        assert json.loads(machine.stdout)["reason"] == reason

    def test_an_env_key_has_nothing_to_unlock(self) -> None:
        result = _run(["unlock"])
        assert result.exit_code == 0
        assert "nothing to unlock" in result.stdout

    @pytest.mark.parametrize("args", [["unlock"], ["status"]], ids=["unlock", "status"])
    def test_no_wording_names_a_keyring_product(
        self, monkeypatch: pytest.MonkeyPatch, args: list[str]
    ) -> None:
        """A18 at the CLI."""
        from functualize._config.vault_keyring import (
            AdapterOutcome,
            AdapterRead,
            UnlockHow,
        )

        monkeypatch.delenv("FUNCTUALIZE_VAULT_KEY")
        _scripted_keychain(
            monkeypatch, AdapterRead(AdapterOutcome.LOCKED, how=UnlockHow.CANCELLED)
        )
        result = _run(args)
        text = (result.stdout + result.stderr).lower()
        for product in ("gnome", "kwallet", "credential manager", "secret service"):
            assert product not in text


class TestBaseIsTheSharedSlot:
    """Vault identity design: the environment name ``base`` addresses shared entries.

    Measured before the fix: ``FUNCTUALIZE_ENV=base … vault put`` stored a
    four-part ``…,"base"]`` key that a ``prod`` run never consulted.
    """

    def _app(self, project: Path) -> FunctualizeApp:
        return FunctualizeApp(
            "vaulttest",
            job_sources=JobSources(directories=[str(project / "jobs")], lazy=False),
        )

    def test_a_put_under_base_stores_and_reports_the_shared_entry(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FUNCTUALIZE_ENV", "base")
        put = _run(
            ["put", "--job", "report", "--field", "password", "--stdin"],
            app=self._app(project),
            stdin=_CONSPICUOUS,
        )

        assert put.exit_code == ExitCode.OK, put.output
        assert "(base, new;" in put.output
        assert {e.key for e in SecretsVault(vault_location()).list_entries()} == {
            VaultIdentity("job", "report", "password").encode()
        }

    def test_a_prod_run_sees_the_entry_written_under_base(
        self, project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FUNCTUALIZE_ENV", "base")
        _run(
            ["put", "--job", "report", "--field", "password", "--stdin"],
            app=self._app(project),
            stdin=_CONSPICUOUS,
        )
        AppState.reset()
        monkeypatch.setenv("FUNCTUALIZE_ENV", "prod")
        seen = _run(
            ["inspect", "--job", "report", "--field", "password", "--json"],
            app=self._app(project),
        )

        assert seen.exit_code == ExitCode.OK, seen.output
        assert json.loads(seen.stdout)["exists"] is True
