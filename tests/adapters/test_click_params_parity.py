"""Frozen parity snapshots for grammar contracts and plugin callbacks.

Each expected tuple was originally captured from typer's ``click.Parameter`` output
(via the old schema→signature→typer→click pipeline) at the Phase 1 boundary and
verified param-for-param. Freezing them here keeps a permanent regression guard
for grammar shapes and ``create_callback_click_command`` without typer.
whole-suite CLI behavior tests remain the broader guard.

Snapshot tuple layout:
    (name, param_cls, opts, secondary_opts, type_repr,
     required, default_repr, nargs, is_flag, multiple)

**Booleans deliberately diverge from typer as of the boolean-flag-negation
feature.** Typer rendered a single flag for a bool carrying an ``Option``
marker or a config-model default, so ``verbose``, ``enabled`` and ``opt_flag``
were captured here with empty ``secondary_opts``. They now carry a ``--no-``
half, because a boolean set ``true`` in a config file could not otherwise be
overridden from the command line — the config ladder promises CLI > env > file
and for booleans it was three-quarters true.

That is a decision, not drift: recorded as D3 of the boolean-flag-negation
package and taken by the maintainer before the work began. ``flag`` and ``http`` are unchanged; they are
plain signature bools, which always had the pair, and the asymmetry between
them and the three above is precisely what the feature removed.

**``job_plain``'s ``path: Path | None = None`` gained ``--path``** when optional
job parameters became CLI flags. Typer never rendered it, so the original
capture had no ``path`` row; its absence was the defect, not the contract.
"""

from __future__ import annotations

import enum
import itertools
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel

from functualize._discovery.providers import extract_signature
from functualize._discovery.schema_extractor import extract_field_descriptors
from functualize._primitives.effective_inputs import build_effective_contract
from functualize._types.descriptors import JobDescriptor
from functualize._types.parameter_contract import Container, Scalar, Verdict
from functualize.app.adapters.click_params import create_callback_click_command
from functualize.job.markers import Arg, Option, Stdin


class Color(enum.Enum):
    RED = "red"
    GREEN = "green"


class Cfg(BaseModel):
    api_url: str
    retries: int = 3
    enabled: bool = False
    opt_flag: bool = True
    color: Color = Color.RED
    maybe: str | None = None
    tags: list[str] = []


def job_args(
    target: Annotated[str, Arg(help="the target")],
    count: Annotated[int, Arg()] = 1,
    files: Annotated[list[str], Arg(help="files")] = [],  # noqa: B006 — corpus fixture
) -> str:
    return "x"


def job_options(
    verbose: Annotated[bool, Option("-v")] = False,
    target: Annotated[str, Option("-t", "--target", help="tgt")] = "prod",
    name: Annotated[str, Option("--name")] = "n",
) -> str:
    return "x"


def job_stdin(data: Annotated[str, Stdin(flag="--data", help="input")] = "") -> str:
    return "x"


def job_plain(count: int = 5, flag: bool = False, path: Path | None = None) -> str:
    return "x"


def job_nodefault(x: int, y: str = "hi") -> str:
    return "x"


def job_config(cfg: Cfg) -> str:
    return "x"


def plugin_cb(
    directory: str,
    name: str | None = None,
    port: int = 8080,
    http: bool = False,
) -> str:
    return "x"


def _type_repr(t: object) -> str:
    # click's FuncParamType (a converter such as ``Path``) has no repr of its own,
    # so the default one carries an object address; its ``name`` is stable.
    if type(t).__name__ == "FuncParamType":
        return f"FuncParamType({t.name})"  # type: ignore[attr-defined]
    return repr(t)


def _snap(p: object) -> tuple:
    return (
        p.name,  # type: ignore[attr-defined]
        type(p).__name__,
        tuple(p.opts),  # type: ignore[attr-defined]
        tuple(p.secondary_opts),  # type: ignore[attr-defined]
        _type_repr(p.type),  # type: ignore[attr-defined]
        p.required,  # type: ignore[attr-defined]
        repr(p.default),  # type: ignore[attr-defined]
        p.nargs,  # type: ignore[attr-defined]
        getattr(p, "is_flag", None),
        getattr(p, "multiple", None),
    )


# Expected click.Parameter shapes — the verified typer output, frozen.
EXPECTED: dict[str, list[tuple]] = {
    "job_args": [
        (
            "target",
            "Argument",
            ("target",),
            (),
            "STRING",
            True,
            "Sentinel.UNSET",
            1,
            None,
            False,
        ),
        ("count", "Argument", ("count",), (), "INT", False, "1", 1, None, False),
        (
            "files",
            "Argument",
            ("files",),
            (),
            "STRING",
            True,
            "Sentinel.UNSET",
            -1,
            None,
            False,
        ),
    ],
    "job_options": [
        (
            "verbose",
            "Option",
            ("--verbose", "-v"),
            ("--no-verbose",),
            "BOOL",
            False,
            "False",
            1,
            True,
            False,
        ),
        (
            "target",
            "Option",
            ("--target", "-t"),
            (),
            "STRING",
            False,
            "'prod'",
            1,
            False,
            False,
        ),
        ("name", "Option", ("--name",), (), "STRING", False, "'n'", 1, False, False),
    ],
    "job_stdin": [
        ("data", "Option", ("--data",), (), "STRING", False, "None", 1, False, False),
    ],
    "job_plain": [
        ("count", "Option", ("--count",), (), "INT", False, "5", 1, False, False),
        (
            "flag",
            "Option",
            ("--flag",),
            ("--no-flag",),
            "BOOL",
            False,
            "False",
            1,
            True,
            False,
        ),
        (
            "path",
            "Option",
            ("--path",),
            (),
            "FuncParamType(Path)",
            False,
            "None",
            1,
            False,
            False,
        ),
    ],
    "job_nodefault": [
        ("x", "Argument", ("x",), (), "INT", True, "Sentinel.UNSET", 1, None, False),
        ("y", "Option", ("--y",), (), "STRING", False, "'hi'", 1, False, False),
    ],
    "job_config": [
        (
            "api_url",
            "Option",
            ("--api-url",),
            (),
            "STRING",
            False,
            "None",
            1,
            False,
            False,
        ),
        (
            "retries",
            "Option",
            ("--retries",),
            (),
            "INT",
            False,
            "None",
            1,
            False,
            False,
        ),
        (
            "enabled",
            "Option",
            ("--enabled",),
            ("--no-enabled",),
            "BOOL",
            False,
            "None",
            1,
            True,
            False,
        ),
        (
            "opt_flag",
            "Option",
            ("--opt-flag",),
            ("--no-opt-flag",),
            "BOOL",
            False,
            "None",
            1,
            True,
            False,
        ),
        (
            "color",
            "Option",
            ("--color",),
            (),
            "Choice(['red', 'green'])",
            False,
            "None",
            1,
            False,
            False,
        ),
        ("maybe", "Option", ("--maybe",), (), "STRING", False, "None", 1, False, False),
        ("tags", "Option", ("--tags",), (), "STRING", False, "None", 1, False, True),
    ],
    # Raw plugin callback (apply_job_filter=False): typer applies no config/CLI
    # filtering, so str | None survives as an option and no-default → argument.
    "plugin_cb": [
        (
            "directory",
            "Argument",
            ("directory",),
            (),
            "STRING",
            True,
            "Sentinel.UNSET",
            1,
            None,
            False,
        ),
        ("name", "Option", ("--name",), (), "STRING", False, "None", 1, False, False),
        ("port", "Option", ("--port",), (), "INT", False, "8080", 1, False, False),
        (
            "http",
            "Option",
            ("--http",),
            ("--no-http",),
            "BOOL",
            False,
            "False",
            1,
            True,
            False,
        ),
    ],
}


def _job_snap(ec) -> list[tuple]:
    rows: list[tuple] = []
    for item in ec.inputs:
        c = item.contract
        assert c is not None
        sh = c.shape
        scalar = sh.scalar if sh else Scalar.STR
        is_bool = scalar is Scalar.BOOL and not (
            sh and sh.container in (Container.LIST, Container.TUPLE)
        )
        neg = tuple(s for s in item.spellings if s.startswith("--no-"))
        pos = tuple(s for s in item.spellings if s not in neg)
        multiple = bool(
            not item.positional
            and (
                (sh and sh.container is Container.LIST) or (c.cli and c.cli.repeatable)
            )
        )
        required = (
            False
            if c.verdict is Verdict.CONFIG_FIELD
            else bool(c.required or (item.positional and c.cli and c.cli.variadic))
        )
        rows.append(
            (
                item.key,
                "Argument" if item.positional else "Option",
                (item.key,) if item.positional else pos,
                () if item.positional else neg,
                required,
                is_bool,
                multiple,
            )
        )
    return rows


def _expected_grammar_rows(expected: list[tuple]) -> list[tuple]:
    return [
        (name, kind, opts, sec_opts, req, bool(is_flag), multiple)
        for name, kind, opts, sec_opts, _tr, req, _dr, _nargs, is_flag, multiple in expected
    ]


def _check(fn, cc, expected, *, raw=False):
    if raw:
        params = create_callback_click_command(fn.__name__, fn).params
        got = [_snap(p) for p in params]
        for want, g in itertools.zip_longest(expected, got):
            assert want == g, f"\nexpected: {want}\ngot:      {g}"
        return
    cfg = extract_field_descriptors(cc) if cc is not None else []
    ec = build_effective_contract(
        JobDescriptor(
            name=fn.__name__,
            group=None,
            parameters=extract_signature(fn).parameters,
            config_fields=cfg,
        ),
        {},
    )
    got_g = _job_snap(ec)
    for want, g in itertools.zip_longest(_expected_grammar_rows(expected), got_g):
        assert want == g, f"\nexpected: {want}\ngot:      {g}"


def test_job_args():
    _check(job_args, None, EXPECTED["job_args"])


def test_job_options():
    _check(job_options, None, EXPECTED["job_options"])


def test_job_stdin():
    _check(job_stdin, None, EXPECTED["job_stdin"])


def test_job_plain():
    _check(job_plain, None, EXPECTED["job_plain"])


def test_job_nodefault():
    _check(job_nodefault, None, EXPECTED["job_nodefault"])


def test_job_config():
    _check(job_config, Cfg, EXPECTED["job_config"])


def test_raw_plugin_callback():
    _check(plugin_cb, None, EXPECTED["plugin_cb"], raw=True)


def test_custom_flag_binds_to_param_name():
    """A custom flag whose spelling differs from the param must still bind the
    param's name — else click infers a wrong name and the engine callback gets
    the wrong keyword (regression guard)."""

    def job_stdin_custom(
        payload: Annotated[str, Stdin(flag="--data")] = "",
    ) -> str:
        return "x"

    def job_opt_custom(
        target: Annotated[str, Option("--dest")] = "x",
    ) -> str:
        return "x"

    ec_stdin = build_effective_contract(
        JobDescriptor(
            name="job_stdin_custom",
            group=None,
            parameters=extract_signature(job_stdin_custom).parameters,
        ),
        {},
    )
    by_stdin = {item.key: item for item in ec_stdin.inputs}
    assert "payload" in by_stdin
    assert by_stdin["payload"].spellings == ("--data",)

    ec_opt = build_effective_contract(
        JobDescriptor(
            name="job_opt_custom",
            group=None,
            parameters=extract_signature(job_opt_custom).parameters,
        ),
        {},
    )
    by_opt = {item.key: item for item in ec_opt.inputs}
    assert "target" in by_opt
    assert by_opt["target"].spellings == ("--dest",)
