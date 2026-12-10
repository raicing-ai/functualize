"""The single authority for flag vocabulary and alias matching.

The value-flag tables, bool-flag set, and the alias matchers that resolve a
token to a field — currently scattered across ``_cli/dispatch.py`` and
``_types/naming.py`` — live here so every surface that renders or matches a
flag asks one source.

Every flag is **boolean or value-required** — there is no optional-value
flag. Which token a value-required flag consumes is behavior, not data, and
its single statement (``value_required_takes_next``) lives in
``_cli/dispatch.py`` beside the pre-boot scans that enforce it; the tables
here are what those scans and the renderers both read.

Pure data + pure functions, stdlib-only, importable from ``_cli``, ``app`` and
``_engine`` alike without a cycle.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from functualize._types.parameter_contract import (
    Container,
    ParameterContract,
    Scalar,
    Verdict,
)

if TYPE_CHECKING:
    from functualize._types.descriptors import FieldDescriptor, GroupOptionsSpec

__all__ = [
    "GLOBAL_OPTIONS_ALWAYS_VALUE",
    "GLOBAL_OPTION_ACCEPTED_VALUES",
    "OPTIONAL_VALUE_VALID_SET",
    "GLOBAL_OPTIONS_WITH_VALUE",
    "GLOBAL_BOOL_FLAGS",
    "accepted_spellings",
    "flag_aliases",
    "negative_aliases",
    "match_group_flag",
    "negative_flag_for",
]


# ---------------------------------------------------------------------------
# Flag vocabulary
# ---------------------------------------------------------------------------

# Global options that always consume the next token as their value — which is
# every value-taking flag: a flag is boolean or value-required, never
# optional-valued. A following known global flag means the value is missing
# (the pre-boot arity rule, enforced in ``_cli/dispatch.py``).
GLOBAL_OPTIONS_ALWAYS_VALUE = frozenset(
    {
        "--log-level",
        "--dotenv-file",
        "--config-directory",
        "--discovery-depth",
        "--require-file-import",
        "--require-file-prefix",
        "--require-file-postfix",
        "--require-file-marker",
        "--require-job-prefix",
        "--require-job-postfix",
        "--require-job-decorators",
        "--exclude",
        "--perf-filter",
        "--import-libs",
        "--run-tag",
        "--perf-report",
        "--emit-format",
    }
)

# TRANSITIONAL(emit-format-alias-diagnostic): the names
# ``OPTIONAL_VALUE_VALID_SET`` and its ``(valid_set, default)`` inner spelling
# predate this feature and no longer describe what they carry — every flag in
# the table is value-*required* now, and the entries are its accepted explicit
# values. The public rename (e.g. GLOBAL_OPTION_ACCEPTED_VALUES) is a separate
# follow-up and keeps the tuple shape; the legacy ``default`` half describes
# what an *absent* flag means, not a bare-flag fallback (there is none).
GLOBAL_OPTION_ACCEPTED_VALUES: dict[str, tuple[frozenset[str], str]] = {
    "--perf-report": (frozenset({"text", "json"}), "text"),
    # §C.2 serialization vocabulary for ``out.emit()``. "auto" (dispatch by the
    # emitted value's type) is both the absent-flag default *and* a typeable
    # value: it has to be a legal value so a user can name the default
    # explicitly — the flag takes it as an ordinary explicit value.
    #
    # **Named `--emit-format`, not `--output`.** It governs `out.emit()` and
    # nothing else: a job's *return value* is never rendered at any format, and
    # `print()` ignores it entirely — two facts the docs had to warn about
    # twice while the flag was called `--output`, because that name promises to
    # control "the command's output" and does not. Renamed 2026-09-10 after two
    # informed guesses at what it meant (`--line-format`, `--return-value-format`)
    # both described something the flag provably does not do. `--output` is left
    # unclaimed rather than repurposed as a destination, so the confusion ends
    # rather than moving — and there is deliberately **no alias and no hint**:
    # pre-alpha, the constitution says delete rather than shim, and a migration
    # aid is how one thing acquires two names.
    "--emit-format": (frozenset({"auto", "json", "ndjson", "raw", "none"}), "auto"),
}

# Retained while public and delivery callers migrate to the clearer name.
OPTIONAL_VALUE_VALID_SET = GLOBAL_OPTION_ACCEPTED_VALUES

# The global-flag detector's table (used for --option=value detection and for
# "move it before the group" advice): with no optional-value flags left, it is
# the same membership as GLOBAL_OPTIONS_ALWAYS_VALUE under its own name.
GLOBAL_OPTIONS_WITH_VALUE = GLOBAL_OPTIONS_ALWAYS_VALUE

# Global options that are boolean flags (no value after the flag).
# NOTE: --version is NOT here — it is handled by the pre-boot fast path in
# main.py (position-aware: only before the first positional). --help/-h are
# here because Click needs to see them for per-command help rendering.
GLOBAL_BOOL_FLAGS = frozenset(
    {
        "--no-dotenv",
        "--prompt-gates",
        "--no-prompt-gates",
        "--force",
        "--help",
        "-h",
    }
)


# ---------------------------------------------------------------------------
# Alias matchers
# ---------------------------------------------------------------------------


_RENDERED_VERDICTS = frozenset(
    {Verdict.ACCEPTED_FLAG, Verdict.ACCEPTED_POSITIONAL, Verdict.CONFIG_FIELD}
)


def _contract_is_value(contract: ParameterContract | None) -> bool:
    if contract is None:
        return True
    return contract.json_schema is not None and contract.verdict is not Verdict.INJECTED


def accepted_spellings(
    contract: ParameterContract | None,
    value_siblings: Iterable[str],
    *,
    from_config: bool = False,
) -> tuple[str, ...]:
    """Canonical accepted CLI option spellings for ``contract`` (K1 / G-1).

    The single authority for flag spellings across effective inputs, Click
    parameter rendering, and deprecated group-flag compatibility wrappers:
    declared long (defaulting to hyphenated ``--<name>``), single-bool negative
    (unless ``no_<name>`` is in ``value_siblings``), and declared short. Returns
    ``()`` for positional parameters, stdin-only inputs, invocation-only types,
    rejected/injected parameters, and ``None``. Never generates underscore
    aliases (G-1).
    """
    if contract is None or contract.cli is None or contract.shape is None:
        return ()
    if contract.verdict not in _RENDERED_VERDICTS:
        return ()
    cli, shape = contract.cli, contract.shape
    is_config = from_config or contract.verdict is Verdict.CONFIG_FIELD
    if cli.positional and not is_config:
        return ()
    long = (
        cli.stdin_flag
        or cli.long
        or (None if cli.stdin else f"--{contract.name.replace('_', '-')}")
    )
    if not long:
        return ()
    names = [long]
    multiple = cli.repeatable or shape.container in {Container.LIST, Container.TUPLE}
    is_flag = shape.scalar is Scalar.BOOL and not multiple
    if (
        is_flag
        and cli.negative
        and negative_flag_for(contract.name, value_siblings) is not None
    ):
        names.append(cli.negative)
    if cli.short:
        names.append(cli.short)
    return tuple(dict.fromkeys(names))


def flag_aliases(field: FieldDescriptor) -> tuple[str, ...]:
    """Deprecated (PD-2): use :func:`accepted_spellings` instead."""
    contract = field.contract
    if contract is None:
        names = [f"--{field.name.replace('_', '-')}"]
        if field.short_flag:
            names.append(field.short_flag)
        return tuple(names)
    return accepted_spellings(
        contract,
        (field.name, f"no_{field.name}"),
        from_config=field.from_config_model,
    )


def negative_aliases(
    field: FieldDescriptor, siblings: Sequence[str]
) -> tuple[str, ...]:
    """Deprecated (PD-2): use :func:`accepted_spellings` instead."""
    contract = field.contract
    if contract is None or contract.cli is None or not contract.cli.negative:
        return ()
    spellings = accepted_spellings(
        contract, siblings, from_config=field.from_config_model
    )
    return (contract.cli.negative,) if contract.cli.negative in spellings else ()


def match_group_flag(
    token: str, specs: Sequence[GroupOptionsSpec]
) -> tuple[FieldDescriptor, str | None, bool] | None:
    """Deprecated (PD-2): match a CLI group-flag token via :func:`accepted_spellings`."""
    name, separator, inline = token.partition("=")
    for spec in reversed(specs):
        siblings = [f.name for f in spec.fields if _contract_is_value(f.contract)]
        for spec_field in spec.fields:
            contract = spec_field.contract
            if contract is None:
                if name in flag_aliases(spec_field):
                    return spec_field, (inline if separator else None), False
                continue
            spellings = accepted_spellings(
                contract, siblings, from_config=spec_field.from_config_model
            )
            if name not in spellings:
                continue
            neg = contract.cli.negative if contract.cli is not None else None
            is_negative = neg is not None and name == neg
            return spec_field, (inline if separator else None), is_negative
    return None


# ---------------------------------------------------------------------------
# Negative-flag rule
# ---------------------------------------------------------------------------


def negative_flag_for(name: str, siblings: Iterable[str] = ()) -> str | None:
    """The ``--no-`` spelling that turns boolean field ``name`` off.

    Returns ``None`` when a **sibling field is literally called** ``no_<name>``.
    That field owns the spelling, and ``name`` renders with no negative form.

    The rule exists because click will not enforce one. Declaring both ``cache``
    and ``no_cache`` gives two parameters contending for ``--no-cache``, and
    click raises nothing — it binds whichever was declared first, so the same
    two fields produce opposite results depending on the order they were
    written in. That silent, order-dependent shadowing is the defect; this
    function's guarantee is **determinism**, not detection. A user gets a
    working CLI in which one field simply has no negative spelling.

    Lives here, and is re-exported through ``functualize.app.utils``, because
    two surfaces must agree on it: the click param builders render the flag,
    and ``func``'s pre-boot dispatch parser matches it mid-path. If they decided
    this independently, ``--no-cache`` would come to mean different things
    depending on how the program was invoked — the divergence class that
    already produced three disagreeing dependency resolvers here.

    Args:
        name: The boolean field's Python name (``dry_run``, not ``--dry-run``).
        siblings: Every field name visible on the same command, this one
            included. Passing only some of them re-opens the collision.

    Returns:
        ``--no-<hyphenated-name>``, or ``None`` when a sibling owns it.
    """
    if f"no_{name}" in siblings:
        return None
    return f"--no-{name.replace('_', '-')}"
