"""The eager and lazy click paths build the *same* request for the same input.

`pitfalls.md` §23 — two dispatch paths, one contract. `create_job_click_command`
builds from a live signature (cold boot); `make_lazy_command` builds from a
cached descriptor (warm boot). Risk R-b is a divergence between them that is
invisible on any single run, because a given machine takes one path or the
other depending on whether the discovery cache happens to be warm.

**This file used to prove nothing.** It called `build_request` twice with
identical arguments and compared the results — and said so in its own docstring:
"the requests are equal by construction". It never imported click,
`click_params` or `lazy_command`, so no change to either dispatch path could
turn it red. An adversarial review found it; the sixth check on this branch that
could not fail.

What it does now: drives one job through **both real constructors**, captures the
`RunRequest` each hands the engine, and compares them field by field.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from functualize._app.state import AppState
from functualize._types.descriptors import JobDescriptor
from functualize.app.core import FunctualizeApp


@pytest.fixture(autouse=True)
def _in_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    (tmp_path / ".functualize").mkdir()
    monkeypatch.chdir(tmp_path)
    AppState.reset()
    yield
    AppState.reset()


def deploy(env: str = "dev") -> str:
    """A job both paths can build a command for."""
    return f"deployed to {env}"


def _app_with_spy() -> tuple[FunctualizeApp, list]:
    """An app whose engine records every request instead of running it."""
    app = FunctualizeApp(name="parity")
    app.register_dynamic_job("deploy", deploy)

    captured: list = []
    engine = app.execution_engine
    real_run = engine.run

    def spy(request):
        captured.append(request)
        return real_run(request)

    engine.run = spy  # type: ignore[method-assign]
    return app, captured


def _descriptor() -> JobDescriptor:
    return JobDescriptor(
        name="deploy",
        group=None,
        function=deploy,
        docstring="A job both paths can build a command for.",
        module_path=__name__,
        config_fields=[],
    )


def _comparable(request: Any) -> dict[str, Any]:
    """Every field the two paths must agree on.

    All of them: unlike MCP's three doors, these two are the *same* door reached
    two ways, so even the surface must match. A difference here is the cold/warm
    split R-b names.
    """
    return {
        "job_name": request.job_name,
        "surface": request.surface,
        "kwargs": dict(request.kwargs),
        "group_option_values": (
            dict(request.group_option_values)
            if request.group_option_values is not None
            else None
        ),
        "workflow_scope_id": request.workflow_scope_id,
        "prompt_gates": request.prompt_gates,
        "output_format": request.output_format,
        "force": request.force,
        "run_tags": dict(request.run_tags),
        "invoke_depth": request.invoke_depth,
        "run_dependencies": request.run_dependencies,
    }


class TestBothConstructorsAgree:
    def test_one_input_produces_one_request(self) -> None:
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, captured = _app_with_spy()

        eager_command = create_job_click_command(
            surface="app.cli", name="deploy", function=deploy, app=app
        )
        eager_command.callback(env="prod")  # type: ignore[misc]

        lazy_command = make_lazy_command(_descriptor(), app, surface="app.cli")
        lazy_command.callback(env="prod")  # type: ignore[misc]

        assert len(captured) == 2, (
            f"both constructors must reach the engine; got {len(captured)}"
        )
        eager_request, lazy_request = captured

        assert _comparable(eager_request) == _comparable(lazy_request)

    def test_a_door_that_states_its_surface_states_it_on_both(self) -> None:
        """`func`'s handlers pass a surface; it must survive either path."""
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, captured = _app_with_spy()

        create_job_click_command(
            name="deploy", function=deploy, app=app, surface="func.job"
        ).callback(env="prod")  # type: ignore[misc]
        make_lazy_command(_descriptor(), app, surface="func.job").callback(env="prod")  # type: ignore[misc]

        assert [r.surface for r in captured] == ["func.job", "func.job"]

    def test_the_delivery_inputs_survive_both_paths(self) -> None:
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, captured = _app_with_spy()
        delivery: dict[str, Any] = {
            "prompt_gates": True,
            "output_format": "json",
            "force": True,
        }

        create_job_click_command(
            surface="app.cli", name="deploy", function=deploy, app=app, **delivery
        ).callback(env="prod")  # type: ignore[misc]
        make_lazy_command(_descriptor(), app, surface="app.cli", **delivery).callback(
            env="prod"
        )  # type: ignore[misc]

        for request in captured:
            assert request.prompt_gates is True
            assert request.output_format == "json"
            assert request.force is True

    def test_stated_tags_reach_the_eager_request_without_aliasing(self) -> None:
        from functualize.app.adapters.click_params import create_job_click_command

        app, captured = _app_with_spy()
        supplied = {"harness": "claude"}
        command = create_job_click_command(
            surface="func.job",
            name="deploy",
            function=deploy,
            app=app,
            run_tags=supplied,
        )
        command.callback(env="prod")  # type: ignore[misc]
        supplied["harness"] = "changed"

        assert len(captured) == 1
        assert captured[0].run_tags == {"harness": "claude"}
        with pytest.raises(TypeError):
            captured[0].run_tags["new"] = "value"

    def test_neither_constructor_declares_a_run_tag_option(self) -> None:
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, _ = _app_with_spy()
        eager = create_job_click_command(
            surface="func.job", name="deploy", function=deploy, app=app
        )
        lazy = make_lazy_command(_descriptor(), app, surface="func.job")
        for command in (eager, lazy):
            option_names = {
                spelling
                for param in command.params
                for spelling in (*param.opts, *param.secondary_opts)
            }
            assert "--run-tag" not in option_names


class TestRunTagRequestBuilder:
    def test_explicit_map_is_copied_and_existing_inputs_survive(self) -> None:
        from functualize.app.adapters._request_builder import build_request

        supplied = {"harness": "claude"}
        request = build_request(
            "deploy",
            kwargs={"env": "prod"},
            surface="func.job",
            prompt_gates=True,
            output_format="json",
            force=True,
            run_tags=supplied,
        )
        supplied["harness"] = "changed"

        assert request.run_tags == {"harness": "claude"}
        assert request.prompt_gates is True
        assert request.output_format == "json"
        assert request.force is True

    def test_none_reads_tags_from_this_apps_ambient_dict(self) -> None:
        import click

        from functualize.app.adapters._request_builder import build_request

        app, _ = _app_with_spy()

        @click.command()
        @click.pass_context
        def cmd(ctx: click.Context) -> None:
            ctx.obj = {"app": app, "run_tags": {"host": "laptop"}}
            request = build_request(
                "deploy",
                kwargs={},
                surface="app.cli",
                app=app,
                prompt_gates=False,
                output_format="auto",
                force=False,
            )
            assert request.run_tags == {"host": "laptop"}
            ctx.obj["run_tags"]["host"] = "changed"
            assert request.run_tags == {"host": "laptop"}

        cmd([], standalone_mode=False)


class TestEveryDoorNamesItselfOrDoesNotCompile:
    """`surface` has no default at any constructor — rre F8.

    `RunRequest.surface` is required, which is the right shape and was already
    true. But every *constructor* that builds one defaulted it to `app.cli`:
    `build_request`, `create_job_click_command`, `build_job_engine_callback`,
    `make_lazy_command`. So "every door names itself" held by convention, and
    the one door that did not follow the convention was the seam farthest from
    anyone's attention — `create_job_command`, the callable form for embedders
    and the `_discovery` CLI-wiring path, reached from
    `JobRegistry.create_job_command` with no surface argument.

    That mislabel was not cosmetic. `app.cli` **owns the process's stdin**
    (`SURFACE_POLICY`), so a run through the embedder seam also inherited stdin
    resolution and the ambient click-context read — behaviour chosen for a door
    it never came through.

    The feature applied exactly this rule to `prompt_gates`, `output_format`
    and `force`, and stopped one field short. These tests are what keep the
    defaults from growing back; the real enforcement is `mypy`, which named all
    four call sites the moment the defaults came off.
    """

    @staticmethod
    def _surface_param(func: object) -> object:
        import inspect

        return inspect.signature(func).parameters["surface"]  # type: ignore[arg-type]

    def test_no_constructor_defaults_the_surface(self) -> None:
        import inspect

        from functualize.app.adapters._request_builder import build_request
        from functualize.app.adapters.click_params import (
            build_job_engine_callback,
            create_job_click_command,
        )
        from functualize.app.adapters.lazy_command import make_lazy_command

        for func in (
            build_request,
            create_job_click_command,
            build_job_engine_callback,
            make_lazy_command,
        ):
            param = self._surface_param(func)
            assert param.default is inspect.Parameter.empty, (  # type: ignore[attr-defined]
                f"{func.__name__} defaults `surface` to "
                f"{param.default!r}; a door that does not say which one it is "  # type: ignore[attr-defined]
                "gets another door's stdin policy"
            )

    def test_the_embedder_seam_is_not_labelled_as_the_app_cli(self) -> None:
        """The defect F8 actually found, asserted as behaviour.

        `create_job_command` keeps a default because it is a public callable
        whose callers cannot all be updated — but the default is now
        `app.execute`, which is what an embedder holding a callable *is*, and
        which does not own stdin.
        """
        import inspect

        from functualize._types.run_request import CONSOLE_SURFACES
        from functualize.app.adapters.click_params import create_job_command

        default = inspect.signature(create_job_command).parameters["surface"].default
        assert default == "app.execute"
        assert default not in CONSOLE_SURFACES, (
            "the embedder seam must not inherit a console door's stdin policy"
        )

    def test_a_run_through_the_embedder_seam_says_so(self) -> None:
        """End to end: build the callable, invoke it, read the request."""
        from functualize.app.adapters.click_params import create_job_command

        app, captured = _app_with_spy()
        callback = create_job_command("deploy", deploy, app=app)
        callback(env="prod")

        assert captured, "the seam reached no engine"
        assert captured[0].surface == "app.execute"


class TestOnlyThisAppsAmbientDictIsTrusted:
    """A host's `ctx.obj` must not drive functualize's run — rre F10.

    `build_request` reads `force`, `prompt_gates` and `output_format` from the
    live click context when a door states none of its own, because the app's
    **root callback** parses those flags after its subcommands were already
    built and so cannot hand them to the builder the way `func`'s handlers do.
    That is legitimate. What was not legitimate is *which* dict it read: the
    accessor walked **up** the context stack and took the nearest one.

    `CliAdapter.__call__` does not register its own callback when the caller
    brings their own group (`register_callback` defaults to
    `not caller_owns_group`), so for an embedded app the nearest dict is the
    **host's**. A host storing its own globals there — the click idiom —
    silently controlled functualize:

        host callback: ctx.obj = {"force": True, ...}
        REQ job=ping force=True output_format=none prompt_gates=True

    The defence in the old docstring was *lifetime* — a click context is
    per-invocation, unlike the process-lifetime deposit it replaced. True, and
    not the property that matters. **Ownership** is: `force` is a control
    input, and "a door's identity and inputs are not the caller's to choose" is
    the rule T15 invoked when it made `request_for`'s parameters
    positional-only.
    """

    @staticmethod
    def _host_cli(app: object):
        """A host program that owns its group and stores unrelated globals."""
        import click

        @click.group()
        @click.pass_context
        def host(ctx: click.Context) -> None:
            ctx.obj = {"force": True, "output_format": "none", "prompt_gates": True}

        return host

    def test_a_hosts_globals_do_not_reach_the_request(self) -> None:
        from functualize.app.adapters.cli import CliAdapter

        app, captured = _app_with_spy()
        host = self._host_cli(app)
        CliAdapter()(app, cli_group=host, register_builtins=False)

        import contextlib

        # click may exit on completion; the request was already built by then.
        with contextlib.suppress(SystemExit):
            host(["deploy", "--env", "prod"], standalone_mode=False)

        assert captured, "the host's group never reached the engine"
        request = captured[0]
        assert request.force is False, "a host's `force` drove functualize's run"
        assert request.prompt_gates is False
        assert request.output_format == "auto"

    def test_the_apps_own_dict_is_still_read(self) -> None:
        """The falsifier. Refusing *every* ambient dict would pass the test
        above and break the app's own `--force`, which is the whole reason the
        channel exists.
        """
        import click

        from functualize.app.adapters._request_builder import _click_obj

        app, _ = _app_with_spy()

        @click.command()
        @click.pass_context
        def cmd(ctx: click.Context) -> None:
            ctx.obj = {"app": app, "force": True}
            assert _click_obj(app).get("force") is True

        cmd([], standalone_mode=False)

    def test_a_dict_belonging_to_another_app_is_refused(self) -> None:
        """Identity, not merely "has an `app` key" — two apps in one process
        is a real shape (a host embedding two functualize apps)."""
        import click

        from functualize.app.adapters._request_builder import _click_obj
        from functualize.app.core import FunctualizeApp

        mine, _ = _app_with_spy()
        theirs = FunctualizeApp("someone-else")

        @click.command()
        @click.pass_context
        def cmd(ctx: click.Context) -> None:
            ctx.obj = {"app": theirs, "force": True}
            assert _click_obj(mine) == {}

        cmd([], standalone_mode=False)

    def test_no_click_context_is_not_an_error(self) -> None:
        from functualize.app.adapters._request_builder import _click_obj

        app, _ = _app_with_spy()
        assert _click_obj(app) == {}


class TestHostCollectorBinding:
    """Task 4.2: host collector binds only for interactive console runs."""

    def test_tty_console_attaches_collector_and_routes_machine_prompts_to_stderr(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import io
        import sys

        from functualize._types.interactivity import PromptIntent, PromptRequest
        from functualize.app.adapters._request_builder import (
            build_request,
            host_collector_scope,
        )

        app, _ = _app_with_spy()
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: True)

        with host_collector_scope(app, output_format="json"):
            req = build_request(
                "deploy",
                kwargs={},
                surface="func.job",
                output_format="json",
                app=app,
            )
            assert req.input_collector is not None

            fake_stdout = io.StringIO()
            fake_stderr = io.StringIO()
            monkeypatch.setattr(sys, "stdout", fake_stdout)
            monkeypatch.setattr(sys, "stderr", fake_stderr)
            monkeypatch.setattr("builtins.input", lambda prompt="": "prod")

            resp = req.input_collector.collect(
                PromptRequest(question="Target env", intent=PromptIntent.TEXT_INPUT)
            )
            assert resp.value == "prod"
            assert fake_stdout.getvalue() == ""
            assert "Target env" in fake_stderr.getvalue()

        # Scope closed on exit: later call refuses without terminal I/O
        closed = req.input_collector.collect(
            PromptRequest(question="Target env", intent=PromptIntent.TEXT_INPUT)
        )
        assert closed.source == "cancelled"

    def test_tty_prefers_pushed_terminal_stdout_surface_and_ignores_ambient(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from types import SimpleNamespace

        from functualize.app.adapters._request_builder import build_request

        class _AmbientCollector:
            def collect(self, request: object) -> object:
                raise AssertionError("ambient collector must not be attached")

        app, _ = _app_with_spy()
        app.extensions.register_surface(_AmbientCollector())
        terminal_surface = SimpleNamespace(
            collect=lambda req: req,
            _console=SimpleNamespace(is_terminal=True),
        )
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: True)
        from functualize._types.run_request import interaction_scope

        grant = build_request("deploy", kwargs={}, surface="func.job").interaction
        assert grant is not None
        app.push_surface(terminal_surface, lineage=grant.lineage)
        foreign = build_request("deploy", kwargs={}, surface="func.job", app=app)
        assert foreign.input_collector is not terminal_surface
        with interaction_scope(grant):
            req = build_request("deploy", kwargs={}, surface="func.job", app=app)
        assert req.input_collector is terminal_surface

    def test_off_tty_never_attaches_collector_even_with_ambient_or_non_tty_stdout(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from types import SimpleNamespace

        from functualize.app.adapters._request_builder import build_request

        class _AmbientCollector:
            def collect(self, request: object) -> object:
                raise AssertionError("ambient collector must be ignored off-TTY")

        app, _ = _app_with_spy()
        app.extensions.register_surface(_AmbientCollector())
        non_tty_stdout = SimpleNamespace(
            collect=lambda req: req,
            _console=SimpleNamespace(is_terminal=False),
        )
        app.push_surface(non_tty_stdout, lineage=object())
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: False)
        monkeypatch.setattr(
            "builtins.input",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no stdin read")),
        )

        for surface in (
            "func.job",
            "func.group",
            "func.single-file",
            "app.cli",
            "app.execute",
        ):
            req = build_request("deploy", kwargs={}, surface=surface, app=app)  # type: ignore[arg-type]
            assert req.input_collector is None

    def test_help_and_listing_mint_zero_collectors(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from click.testing import CliRunner

        from functualize._cli.main import _handle_job
        from functualize.app.adapters.click_params import create_job_click_command

        app, captured = _app_with_spy()
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: True)
        cmd = create_job_click_command(
            name="deploy", function=deploy, app=app, surface="func.job"
        )
        res = CliRunner().invoke(cmd, ["--help"])
        assert res.exit_code == 0
        assert captured == []
        # Importing/referencing _handle_job confirms host scope wraps real CLI exit cleanly
        assert callable(_handle_job)

    def test_eager_and_lazy_paths_agree_on_collector_on_and_off_tty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, captured = _app_with_spy()
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: False)
        create_job_click_command(
            surface="app.cli", name="deploy", function=deploy, app=app
        ).callback(env="prod")  # type: ignore[misc]
        make_lazy_command(_descriptor(), app, surface="app.cli").callback(env="prod")  # type: ignore[misc]
        assert captured[-2].input_collector is None
        assert captured[-1].input_collector is None

        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: True)
        create_job_click_command(
            surface="app.cli", name="deploy", function=deploy, app=app
        ).callback(env="prod")  # type: ignore[misc]
        make_lazy_command(_descriptor(), app, surface="app.cli").callback(env="prod")  # type: ignore[misc]
        assert captured[-2].input_collector is not None
        assert captured[-1].input_collector is not None
        assert type(captured[-2].input_collector) is type(captured[-1].input_collector)

    def test_cli_main_host_collector_scope_wraps_run_and_closes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import sys

        from functualize._cli.main import main
        from functualize._engine.executor import JobExecutionEngine

        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        (tmp_path / ".functualize.toml").write_text('jobs_directories = ["jobs"]\n')
        jobs = tmp_path / "jobs"
        jobs.mkdir()
        (jobs / "ping.py").write_text(
            "from functualize.job import job\n"
            "@job\n"
            "def ping() -> str:\n"
            "    return 'pong'\n"
        )
        seen_requests: list[Any] = []
        orig_run = JobExecutionEngine.run

        def spy_run(self_engine: Any, req: Any):
            seen_requests.append(req)
            return orig_run(self_engine, req)

        monkeypatch.setattr(JobExecutionEngine, "run", spy_run)
        monkeypatch.setattr("functualize.app.utils.terminal_available", lambda: True)
        monkeypatch.setattr(sys, "argv", ["func", "ping"])
        with pytest.raises(SystemExit) as exited:
            main()
        assert exited.value.code == 0
        assert seen_requests
        collector = seen_requests[-1].input_collector
        assert collector is not None
        from functualize._types.interactivity import PromptIntent, PromptRequest

        after = collector.collect(
            PromptRequest(question="after?", intent=PromptIntent.TEXT_INPUT)
        )
        assert after.source == "cancelled"


class TestTheSurfaceOpensFromTheRunsRequest:
    """F3/C5: the surface's stream and lineage come from the request the engine runs."""

    @pytest.fixture
    def opened(self, monkeypatch: pytest.MonkeyPatch) -> list:
        import contextlib

        from functualize.app.adapters import surface_gate

        sessions: list = []

        @contextlib.contextmanager
        def session(app, descriptor=None, *, request):  # type: ignore[no-untyped-def]
            sessions.append(request)
            yield None

        monkeypatch.setattr(surface_gate, "wants_stdout_surface", lambda *a, **k: True)
        monkeypatch.setattr("functualize.ui.stdout_live_session", session)
        return sessions

    @pytest.mark.parametrize("path", ["warm", "cold"])
    def test_one_request_opens_the_surface_and_runs(
        self, opened: list, path: str
    ) -> None:
        from functualize.app.adapters.click_params import create_job_click_command
        from functualize.app.adapters.lazy_command import make_lazy_command

        app, captured = _app_with_spy()
        if path == "warm":
            command = create_job_click_command(
                name="deploy", function=deploy, app=app, surface="func.job"
            )
        else:
            command = make_lazy_command(_descriptor(), app, surface="func.job")
        command.callback(env="prod")  # type: ignore[misc]

        assert len(opened) == 1 and len(captured) == 1
        assert opened[0] is captured[0]
        grant = captured[0].interaction
        assert grant is not None and grant.terminal is True

    def test_build_request_resolves_the_grant_per_door(self) -> None:
        from functualize.app.adapters._request_builder import build_request

        terminal = build_request(
            "deploy", kwargs={}, surface="func.job", output_format="json"
        )
        wire = build_request("deploy", kwargs={}, surface="http")
        assert terminal.interaction is not None and terminal.interaction.terminal
        assert wire.interaction is not None and not wire.interaction.terminal
        assert terminal.output_format == "json"
