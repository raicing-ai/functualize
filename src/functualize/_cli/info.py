"""Structured views over a booted app — the data behind ``func builtin info``.

Separated from the click wiring in ``builtins.py`` because there are three
renderings of the same facts (``rich``, ``plain``, ``json``) and one of them is
a contract: an agent that parses ``info schema`` should not be reading a
function that also knows about panel borders.

The JSON Schema itself is built by ``functualize.app.utils.job_input_schema``,
which the MCP plugin also calls, so a tool definition and
``func builtin info schema`` describe a job identically by construction rather
than by review.
"""

from __future__ import annotations

import contextlib
import os
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any

from functualize.app.utils import resolve_name

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from functualize.app.core import FunctualizeApp
    from functualize.app.utils import JobDescriptor

__all__ = [
    "RENDERERS",
    "discovery_failures",
    "explain_missing_job",
    "full_report",
    "job_catalog",
    "job_detail",
    "command_schemas",
    "collision_notices",
    "collision_projection",
    "is_strict_collision",
    "render_catalog_text",
    "render_collision_notice",
    "render_report_text",
    "resolve_renderer",
    "strict_collision_messages",
]

#: The three renderings, matching the ``[cli] output`` vocabulary.
RENDERERS = ("rich", "plain", "json")


def resolve_renderer(json_flag: bool, cli_config: Any) -> str:
    """Which rendering to use: the explicit flag, else the configured default.

    ``--json`` is an override rather than a mode, so a project that sets
    ``[cli] output = "plain"`` still gets JSON when a caller asks for it, and
    an agent that exports ``FUNCTUALIZE_CLI_OUTPUT=json`` never has to pass a
    flag at all.

    The environment is read directly as a *fallback*, not as a precedence
    change. On the ``func`` entry point the settings store has already folded
    ``FUNCTUALIZE_CLI_OUTPUT`` into ``cli_config``, and that value still wins
    here. But a project's own ``main.py`` builds no store, so ``cli_config`` is
    ``None`` on that surface and the documented env var silently did nothing —
    on the entry point an agent working inside a project actually runs.
    """
    if json_flag:
        return "json"
    configured = getattr(cli_config, "output", None)
    if configured in RENDERERS:
        return str(configured)
    from_env = os.environ.get("FUNCTUALIZE_CLI_OUTPUT")
    return from_env if from_env in RENDERERS else "rich"


def _summary(descriptor: Any) -> str:
    """First line of the docstring — what a listing shows."""
    docstring = getattr(descriptor, "docstring", None)
    if not isinstance(docstring, str) or not docstring.strip():
        return ""
    return docstring.strip().splitlines()[0].strip()


def _parameter(field: Any) -> dict[str, Any]:
    """One published parameter, as data rather than as a flag rendering."""
    entry: dict[str, Any] = {
        "name": field.name,
        # The contract's type label is the one published type description.
        "type": (
            field.contract.display
            if getattr(field, "contract", None) is not None
            else None
        ),
        "required": bool(field.required),
    }
    if field.default is not None:
        entry["default"] = field.default
    if field.description:
        entry["description"] = field.description
    if field.choices:
        entry["choices"] = list(field.choices)
    if getattr(field, "is_stdin", False):
        entry["stdin"] = True
    return entry


#: One cache read per app and discovery fingerprint: ``job_detail`` asks once per job.
_GROUP_OPTIONS_BY_APP: weakref.WeakKeyDictionary[
    Any, tuple[str | None, int | None, dict[str, Any]]
] = weakref.WeakKeyDictionary()


def _group_options(app: FunctualizeApp) -> dict[str, Any]:
    """The ``{group path: GroupOptionsSpec}`` declarations this app's jobs inherit.

    Read from the discovery cache under this app's fingerprint, exactly as the
    MCP server's ``read_cached_group_options`` does, so ``info`` and MCP merge
    the same options into a job's schema (6.1, F-13). A project with no
    declarations, or no cache yet, has none.
    """
    specs: dict[str, Any] = dict(getattr(app, "_group_options", None) or {})
    if specs:
        return specs
    try:
        from functualize.app.utils import (
            discovery_hash_for,
            read_group_options_from_cache,
            resolve_cache_path,
        )

        fingerprint = discovery_hash_for(app)
        cache_path = resolve_cache_path(Path.cwd())
        try:
            cache_stamp = cache_path.stat().st_mtime_ns
        except OSError:
            cache_stamp = None
        try:
            old_fingerprint, old_stamp, cached = _GROUP_OPTIONS_BY_APP[app]
            if (old_fingerprint, old_stamp) == (fingerprint, cache_stamp):
                return cached
        except (KeyError, TypeError):
            pass
        specs = dict(
            read_group_options_from_cache(cache_path, discovery_hash=fingerprint) or {}
        )
    except Exception:
        specs = {}
        fingerprint = None
        cache_stamp = None
    with contextlib.suppress(TypeError):
        _GROUP_OPTIONS_BY_APP[app] = (fingerprint, cache_stamp, specs)
    return specs


def _group_options_class_names(app: FunctualizeApp) -> frozenset[str]:
    """Known ``GroupOptions`` class names, if the app exposes any."""
    specs = _group_options(app)
    try:
        return frozenset(
            name
            for spec in specs.values()
            if (name := getattr(spec, "class_name", None))
        )
    except AttributeError:
        return frozenset()


def _typed_collisions(app: FunctualizeApp) -> list[Any]:
    """The typed collision findings this app's discovery recorded, in order.

    Read by attribute access, not by import: ``_cli`` may not import
    ``_discovery`` (constitution). The same walk :func:`discovery_failures`
    does, kept separate because the projection needs the finding — and its own
    message — rather than the four-key payload.
    """
    pipeline = getattr(app, "_resolution_pipeline", None)
    findings: list[Any] = []
    for entry in getattr(pipeline, "_providers", ()) or ():
        provider = getattr(entry, "provider", entry)
        findings.extend(getattr(provider, "discovery_failures", ()) or ())
    findings.extend(getattr(pipeline, "collisions", ()) or ())
    return findings


def is_strict_collision(record: dict[str, Any]) -> bool:
    """Whether this projection record is a strict collision's.

    The plain record names a survivor and the claimant it displaced. The strict
    one names every claimant and no survivor at all, so its shape is its
    marker — and the plain record never carries ``claimants``, which is what
    keeps the two from being confusable by a truthiness test.
    """
    return "claimants" in record


def collision_projection(app: FunctualizeApp) -> dict[str, list[dict[str, Any]]]:
    """Join typed findings to each final registered claimant by identity.

    The discovery failure payload remains four keys. This in-memory view is
    used only for affected job rows and human notices.

    A strict collision is projected under its canonical name even though it has
    no registered descriptor — neither claimant registered, so there is no
    survivor to join to and no dropped claimant to name. The finding's own
    message already names every definition and its file, and that message is
    what the invocation prints. Requiring a descriptor is what made the strict
    shape unrepresentable here.
    """
    descriptors = {descriptor.name: descriptor for descriptor in app.get_jobs()}
    result: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[str, ...]] = set()
    for finding in _typed_collisions(app):
        detail = getattr(finding, "collision", None)
        if detail is None:
            continue
        name = detail.canonical_name
        claimants = getattr(detail, "claimants", ()) or ()
        if claimants:
            message = str(getattr(finding, "message", "") or "")
            key = (name, "strict", message)
            if key in seen:
                continue
            seen.add(key)
            result.setdefault(name, []).append(
                {
                    "canonical_name": name,
                    "claimants": [
                        {"name": str(claimant), "source_file": str(source)}
                        for claimant, source in claimants
                    ],
                    "message": message,
                }
            )
            continue
        descriptor = descriptors.get(name)
        if descriptor is None:
            continue
        key = (
            name,
            detail.dropped_python_name,
            detail.dropped_source_file,
        )
        if key in seen:
            continue
        seen.add(key)
        result.setdefault(name, []).append(
            {
                "canonical_name": name,
                "dropped_python_name": detail.dropped_python_name,
                "dropped_source_file": detail.dropped_source_file,
                "registered_python_name": descriptor.python_name
                or detail.registered_python_name,
                "registered_source_file": descriptor.source_file
                or detail.registered_source_file,
            }
        )
    for collisions in result.values():
        # Both shapes sort by the same two fields: the strict record has
        # neither, and one list only ever holds one shape, so the fallbacks
        # keep plain ordering byte-identical and give a strict list a stable
        # (message) order.
        collisions.sort(
            key=lambda item: (
                item.get("dropped_source_file", ""),
                item.get("dropped_python_name", ""),
            )
        )
    return result


def strict_collision_messages(app: FunctualizeApp) -> dict[str, str]:
    """The refusal text of every strict collision, keyed by canonical name.

    A name here is declared by a class job and at least one other claimant, so
    nothing is registered under it and the registry has nothing to say about
    it. The one caller is the invocation: it prints this and exits
    ``ExitCode.USAGE``, because the name the user typed is real and the reason
    it cannot run is a contradiction between files rather than a typo.
    """
    return {
        name: record["message"]
        for name, records in collision_projection(app).items()
        for record in records
        if is_strict_collision(record)
    }


def render_collision_notice(path: str, collision: dict[str, str]) -> str:
    """One physical line shared by info, invocation and TUI surfaces."""
    return (
        f"JobNameCollision: {path}: "
        f"{collision['registered_python_name']} "
        f"({collision['registered_source_file']}) runs; "
        f"{collision['dropped_python_name']} "
        f"({collision['dropped_source_file']}) was dropped. "
        "Rename one job."
    )


def collision_notices(app: FunctualizeApp) -> dict[str, list[str]]:
    """Each colliding job's notice lines, keyed by identity.

    The one source for every human surface that warns about a collision -- the
    invocation, group help, the TUI row and pre-flight -- so they cannot word
    or path the same finding differently. A clean job has no entry.

    A strict collision's name is deliberately absent: no claimant is
    registered, so there is no command path to render a survivor notice
    against. Its one surface is :func:`strict_collision_messages`.
    """
    descriptors = {descriptor.name: descriptor for descriptor in app.get_jobs()}
    notices: dict[str, list[str]] = {}
    for name, collisions in collision_projection(app).items():
        descriptor = descriptors.get(name)
        if descriptor is None:
            continue
        lines = [
            render_collision_notice(str(descriptor.command_path), collision)
            for collision in collisions
            if not is_strict_collision(collision)
        ]
        if lines:
            notices[name] = lines
    return notices


def job_catalog(
    app: FunctualizeApp, found: Sequence[JobDescriptor] | None = None
) -> list[dict[str, Any]]:
    """Every discovered job, in the shape a listing needs.

    Deliberately shallow: names, summaries and the few flags that change how a
    job may be called. ``job_detail`` is the deep view.

    A name no claimant registered — a strict collision — is the one row that
    is not a job. It appears anyway, because "your job is not here" is answered
    by showing the name and both definitions, not by omitting it.

    ``found`` is the answer of a tag query. The listing then holds only those
    jobs, with their tags, and no collision rows: such a name has no tags.
    """
    catalog: list[dict[str, Any]] = []
    collisions_by_name = collision_projection(app)
    registered: set[str] = set()
    jobs = app.get_jobs() if found is None else found
    for descriptor in sorted(jobs, key=lambda d: d.name):
        registered.add(descriptor.name)
        entry: dict[str, Any] = {
            "name": descriptor.name,
            "group": descriptor.group,
            "summary": _summary(descriptor),
            "parameters": [f.name for f in descriptor.parameters],
            "requires_tty": bool(getattr(descriptor, "requires_tty", False)),
        }
        if collisions := collisions_by_name.get(descriptor.name):
            entry["collisions"] = collisions
        if found is not None:
            entry["tags"] = _declared_tags(descriptor)
        catalog.append(entry)
    if found is not None:
        return catalog

    # A strict collision's name is a name the user wrote, and the listing is
    # where they look for it. It has no descriptor — neither claimant
    # registered — so it gets a row of its own rather than a detail view: the
    # summary is the fact, and the finding alongside it names both definitions.
    for name in sorted(collisions_by_name):
        if name in registered:
            continue
        strict = [c for c in collisions_by_name[name] if is_strict_collision(c)]
        if not strict:
            continue
        catalog.append(
            {
                "name": name,
                "group": name.rpartition(".")[0] or None,
                "summary": "Name collision: neither definition is registered.",
                "parameters": [],
                "requires_tty": False,
                "collisions": strict,
            }
        )
    catalog.sort(key=lambda entry: entry["name"])
    return catalog


def _declared_tags(descriptor: JobDescriptor) -> list[str]:
    """The job's tags as their authors wrote them: its own, its file's, plugins'."""
    declaration = descriptor.declaration
    return list(declaration.tags) if declaration is not None else []


def job_detail(app: FunctualizeApp, name: str) -> dict[str, Any] | None:
    """One job in full, or None when no job resolves to ``name``.

    Includes the four descriptive fields ``@job`` carries. They survive
    discovery *and* the cache onto ``descriptor.declaration``, and this
    payload — which both the CLI and the MCP tool list render — used to drop
    them. That made the one direction that matters impossible: an agent that
    has found a job could not walk from it to the judgment that explains it.
    """
    from functualize.app.utils import job_input_schema

    descriptors = app.get_jobs()
    try:
        registered_name = resolve_name(name, (d.name for d in descriptors))
    except LookupError:
        return None
    descriptor = next((d for d in descriptors if d.name == registered_name), None)
    if descriptor is None:
        return None

    # A job discovered by convention has no declaration at all. It renders as
    # empty rather than absent, so a consumer never branches on which kind of
    # job it is looking at.
    declaration = getattr(descriptor, "declaration", None)
    fields = descriptor.config_fields or descriptor.parameters
    detail = {
        "name": descriptor.name,
        "group": descriptor.group,
        "summary": _summary(descriptor),
        "docstring": descriptor.docstring,
        "parameters": [_parameter(f) for f in fields],
        "dependencies": list(getattr(descriptor, "dependencies", ()) or ()),
        "requires_tty": bool(getattr(descriptor, "requires_tty", False)),
        "uses_live": bool(getattr(descriptor, "uses_live", False)),
        "source_file": getattr(descriptor, "source_file", None),
        "module_path": getattr(descriptor, "module_path", None),
        "python_name": getattr(descriptor, "python_name", None),
        # `tags` and `examples` are lists, never None -- empty when the job has
        # none, so a consumer need not guard. `extra_description` and
        # `category` are None when unset, matching `JobDeclaration`'s defaults.
        "tags": _declared_tags(descriptor),
        "examples": list(getattr(declaration, "examples", ()) or ()),
        "extra_description": getattr(declaration, "extra_description", None),
        "category": getattr(declaration, "category", None),
        "inputSchema": job_input_schema(
            descriptor,
            group_options_class_names=_group_options_class_names(app),
            group_options=_group_options(app),
        ),
    }
    if collisions := collision_projection(app).get(descriptor.name):
        detail["collisions"] = collisions
    return detail


def _walk_tree(
    nodes: Sequence[Any], path: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], Any]]:
    """Every node in the command tree, depth-first, with its full path."""
    for node in nodes:
        here = (*path, node.name)
        yield here, node
        yield from _walk_tree(node.children(), here)


def _is_runnable(node: Any, has_children: bool) -> bool:
    """Can a caller actually run this node, or is it only a namespace?

    A leaf is runnable. A node with children is runnable only if it accepts
    parameters of its own — ``builtin info`` does (``--json``), ``builtin
    cache`` does not and only prints usage. Publishing a pure namespace as a
    command with an empty schema would tell an agent it can run something that
    exits 2.
    """
    if not has_children:
        return True
    try:
        return bool(node.params())
    except Exception:
        return False


def command_schemas(
    app: FunctualizeApp,
    name: str | None = None,
    *,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    """Input contracts for everything runnable — jobs *and* builtins.

    Walks the one command tree rather than ``app.get_jobs()``, because the
    tree is where this project already decided jobs and builtins are the same
    thing. ``CommandNode``'s own docstring: *"Nothing here distinguishes a job
    from a builtin; that is the point"*, and ``params()`` is *"deliberately the
    existing FieldDescriptor … there is one description of a command's
    parameters and every surface reads it."* Reading ``get_jobs()`` here would
    reinstate the split the convergence work removed, and would leave an agent
    walking ``--help`` for the ~30 builtin subcommands.

    Args:
        app: A booted app.
        name: Restrict to one command, addressed by its dotted path
            (``demo.report``, ``builtin.skills.materialize``).
        kind: Restrict to ``"job"``, ``"plugin"`` or ``"builtin"``.

    The entry shape keeps the MCP tool fields (``name`` / ``description`` /
    ``inputSchema``) so agent tooling reads it unchanged, and adds two:

    ``kind``
        ``"job"``, ``"plugin"`` or ``"builtin"`` — the filter an MCP surface
        applies. ``"plugin"`` is a command a plugin registered, reachable as
        ``func <namespace> <command>``; it is neither first-party nor a job, and
        collapsing it into either would misdescribe what running it does.
    ``path``
        The segments to type, as an array. Structured over opaque: a dotted
        string would have to be re-split, and the split is not obvious for a
        job whose group contains a dot-free name.
    """
    from functualize.app.commands import build_command_tree, command_kind

    entries: list[dict[str, Any]] = []
    for path, node in _walk_tree(build_command_tree(app)):
        if not _is_runnable(node, bool(node.children())):
            continue

        # Asked of the node, not derived from `path[0]`. The path test could
        # only ever answer "builtin or not", so once plugin commands entered
        # the tree it labelled `func mcp serve` a job -- telling an agent that
        # filters on `--kind job` to run something the job registry has never
        # heard of.
        entry_kind = command_kind(node)
        if kind is not None and entry_kind != kind:
            continue

        dotted = ".".join(path)
        if name is not None and dotted != name:
            continue

        entries.append(
            {
                "name": dotted,
                "kind": entry_kind,
                "path": list(path),
                "description": node.help_text or "",
                "inputSchema": _node_schema(app, entry_kind, dotted, node),
            }
        )

    _order = {"job": 0, "plugin": 1, "builtin": 2}
    return sorted(entries, key=lambda e: (_order.get(e["kind"], 3), e["name"]))


def install_facts(*, include_manifest: bool) -> dict[str, Any]:
    """How this ``func`` was installed, for the ``info`` document.

    Nested under an ``install`` key rather than flattened, because the top
    level already carries an unrelated notion of "mode": ``builtin info``
    prints a ``Mode:`` line for *state storage*, whose value can also be the
    word ``standalone`` — meaning "no project directory found", not "the
    pre-baked binary". Two sibling keys spelled ``mode`` in one document would
    be indistinguishable to a parser.

    ``include_manifest`` is False for the overview and True for ``info all``:
    reading the registry is cheap (~39us), but the overview is a summary and a
    list of every installation on the machine is not part of it.
    """
    from functualize.app.packaging import detect_from_process

    try:
        detection = detect_from_process()
    except Exception:  # noqa: BLE001 - never break `info` over a detail
        return {"mode": None, "owning_distribution": None}

    facts: dict[str, Any] = {
        "mode": detection.mode.value,
        "owning_distribution": detection.owning_distribution,
    }
    if not include_manifest:
        return facts

    try:
        from functualize._cli import manifest as _manifest
        from functualize.app.utils import resolve_user_config_dir

        path = _manifest.manifest_path(resolve_user_config_dir())
        registry = _manifest.load(path)
        stale = sum(
            1 for r in registry.installations if not Path(r.binary_path).exists()
        )
        facts["manifest"] = {
            "path": str(path),
            "installations": len(registry.installations),
            "stale": stale,
        }
    except Exception:  # noqa: BLE001 - an unreadable registry is not an error
        facts["manifest"] = None
    return facts


def discovery_failures(app: FunctualizeApp) -> list[dict[str, str]]:
    """Modules discovery could not parse or import, as report payloads.

    Read from the providers themselves rather than from a field on the app,
    because that is where the answer is *current*: discovery is lazy, so the
    scan behind a given set of descriptors may not have happened at boot. A
    field set during boot would report an empty list for a tree whose failures
    had not been found yet.

    Reached by attribute access, not by import. ``_cli`` may not import
    ``_discovery`` (constitution), and B5 is explicitly not allowed to add
    public API -- that belongs to the sibling feature ``third-party-host-seams``,
    which is where a host-facing seam for this would go if one is wanted. The
    same shape as the existing ``_group_options`` read a few lines above.

    Providers that do not scan -- ``StaticProvider``, anything a plugin adds --
    have no such attribute and contribute nothing.
    """
    pipeline = getattr(app, "_resolution_pipeline", None)
    entries = getattr(pipeline, "_providers", ()) or ()
    failures: list[dict[str, str]] = []
    for entry in entries:
        provider = getattr(entry, "provider", entry)
        for failure in getattr(provider, "discovery_failures", ()) or ():
            with contextlib.suppress(Exception):
                failures.append(failure.as_dict())
    # FileSource parses job config documents while the resolution chain is
    # built, outside a provider's discovery collection scope. Its reserved
    # section findings still belong on this same diagnostic channel.
    chain = getattr(app, "_resolution_chain", None)
    for source in getattr(chain, "sources", ()) or ():
        for failure in getattr(source, "discovery_failures", ()) or ():
            with contextlib.suppress(Exception):
                payload = failure.as_dict()
                if payload not in failures:
                    failures.append(payload)
    # Job-name collisions the pipeline resolved. A provider assembled by hand
    # -- `StaticProvider`, a plugin's own -- has no `discovery_failures` to
    # report through, so a collision between two such jobs surfaces only here.
    # Same attribute-access read as above: `_cli` may not import `_discovery`.
    # Jobs whose dependencies could not be resolved. Same reasoning as the
    # collisions above: the job the user wrote is not in the CLI, so it belongs
    # in the one list that answers "why is my job missing?".
    for unsatisfiable in getattr(app, "_unsatisfiable_jobs", ()) or ():
        with contextlib.suppress(Exception):
            payload = unsatisfiable.as_dict()
            if payload not in failures:
                failures.append(payload)

    for collision in getattr(pipeline, "collisions", ()) or ():
        with contextlib.suppress(Exception):
            payload = collision.as_dict()
            if payload not in failures:
                failures.append(payload)
    return failures


def full_report(app: FunctualizeApp, cli_config: Any = None) -> dict[str, Any]:
    """Everything ``info`` knows, as one document.

    What an agent should fetch once at the start of a session instead of
    running four commands and parsing three prose formats.
    """
    from functualize import __version__
    from functualize._cli.data.config_vocabulary import unknown_keys_in_layers
    from functualize._cli.skills import list_skills, resolve_skills_locations

    report: dict[str, Any] = {
        "functualize": __version__,
        "environment": {
            "name": app.configuration.active_environment(),
            "source": getattr(app.configuration.environment_source(), "value", None),
        },
        # A strict collision's name has a catalog row but no job: nothing is
        # registered under it, so `job_detail` answers None and there is no
        # honest detail to carry. `discovery_failures` is where that name is
        # explained, with both definitions and both files.
        "jobs": [
            detail
            for entry in job_catalog(app)
            if (detail := job_detail(app, entry["name"])) is not None
        ],
    }

    # After the jobs key, deliberately: building it is what forces the scan
    # under a lazy boot, and the failures only exist once something has tried
    # to read the tree.
    #
    # Always present, `[]` when there are none, so a consumer never has to
    # guard for the key -- the same rule the `config` block below follows.
    report["discovery_failures"] = discovery_failures(app)

    # Always present, even with no store to read. This is a document an agent
    # parses, so its *shape* must not depend on which entry point produced it:
    # a project's own `main.py` builds no CLI settings store, and omitting the
    # key there means every consumer needs a branch for "which surface am I
    # talking to" — the drift ADR-010 exists to prevent.
    anchor = getattr(cli_config, "anchor", None)
    unknown_keys = unknown_keys_in_layers(app.settings.layers, app.settings_schema)
    report["config"] = {
        "anchor": str(anchor) if anchor is not None else None,
        "import_libs": [str(p) for p in getattr(cli_config, "import_libs", ()) or ()],
        "dotenv": bool(getattr(cli_config, "dotenv", False)),
        "output": getattr(cli_config, "output", None),
        "unknown_keys": [
            {
                "file": str(finding.file),
                "key": finding.key,
                "suggestion": finding.suggestion,
            }
            for finding in unknown_keys
        ],
    }

    report["install"] = install_facts(include_manifest=True)

    # A **list**, one entry per hosting distribution, and always present --
    # `[]` when there are none, following the same rule as
    # `discovery_failures` and `config` above. It was a single object or
    # `null` until `third-party-host-seams`/4.2; a third-party distribution can
    # now host its own skills, and an object could only ever describe core's.
    #
    # Each entry carries its *own* distribution and version rather than
    # functualize's, which is the whole point of stamping per source: a skill
    # read from a host's directory belongs to that host's release.
    report["skills"] = [
        {
            "path": str(location.path),
            "origin": location.origin,
            "distribution": location.distribution,
            "version": location.version,
            "names": [s.name for s in list_skills(location.path)],
        }
        for location in resolve_skills_locations()
    ]

    return report


def with_tags(row: str, tags: Sequence[str]) -> str:
    """A row of a listing, with the tags of what it describes at the end.

    A tag may hold any text, so a line break or an escape sequence in one is
    shown, not sent to the terminal.
    """
    if not tags:
        return row
    shown = " ".join(tags)
    if not shown.isprintable():
        shown = "".join(c if c.isprintable() else repr(c)[1:-1] for c in shown)
    return f"{row}  {shown}"


def render_catalog_text(catalog: list[dict[str, Any]]) -> list[str]:
    """The catalog as aligned columns — no box drawing, safe through a pipe."""
    from functualize.types import CommandPath

    if not catalog:
        return ["No jobs discovered."]

    width = max(len(entry["name"]) for entry in catalog)
    lines = []
    for entry in catalog:
        summary = entry["summary"]
        marker = "  [tty]" if entry["requires_tty"] else ""
        row = f"{entry['name']:<{width}}  {summary}{marker}".rstrip()
        lines.append(with_tags(row, entry.get("tags", ())))
        if collisions := entry.get("collisions"):
            path = str(CommandPath.of(entry.get("group"), entry["name"]))
            lines.extend(
                f"  {collision['message']}"
                if is_strict_collision(collision)
                else f"  {render_collision_notice(path, collision)}"
                for collision in collisions
            )
    return lines


def render_report_text(report: dict[str, Any]) -> list[str]:
    """The full report as plain key/value lines.

    The ``plain`` rendering of ``func builtin info``: the same facts the rich
    panels carry, minus the 300-odd box-drawing characters that made the
    piped output unparseable.
    """
    lines = [f"functualize {report['functualize']}"]

    environment = report.get("environment") or {}
    source = environment.get("source") or "default"
    lines.append(f"environment: {environment.get('name')} ({source})")

    install = report.get("install") or {}
    if install:
        # `Install mode:`, never `Mode:` — the Runtime State section already
        # prints a `Mode:` line for state storage whose value can also read
        # `standalone`, meaning something entirely different.
        lines.append(f"install mode: {install.get('mode')}")
        lines.append(f"owned by: {install.get('owning_distribution')}")
        manifest = install.get("manifest")
        if manifest:
            lines.append(
                f"installations: {manifest.get('installations')} registered, "
                f"{manifest.get('stale')} stale"
            )

    config = report.get("config") or {}
    if config:
        lines.append(f"anchor: {config.get('anchor')}")
        lines.append(f"dotenv: {config.get('dotenv')}")
        import_libs = config.get("import_libs") or []
        lines.append(
            f"import_libs: {', '.join(import_libs) if import_libs else '(none)'}"
        )

    skills = report.get("skills") or []
    if skills:
        for entry in skills:
            stamp = entry.get("distribution") or "?"
            if entry.get("version"):
                stamp = f"{stamp} {entry['version']}"
            lines.append(f"skills: {entry['path']} ({stamp}, {entry['origin']})")
    else:
        lines.append("skills: (none found)")

    # Before the job list, not after: this is the explanation for a job list
    # that looks shorter than it should, and an explanation printed below the
    # thing it explains gets scrolled past.
    failures = report.get("discovery_failures") or []
    if failures:
        lines.append("")
        lines.append(f"discovery failures ({len(failures)}):")
        for failure in failures:
            lines.append(f"  {failure['path']}")
            lines.append(f"    {failure['error_type']}: {failure['message']}")

    jobs = report.get("jobs") or []
    lines.append("")
    lines.append(f"jobs ({len(jobs)}):")
    catalog = [
        {
            "name": job["name"],
            "group": job.get("group"),
            "summary": job["summary"],
            "requires_tty": job["requires_tty"],
            "collisions": job.get("collisions", []),
        }
        for job in jobs
        if job is not None
    ]
    lines.extend(f"  {line}" for line in render_catalog_text(catalog))
    return lines


#: ``DiscoveryFailure.error_type`` → what actually happened to the file, for the
#: attributed note below. A missing entry means "failed to load", which is the
#: right default: the error types not listed here *are* import and parse
#: failures, and they are the majority.
_WHAT_HAPPENED: dict[str, str] = {
    "GroupOptionsConflictError": (
        "was dropped because it contests a group's flags with another file"
    ),
}


def explain_missing_job(
    job_name: str, app: Any, _failures: list[dict[str, str]] | None = None
) -> str | None:
    """Why a typed name is not a command, when discovery can say.

    The user's model is "my job is broken"; the CLI's answer was "it never
    existed". When a source failed to load, the job it defines is missing for
    a reason the CLI already knows and was not saying.

    Attribution reads the failed file's **source** and never imports it —
    importing is the thing that failed, and doing it again on an error path
    would run half a module's side effects to produce a hint. `ast.parse` sees
    top-level definitions, which is the case that matters. A file whose own
    body is what raised still parses, so it is still attributable.

    Returns None when nothing failed, so a plain typo's output is unchanged.
    """
    import ast
    from pathlib import Path

    from functualize.app.utils import normalize_name

    if _failures is not None:
        failures = _failures
    else:
        try:
            failures = discovery_failures(app)
        except Exception:  # pragma: no cover - a hint must not replace the error
            return None
    if not failures:
        return None

    wanted = normalize_name(job_name) or job_name
    for failure in failures:
        path = failure.get("path") or ""
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            # A file that will not parse cannot be attributed from, which is
            # itself fine: the generic note below still fires.
            continue
        defined = {
            normalize_name(node.name) or node.name
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and not node.name.startswith("_")
        }
        if wanted in defined:
            # The generic note below is careful not to say "failed to load",
            # because three kinds share this list and only one is a load
            # failure. The attributed note was not, and it is the one a reader
            # acts on: a group-options conflict sent them looking for an import
            # error in a file that had imported perfectly (adj M4, D-4). Say
            # what happened to the file, per kind.
            what_happened = _WHAT_HAPPENED.get(
                failure.get("error_type") or "", "failed to load"
            )
            return (
                f"  {Path(path).name} {what_happened}, so the job it defines "
                f"is missing:\n    {failure.get('message') or ''}"
            )

    # Deliberately not "failed to load": three kinds share this list — a
    # source that would not parse or import, two functions colliding on one
    # job name, and a job whose parameters cannot be satisfied. Only the first
    # is a load failure, and naming the wrong one sends the reader to the
    # wrong file.
    count = len(failures)
    plural = "" if count == 1 else "s"
    return (
        f"  ({count} discovery problem{plural} found — "
        f"run 'func builtin info' for details)"
    )


def _node_schema(
    app: FunctualizeApp, kind: str, name: str, node: Any
) -> dict[str, Any]:
    """A command node's input schema: a job's through ``job_input_schema``.

    A job publishes exactly what MCP publishes for it, group options merged by
    the same function (6.1, F-13). A plugin or builtin node has no job
    descriptor, so its params render directly.
    """
    from functualize.app.utils import input_schema, job_input_schema

    descriptor = app.get_job(name) if kind == "job" else None
    if descriptor is None:
        return input_schema(node.params())
    return job_input_schema(
        descriptor,
        group_options_class_names=_group_options_class_names(app),
        group_options=_group_options(app),
    )
