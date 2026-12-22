"""Completion data extraction — the word lists, with no shell in sight (T44a).

`func` warm boot is ~375–520ms; a completion that boots the app on every TAB is
unusable. So completion is the direnv model: boot **once**, at generation time,
bake the answers into a static shell script (T44b), and put zero Python in the
TAB path. This module is the "boot once and read the answers" half — pure data,
no shell emission, independently testable.

Everything here is extracted from the app's own in-memory state through the
**same** primitives every other surface uses: the namespace trie for the
group/job structure and group-option inheritance (`build_group_trie`,
`group_options_on_path`), and the job descriptors for a job's own flags. That
reuse is the point. Shell completion is a *settable* surface — a place a field
name is shown — and the five leaks this feature already shipped were all one
surface disagreeing with another about what a field *is*. If completion
computed its own idea of "which flags does this job have", it would be the sixth.
`tests/group_options/test_surface_parity.py` has a probe that fails if it drifts.

The partition falls out for free: a job's own flags come from
`descriptor.config_fields`, which already excludes the `GroupOptions` injection
parameter (it is never chosen as the config class, see `_discovery/sync.py`), and
the group's flags come from the trie's inheritance walk. So an injection point
(`opts: DeployOptions`) appears in neither — exactly as it must.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

__all__ = ["CompletionData", "extract_completion_data"]


def _normalize_field(fd: Any) -> Any:
    contract = getattr(fd, "contract", None)
    if (
        contract is not None
        and contract.json_schema is None
        and contract.shape is not None
        and contract.verdict.value not in ("injected", "rejected_discovery")
    ):
        return replace(fd, contract=replace(contract, json_schema={"type": "string"}))
    return fd


@dataclass(frozen=True)
class CompletionData:
    """The word lists a static completion script needs.

    Attributes:
        command_tree: Space-joined command path → the words that may follow it.
            ``""`` is the top level (groups + jobs + ``builtin``); ``"deploy"``
            → its children and, if it is also runnable, its flags; a leaf job →
            its flags. Keyed by the space-separated spelling the shell matches
            against, not the dotted canonical name, so a script can look up
            ``$words`` directly.
        flag_choices: Space-joined job path → ``{flag: [choice, …]}`` for
            enum-valued flags, so ``--env <TAB>`` can offer ``dev prod`` rather
            than nothing.
    """

    command_tree: dict[str, list[str]] = field(default_factory=dict)
    flag_choices: dict[str, dict[str, list[str]]] = field(default_factory=dict)

    def paths(self) -> list[str]:
        """Every command path with completions, sorted — for a stable script."""
        return sorted(self.command_tree)


def _flag_opts(fields: list[Any]) -> list[str]:
    """The canonical ``--long`` / ``-s`` spellings a set of fields contributes.

    Derived from the shared effective-inputs grammar with zero Click object
    construction (K5). Hidden options are omitted.
    """
    from functualize.app.utils import JobDescriptor, build_effective_contract

    norm = [_normalize_field(f) for f in fields]
    contract = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=norm), {}
    )
    opts: list[str] = []
    for item in contract.inputs:
        cli = item.contract.cli if item.contract else None
        if cli is not None and cli.hidden:
            continue
        for opt in item.spellings:
            if opt.startswith("-"):
                opts.append(opt)
    return opts


def _field_choices(fields: list[Any]) -> dict[str, list[str]]:
    """``{--flag: [choice, …]}`` for choice-valued fields in ``fields`` (K5)."""
    from functualize.app.utils import JobDescriptor, build_effective_contract

    norm = [_normalize_field(f) for f in fields]
    by_name = {f.name: f for f in norm}
    contract = build_effective_contract(
        JobDescriptor(name="job", group=None, parameters=norm), {}
    )
    choices: dict[str, list[str]] = {}
    for item in contract.inputs:
        cli = item.contract.cli if item.contract else None
        if cli is not None and cli.hidden:
            continue
        sh = item.contract.shape if item.contract else None
        enum_vals = sh.enum_values if sh is not None and sh.enum_values else ()
        if not enum_vals:
            raw_field = by_name.get(item.key)
            enum_vals = tuple(getattr(raw_field, "choices", None) or ())
        if not enum_vals:
            continue
        long_opts = [o for o in item.spellings if o.startswith("--")]
        if long_opts:
            choices[long_opts[0]] = [str(c) for c in enum_vals]
    return choices


def _builtin_structure() -> tuple[list[str], dict[str, list[str]]]:
    """``builtin``'s children and each child's subcommands, from the registry.

    Read from ``BUILTIN_COMMANDS`` rather than the trie: the trie seeds the
    ``builtin`` node but not the two-level subcommand shape (``cache show``),
    and the registry is the single source of truth for that shape anyway (a
    test already pins the derived lists to it).
    """
    from functualize._cli.builtins import BUILTIN_COMMANDS

    children = [c.name for c in BUILTIN_COMMANDS]
    subcommands = {
        c.name: [name for name, _ in c.subcommands]
        for c in BUILTIN_COMMANDS
        if c.subcommands
    }
    return children, subcommands


def extract_completion_data(func_app: Any) -> CompletionData:
    """Extract the completion word lists from a **booted** app (T44a).

    The app must already be booted (its jobs discovered) — this is called once,
    from ``func builtin shell-init``, which the CLI boots for exactly this. It
    imports no job module and runs nothing: everything comes from descriptors
    and the trie.
    """
    from pathlib import Path

    from functualize.app.commands import unshadowed_plugin_commands
    from functualize.app.utils import (
        build_group_trie,
        discovery_hash_for,
        project_command_metadata,
        read_command_projections_from_cache,
        read_group_options_from_cache,
        resolve_cache_path,
    )

    jobs = func_app.get_jobs()
    cache_path = resolve_cache_path(Path.cwd())
    d_hash = discovery_hash_for(func_app)
    specs = (
        read_group_options_from_cache(
            cache_path,
            discovery_hash=d_hash,
        )
        or None
    )
    projections = read_command_projections_from_cache(
        cache_path,
        discovery_hash=d_hash,
    )
    if projections is None or {j.name for j in jobs} != set(projections):
        projections = project_command_metadata(jobs, specs or {})

    plugin_rows = [
        (getattr(cmd, "namespace", None), cmd.name)
        for cmd in unshadowed_plugin_commands(func_app)
    ]
    trie = build_group_trie(
        [(j.group, j.name, "job") for j in jobs],
        plugin_rows,
        group_options=specs,
    )

    by_name = {j.name: j for j in jobs}

    command_tree: dict[str, list[str]] = {}
    flag_choices: dict[str, dict[str, list[str]]] = {}

    def job_flags(dotted: str, segments: list[str]) -> list[str]:
        """A job's flags from its admitted grammar projection (K5)."""
        proj = projections.get(dotted)
        if proj is not None:
            opts = [s for opt in proj.options for s in opt.spellings]
            choices = {k: list(v) for k, v in proj.flag_choices.items()}
        else:
            descriptor = by_name.get(dotted)
            own = (
                list(getattr(descriptor, "config_fields", []) or [])
                if descriptor
                else []
            )
            opts = _flag_opts(own)
            choices = _field_choices(own)
            if len(segments) >= 2 and trie is not None:
                for spec in trie.group_options_on_path(segments[:-1]):
                    opts.extend(_flag_opts(spec.fields))
                    choices.update(_field_choices(spec.fields))
        if choices:
            flag_choices[" ".join(segments)] = choices
        return opts

    def walk(node: Any, segments: list[str]) -> None:
        from functualize.app.utils import NodeKind

        path_key = " ".join(segments)
        child_segments = sorted(node.children)
        words: list[str] = list(child_segments)

        # A runnable node also offers its flags after it. The `builtin` subtree
        # is handled separately (its shape is two-level and registry-owned), so
        # it is not recursed into here.
        if node.kind is not NodeKind.BUILTIN and node.payload is not None:
            words.extend(job_flags(node.payload, segments))

        if words:
            command_tree[path_key] = _dedupe(words)

        for child in node.children.values():
            if child.kind is NodeKind.BUILTIN:
                continue
            walk(child, [*segments, child.segment])

    walk(trie.root, [])

    # Builtin subtree, from the registry.
    builtin_children, builtin_subs = _builtin_structure()
    top = command_tree.get("", [])
    command_tree[""] = _dedupe([*top, "builtin"])
    command_tree["builtin"] = builtin_children
    for child, subs in builtin_subs.items():
        command_tree[f"builtin {child}"] = subs

    return CompletionData(command_tree=command_tree, flag_choices=flag_choices)


def _dedupe(words: list[str]) -> list[str]:
    """Order-preserving de-duplication, so a stable list reads predictably."""
    return list(dict.fromkeys(words))
