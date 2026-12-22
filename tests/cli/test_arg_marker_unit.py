"""Unit tests for building job commands with Arg markers.

# Feature: cli-unix-compatibility, Task 4.5

Tests that the click-native builder registers Arg()-marked parameters as
positional click Arguments and non-Arg CLI params as named options.

Requirements: 3.1, 3.3, 3.6
"""

from __future__ import annotations

from unittest.mock import MagicMock

from click.testing import CliRunner

from functualize._discovery.providers import extract_signature
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import JobDescriptor
from functualize._types.parameter_contract import Scalar
from functualize.app.adapters.click_params import (
    create_job_click_command,
)
from tests._support.engine_storage import engine_storage
from tests.cli._arg_marker_subjects import (
    mixed_positional_and_options,
    multi_positional,
    positional_with_default,
    required_positional_no_default,
    single_positional,
    variadic_positional,
)

runner = CliRunner()


def _command(name, fn, app=None):
    """Build the click command for a job function under test.

    The job is registered with the app's engine when there is one:
    `engine.run()` resolves by *name* (run-request-entry/T11), so a command
    whose job the registry has never heard of cannot execute. Production
    discovery registers; these unit tests build a command by hand and used to
    get away with it because the command carried the function.
    """
    if app is not None and getattr(app, "_execution_engine", None) is not None:
        from tests._support.engine_run import register

        register(app._execution_engine, name, fn)
    return create_job_click_command(name, fn, app=app, surface="app.cli")


def _params(fn):
    ec = build_effective_contract(
        JobDescriptor(
            name=fn.__name__, group=None, parameters=extract_signature(fn).parameters
        ),
        {},
    )
    return {item.key: item for item in ec.inputs}


def _make_app_mock():
    """Create a minimal FunctualizeApp mock with a real execution engine."""
    from functualize._engine.executor import JobExecutionEngine
    from functualize._engine.middleware import ExecutionMiddlewareChain
    from functualize._events.bus import EventBus
    from functualize._events.hooks import HookRegistry
    from functualize._primitives.di import DIRegistry

    app_mock = MagicMock()
    app_mock._di_registry = DIRegistry()
    app_mock.event_bus = EventBus()
    app_mock.plugin_config_registry = MagicMock()
    app_mock.plugin_config_registry.get_all.return_value = {}

    engine = JobExecutionEngine(
        di_registry=app_mock._di_registry,
        event_bus=app_mock.event_bus,
        hook_registry=HookRegistry(),
        middleware_chain=ExecutionMiddlewareChain(),
        **engine_storage(),
    )
    app_mock._execution_engine = engine
    app_mock.execution_engine = engine
    return app_mock


class TestSinglePositionalArg:
    """Arg()-marked parameter becomes a positional click Argument.

    **Validates: Requirement 3.1**
    """

    def test_param_is_click_argument(self):
        param = _params(single_positional)["target"]
        assert param.positional is True

    def test_param_type_is_base_type(self):
        param = _params(single_positional)["target"]
        assert param.contract is not None and param.contract.shape is not None
        assert param.contract.shape.scalar is Scalar.STR

    def test_cli_invocation_single_positional(self):
        cmd = _command("deploy", single_positional, app=_make_app_mock())
        result = runner.invoke(cmd, ["production"])
        assert result.exit_code == 0, f"CLI failed: {result.output}"


class TestMultiplePositionalArgs:
    """Multiple Arg()-marked params are registered in signature order.

    **Validates: Requirements 3.1, 3.3**
    """

    def test_order_preserved(self):
        names = [
            item.key
            for item in build_effective_contract(
                JobDescriptor(
                    name="multi",
                    group=None,
                    parameters=extract_signature(multi_positional).parameters,
                ),
                {},
            ).inputs
        ]
        assert names == ["env", "region"]

    def test_both_are_arguments(self):
        params = _params(multi_positional)
        for name in ("env", "region"):
            assert params[name].positional is True, (
                f"Parameter '{name}' should be positional"
            )

    def test_cli_invocation_multiple_positional(self):
        cmd = _command("deploy", multi_positional, app=_make_app_mock())
        result = runner.invoke(cmd, ["staging", "us-west-2"])
        assert result.exit_code == 0, f"CLI failed: {result.output}"


class TestVariadicPositionalArg:
    """Annotated[list[str], Arg()] becomes a variadic positional.

    **Validates: Requirement 3.3**
    """

    def test_param_is_argument(self):
        assert _params(variadic_positional)["files"].positional is True

    def test_variadic_nargs(self):
        param = _params(variadic_positional)["files"]
        assert param.contract is not None and param.contract.cli is not None
        assert param.contract.cli.variadic is True

    def test_cli_invocation_variadic(self):
        cmd = _command("process", variadic_positional, app=_make_app_mock())
        result = runner.invoke(cmd, ["file1.txt", "file2.txt", "file3.txt"])
        assert result.exit_code == 0, f"CLI failed: {result.output}"


class TestMixedPositionalAndOptions:
    """Arg()-marked params become positional; others remain named options.

    **Validates: Requirements 3.1, 3.3**
    """

    def test_positional_is_argument_and_others_are_options(self):
        params = _params(mixed_positional_and_options)
        assert params["target"].positional is True
        assert params["replicas"].positional is False
        assert params["verbose"].positional is False

    def test_cli_invocation_mixed(self):
        cmd = _command("deploy", mixed_positional_and_options, app=_make_app_mock())
        result = runner.invoke(cmd, ["prod", "--replicas", "5", "--verbose"])
        assert result.exit_code == 0, f"CLI failed: {result.output}"

    def test_cli_positional_only(self):
        cmd = _command("deploy", mixed_positional_and_options, app=_make_app_mock())
        result = runner.invoke(cmd, ["staging"])
        assert result.exit_code == 0, f"CLI failed: {result.output}"


class TestMissingRequiredPositional:
    """Required positional arg (no default) produces CLI error when omitted.

    **Validates: Requirement 3.6**
    """

    def test_missing_required_positional_exits_with_error(self):
        cmd = _command("greet", required_positional_no_default, app=_make_app_mock())
        result = runner.invoke(cmd, [])
        assert result.exit_code != 0, "Should fail when required positional is missing"

    def test_error_message_mentions_argument(self):
        cmd = _command("greet", required_positional_no_default, app=_make_app_mock())
        result = runner.invoke(cmd, [])
        assert "missing" in result.output.lower() or "required" in result.output.lower()

    def test_positional_with_default_not_required(self):
        cmd = _command("deploy_env", positional_with_default, app=_make_app_mock())
        result = runner.invoke(cmd, [])
        assert result.exit_code == 0, f"CLI failed: {result.output}"
