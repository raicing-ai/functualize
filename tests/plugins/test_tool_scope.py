"""Unit tests for the ToolScope builder class.

Tests the deny-by-default tool visibility builder for AI calls,
validating filtering, composition, and resolution to ToolDefs.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from functualize_ai import ToolDef, ToolScope

# ===========================================================================
# Test fixtures / helpers
# ===========================================================================


def _make_descriptor(
    name: str,
    group: str | None = None,
    docstring: str = "",
    tags: list[str] | None = None,
    config_fields: list[Any] | None = None,
) -> SimpleNamespace:
    """Create a mock job descriptor for testing."""
    metadata = SimpleNamespace(tags=tags) if tags else SimpleNamespace(tags=[])
    return SimpleNamespace(
        name=name,
        group=group,
        docstring=docstring,
        metadata=metadata,
        config_fields=config_fields or [],
        parameters=[],
    )


class MockRegistry:
    """A mock job registry for testing ToolScope resolution."""

    def __init__(self, descriptors: list[Any]) -> None:
        self._descriptors = descriptors

    def get_descriptors(self) -> list[Any]:
        return self._descriptors


@pytest.fixture
def sample_descriptors() -> list[Any]:
    """Create a sample set of job descriptors."""
    return [
        _make_descriptor(
            "deploy",
            group="ops",
            docstring="Deploy app",
            tags=["production", "deployment"],
        ),
        _make_descriptor(
            "build", group="dev", docstring="Build project", tags=["development"]
        ),
        _make_descriptor(
            "test_suite",
            group="dev",
            docstring="Run tests",
            tags=["testing", "development"],
        ),
        _make_descriptor(
            "monitor",
            group="ops",
            docstring="Monitor services",
            tags=["production", "observability"],
        ),
        _make_descriptor(
            "cleanup", group=None, docstring="Clean up resources", tags=[]
        ),
    ]


@pytest.fixture
def registry(sample_descriptors: list[Any]) -> MockRegistry:
    """Create a mock registry with sample descriptors."""
    return MockRegistry(sample_descriptors)


# ===========================================================================
# Test ToolScope.only()
# ===========================================================================


class TestToolScopeOnly:
    """Tests for ToolScope.only() class method."""

    def test_filters_to_listed_names(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy", "build"])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 2
        assert {d.name for d in defs} == {"deploy", "build"}

    def test_single_name(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "deploy"

    def test_empty_list_returns_no_tools(self, registry: MockRegistry) -> None:
        scope = ToolScope.only([])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 0

    def test_nonexistent_name_ignored(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy", "nonexistent"])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "deploy"

    def test_returns_tool_defs(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"])
        defs = scope.to_tool_defs(registry)
        assert all(isinstance(d, ToolDef) for d in defs)

    def test_tool_def_has_job_name(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"])
        defs = scope.to_tool_defs(registry)
        assert defs[0].job_name == "deploy"

    def test_tool_def_has_description(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"])
        defs = scope.to_tool_defs(registry)
        assert defs[0].description == "Deploy app"


# ===========================================================================
# Test ToolScope.tagged()
# ===========================================================================


class TestToolScopeTagged:
    """Tests for ToolScope.tagged() class method."""

    def test_single_tag(self, registry: MockRegistry) -> None:
        scope = ToolScope.tagged("production")
        defs = scope.to_tool_defs(registry)
        assert {d.name for d in defs} == {"deploy", "monitor"}

    def test_multiple_tags_requires_all(self, registry: MockRegistry) -> None:
        scope = ToolScope.tagged("production", "deployment")
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "deploy"

    def test_no_matching_tags(self, registry: MockRegistry) -> None:
        scope = ToolScope.tagged("nonexistent")
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 0

    def test_empty_tags_matches_all(self, registry: MockRegistry) -> None:
        # No tags required means all pass the filter
        scope = ToolScope.tagged()
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 5


# ===========================================================================
# Test ToolScope.group()
# ===========================================================================


class TestToolScopeGroup:
    """Tests for ToolScope.group() class method."""

    def test_filters_by_group(self, registry: MockRegistry) -> None:
        scope = ToolScope.group("ops")
        defs = scope.to_tool_defs(registry)
        assert {d.name for d in defs} == {"deploy", "monitor"}

    def test_different_group(self, registry: MockRegistry) -> None:
        scope = ToolScope.group("dev")
        defs = scope.to_tool_defs(registry)
        assert {d.name for d in defs} == {"build", "test_suite"}

    def test_nonexistent_group(self, registry: MockRegistry) -> None:
        scope = ToolScope.group("nonexistent")
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 0


# ===========================================================================
# Test ToolScope.functions()
# ===========================================================================


class TestToolScopeFunctions:
    """Tests for ToolScope.functions() class method."""

    def test_includes_callable(self, registry: MockRegistry) -> None:
        def my_tool(x: int, y: str) -> str:
            """Does something."""
            return f"{x}{y}"

        scope = ToolScope.functions([my_tool])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "my_tool"

    def test_uses_docstring_as_description(self, registry: MockRegistry) -> None:
        def my_tool(x: int) -> int:
            """Compute a value."""
            return x * 2

        scope = ToolScope.functions([my_tool])
        defs = scope.to_tool_defs(registry)
        assert defs[0].description == "Compute a value."

    def test_no_docstring(self, registry: MockRegistry) -> None:
        def bare_tool(x: int) -> int:
            return x

        scope = ToolScope.functions([bare_tool])
        defs = scope.to_tool_defs(registry)
        assert defs[0].description == ""

    def test_function_ref_preserved(self, registry: MockRegistry) -> None:
        def my_tool() -> None:
            """A tool."""
            pass

        scope = ToolScope.functions([my_tool])
        defs = scope.to_tool_defs(registry)
        assert defs[0].function is my_tool

    def test_job_name_is_none(self, registry: MockRegistry) -> None:
        def my_tool() -> None:
            """A tool."""
            pass

        scope = ToolScope.functions([my_tool])
        defs = scope.to_tool_defs(registry)
        assert defs[0].job_name is None

    def test_schema_from_signature(self, registry: MockRegistry) -> None:
        def my_tool(name: str, count: int, flag: bool = False) -> None:
            """A tool."""
            pass

        scope = ToolScope.functions([my_tool])
        defs = scope.to_tool_defs(registry)
        schema = defs[0].parameters_schema
        assert schema["type"] == "object"
        assert "name" in schema["properties"]
        assert schema["properties"]["name"]["type"] == "string"
        assert schema["properties"]["count"]["type"] == "integer"
        assert schema["properties"]["flag"]["type"] == "boolean"
        assert "name" in schema["required"]
        assert "count" in schema["required"]
        assert "flag" not in schema["required"]

    def test_multiple_functions(self, registry: MockRegistry) -> None:
        def tool_a() -> None:
            """Tool A."""
            pass

        def tool_b(x: int) -> int:
            """Tool B."""
            return x

        scope = ToolScope.functions([tool_a, tool_b])
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 2
        assert {d.name for d in defs} == {"tool_a", "tool_b"}


# ===========================================================================
# Test + operator (union)
# ===========================================================================


class TestToolScopeUnion:
    """Tests for the + operator combining ToolScopes."""

    def test_union_includes_both(self, registry: MockRegistry) -> None:
        scope1 = ToolScope.only(["deploy"])
        scope2 = ToolScope.only(["build"])
        combined = scope1 + scope2
        defs = combined.to_tool_defs(registry)
        assert {d.name for d in defs} == {"deploy", "build"}

    def test_union_deduplicates(self, registry: MockRegistry) -> None:
        scope1 = ToolScope.only(["deploy"])
        scope2 = ToolScope.only(["deploy", "build"])
        combined = scope1 + scope2
        defs = combined.to_tool_defs(registry)
        assert len(defs) == 2
        names = [d.name for d in defs]
        assert names.count("deploy") == 1

    def test_union_mixed_filter_types(self, registry: MockRegistry) -> None:
        scope1 = ToolScope.only(["deploy"])
        scope2 = ToolScope.group("dev")
        combined = scope1 + scope2
        defs = combined.to_tool_defs(registry)
        assert {d.name for d in defs} == {"deploy", "build", "test_suite"}

    def test_union_with_functions(self, registry: MockRegistry) -> None:
        def helper(x: int) -> int:
            """Help."""
            return x

        scope1 = ToolScope.only(["deploy"])
        scope2 = ToolScope.functions([helper])
        combined = scope1 + scope2
        defs = combined.to_tool_defs(registry)
        assert len(defs) == 2
        assert {d.name for d in defs} == {"deploy", "helper"}

    def test_union_merges_instructions(self) -> None:
        scope1 = ToolScope.only(["a"]).with_instructions("First")
        scope2 = ToolScope.only(["b"]).with_instructions("Second")
        combined = scope1 + scope2
        assert combined.instructions == "First\nSecond"

    def test_union_one_has_instructions(self) -> None:
        scope1 = ToolScope.only(["a"]).with_instructions("Only one")
        scope2 = ToolScope.only(["b"])
        combined = scope1 + scope2
        assert combined.instructions == "Only one"

    def test_union_merges_approval(self) -> None:
        scope1 = ToolScope.only(["a"]).approval_required()
        scope2 = ToolScope.only(["b"])
        combined = scope1 + scope2
        assert combined.requires_approval is True

    def test_union_returns_new_instance(self) -> None:
        scope1 = ToolScope.only(["a"])
        scope2 = ToolScope.only(["b"])
        combined = scope1 + scope2
        assert combined is not scope1
        assert combined is not scope2


# ===========================================================================
# Test with_instructions()
# ===========================================================================


class TestToolScopeWithInstructions:
    """Tests for ToolScope.with_instructions() modifier."""

    def test_attaches_instructions(self) -> None:
        scope = ToolScope.only(["deploy"]).with_instructions("Be careful")
        assert scope.instructions == "Be careful"

    def test_returns_new_instance(self) -> None:
        scope1 = ToolScope.only(["deploy"])
        scope2 = scope1.with_instructions("Be careful")
        assert scope1 is not scope2
        assert scope1.instructions is None
        assert scope2.instructions == "Be careful"

    def test_preserves_filters(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"]).with_instructions("text")
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "deploy"


# ===========================================================================
# Test approval_required()
# ===========================================================================


class TestToolScopeApprovalRequired:
    """Tests for ToolScope.approval_required() modifier."""

    def test_marks_approval_required(self) -> None:
        scope = ToolScope.only(["deploy"]).approval_required()
        assert scope.requires_approval is True

    def test_default_no_approval(self) -> None:
        scope = ToolScope.only(["deploy"])
        assert scope.requires_approval is False

    def test_with_gate_callable(self) -> None:
        def my_gate() -> bool:
            return True

        scope = ToolScope.only(["deploy"]).approval_required(gate=my_gate)
        assert scope.requires_approval is True
        assert scope.approval_gate is my_gate

    def test_returns_new_instance(self) -> None:
        scope1 = ToolScope.only(["deploy"])
        scope2 = scope1.approval_required()
        assert scope1 is not scope2
        assert scope1.requires_approval is False
        assert scope2.requires_approval is True

    def test_preserves_filters(self, registry: MockRegistry) -> None:
        scope = ToolScope.only(["deploy"]).approval_required()
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "deploy"


# ===========================================================================
# Test to_tool_defs() with config fields
# ===========================================================================


class TestToolScopeToToolDefs:
    """Tests for ToolScope.to_tool_defs() resolution."""

    def test_group_context_refuses_silent_winner_on_collision(self) -> None:
        from tests._support.declared_fields import declared

        own = declared("env", default="own", from_config_model=True)
        group_env = declared("env", default="group", group=True)
        group_replicas = declared("replicas", "int", default=1, group=True)
        descriptor = _make_descriptor(
            "deploy.web.run", group="deploy.web", config_fields=[own]
        )
        scope = ToolScope.only([descriptor.name])
        registry = MockRegistry([descriptor])
        context = {
            "deploy": SimpleNamespace(
                class_name="DeployOptions", fields=[group_env, group_replicas]
            )
        }

        without_context = scope.to_tool_defs(registry)[0].parameters_schema
        with_context = scope.to_tool_defs(registry, group_context=context)[
            0
        ].parameters_schema

        assert set(without_context["properties"]) == {"env"}
        assert with_context == {"type": "object", "properties": {}, "required": []}

    def test_group_context_includes_disjoint_ancestor_options(self) -> None:
        from tests._support.declared_fields import declared

        own = declared("image", default="nginx", from_config_model=True)
        group_env = declared("env", default="group", group=True)
        group_replicas = declared("replicas", "int", default=1, group=True)
        descriptor = _make_descriptor(
            "deploy.web.run", group="deploy.web", config_fields=[own]
        )
        scope = ToolScope.only([descriptor.name])
        registry = MockRegistry([descriptor])
        context = {
            "deploy": SimpleNamespace(
                class_name="DeployOptions", fields=[group_env, group_replicas]
            )
        }

        without_context = scope.to_tool_defs(registry)[0].parameters_schema
        with_context = scope.to_tool_defs(registry, group_context=context)[
            0
        ].parameters_schema

        assert set(without_context["properties"]) == {"image"}
        assert set(with_context["properties"]) == {"image", "env", "replicas"}
        assert (
            with_context["properties"]["image"]
            == without_context["properties"]["image"]
        )
        assert "env" not in with_context.get("required", [])
        assert "replicas" not in with_context.get("required", [])

    def test_generates_schema_from_the_jobs_contracts(self) -> None:
        """The tool's parameters are the job's one schema (spec B-21, S-1)."""
        from functualize._discovery import extract_parameters_from_signature

        def deploy(target: str, dry_run: bool = False) -> None: ...

        desc = _make_descriptor(
            "deploy", config_fields=extract_parameters_from_signature(deploy)
        )
        defs = ToolScope.only(["deploy"]).to_tool_defs(MockRegistry([desc]))

        assert defs[0].parameters_schema == {
            "type": "object",
            "properties": {
                "target": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["target"],
        }

    def test_a_job_without_inputs_publishes_an_empty_object(self) -> None:
        """No inputs is the same document ``info schema`` and MCP publish."""
        desc = _make_descriptor("simple")
        registry = MockRegistry([desc])

        scope = ToolScope.only(["simple"])
        defs = scope.to_tool_defs(registry)
        assert defs[0].parameters_schema == {
            "type": "object",
            "properties": {},
            "required": [],
        }

    def test_metadata_with_dict_tags(self) -> None:
        """Test that descriptors with dict-style metadata also work."""
        desc = SimpleNamespace(
            name="my_job",
            group="grp",
            docstring="A job",
            metadata={"tags": ["alpha", "beta"]},
            config_fields=[],
            parameters=[],
        )
        registry = MockRegistry([desc])

        scope = ToolScope.tagged("alpha")
        defs = scope.to_tool_defs(registry)
        assert len(defs) == 1
        assert defs[0].name == "my_job"

    def test_duck_typed_iterable_registry(self) -> None:
        """Test that an iterable can be used as a registry."""
        descriptors = [_make_descriptor("job1"), _make_descriptor("job2")]
        scope = ToolScope.only(["job1"])
        defs = scope.to_tool_defs(descriptors)
        assert len(defs) == 1
        assert defs[0].name == "job1"

    def test_zero_ai_plugin_dependencies(self) -> None:
        """Ensure ToolScope has no imports from AI implementation plugins."""

        import functualize_ai._tool_scope as module

        # Check that no pydantic-ai or litellm modules are loaded by our module
        source = module.__file__
        assert source is not None
        with open(source) as f:
            content = f.read()
        assert "pydantic_ai" not in content
        assert "litellm" not in content
        assert "openai" not in content
        assert "anthropic" not in content


# ===========================================================================
# Tool-call approval: types, decision helper, per-filter stamping, folding
# ===========================================================================


def _allow_all(tool_name: str, args: dict[str, Any], ctx: Any) -> bool:
    return True


def _deny_all(tool_name: str, args: dict[str, Any], ctx: Any) -> bool:
    return False


class TestToolDefApprovalMembers:
    """Tests for the additive approval members on ToolDef (E10)."""

    def test_positional_construction_stays_valid(self) -> None:
        tool_def = ToolDef("search", "Search things")
        assert tool_def.requires_approval is False
        assert tool_def.approval_gate is None

    def test_keyword_construction_stays_valid(self) -> None:
        tool_def = ToolDef(
            name="search",
            description="Search things",
            parameters_schema={"type": "object"},
            job_name="search",
            function=None,
            config_class=None,
        )
        assert tool_def.requires_approval is False
        assert tool_def.approval_gate is None

    def test_deny_all_encoding(self) -> None:
        tool_def = ToolDef(name="delete", description="d", requires_approval=True)
        assert tool_def.requires_approval is True
        assert tool_def.approval_gate is None

    def test_gated_encoding(self) -> None:
        tool_def = ToolDef(
            name="delete",
            description="d",
            requires_approval=True,
            approval_gate=_allow_all,
        )
        assert tool_def.approval_gate is _allow_all


class TestToolCallContext:
    """Tests for the gate's context type."""

    def test_exported_next_to_tool_def(self) -> None:
        from functualize_ai import ToolCallContext

        assert ToolCallContext is not None

    def test_frozen_with_fields(self) -> None:
        from functualize_ai import ToolCallContext

        ctx = ToolCallContext(job_name="deploy", description="Deploy app")
        assert ctx.job_name == "deploy"
        assert ctx.description == "Deploy app"
        import dataclasses

        with pytest.raises(dataclasses.FrozenInstanceError):
            ctx.job_name = "other"  # type: ignore[misc]

    def test_none_job_name_for_callables(self) -> None:
        from functualize_ai import ToolCallContext

        ctx = ToolCallContext(job_name=None, description="")
        assert ctx.job_name is None


class TestApprovalDecision:
    """Tests for the single approval decision helper."""

    def _gated(self, gate: Any = None) -> ToolDef:
        return ToolDef(
            name="delete",
            description="Delete a row.",
            requires_approval=True,
            approval_gate=gate,
        )

    def test_ungated_runs(self) -> None:
        from functualize_ai._approval import evaluate_tool_approval

        tool_def = ToolDef(name="delete", description="d")
        assert evaluate_tool_approval(tool_def, {"id": 1}) is None

    def test_no_gate_denies_every_call(self) -> None:
        from functualize_ai._approval import evaluate_tool_approval

        refusal = evaluate_tool_approval(self._gated(), {"id": 1})
        assert refusal == "Tool call refused: approval required for 'delete'."

    def test_strict_true_admits(self) -> None:
        from functualize_ai._approval import evaluate_tool_approval

        assert evaluate_tool_approval(self._gated(_allow_all), {"id": 1}) is None

    @pytest.mark.parametrize("bad_return", [False, None, 1, "yes", [True]])
    def test_non_true_denies(self, bad_return: Any) -> None:
        from functualize_ai._approval import evaluate_tool_approval

        def gate(tool_name: str, args: dict[str, Any], ctx: Any) -> Any:
            return bad_return

        refusal = evaluate_tool_approval(self._gated(gate), {"id": 1})
        assert refusal == "Tool call refused: approval required for 'delete'."

    def test_gate_receives_positional_triple(self) -> None:
        from functualize_ai import ToolCallContext
        from functualize_ai._approval import evaluate_tool_approval

        seen: list[tuple[Any, Any, Any]] = []

        def gate(tool_name: str, args: dict[str, Any], ctx: Any) -> bool:
            seen.append((tool_name, args, ctx))
            return True

        evaluate_tool_approval(self._gated(gate), {"id": 7})
        assert seen == [
            (
                "delete",
                {"id": 7},
                ToolCallContext(job_name=None, description="Delete a row."),
            )
        ]

    def test_gate_exception_propagates_marked(self) -> None:
        from functualize_ai._approval import (
            evaluate_tool_approval,
            unwrap_gate_failure,
        )

        def boom(tool_name: str, args: dict[str, Any], ctx: Any) -> bool:
            raise RuntimeError("gate exploded")

        with pytest.raises(RuntimeError, match="gate exploded") as excinfo:
            evaluate_tool_approval(self._gated(boom), {"id": 1})
        assert unwrap_gate_failure(excinfo.value) is excinfo.value

    def test_is_tool_refusal_round_trip(self) -> None:
        from functualize_ai._approval import is_tool_refusal, refusal_message

        assert is_tool_refusal(refusal_message("delete"), "delete") is True
        assert is_tool_refusal(refusal_message("delete"), "other") is False
        assert is_tool_refusal("deleted 1", "delete") is False
        assert is_tool_refusal(None, "delete") is False


class TestPerFilterApproval:
    """Tests for per-filter approval stamping on ToolScope (D5)."""

    def _fn(self, name: str) -> Any:
        def tool(x: int) -> str:
            """Do something."""
            return f"{name}:{x}"

        tool.__name__ = name
        return tool

    def test_stamp_marks_every_filter(self) -> None:
        scope = (
            ToolScope.functions([self._fn("a")]) + ToolScope.functions([self._fn("b")])
        ).approval_required(_deny_all)
        assert scope.requires_approval is True
        assert scope.approval_gate is _deny_all
        defs = {d.name: d for d in scope.to_tool_defs([])}
        assert all(d.requires_approval for d in defs.values())

    def test_union_keeps_approval_per_operand(self) -> None:
        gated = ToolScope.functions([self._fn("a")]).approval_required(_deny_all)
        plain = ToolScope.functions([self._fn("b")])
        combined = gated + plain
        defs = {d.name: d for d in combined.to_tool_defs([])}
        assert defs["a"].requires_approval is True
        assert defs["a"].approval_gate is _deny_all
        assert defs["b"].requires_approval is False
        assert defs["b"].approval_gate is None
        # Property semantics: any tool gated -> True (union test stands).
        assert combined.requires_approval is True

    def test_double_apply_ands_gates(self) -> None:
        scope = ToolScope.functions([self._fn("a")]).approval_required(_allow_all)
        folded = scope.approval_required(_deny_all)
        d = folded.to_tool_defs([])[0]
        assert d.requires_approval is True
        assert d.approval_gate is not _allow_all
        assert d.approval_gate is not _deny_all
        assert d.approval_gate("a", {}, None) is False

    def test_single_gate_identity_preserved(self) -> None:
        scope = ToolScope.functions([self._fn("a")]).approval_required(_allow_all)
        d = scope.to_tool_defs([])[0]
        assert d.approval_gate is _allow_all

    def test_with_instructions_preserves_stamps(self) -> None:
        scope = (
            ToolScope.functions([self._fn("a")])
            .approval_required(_deny_all)
            .with_instructions("be careful")
        )
        assert scope.requires_approval is True
        d = scope.to_tool_defs([])[0]
        assert d.requires_approval is True
        assert d.approval_gate is _deny_all

    def test_approval_gate_first_in_filter_order(self) -> None:
        gated = ToolScope.functions([self._fn("a")]).approval_required(_deny_all)
        other = ToolScope.functions([self._fn("b")])
        assert (gated + other).approval_gate is _deny_all
        assert (other + gated).approval_gate is _deny_all

    def test_default_no_approval(self) -> None:
        scope = ToolScope.functions([self._fn("a")])
        assert scope.requires_approval is False
        assert scope.approval_gate is None


class TestToToolDefsApprovalFolding:
    """Tests for approval folding in to_tool_defs()."""

    def _fn(self, name: str, doc: str = "Doc.") -> Any:
        def tool(x: int) -> str:
            return f"{name}:{x}"

        tool.__name__ = name
        tool.__doc__ = doc
        return tool

    def test_ungated_scope_defs_ungated(self) -> None:
        scope = ToolScope.functions([self._fn("a")])
        d = scope.to_tool_defs([])[0]
        assert d.requires_approval is False
        assert d.approval_gate is None

    def test_no_gate_stamp_denies_all(self) -> None:
        scope = ToolScope.functions([self._fn("a")]).approval_required()
        d = scope.to_tool_defs([])[0]
        assert d.requires_approval is True
        assert d.approval_gate is None

    def test_no_gate_then_gate_remains_deny_all(self) -> None:
        scope = (
            ToolScope.functions([self._fn("a")])
            .approval_required()
            .approval_required(_allow_all)
        )
        d = scope.to_tool_defs([])[0]
        assert d.requires_approval is True
        assert d.approval_gate is None

    def test_gate_then_no_gate_remains_deny_all(self) -> None:
        scope = (
            ToolScope.functions([self._fn("a")])
            .approval_required(_allow_all)
            .approval_required()
        )
        d = scope.to_tool_defs([])[0]
        assert d.requires_approval is True
        assert d.approval_gate is None

    def test_no_gate_dominates_matching_filter_in_both_orders(self) -> None:
        deny_all = ToolScope.functions([self._fn("a")]).approval_required()
        allow = ToolScope.functions([self._fn("a")]).approval_required(_allow_all)
        for combined in (deny_all + allow, allow + deny_all):
            d = combined.to_tool_defs([])[0]
            assert d.requires_approval is True
            assert d.approval_gate is None

    def test_gated_wins_regardless_of_order(self) -> None:
        gated = ToolScope.functions([self._fn("a")]).approval_required(_deny_all)
        plain = ToolScope.functions([self._fn("a"), self._fn("b")])
        for combined in (gated + plain, plain + gated):
            defs = {d.name: d for d in combined.to_tool_defs([])}
            assert defs["a"].requires_approval is True, combined
            assert defs["b"].requires_approval is False

    def test_same_name_keeps_first_seen_def_with_combined_approval(self) -> None:
        first = ToolScope.functions([self._fn("a", "First doc.")])
        second = ToolScope.functions([self._fn("a", "Second doc.")]).approval_required(
            _deny_all
        )
        defs = (first + second).to_tool_defs([])
        assert len(defs) == 1
        assert defs[0].description == "First doc."
        assert defs[0].requires_approval is True

    def test_folded_gate_ands_strict_true(self) -> None:
        seen: list[str] = []

        def allow(name: str, args: dict[str, Any], ctx: Any) -> bool:
            seen.append("allow")
            return True

        def deny(name: str, args: dict[str, Any], ctx: Any) -> bool:
            seen.append("deny")
            return False

        scope = (
            ToolScope.functions([self._fn("a")])
            .approval_required(allow)
            .approval_required(deny)
        )
        d = scope.to_tool_defs([])[0]
        assert d.approval_gate is not None
        assert d.approval_gate("a", {}, None) is False
        assert seen == ["allow", "deny"]  # short-circuit order preserved
