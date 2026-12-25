"""remote_first() resolves remotely, or refuses. It never quietly becomes classic().

The defect this closes: the preset returned `config_resolution_chain=None` and
no boot path built a remote source, so `None` fell through to the classic
chain builder. Someone selecting it for AWS Secrets Manager got local files and
environment variables, silently, for the whole life of the shipped preset.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from functualize._app.boot import build_resolution_chain, build_vault_source
from functualize._config.registry import ProviderRegistry
from functualize._config.vault import KEY_BYTES, SecretsVault
from functualize._config.vault_key_resolver import KeyAccess, VaultKeyResolver
from functualize._config.vault_source import VaultSource
from functualize._primitives.vault_identity import VaultIdentity
from functualize.app.presets import classic, env_only, remote_first, twelve_factor
from functualize.job import GroupOptions, Vault

_KEY = b"\x07" * KEY_BYTES


def _fixed(key: bytes = _KEY) -> VaultKeyResolver:
    return VaultKeyResolver.fixed(key, "test")


class _NothingStored:
    """A live keyring that holds no vault key: lookups end NOT_STORED."""

    def identifier(self) -> str:
        return "keychain"

    def interactive(self) -> bool:
        return False

    def is_available(self) -> bool:
        return True

    def get_key(self, project_id: str) -> bytes | None:
        return None


def _no_key() -> VaultKeyResolver:
    return VaultKeyResolver("proj", providers=[_NothingStored()], timeout=5.0)


class _FakeRemoteProvider:
    def __init__(self, *, failure: Exception | None = None) -> None:
        self.fetched: list[str] = []
        self.failure = failure

    def identifier(self) -> str:
        return "fake-sm"

    def is_ready(self) -> bool:
        return True

    def fetch(self, reference: str) -> str:
        self.fetched.append(reference)
        if self.failure is not None:
            raise self.failure
        return f"fetched:{reference}"


def _scoped_sync_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: _FakeRemoteProvider
) -> Any:
    from functualize.app import FunctualizeApp, JobSources

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FUNCTUALIZE_ENV", "prod")
    monkeypatch.setenv("FUNCTUALIZE_VAULT_KEY", _KEY.hex())
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "web.py").write_text(
        'JOB_GROUP = "deploy"\n'
        "from pydantic import BaseModel\n"
        "from functualize.job.decorators import job\n"
        "from functualize.types import Secret\n"
        "class Config(BaseModel):\n    token: Secret[str]\n"
        "@job\ndef web(config: Config) -> str:\n    return 'ok'\n"
    )
    for slot in ("base", "prod", "staging"):
        (tmp_path / f"config.{slot}.toml").write_text(
            '[[vault_secret]]\ngroup = "deploy"\njob = "web"\n'
            f'field = "token"\nsource = "fake-sm://{slot}"\n'
        )
    monkeypatch.setattr(
        ProviderRegistry,
        "_discover_remote_entry_points",
        lambda self: self.register_remote_provider(provider),
    )
    return FunctualizeApp(
        "vaultlab",
        config_sources=remote_first(),
        job_sources=JobSources(directories=[str(jobs)], lazy=False),
    )


def test_sync_fetches_only_base_and_selected_overlay_with_composed_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize.app.utils import vault_location, vault_sync

    provider = _FakeRemoteProvider()
    app = _scoped_sync_app(tmp_path, monkeypatch, provider)

    report = vault_sync(app, cwd=tmp_path)

    assert report.failed == ()
    assert provider.fetched == ["base", "prod"]
    assert {
        entry.key for entry in SecretsVault(vault_location(tmp_path)).list_entries()
    } == {
        VaultIdentity("job", "deploy.web", "token").encode(),
        VaultIdentity("job", "deploy.web", "token", "prod").encode(),
    }


@pytest.mark.parametrize("opted_in", [True, False])
def test_sync_stores_an_undeclared_address_only_when_the_block_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opted_in: bool
) -> None:
    from functualize._config.vault_declarations import VaultDeclarationError
    from functualize.app.utils import vault_location, vault_sync

    provider = _FakeRemoteProvider()
    app = _scoped_sync_app(tmp_path, monkeypatch, provider)
    (tmp_path / "config.prod.toml").write_text(
        '[[vault_secret]]\ngroup = "cloud_dev.d1.main"\nfield = "api_token"\n'
        'source = "fake-sm://main"\n' + ("undeclared = true\n" if opted_in else "")
    )
    app.refresh()

    if not opted_in:
        with pytest.raises(VaultDeclarationError, match="undeclared = true"):
            vault_sync(app, cwd=tmp_path)
        assert provider.fetched == []
        return

    assert vault_sync(app, cwd=tmp_path).ok
    stored = {e.key for e in SecretsVault(vault_location(tmp_path)).list_entries()}
    wanted = VaultIdentity("group", "cloud-dev.d1.main", "api_token", "prod")
    assert wanted.encode() in stored


class Below(GroupOptions, group="cloud_dev.d1.main"):
    api_token: str = "plain-default"


def test_a_synced_undeclared_value_is_read_masked_and_fills_no_plain_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from functualize.app.core import request_for
    from functualize.app.utils import vault_sync

    app = _scoped_sync_app(tmp_path, monkeypatch, _FakeRemoteProvider())
    (tmp_path / "config.prod.toml").write_text(
        '[[vault_secret]]\ngroup = "cloud_dev.d1"\nfield = "api_token"\n'
        'source = "fake-sm://main"\nundeclared = true\n'
    )
    app.refresh()
    assert vault_sync(app, cwd=tmp_path).ok
    app.refresh()

    seen: list[str] = []

    def use(options: Below, vault: Vault) -> None:
        secret = vault.read("cloud_dev.d1.main", "api_token")
        print(secret, options.api_token)
        seen.extend([secret.get_secret_value(), options.api_token])

    app.register_dynamic_job("use", use)
    app.execute(request_for("use"))

    assert seen == ["fetched:main", "plain-default"]
    assert "fetched:main" not in "".join(capsys.readouterr())


def test_sync_checks_direct_conflict_before_fetching_that_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize._config.vault import VaultOrigin
    from functualize.app.utils import vault_location, vault_sync

    provider = _FakeRemoteProvider()
    app = _scoped_sync_app(tmp_path, monkeypatch, provider)
    active = VaultIdentity("job", "deploy.web", "token", "prod").encode()
    SecretsVault(vault_location(tmp_path)).put(
        active, "typed", encryption_key=_KEY, origin=VaultOrigin.DIRECT
    )

    report = vault_sync(app, cwd=tmp_path)

    assert provider.fetched == ["base"]
    assert report.failed == (
        (active, "direct entry already exists; remove it before syncing"),
    )


def test_sync_failure_does_not_echo_provider_exception_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from functualize.app.utils import vault_sync

    conspicuous = "PRIVATE-PROVIDER-TEXT-6f12a35d"
    provider = _FakeRemoteProvider(failure=RuntimeError(conspicuous))
    app = _scoped_sync_app(tmp_path, monkeypatch, provider)

    report = vault_sync(app, cwd=tmp_path)

    assert provider.fetched == ["base", "prod"]
    assert len(report.failed) == 2
    assert conspicuous not in str(report)


class _FakeApp:
    """The minimum `build_vault_source` reads. Avoids a full boot."""

    def __init__(self, *, remote: bool, providers: bool) -> None:
        self._environment = "DEV"
        self._config_sources = remote_first() if remote else classic()
        self.config_registry = ProviderRegistry()
        if providers:
            self.config_registry.register_remote_provider(_FakeRemoteProvider())


class TestThePresetCarriesItsIntent:
    def test_remote_first_sets_the_marker(self) -> None:
        """A bare None cannot say 'build the remote chain' — hence the flag."""
        assert remote_first().remote is True

    @pytest.mark.parametrize(
        "preset", [classic, twelve_factor, env_only], ids=["classic", "12f", "env"]
    )
    def test_every_other_preset_leaves_it_off(self, preset: Any) -> None:
        assert preset().remote is False

    def test_remote_first_still_leaves_the_chain_for_boot_to_build(self) -> None:
        assert remote_first().config_resolution_chain is None


class TestRefusalWhenNothingCouldResolve:
    def test_it_raises_rather_than_degrading_to_classic(self) -> None:
        """The headline behaviour. Falling back here is the original bug."""
        app = _FakeApp(remote=True, providers=False)
        with pytest.raises(RuntimeError) as exc:
            build_vault_source(app)
        assert "remote_first()" in str(exc.value)

    def test_the_error_names_the_entry_point_group(self) -> None:
        """An operator needs to know what to install, not just that it failed."""
        app = _FakeApp(remote=True, providers=False)
        with pytest.raises(RuntimeError, match="functualize.remote_providers"):
            build_vault_source(app)

    def test_the_error_explains_why_it_refuses(self) -> None:
        app = _FakeApp(remote=True, providers=False)
        with pytest.raises(RuntimeError, match="Refusing"):
            build_vault_source(app)


class TestOtherPresetsAreUntouched:
    def test_a_non_remote_app_builds_no_remote_source(self) -> None:
        assert build_vault_source(_FakeApp(remote=False, providers=False)) is None

    def test_a_non_remote_app_does_not_require_providers(self) -> None:
        """classic() must not start demanding a provider plugin."""
        assert build_vault_source(_FakeApp(remote=False, providers=True)) is None


class TestChainComposition:
    def _chain(self, remote_source: Any, tmp_path: Path) -> list[str]:
        chain = build_resolution_chain(
            str(tmp_path),
            "app",
            ProviderRegistry(),
            remote_source=remote_source,
        )
        return [s.source_type for s in chain.sources]

    def test_classic_composition_is_unchanged(self, tmp_path: Path) -> None:
        """One builder serves both presets; classic() must not have moved."""
        assert self._chain(None, tmp_path) == ["cli", "env", "file", "default"]

    def test_the_vault_slots_between_cli_and_env(self, tmp_path: Path) -> None:
        """A synced secret outranks env and file; an explicit CLI arg wins."""
        source = VaultSource(tmp_path / "v.db", key=_fixed())
        assert self._chain(source, tmp_path) == [
            "cli",
            "remote",
            "env",
            "file",
            "default",
        ]


class TestTheVaultSource:
    def _vault(self, tmp_path: Path) -> Path:
        path = tmp_path / "vault.db"
        vault = SecretsVault(path)
        vault.put(
            VaultIdentity("job", "database", "password").encode(),
            "s3cret",
            annotation="fake-sm://prod/db",
            provider="fake-sm",
            encryption_key=_KEY,
        )
        return path

    def test_a_synced_value_resolves(self, tmp_path: Path) -> None:
        source = VaultSource(self._vault(tmp_path), key=_fixed())
        assert source.get("password", "database") == "s3cret"

    def test_a_miss_returns_none_and_is_recorded(self, tmp_path: Path) -> None:
        """Recorded so task 3.2 can warn; returning None defers to the chain."""
        source = VaultSource(self._vault(tmp_path), key=_fixed())
        assert source.get("absent", "database") is None
        assert "database.absent" in source.misses

    def test_no_key_leaves_the_source_inert_for_everything_but_a_stored_key(
        self, tmp_path: Path
    ) -> None:
        """Still safe from `func --help`; no longer silent about a stored value.

        **Updated for ADR-023 §1.** `get` for a key the store actually holds
        refuses: returning None let the chain hand the job whatever the
        environment happened to carry — a different secret than the one
        provisioned, with the run reporting success.

        **Updated for the lazy key.** `usable`, `has` and `keys` now answer
        from the clear-text metadata whether or not a key is available — which
        entries are stored needs no key — so a section holding a stored entry
        reaches `get` and refuses there instead of silently omitting it.
        """
        from functualize._config.vault import VaultEntryUnreadableError

        source = VaultSource(self._vault(tmp_path), key=_no_key())
        assert source.usable is True
        assert source.has("password", "database") is True
        assert source.keys("database") == {"password"}
        assert source.get("absent", "database") is None

        with pytest.raises(VaultEntryUnreadableError):
            source.get("password", "database")

    def test_a_missing_vault_file_is_inert(self, tmp_path: Path) -> None:
        """Nobody has run `vault sync` yet."""
        source = VaultSource(tmp_path / "never-synced.db", key=_fixed())
        assert source.usable is False
        assert source.get("password", "database") is None

    def test_has_and_get_agree(self, tmp_path: Path) -> None:
        """A source claiming a key it cannot deliver breaks the chain."""
        source = VaultSource(self._vault(tmp_path), key=_fixed())
        for key in ("password", "absent"):
            assert source.has(key, "database") is (
                source.get(key, "database") is not None
            )

    def test_keys_lists_a_section_without_decrypting(self, tmp_path: Path) -> None:
        source = VaultSource(self._vault(tmp_path), key=_fixed())
        assert source.keys("database") == {"password"}
        assert source.keys("other") == set()

    def test_a_wrong_key_propagates_rather_than_becoming_a_miss(
        self, tmp_path: Path
    ) -> None:
        """A vault that cannot be READ differs from one that lacks the key.

        Collapsing them would hide a wrong-key configuration behind a silent
        fall-through — the shape of the defect this feature removes.
        """
        from functualize._config.vault import (
            VaultEntryUnreadableError,
            VaultError,
        )

        source = VaultSource(self._vault(tmp_path), key=_fixed(b"\x09" * KEY_BYTES))
        with pytest.raises(VaultError) as exc:
            source.get("password", "database")

        # **Updated for ADR-023 §2.** This used to be VaultDecryptionError,
        # raised after trying to decrypt the stored value and failing. The key
        # check value now catches it first, so the refusal happens without any
        # secret's ciphertext being touched at all — a stricter guarantee than
        # the one this test was written for, reached by a cheaper route.
        assert isinstance(exc.value, VaultEntryUnreadableError)

    def test_it_satisfies_the_source_protocol(self, tmp_path: Path) -> None:
        from functualize._types.protocols import Source

        assert isinstance(VaultSource(tmp_path / "v.db", key=_fixed()), Source)


class TestOneChainBuilder:
    """Boot and `refresh()` build the chain through one call site.

    Two sites kept equal by a comment drifted twice: `environment` was omitted
    from the rebuild and leaked a prod config file into a dev run, and
    `remote_source` was wired into boot alone so `refresh()` silently dropped
    the vault. The first was fixed with a regression test, which did not
    prevent the second — a test cannot be written for an argument nobody has
    added yet. One call site cannot be forgotten.
    """

    def test_there_is_exactly_one_call_site(self) -> None:
        """Structural, because the defect is structural.

        A behavioural test here would only prove the arguments that exist
        today are passed; what keeps drifting is the *next* one.
        """
        import re
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "src" / "functualize"
        pattern = re.compile(r"(?<![_\w])build_resolution_chain\(")
        sites = [
            f"{path.relative_to(src)}:{n}"
            for path in src.rglob("*.py")
            for n, line in enumerate(path.read_text().splitlines(), 1)
            if pattern.search(line) and not line.lstrip().startswith("def ")
        ]

        assert sites == ["_app/impl.py:1346"] or len(sites) == 1, sites

    def test_the_file_pattern_default_is_compared_in_one_place(self) -> None:
        """The other half of what drifted: both sites computed `custom_regex`,
        by two different mechanisms, for a layer reason that no longer holds."""
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "src" / "functualize"
        hits = [
            f"{path.relative_to(src)}:{n}"
            for path in src.rglob("*.py")
            for n, line in enumerate(path.read_text().splitlines(), 1)
            if "type(app._config_sources).file_pattern" in line
            or "!= ConfigSources.file_pattern" in line
        ]

        assert len(hits) == 1, hits

    def test_refresh_keeps_the_vault_in_the_chain(self, tmp_path: Path) -> None:
        """The bug this collapse removes, asserted behaviourally too.

        `FunctualizeApp.refresh()` is public and is what the TUI and MCP server
        call when a file changes. It used to return a chain with no vault
        source at all.
        """
        from functualize._config.vault_keys import ENV_VAR, generate_key
        from functualize.app import ConfigSources, FunctualizeApp, JobSources

        (tmp_path / ".functualize").mkdir()
        jobs = tmp_path / "jobs"
        jobs.mkdir()

        import os

        os.environ[ENV_VAR] = generate_key()
        try:
            app = FunctualizeApp(
                "refreshlab",
                job_sources=JobSources(directories=[str(jobs)], lazy=False),
                config_sources=ConfigSources(dotenv=False),
            )
            app._config_path = str(tmp_path)

            before = [s.source_id for s in app.resolution_chain().sources]
            app.refresh()
            after = [s.source_id for s in app.resolution_chain().sources]

            assert before == after
        finally:
            os.environ.pop(ENV_VAR, None)


class TestTheDormantSource:
    """An ordinary app reads a vault it has, and pays a `stat` when it hasn't."""

    def _project(self, tmp_path: Path) -> Path:
        (tmp_path / ".functualize").mkdir()
        (tmp_path / "jobs").mkdir()
        return tmp_path

    def test_a_project_with_no_vault_gets_no_source(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`classic()` builds exactly the chain it always did."""
        monkeypatch.chdir(self._project(tmp_path))

        assert build_vault_source(_FakeApp(remote=False, providers=False)) is None

    def test_a_project_with_a_vault_gets_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without this, `vault put` would store a value that every ordinary
        run then ignored."""
        from functualize._config.vault import SecretsVault
        from functualize._config.vault_paths import vault_path_for_project

        project = self._project(tmp_path)
        monkeypatch.chdir(project)
        SecretsVault(vault_path_for_project(project)).put(
            VaultIdentity("job", "deploy", "api_token").encode(),
            "v",
            encryption_key=_KEY,
            provider="p",
            annotation="a",
        )

        source = build_vault_source(_FakeApp(remote=False, providers=False))

        assert source is not None
        assert source.source_id == "vault"

    def test_remote_first_is_unchanged(self, tmp_path: Path) -> None:
        """The existing preset must not have acquired new behaviour."""
        with pytest.raises(RuntimeError, match="no remote configuration"):
            build_vault_source(_FakeApp(remote=True, providers=False))


class TestTheColdBootGate:
    """`cryptography` must not reach a boot that never opens a vault.

    `app/config.py` records that `_config.vault` is deliberately kept off the
    cold boot path. Making the vault source universal would undo that for every
    app in the package unless the existence check comes first — so the check is
    a `stat` through a module that imports only `_primitives`.

    Asserted in a subprocess because it is a statement about `sys.modules`
    after an import, which the test session has already polluted.
    """

    def _probe(self, cwd: Path) -> set[str]:
        import json
        import subprocess
        import sys

        script = (
            "import json, sys\n"
            "from functualize._app.boot import build_vault_source\n"
            "class A:\n"
            "    class _config_sources:\n"
            "        remote = False\n"
            "    _config_sources = _config_sources()\n"
            "assert build_vault_source(A()) is None\n"
            "print(json.dumps([m for m in sys.modules "
            "if m.startswith('cryptography') "
            "or m == 'functualize._config.vault']))\n"
        )
        out = subprocess.run(
            [sys.executable, "-c", script],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
        return set(json.loads(out.stdout))

    def test_no_vault_means_no_cipher_import(self, tmp_path: Path) -> None:
        (tmp_path / ".functualize").mkdir()

        loaded = self._probe(tmp_path)

        assert loaded == set(), (
            f"a project with no vault imported {sorted(loaded)} while deciding "
            f"it had no vault"
        )

    def test_the_existence_check_itself_imports_no_cipher(self) -> None:
        """The gate module is the thing that must stay cheap.

        Scoped to `functualize.*` imports: stdlib is free, and the claim is
        about which *internal* layers this module may reach — `_primitives`
        only, because anything in `_config` risks pulling the cipher back in
        through a sibling.
        """
        import ast

        src = (
            Path(__file__).resolve().parents[2]
            / "src/functualize/_config/vault_paths.py"
        )
        tree = ast.parse(src.read_text())
        imported = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        internal = {m for m in imported if m.startswith("functualize")}

        assert not any(m.startswith("cryptography") for m in imported)
        assert internal, "expected at least one internal import"
        assert all(m.startswith("functualize._primitives") for m in internal), internal


class TestBootResolvesNothing:
    """B1 / A2 — building an app over a project with a vault asks no keyring.

    The field report's run needed no secret and still went to the keyring,
    because boot resolved the key eagerly. Boot now builds a resolver and
    hands it to the source; nothing asks it until a stored entry is opened.
    """

    def test_boot_never_touches_the_keyring(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize._config.vault_paths import vault_path_for_project
        from functualize.app import FunctualizeApp, JobSources
        from functualize.app.core import request_for
        from functualize.job import RunStatus

        (tmp_path / ".functualize").mkdir()
        jobs = tmp_path / "jobs"
        jobs.mkdir()
        (jobs / "hello.py").write_text("def hello() -> str:\n    return 'hi'\n")
        monkeypatch.chdir(tmp_path)
        SecretsVault(vault_path_for_project(tmp_path)).put(
            "deploy.api_token", "v", encryption_key=_KEY, provider="p", annotation="a"
        )

        backend_calls: list[str] = []

        class _Exploding:
            """A keyring that fails the test on any call at all."""

            def _touched(self, name: str) -> None:
                backend_calls.append(name)
                msg = f"the keyring was touched ({name})"
                raise AssertionError(msg)

            def identifier(self) -> str:
                self._touched("identifier")
                return "keychain"

            def interactive(self) -> bool:
                self._touched("interactive")
                return False

            def is_available(self) -> bool:
                self._touched("is_available")
                return True

            def get_key(self, project_id: str) -> bytes | None:
                self._touched("get_key")
                return None

        monkeypatch.setattr(
            "functualize._config.vault_key_resolver.default_providers",
            lambda: (_Exploding(),),
        )
        lookups: list[KeyAccess] = []
        original = VaultKeyResolver.lookup

        def counting(
            self: VaultKeyResolver, access: KeyAccess = KeyAccess.BOUNDED
        ) -> Any:
            lookups.append(access)
            return original(self, access)

        monkeypatch.setattr(VaultKeyResolver, "lookup", counting)

        app = FunctualizeApp(
            "bootlab", job_sources=JobSources(directories=[str(jobs)], lazy=False)
        )
        sources = [s.source_id for s in app.resolution_chain().sources]
        result = app.execute(request_for("hello"))

        assert "vault" in sources
        assert result.status is RunStatus.SUCCESS
        assert lookups == []
        assert backend_calls == []
