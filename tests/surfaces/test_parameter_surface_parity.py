"""One verdict per parameter, on every surface (spec AC-10).

Every row of ``tests/_support/parameter_matrix.py`` is a job module. The rows
are booted in groups by the real ``func``, in a subprocess, cold and then warm
(``pitfalls.md`` §23), with and without ``from __future__ import annotations``
(B-6). Inside each boot the probe plugin (``_parity_probe``) records what ten
surfaces publish and deliver for each row: ``func <job> --help``, the bash and
zsh completion scripts, the SmartBar, the inline TUI's door, ``info``'s input
schema, the MCP tool's schema and call, the HTTP route and the Lambda handler.
:func:`expectations_for` states what the row's verdict requires of each, and
the test reports every disagreement for a group at once.

A refusal's rendering is asserted where only a real process can show it
(§25): ``func <job>`` for each refusal class exits 2 with one ``Error:`` line
and no traceback, cold and warm.

The second half of this module holds the assertions folded in from the three
cross-builder tests this one replaces (``tests/adapters/test_cold_warm_parity.py``,
``tests/config/test_click_builder_agreement.py``,
``tests/cli/test_schema_surface_parity.py``), each under its original name.
"""

from __future__ import annotations

from enum import Enum, StrEnum
from pathlib import Path
from typing import Annotated, Any

import pytest
from pydantic import BaseModel, Field

from functualize._discovery.group_options_extractor import extract_group_options_spec
from functualize._discovery.providers import extract_signature
from functualize._discovery.schema_extractor import extract_field_descriptors
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._primitives.parameter_contract import build_contracts
from functualize._types.descriptors import FieldDescriptor, JobDescriptor
from functualize._types.parameter_contract import ParameterContract, Verdict
from functualize.app.utils import (
    build_group_trie,
    field_property,
    input_schema,
    job_input_schema,
    reduce,
    scan,
)
from functualize.job import GroupOptions, Log, Option
from tests._support.declared_fields import declared
from tests.surfaces._parity_project import (
    GROUPS,
    dump,
    func,
    is_group_row,
    write_project,
)

MODES = pytest.mark.parametrize("future", [False, True], ids=["eager", "pep563"])
_CALLER = {"ACCEPTED_FLAG", "ACCEPTED_POSITIONAL", "CONFIG_FIELD"}
_WIRE_SURFACES = ("mcp", "http", "lambda")
#: The class name a delivered value has, where it is not the annotation's own.
_DELIVERED_AS = {"Path": {"PosixPath", "WindowsPath", "Path"}}


# ─── reading a cell ──────────────────────────────────────────────────────────


def _help_section(text: str, heading: str) -> list[tuple[str, str]]:
    """Read rendered labels and descriptions from one help section."""
    _, _, section = text.partition(f"\n{heading}:\n")
    rows = []
    for line in section.splitlines():
        if line and not line.startswith(" "):
            break
        if line.startswith("  ") and not line.startswith("   "):
            label, _, details = line.strip().partition("  ")
            rows.append((label, details.strip()))
    return rows


def _accepted(cell: Any, surface: str = "") -> bool:
    """The job ran and succeeded; on MCP the tool result says so too."""
    if not isinstance(cell, dict) or "raised" in cell:
        return False
    if surface == "mcp" and cell.get("is_error") is not False:
        return False
    return cell.get("status") == "success" and cell.get("code", 200) == 200


def _refused(cell: Any, surface: str = "", reason: str = "") -> bool:
    """A refusal before the job ran: a usage error, or ``Invalid`` with a 4xx.

    On MCP the client must see the refusal as one: ``isError`` is true
    (contracts.md §6), whatever the envelope's status says. ``reason``, when
    given, must appear in the reason the door reports for an ``Invalid`` run.
    """
    if not isinstance(cell, dict):
        return False
    if surface == "mcp" and cell.get("is_error") is not True:
        return False
    if "raised" in cell:
        return cell["raised"].split(":", 1)[0] in {
            "UsageError",
            "NoSuchOption",
            "MissingParameter",
            "BadParameter",
            "BadOptionUsage",
            "BadArgumentUsage",
        }
    code = cell.get("code", 400)
    if reason and reason not in str(cell.get("reason", "")):
        return False
    return cell.get("status") == "invalid" and 400 <= code < 500


def _implements(implementation: type, declared: type) -> bool:
    """``implementation`` is a ``declared``: a subclass, or a runtime protocol
    whose public members it carries (``issubclass`` refuses protocols with
    non-method members)."""
    try:
        return issubclass(implementation, declared)
    except TypeError:
        members = [name for name in dir(declared) if not name.startswith("_")]
        return all(hasattr(implementation, name) for name in members)


def _wired_capabilities() -> dict[str, set[str]]:
    """Capability name → the class the engine delivers for it.

    A capability is declared by its public type and delivered as its wired
    implementation (``WiredShell`` for ``Shell``). The pair is accepted only
    where the implementation really is the declared capability, checked here
    against the classes themselves, so a different object would not pass.
    """
    from functualize._app.vault_reader import _LocalVaultReader
    from functualize._engine.capabilities.invoke import WiredInvoke
    from functualize._engine.capabilities.perf import WiredPerf
    from functualize._engine.capabilities.shell import WiredShell
    from functualize._engine.capabilities.stdout import WiredStdout
    from functualize.job import Invoke, Perf, Shell, Stdout, Vault

    pairs = {
        "Invoke": (WiredInvoke, Invoke),
        "Perf": (WiredPerf, Perf),
        "Shell": (WiredShell, Shell),
        "Stdout": (WiredStdout, Stdout),
        "Vault": (_LocalVaultReader, Vault),
    }
    wired: dict[str, set[str]] = {}
    for name, (implementation, capability) in pairs.items():
        assert _implements(implementation, capability), (implementation, capability)
        wired[name] = {name, implementation.__name__}
    return wired


_WIRED = _wired_capabilities()

#: Rows whose omitted injected value may resolve to ``None``, with the rule:
#: ``tty: TTY | None`` is a preference, "injected when the job can own the
#: terminal, ``None`` otherwise" (docs/guides/interactivity.md, *Adaptive
#: jobs*; ``_engine/capabilities/tty.py``). The probe owns no terminal.
_MAY_RESOLVE_TO_NONE = {"E133": "TTY | None without a terminal"}


def _delivered(expected: str | None, cell: dict[str, Any]) -> bool:
    if not expected:
        return True
    base = expected.split("[", 1)[0]
    accepted = _DELIVERED_AS.get(base, set()) | _WIRED.get(base, set()) | {base}
    return cell.get("type") in accepted


# ─── what a verdict requires ─────────────────────────────────────────────────


def check_row(row: dict[str, Any], seen: dict[str, Any]) -> list[str]:
    """Every way ``seen`` disagrees with ``row``'s verdict; empty when none."""
    verdict, required = row["expected_verdict"], row["required"]
    spelling, wire = row["cli_spelling"], row["wire_spelling"]
    probe, group = row["probe"], is_group_row(row)
    problems: list[str] = []

    def bad(surface: str, what: str) -> None:
        problems.append(f"{surface}: {what}")

    # info and MCP publish exactly the wire inputs, with their requiredness.
    for surface in ("info", "mcp_schema"):
        schema = seen.get(surface)
        if not isinstance(schema, dict) or "raised" in schema:
            bad(surface, f"no schema ({schema})")
            continue
        props, needed = schema.get("properties", {}), schema.get("required", [])
        if wire:
            key = wire[0]
            if key not in props:
                bad(surface, f"{key!r} not published")
            elif (key in needed) != (required and not group):
                bad(
                    surface,
                    f"{key!r} required={key in needed}, verdict says {required}",
                )
        elif probe in props:
            bad(surface, f"{probe!r} published for a {verdict} parameter")

    # `func <job> --help` renders exactly the command-line inputs.
    helped = seen.get("help", {})
    if not group:
        if "raised" in helped:
            bad("help", helped["raised"])
        else:
            text = helped["text"]
            name = row["probe"]
            arguments = _help_section(text, "Arguments")
            options = _help_section(text, "Options")
            positional = not spelling or not spelling[0].startswith("-")
            if positional:
                match = next(
                    (
                        details
                        for label, details in arguments
                        if label.split()[0].rstrip(".") == name.upper()
                    ),
                    None,
                )
            else:
                match = next(
                    (
                        details
                        for label, details in options
                        if spelling[0] in label.replace(",", " ").split()
                    ),
                    None,
                )
            if spelling and not row["hidden"] and match is None:
                bad("help", f"{name!r} not rendered")
            if (not spelling or row["hidden"]) and match is not None:
                bad("help", f"{name!r} unexpectedly rendered for {verdict}")
            if not spelling and any(
                f"--{name.replace('_', '-')}" in label.replace(",", " ").split()
                for label, _ in options
            ):
                bad("help", f"{name!r} unexpectedly rendered as an option")
            if (
                match is not None
                and required
                and "Stdin(" not in row["declaration"]
                and "required" not in match
            ):
                bad("help", f"{name!r} is missing the required marker")
            if (
                positional
                and match is not None
                and not required
                and "[default" not in match
            ):
                bad("help", f"{name!r} is missing declared default metadata")

    # Completion and the SmartBar offer exactly the visible flags.
    flag = spelling[0] if spelling and spelling[0].startswith("-") else None
    for surface in ("bash", "zsh", "smartbar"):
        if group:
            break
        words = seen.get(surface)
        if not isinstance(words, list):
            bad(surface, f"no candidates ({words})")
            continue
        if flag and not row["hidden"] and flag not in words:
            bad(surface, f"{flag} not offered (offers {words})")
        if flag and row["hidden"] and flag in words:
            bad(surface, f"hidden {flag} offered")
        if not flag and f"--{probe}" in words:
            bad(surface, f"--{probe} offered for a {verdict} parameter")

    # Calls: what each door does with a supplied value, and with none.
    for surface in ("tui", *_WIRE_SURFACES):
        given, absent = seen.get(f"{surface}_given"), seen.get(f"{surface}_absent")
        on_wire = surface in _WIRE_SURFACES
        if verdict in _CALLER or (verdict == "INVOCATION_ONLY" and on_wire):
            if not _accepted(given, surface):
                bad(surface, f"a supplied value was not accepted: {given}")
            elif not _delivered(row["delivered_type"], given):
                bad(
                    surface,
                    f"delivered {given.get('type')}, declared {row['delivered_type']}",
                )
            if (
                required
                and not group
                and verdict != "CONFIG_FIELD"
                and not _refused(
                    absent, surface, f"Required input {probe!r} is missing"
                )
            ):
                bad(surface, f"a required input absent was not refused: {absent}")
            if not required and not _accepted(absent, surface):
                bad(surface, f"an optional input absent was not accepted: {absent}")
        elif verdict == "INVOCATION_ONLY":  # the TUI has no spelling for it (B-15)
            if not _refused(given, surface):
                bad(surface, f"a command-line spelling was accepted: {given}")
        elif verdict == "INJECTED":
            # A caller may not supply it (B-30) ...
            if not _refused(given, surface, "supplied by the framework"):
                bad(
                    surface,
                    f"a value for an injected parameter was not refused: {given}",
                )
            # ... and without one the engine resolves it: the job runs and
            # receives the declared type (B-29).
            if not _accepted(absent, surface):
                bad(surface, f"an injected parameter was not resolved: {absent}")
            elif row["id"] in _MAY_RESOLVE_TO_NONE and absent.get("type") == "NoneType":
                pass
            elif not _delivered(row["delivered_type"], absent):
                bad(
                    surface,
                    f"injected {absent.get('type')}, declared {row['delivered_type']}",
                )
        else:  # REJECTED_DISCOVERY: listed, and every call refused (DC-1 = B)
            for case, cell in (("given", given), ("absent", absent)):
                if not _refused(cell, surface, "refused at discovery"):
                    bad(
                        surface,
                        f"a call ({case}) to a refused job was not refused: {cell}",
                    )
    return problems


def _report(
    group: tuple[dict[str, Any], ...], seen: dict[str, Any], future: bool
) -> list[str]:
    lines: list[str] = []
    for row in group:
        cell = seen.get(row["id"], {})
        if row["id"] == "E142" and not future:
            # `FromJob[...]` is not a type: the module fails to import without
            # PEP 563, so the job is reported and never registered (B-6).
            if cell.get("registered"):
                lines.append("E142: registered although its module cannot import")
            continue
        if not cell.get("registered"):
            lines.append(f"{row['id']}: not registered")
            continue
        lines += [f"{row['id']} {problem}" for problem in check_row(row, cell)]
    return lines


#: Slow tier: sixteen cold-and-warm boot pairs, about seven minutes serial (418 s
#: measured), so it runs where `--run-slow` runs — `test-full`, on every CI
#: Python version (AC-10) — and in a wave barrier, not on every fast run.
@pytest.mark.slow
@MODES
@pytest.mark.parametrize("index", range(len(GROUPS)), ids=lambda i: f"rows{i}")
def test_every_surface_follows_the_rows_verdict(
    index: int, future: bool, tmp_path: Path
) -> None:
    group = GROUPS[index]
    project = write_project(tmp_path / "project", future=future, rows=group)
    for phase in ("cold", "warm"):
        seen = dump(project, phase)
        problems = _report(group, seen, future)
        assert not problems, f"{phase} boot:\n" + "\n".join(problems)


# ─── a refusal renders as one line, in a real process (§25) ──────────────────

#: One row per refusal class: missing required, non-converting, wire-only on
#: a command line, an injected key's flag, and a job refused at discovery.
_REFUSALS = {
    "A001": [],
    "A005": ["seven"],
    "C082": [],
    "H163": ["--p", "x"],
    "H166": [],
}


@MODES
def test_a_refused_call_is_one_error_line_and_exit_2(
    future: bool, tmp_path: Path
) -> None:
    by_id = {row["id"]: row for group in GROUPS for row in group}
    rows = tuple(by_id[rid] for rid in _REFUSALS)
    project = write_project(tmp_path / "project", future=future, rows=rows)
    for phase in ("cold", "warm"):
        for rid, argv in _REFUSALS.items():
            done = func(project, *by_id[rid]["path"], *argv, timeout=120)
            errors = [
                line for line in done.stderr.splitlines() if line.startswith("Error:")
            ]
            assert done.returncode == 2, (phase, rid, done.stderr[-800:])
            assert len(errors) == 1, (phase, rid, done.stderr[-800:])
            assert "Traceback" not in done.stderr, (phase, rid, done.stderr[-800:])


# ─── an accepted call runs on the command line, in a real process ───────────

#: One row per accepted CLI shape: a required positional, a repeatable flag, a
#: choice converted to its member, and a required config field's option.
_ACCEPTED = ("A001", "B053", "A045", "F144")


@MODES
def test_an_accepted_call_runs_on_the_command_line(
    future: bool, tmp_path: Path
) -> None:
    """`func <job> <tokens>` runs the job and delivers the declared type.

    The matrix half observes the command's parameters and the TUI door, which
    shares its click parse; this is the door itself, cold and warm.
    """
    by_id = {row["id"]: row for group in GROUPS for row in group}
    rows = tuple(by_id[rid] for rid in _ACCEPTED)
    project = write_project(tmp_path / "project", future=future, rows=rows)
    for phase in ("cold", "warm"):
        for row in rows:
            positional = row["expected_verdict"] == "ACCEPTED_POSITIONAL"
            argv = row["pos_argv"] if positional else row["flag_argv"]
            if row["id"] == "F144":
                argv = ("--f", "7")
            done = func(project, *row["path"], *argv, timeout=120)
            base = row["delivered_type"].split("[", 1)[0]
            assert done.returncode == 0, (phase, row["id"], done.stderr[-800:])
            assert f"type={base}" in done.stdout, (phase, row["id"], done.stdout[-400:])


# ─── the oracle has teeth (gate 2 review) ───────────────────────────────────


def _injected_observation() -> tuple[dict[str, Any], dict[str, Any]]:
    """A well-formed observation of E110 (`p: Log`) on every door."""
    by_id = {row["id"]: row for group in GROUPS for row in group}
    refusal = "Argument 'p' is supplied by the framework, not the caller."
    seen: dict[str, Any] = {
        "registered": True,
        "help": {"text": "Usage: func e110 [OPTIONS]", "params": []},
        "bash": [],
        "zsh": [],
        "smartbar": [],
        "info": {"type": "object", "properties": {}},
        "mcp_schema": {"type": "object", "properties": {}},
        "tui_given": {"raised": "NoSuchOption: No such option: --p"},
        "tui_absent": {"status": "success", "reason": "", "type": "Log"},
        "mcp_given": {"status": "invalid", "is_error": True, "reason": refusal},
        "mcp_absent": {"status": "success", "is_error": False, "type": "Log"},
    }
    for door in ("http", "lambda"):
        seen[f"{door}_given"] = {"code": 400, "status": "invalid", "reason": refusal}
        seen[f"{door}_absent"] = {"code": 200, "status": "success", "type": "Log"}
    return by_id["E110"], seen


def test_the_oracle_passes_a_well_formed_observation() -> None:
    row, seen = _injected_observation()
    assert check_row(row, seen) == []


def test_the_oracle_requires_an_omitted_injection_to_resolve() -> None:
    row, seen = _injected_observation()
    for door in ("tui", "mcp", "http", "lambda"):
        seen[f"{door}_absent"] = {"status": "invalid", "is_error": True, "code": 400}
    problems = check_row(row, seen)
    assert len(problems) == 4
    assert all("an injected parameter was not resolved" in p for p in problems)


def test_the_oracle_requires_the_declared_injected_type() -> None:
    row, seen = _injected_observation()
    seen["http_absent"]["type"] = "str"
    assert check_row(row, seen) == ["http: injected str, declared Log"]


def test_the_oracle_requires_mcp_to_flag_a_refusal() -> None:
    row, seen = _injected_observation()
    seen["mcp_given"]["is_error"] = False
    problems = check_row(row, seen)
    assert len(problems) == 1
    assert problems[0].startswith(
        "mcp: a value for an injected parameter was not refused"
    )


def test_the_oracle_requires_the_refusal_reason() -> None:
    row, seen = _injected_observation()
    seen["lambda_given"]["reason"] = "Missing required argument 'p'"
    problems = check_row(row, seen)
    assert len(problems) == 1
    assert problems[0].startswith("lambda: a value for an injected parameter")


# ─── Folded from tests/adapters/test_cold_warm_parity.py — a config field's short flag, cold and warm ───


class ShortFlagConfig(BaseModel):
    """A config model whose field declares a short flag."""

    region: Annotated[str, Option("-s")] = Field(
        default="us-east-1", description="Target region"
    )


def target(log: Log, config: ShortFlagConfig) -> None:
    """A job whose only config field carries a short flag."""


def _by_name(params: object) -> dict[str, object]:
    """Flatten whatever the builder returns into {param name: param}."""
    flat: list = []
    stack = [params]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(item)
        elif hasattr(item, "name"):
            flat.append(item)
    return {p.name: p for p in flat}


def _warm_descriptors() -> list:
    """The cached shape the warm builder consumes, with the marker resolved."""
    import dataclasses

    from functualize._discovery.group_options_extractor import (
        extract_field_descriptors,
    )

    resolved = []
    for descriptor in extract_field_descriptors(ShortFlagConfig):
        info = ShortFlagConfig.model_fields.get(descriptor.name)
        short = descriptor.short_flag
        for meta in getattr(info, "metadata", ()) or ():
            if type(meta).__name__ == "Option" and getattr(meta, "short", None):
                short = meta.short
        resolved.append(
            dataclasses.replace(descriptor, short_flag=short, from_config_model=True)
        )
    return resolved


def _cold_short_ec() -> dict[str, tuple[str, ...]]:
    ec = build_effective_contract(
        JobDescriptor(
            name="target",
            group=None,
            parameters=extract_signature(target).parameters,
            config_fields=extract_field_descriptors(ShortFlagConfig),
        ),
        {},
    )
    return {item.key: item.spellings for item in ec.inputs}


def _warm_short_ec() -> dict[str, tuple[str, ...]]:
    ec = build_effective_contract(
        JobDescriptor(name="target", group=None, parameters=_warm_descriptors()),
        {},
    )
    return {item.key: item.spellings for item in ec.inputs}


def test_both_builders_render_the_same_opts_for_a_short_flagged_config_field() -> None:
    """A1's precondition: one declaration, one spelling, on both boot paths."""
    cold = _cold_short_ec()
    warm = _warm_short_ec()

    assert "region" in cold, f"cold contract produced {sorted(cold)}"
    assert "region" in warm, f"warm contract produced {sorted(warm)}"

    assert cold["region"] == warm["region"], (
        f"cold={cold['region']} warm={warm['region']}"
    )


def test_the_short_flag_is_actually_present() -> None:
    """The control.

    Without it, a fix that dropped `-s` from *both* paths would satisfy the
    agreement test perfectly while removing the capability.
    """
    cold = _cold_short_ec()

    assert "-s" in cold["region"], (
        f"the declared short flag is missing: {cold['region']}"
    )


# ─── Folded from tests/config/test_click_builder_agreement.py — the live and cached contracts agree ───


class Mode(StrEnum):
    FAST = "fast"
    THOROUGH = "thorough"


class WideConfig(BaseModel):
    """One field per shape the two paths inspect."""

    required_str: str
    defaulted_str: str = Field(default="DEFAULT")
    defaulted_int: int = 3
    flag_false: bool = False
    flag_true: bool = True
    optional_none: str | None = None
    factory_list: list[str] = Field(default_factory=list)
    enum_field: Mode = Mode.FAST


def _wide_cold_ec():
    def job() -> None: ...

    return build_effective_contract(
        JobDescriptor(
            name="job",
            group=None,
            parameters=extract_signature(job).parameters,
            config_fields=extract_field_descriptors(WideConfig),
        ),
        {},
    )


def _wide_warm_ec():
    return build_effective_contract(
        JobDescriptor(
            name="job", group=None, parameters=extract_field_descriptors(WideConfig)
        ),
        {},
    )


def _wide_cold() -> dict[str, object]:
    return {item.key: item for item in _wide_cold_ec().inputs}


def _wide_warm() -> dict[str, object]:
    return {item.key: item for item in _wide_warm_ec().inputs}


WIDE_FIELDS = sorted(WideConfig.model_fields)


@pytest.mark.parametrize("field", WIDE_FIELDS)
def test_the_two_builders_agree_on_the_default(field: str) -> None:
    """A default supplied by the CLI layer outranks the config file.

    Both paths omit absent flags when ``include_transitional_defaults=False``,
    so neither smuggles a model default into CLI kwargs.
    """
    cold_ec, warm_ec = _wide_cold_ec(), _wide_warm_ec()
    trie = build_group_trie([("", "job", "job")], builtin=False)
    cold_kwargs = reduce(
        scan(trie, lambda _j: cold_ec, ["job"]),
        cold_ec,
    ).kwargs
    warm_kwargs = reduce(
        scan(trie, lambda _j: warm_ec, ["job"]),
        warm_ec,
    ).kwargs
    assert field not in cold_kwargs and field not in warm_kwargs


@pytest.mark.parametrize("field", WIDE_FIELDS)
def test_the_two_builders_agree_on_the_parameter_shape(field: str) -> None:
    """A field must have identical spellings and requiredness on cold and warm paths."""
    cold, warm = _wide_cold().get(field), _wide_warm().get(field)
    assert cold is not None and warm is not None, f"{field} missing from a path"
    assert warm.spellings == cold.spellings, (
        f"{field}: cold={cold.spellings}, warm={warm.spellings}"
    )
    assert warm.positional == cold.positional
    cold_req = cold.contract.required if cold.contract else None  # type: ignore[attr-defined]
    warm_req = warm.contract.required if warm.contract else None  # type: ignore[attr-defined]
    assert warm_req == cold_req, (
        f"{field}: cold required={cold_req}, warm required={warm_req}"
    )


# ─── Folded from tests/cli/test_schema_surface_parity.py — info and MCP publish one schema ───


def _schema_field(
    name,
    annotation="str",
    default=None,
    description=None,
    required=False,
    choices=None,
):
    """A field whose schema comes from its declaration contract."""
    return declared(
        name,
        annotation or "str",
        default=default,
        description=description or "",
        required=required,
        choices=choices,
    )


class _Descriptor:
    def __init__(self, parameters, config_fields=None):
        self.parameters = parameters
        self.config_fields = config_fields


def test_known_types_map_to_json_schema_types():
    assert field_property(_schema_field("a", "int"))["type"] == "integer"
    assert field_property(_schema_field("a", "float"))["type"] == "number"
    assert field_property(_schema_field("a", "bool"))["type"] == "boolean"
    assert field_property(_schema_field("a", "list[str]")) == {
        "type": "array",
        "items": {"type": "string"},
    }


def test_unknown_type_is_refused_by_the_contract():
    """An unresolved declaration publishes no input schema."""
    assert field_property(_schema_field("a", "SomeCustomClass")) == {}
    assert field_property(_schema_field("a", None))["type"] == "string"


def test_default_is_omitted_on_a_required_field():
    """A default on a required field advertises a value the caller must supply."""
    prop = field_property(_schema_field("a", "int", default=5, required=True))
    assert "default" not in prop
    assert field_property(_schema_field("a", "int", default=5))["default"] == 5


def test_choices_become_an_enum():
    assert field_property(_schema_field("a", "str", choices=["x", "y"]))["enum"] == [
        "x",
        "y",
    ]


def test_required_is_omitted_rather_than_emitted_empty():
    """An empty `required` is noise, and some consumers read its presence."""
    schema = input_schema([_schema_field("a")])
    assert "required" not in schema

    schema = input_schema([_schema_field("a", required=True)])
    assert schema["required"] == ["a"]


def test_config_fields_win_over_parameters():
    """A job taking a config model publishes the model's fields, not the model."""
    descriptor = _Descriptor(
        parameters=[_schema_field("config", "DeployConfig")],
        config_fields=[_schema_field("region", "str", required=True)],
    )
    assert set(job_input_schema(descriptor)["properties"]) == {"region"}


def test_group_options_injection_point_is_not_published():
    """`opts: DeployOptions` is where resolved options land, not an argument.

    Its flags are published individually; exposing the parameter too would
    offer a bare string an agent might try to fill in.
    """
    descriptor = _Descriptor(
        parameters=[
            _schema_field("image", "str", required=True),
            _schema_field("opts", "DeployOptions"),
        ]
    )
    schema = job_input_schema(descriptor, group_options_class_names={"DeployOptions"})
    assert set(schema["properties"]) == {"image"}


def test_refused_group_option_is_absent_from_core_and_mcp():
    from functualize_mcp._translator import JobToolTranslator

    class BadOptions(GroupOptions, group="deploy"):
        bad: dict[str, str] = {}

    specs = {"deploy": extract_group_options_spec(BadOptions)}
    descriptor = JobDescriptor(name="run", group="deploy")
    core = job_input_schema(descriptor, group_options=specs)
    mcp = JobToolTranslator(specs).translate(descriptor).input_schema
    assert "bad" not in core["properties"]
    assert "bad" not in mcp["properties"]


def test_contract_enum_values_keep_their_integer_type():
    class Number(Enum):
        ONE = 1
        TWO = 2

    class Config(BaseModel):
        number: Number = Number.ONE

    field = extract_field_descriptors(Config)[0]
    assert field_property(field) == {"type": "integer", "enum": [1, 2], "default": 1}


def test_literal_required_sentinel_is_a_valid_default():
    def job(value: str = "__REQUIRED__") -> None:
        pass

    contract = build_contracts(job)[0]
    field = FieldDescriptor(
        name="value",
        default="__REQUIRED__",
        description="",
        required=False,
        contract=contract,
    )
    assert field_property(field)["default"] == "__REQUIRED__"


def test_nested_group_conflict_refuses_silent_winner_across_surfaces():
    from functualize_ai._tool_scope import _descriptor_to_tool_def
    from functualize_mcp._translator import JobToolTranslator

    from functualize._cli.info import job_detail

    class Parent(GroupOptions, group="a"):
        x: str = "parent"

    class Child(GroupOptions, group="a.b"):
        x: int = 2

    specs = {
        "a": extract_group_options_spec(Parent),
        "a.b": extract_group_options_spec(Child),
    }
    translator = JobToolTranslator(specs)

    class AppLike:
        _discovery_config = None
        _group_options = specs

        def __init__(self, job_descriptor):
            self.job_descriptor = job_descriptor

        def get_jobs(self):
            return [self.job_descriptor]

    admitted_desc = JobDescriptor(name="run", group="a")
    admitted_core = job_input_schema(admitted_desc, group_options=specs)
    admitted_mcp = translator.translate(admitted_desc)
    admitted_detail = job_detail(AppLike(admitted_desc), "run")
    admitted_ai = _descriptor_to_tool_def(admitted_desc, group_context=specs)
    assert admitted_detail is not None
    assert (
        admitted_core
        == admitted_mcp.input_schema
        == admitted_detail["inputSchema"]
        == admitted_ai.parameters_schema
    )
    assert admitted_core == {
        "type": "object",
        "properties": {"x": {"type": "string", "default": "parent"}},
        "required": [],
    }
    assert admitted_mcp.group_option_names == frozenset({"x"})

    # Nested group `a.b` redeclares `x`: the effective contract is refused, so
    # no surface may silently pick Child (`2`) or Parent (`"parent"`).
    conflict_desc = JobDescriptor(name="run", group="a.b")
    conflict_core = job_input_schema(conflict_desc, group_options=specs)
    conflict_mcp = translator.translate(conflict_desc)
    conflict_detail = job_detail(AppLike(conflict_desc), "run")
    conflict_ai = _descriptor_to_tool_def(conflict_desc, group_context=specs)
    assert conflict_detail is not None
    expected_refused = {"type": "object", "properties": {}, "required": []}
    assert conflict_core == expected_refused
    assert conflict_mcp.input_schema == expected_refused
    assert conflict_detail["inputSchema"] == expected_refused
    assert conflict_ai.parameters_schema == expected_refused
    assert conflict_mcp.group_option_names == frozenset()


def test_info_group_options_reader_tracks_app_changes():
    from functualize._cli.info import _group_options

    class AppLike:
        _discovery_config = None

        def __init__(self):
            self._group_options = {"a": object()}

    app = AppLike()
    first = _group_options(app)
    app._group_options = {"b": object()}
    second = _group_options(app)
    assert set(first) == {"a"}
    assert set(second) == {"b"}


def test_mcp_translator_delegates_to_the_core_renderer():
    """The plugin must not carry a second builder.

    Imported lazily so the test skips cleanly where the plugin is absent
    rather than failing for an unrelated reason.
    """
    translator_module = pytest.importorskip("functualize_mcp._translator")

    source = __import__("inspect").getsource(translator_module)
    assert "job_input_schema" in source, (
        "the MCP translator no longer delegates to core's schema renderer — "
        "a second builder is how Stdout and Shell leaked last time"
    )
    assert "_TYPE_MAP: dict" not in source, (
        "the plugin has reintroduced a local type map; core owns TYPE_MAP"
    )


def test_cli_schema_matches_mcp_schema_for_the_same_job(cli_run, project_tree):
    """End to end: the two surfaces agree on a real job, not a stub."""
    pytest.importorskip("functualize_mcp")
    import json

    project = project_tree(
        jobs={
            "jobs.py": (
                '"""Jobs."""\n'
                "from functualize.job import Log, Shell, Stdout\n"
                "\n"
                "\n"
                "def deploy(log: Log, sh: Shell, out: Stdout,\n"
                "           region: str, dry_run: bool = False) -> None:\n"
                '    """Deploy the app."""\n'
            )
        }
    )

    cli = cli_run(["builtin", "info", "schema", "deploy"], cwd=project)
    assert cli.exit_code == 0
    cli_schema = json.loads(cli.stdout)

    mcp = cli_run(["mcp", "schema"], cwd=project)
    assert mcp.exit_code == 0
    mcp_schema = next(
        tool for tool in json.loads(mcp.stdout) if tool["name"] == "deploy"
    )

    assert cli_schema["inputSchema"] == mcp_schema["inputSchema"]
    # And neither publishes a capability.
    assert set(cli_schema["inputSchema"]["properties"]) == {"region", "dry_run"}


def test_off_path_group_options_publish_with_parity_and_no_live_reads(
    cli_run, project_tree, monkeypatch
):
    """D09/D15/D22: admitted off-path GroupOptions publish across all surfaces;
    conflicting off-path declarations refuse; default factories and env never run."""
    pytest.importorskip("functualize_mcp")
    pytest.importorskip("functualize_ai")
    import json
    import sys

    from functualize_ai._tool_scope import _descriptor_to_tool_def
    from functualize_mcp._translator import JobToolTranslator

    from functualize.app import FunctualizeApp, JobSources

    project = project_tree(
        jobs={
            "catalog.py": (
                "from pydantic import Field\n"
                "from functualize.job import GroupOptions, job\n"
                "\n"
                "FACTORY_CALLS = []\n"
                "\n"
                "def _make_token() -> str:\n"
                "    FACTORY_CALLS.append('token')\n"
                "    return 'SECRET_FACTORY_VALUE'\n"
                "\n"
                "class DeployOptions(GroupOptions, group='deploy'):\n"
                "    target: str = 'staging'\n"
                "    dry_run: bool = False\n"
                "    token: str = Field(default_factory=_make_token)\n"
                "\n"
                "@job(group='monitoring')\n"
                "def check(opts: DeployOptions, probe: str = 'ping') -> str:\n"
                "    return probe\n"
                "\n"
                "@job(group='monitoring')\n"
                "def clash(opts: DeployOptions, target: str = 'own') -> str:\n"
                "    return target\n"
                "\n"
                "@job(group='staging')\n"
                "def isolated(probe: str = 'ok') -> str:\n"
                "    return probe\n"
            )
        }
    )
    monkeypatch.setenv("DEPLOY__TARGET", "LIVE_ENV_SHOULD_NOT_LEAK")

    app = FunctualizeApp(
        name="off-path-parity",
        job_sources=JobSources(directories=[str(project / ".functualize" / "jobs")]),
    )
    specs = {
        group: spec
        for group in ("deploy", "monitoring", "staging")
        if (spec := app.get_group_options_spec(group)) is not None
    }
    translator = JobToolTranslator(specs)
    check_desc = app.get_job("monitoring.check")
    clash_desc = app.get_job("monitoring.clash")
    isolated_desc = app.get_job("staging.isolated")
    assert (
        check_desc is not None and clash_desc is not None and isolated_desc is not None
    )

    catalog_mod = next(
        m
        for m in list(sys.modules.values())
        if getattr(m, "__file__", None) == check_desc.source_file
    )
    calls_before = list(catalog_mod.FACTORY_CALLS)

    core_check = job_input_schema(
        check_desc,
        group_options_class_names=[
            s.class_name for s in specs.values() if s.class_name
        ],
        group_options=specs,
    )
    mcp_check = translator.translate(check_desc)
    ai_check = _descriptor_to_tool_def(check_desc, group_context=specs)
    cli_check = cli_run(["builtin", "info", "schema", "monitoring.check"], cwd=project)
    assert cli_check.exit_code == 0, cli_check.stderr
    info_check = json.loads(cli_check.stdout)["inputSchema"]

    assert (
        core_check == mcp_check.input_schema == ai_check.parameters_schema == info_check
    )
    assert set(core_check["properties"]) == {"probe", "target", "dry_run", "token"}
    assert "opts" not in core_check["properties"]
    assert core_check["properties"]["target"] == {
        "type": "string",
        "default": "staging",
    }
    assert core_check["properties"]["dry_run"] == {
        "type": "boolean",
        "default": False,
    }
    assert core_check["properties"]["token"] == {"type": "string"}
    assert "required" not in core_check
    assert mcp_check.group_option_names == frozenset({"target", "dry_run", "token"})

    # Metadata-only guarantee: zero factory execution, zero live env reads.
    assert calls_before == catalog_mod.FACTORY_CALLS
    assert "LIVE_ENV_SHOULD_NOT_LEAK" not in json.dumps(core_check)
    assert "SECRET_FACTORY_VALUE" not in json.dumps(core_check)

    # Off-path clash: no surface may silently let own `target` win.
    expected_refused = {"type": "object", "properties": {}, "required": []}
    core_clash = job_input_schema(clash_desc, group_options=specs)
    mcp_clash = translator.translate(clash_desc)
    ai_clash = _descriptor_to_tool_def(clash_desc, group_context=specs)
    cli_clash = cli_run(["builtin", "info", "schema", "monitoring.clash"], cwd=project)
    assert cli_clash.exit_code == 0, cli_clash.stderr
    info_clash = json.loads(cli_clash.stdout)["inputSchema"]
    assert core_clash == expected_refused
    assert mcp_clash.input_schema == expected_refused
    assert ai_clash.parameters_schema == expected_refused
    assert info_clash == expected_refused
    assert mcp_clash.group_option_names == frozenset()

    # Sibling job that does not inject DeployOptions gets only its own field.
    core_iso = job_input_schema(isolated_desc, group_options=specs)
    assert set(core_iso["properties"]) == {"probe"}


def test_injected_no_cache_omits_schema_entry_and_preserves_bool_cache(
    cli_run, project_tree
):
    """An injected non-value parameter named `no_cache` beside a bool `cache`
    must contribute no schema property and leave `cache`'s schema entry unchanged."""
    pytest.importorskip("functualize_mcp")
    pytest.importorskip("functualize_ai")
    import json

    from functualize_ai._tool_scope import _descriptor_to_tool_def
    from functualize_mcp._translator import JobToolTranslator

    from functualize.app import FunctualizeApp, JobSources

    project = project_tree(
        jobs={
            "cache_jobs.py": (
                "from functualize.job import GroupOptions, Log, job\n"
                "\n"
                "class CacheOptions(GroupOptions, group='cacheopts'):\n"
                "    region: str = 'eu'\n"
                "\n"
                "@job(group='ops')\n"
                "def plain(cache: bool = True) -> bool:\n"
                "    return cache\n"
                "\n"
                "@job(group='ops')\n"
                "def with_cap(no_cache: Log, cache: bool = True) -> bool:\n"
                "    return cache\n"
                "\n"
                "@job(group='ops')\n"
                "def with_group(no_cache: CacheOptions, cache: bool = True) -> bool:\n"
                "    return cache\n"
            )
        }
    )

    app = FunctualizeApp(
        name="injected-no-cache",
        job_sources=JobSources(directories=[str(project / ".functualize" / "jobs")]),
    )
    specs = {
        group: spec
        for group in ("cacheopts", "ops")
        if (spec := app.get_group_options_spec(group)) is not None
    }
    translator = JobToolTranslator(specs)
    plain_desc = app.get_job("ops.plain")
    cap_desc = app.get_job("ops.with-cap")
    grp_desc = app.get_job("ops.with-group")
    assert plain_desc is not None and cap_desc is not None and grp_desc is not None

    plain_schema = job_input_schema(plain_desc, group_options=specs)
    cap_schema = job_input_schema(cap_desc, group_options=specs)
    grp_schema = job_input_schema(grp_desc, group_options=specs)

    assert "no_cache" not in cap_schema["properties"]
    assert cap_schema == plain_schema
    assert cap_schema["properties"]["cache"] == {"type": "boolean", "default": True}

    assert "no_cache" not in grp_schema["properties"]
    assert grp_schema["properties"]["cache"] == plain_schema["properties"]["cache"]
    assert grp_schema["properties"]["region"] == {"type": "string", "default": "eu"}
    assert "required" not in grp_schema

    # Confirm parity through info CLI, MCP translator, and AI tool scope.
    for name, desc, expected in (
        ("ops.with-cap", cap_desc, cap_schema),
        ("ops.with-group", grp_desc, grp_schema),
    ):
        cli_out = cli_run(["builtin", "info", "schema", name], cwd=project)
        assert cli_out.exit_code == 0, cli_out.stderr
        assert json.loads(cli_out.stdout)["inputSchema"] == expected
        assert translator.translate(desc).input_schema == expected
        assert (
            _descriptor_to_tool_def(desc, group_context=specs).parameters_schema
            == expected
        )


def test_class_job_publishes_both_class_and_method_inputs_and_refuses_clash(
    project_tree,
):
    """Admitted class jobs publish class fields and method parameters; a class
    field clashing with a method parameter refuses to pick a silent winner."""
    pytest.importorskip("functualize_mcp")
    pytest.importorskip("functualize_ai")
    from functualize_ai._tool_scope import _descriptor_to_tool_def
    from functualize_mcp._translator import JobToolTranslator

    from functualize.app import FunctualizeApp, JobSources

    project = project_tree(
        jobs={
            "db.py": (
                "from pydantic import BaseModel\n"
                "from functualize.job import RunContext, job\n"
                "\n"
                "@job(group='pg')\n"
                "class LocalDb(BaseModel):\n"
                "    port: int = 5432\n"
                "\n"
                "    def start_up(self, rc: RunContext, force: bool = False) -> str:\n"
                "        return 'up'\n"
                "\n"
                "@job(group='broken')\n"
                "class BrokenDb(BaseModel):\n"
                "    target: str = 'local'\n"
                "\n"
                "    def migrate(self, rc: RunContext, target: str = 'remote') -> str:\n"
                "        return target\n"
            )
        }
    )

    app = FunctualizeApp(
        name="class-schema",
        job_sources=JobSources(directories=[str(project / ".functualize" / "jobs")]),
    )
    specs = {
        group: spec
        for group in ("pg", "broken")
        if (spec := app.get_group_options_spec(group)) is not None
    }
    translator = JobToolTranslator(specs)

    admitted = app.get_job("pg.start-up")
    clashing = app.get_job("broken.migrate")
    assert admitted is not None and clashing is not None

    admitted_schema = job_input_schema(admitted, group_options=specs)
    assert admitted_schema["properties"] == {
        "force": {"type": "boolean", "default": False},
        "port": {"type": "integer", "default": 5432},
    }
    assert translator.translate(admitted).input_schema == admitted_schema
    assert (
        _descriptor_to_tool_def(admitted, group_context=specs).parameters_schema
        == admitted_schema
    )

    expected_refused = {"type": "object", "properties": {}, "required": []}
    assert job_input_schema(clashing, group_options=specs) == expected_refused
    assert translator.translate(clashing).input_schema == expected_refused
    assert (
        _descriptor_to_tool_def(clashing, group_context=specs).parameters_schema
        == expected_refused
    )


def test_group_options_class_names_filters_matching_display_contract():
    """PF2: explicit ``group_options_class_names`` excludes an own parameter whose
    contract display matches a known GroupOptions class even when not INJECTED."""
    descriptor = _Descriptor(
        parameters=[
            _schema_field("image", "str", required=True),
            FieldDescriptor(
                name="opts",
                default=None,
                description="",
                required=False,
                contract=ParameterContract(
                    name="opts",
                    verdict=Verdict.ACCEPTED_FLAG,
                    shape=None,
                    required=False,
                    default_json=None,
                    cli=None,
                    json_schema={"type": "string"},
                    display="DeployOptions",
                ),
            ),
        ]
    )
    without_filter = job_input_schema(descriptor)
    with_filter = job_input_schema(
        descriptor, group_options_class_names={"DeployOptions"}
    )
    assert set(without_filter["properties"]) == {"image", "opts"}
    assert set(with_filter["properties"]) == {"image"}


def test_cross_owner_same_name_preserves_own_field_metadata(cli_run, project_tree):
    """PF3: an admitted job's own field with the same name as a non-injected
    GroupOptions field in another group preserves its own schema metadata."""
    pytest.importorskip("functualize_mcp")
    pytest.importorskip("functualize_ai")
    import json

    from functualize_ai._tool_scope import _descriptor_to_tool_def
    from functualize_mcp._translator import JobToolTranslator

    from functualize.app import FunctualizeApp, JobSources

    project = project_tree(
        jobs={
            "catalog.py": (
                "from functualize.job import GroupOptions, job\n"
                "\n"
                "class CacheOptions(GroupOptions, group='cacheopts'):\n"
                "    region: str = 'eu'\n"
                "\n"
                "@job(group='extra')\n"
                "def shadow(region: int = 7) -> int:\n"
                "    return region\n"
            )
        }
    )

    app = FunctualizeApp(
        name="cross-owner-index",
        job_sources=JobSources(directories=[str(project / ".functualize" / "jobs")]),
    )
    specs = {
        group: spec
        for group in ("cacheopts", "extra")
        if (spec := app.get_group_options_spec(group)) is not None
    }
    shadow_desc = app.get_job("extra.shadow")
    assert shadow_desc is not None

    expected = {
        "type": "object",
        "properties": {"region": {"type": "integer", "default": 7}},
    }
    assert job_input_schema(shadow_desc, group_options=specs) == expected
    assert JobToolTranslator(specs).translate(shadow_desc).input_schema == expected
    assert (
        _descriptor_to_tool_def(shadow_desc, group_context=specs).parameters_schema
        == expected
    )
    cli_out = cli_run(["builtin", "info", "schema", "extra.shadow"], cwd=project)
    assert cli_out.exit_code == 0, cli_out.stderr
    assert json.loads(cli_out.stdout)["inputSchema"] == expected


def test_ai_mcp_info_schema_parity_for_path_and_off_path_groups_without_live_reads(
    cli_run, project_tree, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 7.2 (D15/D22): AI ToolScope, MCP, info schema, and core agree cleanly."""
    pytest.importorskip("functualize_mcp")
    pytest.importorskip("functualize_ai")
    import json

    from functualize_ai import ToolScope
    from functualize_mcp._translator import JobToolTranslator

    from functualize.app import FunctualizeApp, JobSources

    marker_file = tmp_path / "factory_calls.txt"
    project = project_tree(
        jobs={
            "deploy.py": (
                "from pathlib import Path\n"
                "from pydantic import BaseModel, Field\n"
                "from functualize.job import GroupOptions, job\n"
                f"_MARKER = Path({str(marker_file)!r})\n"
                "def _factory() -> str:\n"
                "    _MARKER.write_text('called')\n"
                "    return 'dyn'\n"
                "class DeployOpts(GroupOptions, group='deploy'):\n"
                "    env: str = 'staging'\n"
                "class NotifyOpts(GroupOptions, group='notify'):\n"
                "    webhook: str = 'https://hooks.invalid/ok'\n"
                "class UninjectedOpts(GroupOptions, group='other'):\n"
                "    unused_flag: bool = False\n"
                "@job(group='deploy')\n"
                "class Release(BaseModel):\n"
                "    tag: str\n"
                "    token: str = Field(default_factory=_factory)\n"
                "    def ship(\n"
                "        self,\n"
                "        dry_run: bool = False,\n"
                "        opts: DeployOpts = None,\n"
                "        notify: NotifyOpts = None,\n"
                "    ) -> str:\n"
                "        return f'{self.tag}:{dry_run}:{opts.env}:{notify.webhook}'\n"
            )
        }
    )
    (project / "config.base.toml").write_text("[deploy]\ntag = 'from-config'\n")
    monkeypatch.setenv("DEPLOY__TAG", "from-env")

    app = FunctualizeApp(
        name="ai-parity",
        job_sources=JobSources(directories=[str(project / ".functualize" / "jobs")]),
    )
    specs = {
        group: spec
        for group in ("deploy", "notify", "other")
        if (spec := app.get_group_options_spec(group)) is not None
    }
    desc = app.get_job("deploy.ship")
    assert desc is not None

    core_schema = job_input_schema(
        desc,
        group_options_class_names=[s.class_name for s in specs.values()],
        group_options=specs,
    )
    mcp_schema = JobToolTranslator(specs).translate(desc).input_schema
    ai_tools = ToolScope.only(["deploy.ship"]).to_tool_defs(
        app.job_registry, group_context=specs
    )
    assert len(ai_tools) == 1
    ai_schema = ai_tools[0].parameters_schema

    cli_out = cli_run(["builtin", "info", "schema", "deploy.ship"], cwd=project)
    assert cli_out.exit_code == 0, cli_out.stderr
    info_schema = json.loads(cli_out.stdout)["inputSchema"]

    assert ai_schema == core_schema == mcp_schema == info_schema
    assert {"tag", "token", "dry_run", "env", "webhook"} == set(ai_schema["properties"])
    assert "unused_flag" not in ai_schema["properties"]
    assert "from-config" not in json.dumps(ai_schema)
    assert "from-env" not in json.dumps(ai_schema)
    assert not marker_file.exists()
