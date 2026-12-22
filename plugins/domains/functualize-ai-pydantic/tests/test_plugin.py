"""Unit tests for functualize-ai-pydantic plugin.

Tests Pydantic model integration with the AI capability layer.
"""

from __future__ import annotations


class TestImports:
    """Verify the plugin is importable."""

    def test_import_package(self):
        import functualize_ai_pydantic

        assert dir(functualize_ai_pydantic)


class TestStateNamespace:
    """`_resolve_state_namespace` had no coverage, and needed some.

    It used to import `StateBackend` from the retired `functualize-state`
    domain and reach past the facades into the app's private DI registry,
    behind `except (ImportError, Exception)`. The import always raised, so the
    backend handed on was always `None` — but T2's sabotage showed that
    breaking `resolve_ai_state_backend` outright left every AI test green, so
    nothing here was proven either way.
    """

    def test_resolves_an_ephemeral_backend_without_reading_the_app(self):
        from functualize_ai._state_fallback import EphemeralStateBackend
        from functualize_ai_pydantic._plugin import PydanticAIPlugin

        class HostileApp:
            """Raises on any attribute access — this helper reads none."""

            def __getattr__(self, name):
                raise AssertionError(
                    f"_resolve_state_namespace must not read app.{name}"
                )

        backend = PydanticAIPlugin()._resolve_state_namespace(HostileApp())

        assert isinstance(backend, EphemeralStateBackend)

    def test_the_backend_it_returns_actually_stores(self):
        from functualize_ai_pydantic._plugin import PydanticAIPlugin

        backend = PydanticAIPlugin()._resolve_state_namespace(object())

        backend.set("budget.spent", 3)
        assert backend.get("budget.spent") == 3


class TestTheProviderCostsNothingUntilAJobAsks:
    """Boot activates this plugin in every project that has it installed.

    So importing it, and booting with it, must not pay for AI. Measured before
    the lazy binding: the package import pulled in `logfire` through pydantic's
    plugin loader (~0.5 s, over the loader's 50 ms budget), and every boot
    printed the in-memory-budget advisory on stderr. Both broke CLI tests that
    assert a clean stderr for projects with no AI job.
    """

    def test_importing_the_package_loads_neither_pydantic_ai_nor_logfire(self):
        import subprocess
        import sys

        probe = (
            "import sys, functualize_ai_pydantic\n"
            "heavy = [m for m in ('pydantic_ai', 'logfire') if m in sys.modules]\n"
            "print(heavy)\n"
        )
        out = subprocess.run(
            [sys.executable, "-I", "-c", probe],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert out == "[]", out

    def test_ai_is_bound_at_boot_and_built_on_first_resolution(self):
        from functualize_ai import AI
        from functualize_ai_pydantic import PydanticAIPlugin

        from functualize._primitives.di import DIRegistry

        class _Host:
            def __init__(self) -> None:
                self.di = DIRegistry()
                self.event_bus = None
                self.job_registry = None
                # `discovery_hash_for` reads it; None is "no discovery config".
                self._discovery_config = None

                class _Cfg:
                    def resolve_model(self, section, model):
                        return model()

                self.configuration = _Cfg()

        host = _Host()
        plugin = PydanticAIPlugin()
        plugin._on_app_ready(host)

        assert host.di.has(AI)
        assert plugin.provider is None, "the provider was built at boot"

        first = host.di.resolve(AI)
        assert plugin.provider is not None
        assert first is plugin._pydantic_ai
        assert host.di.resolve(AI) is first, "AI is not a singleton"
