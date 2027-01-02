"""Protocol definitions for the functualize shared vocabulary.

Contains all protocol (interface) definitions that establish contracts
between layers. Zero imports from any _-prefixed internal package
(except _types itself for type references). Only stdlib imports.

Protocols defined here:
- JobProvider: Sources of job descriptors
- AdapterPlugin: Delivery surface adapters
- PluginWithShutdown: Plugins requiring cleanup on shutdown
- Source: Configuration value sources
- FormatProvider: Configuration file format plugins
- JobTransform: Job descriptor interceptors/modifiers
- ModulePreFilter: Pre-import discovery predicates
- VaultKeyProvider: Where the local secrets vault's key comes from
- Vault: The job-facing explicit group secret read
- VaultReaderFactory: How the engine obtains a ``Vault`` for one invocation
- EngineHost: What the execution engine needs from outside itself
- AgentStepExecutor: Runs a workflow step by delegating it to an agent
- StoreSubstrate: Where functualize keeps its own bookkeeping

The agent step port carries its own payload vocabulary — ``AgentCapability``
(what an executor promises it can enforce), ``AgentStepContext`` (what it is
given) and ``AgentStepResult`` (what it returns). Those three live here rather
than in a module of their own because the port is their only consumer, and an
implementation that imports the Protocol needs the other three names at the
same moment.

The store substrate port likewise carries ``Stored`` — a document and the
revision it was read at, which travel together because compare-and-swap
cannot work if they can disagree.

Re-exported from functualize._types.interactivity:
- Surface: renders a job's events
- PromptCollector: answers a job's prompts
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NewType,
    Protocol,
    runtime_checkable,
)

from functualize._types.enums import KeyAvailability
from functualize._types.interactivity import (
    InputNotAvailable,
    PromptChoice,
    PromptCollector,
    PromptIntent,
    PromptRequest,
    PromptResponse,
    PromptSeverity,
    Surface,
)

if TYPE_CHECKING:
    from pathlib import Path

    from functualize._types.descriptors import JobDescriptor, RegisteredJob
    from functualize._types.host import PluginHost
    from functualize._types.parameter_contract import ParameterContract
    from functualize._types.redaction import Secret
    from functualize._types.run_request import RunRequest
    from functualize._types.workflow import Notification

# `PluginHost` is deferred to break a declaration cycle inside this package, not
# to dodge a layer rule: `_types/host.py` names `StoreSubstrate` from here, and
# the two ports are peers. Both sides are `TYPE_CHECKING`, so there is no
# runtime import either way.


@runtime_checkable
class JobProvider(Protocol):
    """Protocol for job descriptor sources.

    Implementations provide job descriptors from various sources
    (filesystem scan, entry points, static definitions, etc.).

    Note on workflows: the cached ``JobDescriptor.workflow`` shape is populated
    only by directory discovery, which projects it via the internal
    ``workflow_shape_of``. A provider building descriptors by hand leaves it
    ``None`` and has no public way to set it — deliberately, to keep the cache
    projection one-sided. Consumers that need a provider-declared workflow's
    topology read it live from ``descriptor.function.__functualize_workflow__``
    when the cached shape is absent (e.g. the MCP ``WorkflowToolProvider``);
    providers do not populate the field.
    """

    def list_jobs(self) -> Sequence[JobDescriptor]:
        """Return all job descriptors from this source."""
        ...

    def get_job(self, name: str) -> JobDescriptor | None:
        """Retrieve a specific job by name. None if not found."""
        ...


@runtime_checkable
class AdapterPlugin(Protocol):
    """Protocol for delivery surface adapters.

    Adapters decouple delivery surfaces (CLI, HTTP, Lambda, MCP) from
    the application kernel. Each adapter implements a setup/run/shutdown
    lifecycle.
    """

    name: str
    version: str
    description: str
    adapter_type: str  # "cli", "http", "lambda", "mcp"

    def __call__(self, app: PluginHost) -> None:
        """Setup phase — called during boot to wire the adapter.

        ``app: PluginHost`` since `plugin-host-protocol`/T9, replacing ``Any``.
        This is the framework's own front door: an adapter is the thing the
        kernel hands itself to, so if any signature in the repository should
        name what it is being handed, it is this one.

        **Widening, not narrowing.** An adapter that declares
        ``app: FunctualizeApp`` no longer satisfies this protocol — a parameter
        type is contravariant, so an implementation must accept *at least* what
        the protocol promises to pass, and ``FunctualizeApp`` is one
        ``PluginHost`` rather than any. The four concrete adapters that did
        were widened by T10.
        """
        ...

    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Universal entrypoint with platform-specific signatures."""
        ...

    def shutdown(self) -> None:
        """Graceful shutdown. No-op if not needed."""
        ...


@runtime_checkable
class PluginWithShutdown(Protocol):
    """Protocol for plugins requiring cleanup on application shutdown.

    Plugins satisfying this protocol will have on_shutdown called in
    reverse loading order when the application completes execution.
    """

    def on_shutdown(self, app: PluginHost) -> None:
        """Called during application shutdown for resource cleanup.

        Args:
            app: The host being shut down, as the plugin port rather than
                ``Any`` (`plugin-host-protocol`/T9). A shutdown handler that
                reaches past these eleven members is reaching into an
                application that is already tearing itself down.
        """
        ...


@runtime_checkable
class Source(Protocol):
    """Protocol for configuration value sources in the Resolution Chain.

    Each source represents one origin of configuration values (CLI args,
    environment variables, remote providers, file-based config, defaults).

    ``scope`` says whether the section names a **group** or a **job**. Most
    sources ignore it — a file section or a default is spelled the same either
    way — but the two sources whose *lookup spelling* depends on it (the
    vault's storage identity, the environment's ``GROUP__FIELD`` form) read it.
    Every implementation must accept it, so a scope-blind source is a
    compile-time visible deviation rather than a silent one.
    """

    @property
    def source_type(self) -> str:
        """Source type identifier (e.g., 'cli', 'env', 'remote', 'file', 'default')."""
        ...

    @property
    def source_id(self) -> str:
        """Source identifier (e.g., file path, provider name, 'environ')."""
        ...

    def get(
        self,
        key: str,
        section: str | None = None,
        *,
        scope: Literal["group", "job"] = "job",
    ) -> Any | None:
        """Retrieve a value for the given key.

        Args:
            key: The configuration key name.
            section: Optional section/namespace.
            scope: Whether ``section`` names a group or a job.

        Returns:
            The value if found, None if not present in this source.
        """
        ...

    def has(
        self,
        key: str,
        section: str | None = None,
        *,
        scope: Literal["group", "job"] = "job",
    ) -> bool:
        """Check if this source can provide a value for the key."""
        ...

    def keys(self, section: str, *, scope: Literal["group", "job"] = "job") -> set[str]:
        """Return all keys available for the given section.

        Args:
            section: The section/namespace to query.
            scope: Whether ``section`` names a group or a job.

        Returns:
            Set of key names this source can provide for the section.
        """
        ...


@runtime_checkable
class FormatProvider(Protocol):
    """Protocol for configuration file format plugins.

    Implementations parse configuration files into normalized dictionaries
    and serialize dictionaries back to formatted strings.
    """

    def extensions(self) -> list[str]:
        """Return file extensions this provider handles (e.g., ['.toml']).

        Each extension MUST include the leading dot.
        """
        ...

    def parse(self, path: str) -> dict[str, Any]:
        """Parse a configuration file and return a normalized dictionary.

        Args:
            path: Absolute path to the configuration file.

        Returns:
            Normalized dict with primitive values, lists, or nested dicts.
        """
        ...

    def serialize(self, data: dict[str, Any]) -> str:
        """Serialize a configuration dictionary to the provider's format.

        Args:
            data: Configuration dictionary to serialize.

        Returns:
            Formatted string representation.
        """
        ...


@runtime_checkable
class ModulePreFilter(Protocol):
    """Decide whether a module is worth importing, without importing it.

    Discovery reads a candidate file's AST before executing it, and a filter
    answers from that alone. The built-in filters
    (``_primitives/pre_filter.py``) express the ``require_*`` settings; a host
    whose jobs are, say, methods on classes cannot express itself in any of
    those and supplies its own.

    Implementations satisfy this structurally -- there is nothing to inherit,
    and ``_primitives`` does not import this module's package upward.

    ``fingerprint()`` is not decorative. The discovery cache persists
    *negative* pre-filter decisions and replays them, trusting them only while
    the discovery fingerprint matches. A caller-supplied predicate cannot join
    that hash by identity: ``_normalize_discovery_value`` renders an unknown
    value with ``str()``, and ``str()`` of a function carries its address, so
    the digest would differ on every boot and invalidate the cache on every
    run. Omitting it instead reproduces the X1-X4 replay defect that
    ``CACHE_VERSION`` 15->16->17 and ADR-010/ADR-011 exist to close. A stable,
    caller-declared string is the only option that keeps the cache both warm
    and correct.
    """

    def should_import(self, source_file: Path) -> bool:
        """Return whether this module should be imported for discovery."""
        ...

    def fingerprint(self) -> str:
        """Stable identity of this filter's logic, for cache invalidation.

        Must be identical across processes for identical behaviour, and must
        change when the predicate's behaviour changes. A host that forgets to
        bump it gets a stale cache -- the same contract as any cache key, and
        the same failure the ``require_*`` fields already have when a config
        is edited without invalidation.
        """
        ...


@runtime_checkable
class JobTransform(Protocol):
    """Protocol for intercepting and modifying job descriptors.

    Implementations transform job descriptors as they flow from providers
    to the registry.
    """

    def transform_list(self, jobs: Sequence[JobDescriptor]) -> Sequence[JobDescriptor]:
        """Transform a list of job descriptors."""
        ...

    def transform_get(
        self, name: str, descriptor: JobDescriptor | None
    ) -> JobDescriptor | None:
        """Transform a single job descriptor lookup."""
        ...


@runtime_checkable
class VaultKeyProvider(Protocol):
    """Protocol for supplying the key that opens the local secrets vault.

    The vault caches values synced from remote providers (AWS Secrets Manager,
    Bitwarden, …) so that jobs resolve configuration without touching the
    network. It is encrypted at rest; this protocol is *where the key comes
    from*, and it is a seam rather than a fixed source so that an OS keychain,
    a cloud KMS, a password manager or a hosted control plane are all the same
    shape (ADR-016).

    Two implementations ship: an environment-variable provider and an OS
    keychain provider.

    **Reading the key is not gated on a terminal, and never prompts.** A run
    that needs the key consults providers whether or not stdin and stdout are
    TTYs, so :meth:`get_key` must answer silently: return the key, return
    None, or raise a typed locked/unavailable error — promptly, and without
    ever asking a keyring to unlock. A run must never create an unlock prompt,
    because a prompt the client later abandons (a deadline, Ctrl-C, an agent
    killing its child) can crash the keyring daemon and re-lock every keyring
    the user has. Unlocking is a separate, explicit capability:
    :class:`VaultKeyUnlocker`.

    The terminal rule survives only for providers that need a person *at this
    terminal*: a provider whose :meth:`interactive` is True is still consulted
    only on a real TTY, so an unattended run cannot block forever on a prompt
    nobody can answer.
    """

    def identifier(self) -> str:
        """Return the short provider name, e.g. 'env' or 'keychain'."""
        ...

    def interactive(self) -> bool:
        """Whether obtaining the key **requires a person at a terminal**.

        True means the provider can only work through a prompt a pipe cannot
        answer; such a provider is consulted only on a real TTY. A provider
        backed by an OS keyring returns False: its :meth:`get_key` reads
        silently, and unlocking it is :class:`VaultKeyUnlocker`'s job, done
        only when a person asks for it.
        """
        ...

    def is_available(self) -> bool:
        """Whether this provider can supply a key in this environment.

        Reports capability, not success: a keychain provider returns False
        where no keyring exists, rather than raising when asked for a key.
        """
        ...

    def get_key(self, project_id: str) -> bytes | None:
        """Return the 32-byte key for a project's vault, or None.

        Args:
            project_id: The project identity the vault is scoped to. Vaults are
                per-project, so a provider may hold a distinct key per project.

        Returns:
            Exactly 32 bytes, or None when this provider has no key to offer.
            Returning None is normal and lets resolution continue; it is not an
            error.

        **Must not prompt, and must return promptly.** A locked backend is
        reported by raising a typed locked error (or returning None), never
        by asking it to unlock: the caller may be a pipe, an agent or a cron
        job, and nobody there can answer a dialog.
        """
        ...


@runtime_checkable
class VaultKeyInitializer(VaultKeyProvider, Protocol):
    """A key provider that can also *create* the key, not only read it.

    Separate from :class:`VaultKeyProvider` rather than a method added to it,
    because widening that protocol would retroactively invalidate every
    structural implementation that satisfies it today — read-only providers are
    valid providers and must stay so. A provider opts in by having the method;
    nothing registers, and nothing inherits.

    ``func builtin vault init`` looks for this capability. A provider that
    lacks it is not an error: the environment provider cannot create anything,
    because only the operator can set an environment variable, and `init`
    refuses with instructions rather than pretending otherwise.

    **Key scope is this provider's choice, and both shipped providers choose
    user-scope.** `project_id` is carried here for symmetry with
    :meth:`VaultKeyProvider.get_key` and so a third-party KMS or hosted
    provider *can* hold one key per project — but the environment provider
    ignores it (one variable, many projects) and the keychain provider matches
    it deliberately. Isolation between projects comes from the separate vault
    files, not from separate keys. A seam whose two implementations disagreed
    about scope meant that *which* scope applied depended on whether an
    environment variable happened to be exported.
    """

    def initialize_key(self, project_id: str) -> bytes:
        """Return the existing key, or create, persist, and return one.

            Args:
                project_id: Carried for providers that scope per project. Both
                    shipped implementations ignore it; see the class docstring.

            Returns:
                Exactly ``KEY_BYTES`` bytes. Idempotent: a second call returns what
                the first one persisted, never a fresh key — a provider that
                generated a new key each time would silently strand every value
                already written under the old one.

        The key is never logged, printed or returned through any report. `init`
        reports *which provider* holds it, never the key itself; `keygen` is the
        one command that puts a key on screen, and it is explicitly the
        operator's to place.
        """
        ...


@runtime_checkable
class VaultKeyProbe(VaultKeyProvider, Protocol):
    """A key provider that can say whether it would prompt, without prompting.

    Separate from :class:`VaultKeyProvider` rather than a method added to it,
    exactly as :class:`VaultKeyInitializer` is: widening that protocol would
    retroactively invalidate every structural implementation that satisfies
    it today. A provider opts in by having the method; nothing registers,
    and nothing inherits.

    ``vault status`` and ``vault inspect`` look for this capability. They must
    never raise a dialog and never wait on one, so they ask ``probe()`` first
    and read the key only when the answer is
    :attr:`~functualize._types.enums.KeyAvailability.UNLOCKED`.
    """

    def probe(self) -> KeyAvailability:
        """Report whether this provider can answer without prompting.

        Never prompts, never blocks beyond a short fixed bound, never raises:
        a backend that cannot answer the question returns ``UNKNOWN`` rather
        than failing the surface that asked.
        """
        ...


@runtime_checkable
class VaultKeyUnlocker(VaultKeyProvider, Protocol):
    """A key provider that can ask its backend to unlock — the one call that may prompt.

    Separate from :class:`VaultKeyProvider` for the same reason
    :class:`VaultKeyInitializer` and :class:`VaultKeyProbe` are: widening that
    protocol would invalidate every read-only implementation. A provider opts
    in by having the method.

    ``func builtin vault unlock`` is the only caller. It runs because a person
    asked for it, so it may show the keyring's own unlock dialog and waits,
    with no deadline, for the dialog's own outcome. An implementation must
    never cancel an active prompt from its side: ending a prompt from the
    client can crash the keyring daemon.
    """

    def unlock(self) -> bool:
        """Ask the backend to unlock, waiting for the prompt's own outcome.

        Returns:
            True when a key is available afterwards (already unlocked, or
            unlocked now); False when the person cancelled or no key could be
            reached.
        """
        ...


@dataclass(frozen=True)
class VaultPushResult:
    """Metadata-only outcome of one :meth:`Vault.push` call. Never carries values."""

    group: str
    field: str
    environment: str
    destination: str
    provider: str
    outcome: str
    adopted: bool = False
    synced_at: str | None = None


@runtime_checkable
class Vault(Protocol):
    """Read one group secret from the local vault, as a job.

    The injected job capability behind ``from functualize.job import Vault``.
    A job declares ``vault: Vault`` and names the group (a command group path
    or a subject address) and the field at run time::

        def deploy_target(vault: Vault) -> None:
            token = vault.read("cloudflare_dev.d1.main", "api_token")

    The lookup is the existing group lookup and nothing else: the active
    environment's entries from the exact group through its nearest ancestors,
    then the shared slot in the same order. The first **stored** entry is the
    answer, even when it cannot be opened. No job-scope entry, other named
    environment, environment variable, config file or default is consulted,
    and nothing contacts a provider -- ``vault sync`` is the remote operation.

    There is no second argument for an environment or a source on purpose:
    the environment is the one the app already selected for the run.
    """

    def read(self, group: str, field: str) -> Secret[str]:  # type: ignore[type-arg]
        """Return the selected entry's value, wrapped and masked.

        ``Secret`` is not generic to mypy; ``Secret[str]`` is the spelling the
        public contract and every config annotation use, and the value it
        holds is always a ``str``.

        Raises:
            VaultEntryMissingError: No candidate is stored, including when the
                project has no vault file.
            VaultEntryUnreadableError: The first stored candidate exists and no
                usable key opens it. Later candidates are not consulted.
            VaultDecryptionError: The first stored candidate will not
                authenticate. Later candidates are not consulted.
            ValueError: ``group`` or ``field`` is not a valid address.
        """
        ...

    def push(
        self,
        group: str,
        field: str,
        value: Secret[str] | str,  # type: ignore[type-arg]
        *,
        replace: bool = False,
    ) -> VaultPushResult:
        """Publish one group secret to its declared active-environment destination.

        Refuses when no matching ``[[vault_secret]]`` block exists in the active
        environment; a job never creates a remote item.

        Raises:
            VaultPushError: Missing declaration, wrong environment, chain
                destination, differing remote value without ``replace=True``,
                or backend refusal/conflict/failure.
            TypeError: ``group``/``field`` is not ``str`` or ``value`` is not
                ``Secret`` / ``str``.
            ValueError: ``group`` or ``field`` is not a valid address.
        """
        ...


@runtime_checkable
class VaultReaderFactory(Protocol):
    """Where the engine gets a :class:`Vault` for one invocation.

    The engine may not import the config layer that owns the vault source
    (peer layers are independent), so the composition root builds a factory
    and hands it to the engine at its one construction site. The engine holds
    the port and calls :meth:`open` when a job declares ``Vault``; it carries
    no vault policy of its own.
    """

    def open(self) -> Vault:
        """A reader over the app's current vault source."""
        ...


@runtime_checkable
class EngineHost(Protocol):
    """Everything the engine needs from outside itself, wired once.

    The execution engine is **complete at construction**. It is handed a host
    and reads it; it is no longer finished afterwards by owners that write
    private fields into it and read back out through a back-reference. There is
    no supported way to modify an engine once it is built — which is the point,
    because "open for modification" then stops being a review note and becomes
    structurally false for this axis.

    :class:`~functualize.app.core.FunctualizeApp` is the host that ships, and
    ``_app/boot.build_engine(host)`` is the one construction site both boot
    paths call. An engine may also be built with no host at all (embedding,
    unit tests); every member here then has a defined absent answer, which is
    why the engine's own accessors are None-tolerant rather than reaching for
    an attribute that may not be there.

    **Members ask; none of them lends.** ``registered_jobs()`` returns a
    read-only mapping: the app registry used to hand the engine its private
    dict by reference, so two objects shared mutable state with no contract
    between them, and only one of them knew it.

    Deliberately absent: everything the engine takes as a constructor argument
    already — the DI registry, the hook registry, the middleware chain, the
    event bus, the gate registry, the config factories. A port lists what must
    come *from outside*, not what it was handed at birth.
    """

    def admitted_contracts(self, name: str) -> Mapping[str, ParameterContract] | None:
        """Contracts admitted for a registered job, or None without admission."""
        ...

    def get_descriptor(self, name: str) -> JobDescriptor | None:
        """The descriptor for ``name``, or None when nothing is registered.

        One call, replacing a walk from the kernel out through the app it was
        handed and into that app's registry.
        """
        ...

    def admitted_job(self, name: str) -> JobDescriptor | None:
        """The job that a run of ``name`` runs, with all its tags and its group.

        Differs from :meth:`get_descriptor` for an installed job only: that one is
        registered without reading what it declares. Asked when a run opens.
        """
        ...

    def registered_jobs(self) -> Mapping[str, RegisteredJob]:
        """Every registered job, as a read-only mapping.

        Read-only on purpose: the engine asks, rather than being given the
        registry's private dict to mutate.
        """
        ...

    def replace_job(self, current: RegisteredJob, replacement: RegisteredJob) -> None:
        """Swap ``current`` for ``replacement`` wherever the host holds it.

        Materializing a lazily-registered job replaces the placeholder that
        carries the deferred import with one carrying the real function. The
        engine holds its own entry; the host holds the copy the rest of the app
        reads. This call is what keeps the two from diverging — a contract,
        where a shared dict was not.
        """
        ...

    def resolution_chain(self) -> Any:
        """The active config resolution chain.

        A method rather than a property because the app's sanctioned accessor
        has been one since the provenance panels began calling it, and a port
        that does not fit its implementation is the wrong port.

        Read live rather than captured: ``refresh()`` rebuilds the chain in
        place, and a captured copy would leave the engine resolving against a
        discarded one.
        """
        ...

    @property
    def substrate_override(self) -> StoreSubstrate | None:
        """The override a plugin installed, or None for "resolve the default".

        The **one** place a configured backend is chosen
        (`store-substrate`/T5). A plugin that wants a database installs one at
        boot and every store the engine builds follows, so scope records and
        the job state inside them cannot end up in different backends.

        Read by **boot** since runtime-persistence-ports/T12 — step 6.5 takes this or the default
        below and hands the result to the engine, which has no resolution of
        its own. Until then the *engine* read it, lazily on first use, so an
        install only took effect if nothing had asked for storage earlier.

        None means "resolve the filesystem default from :attr:`fresh_root`",
        which is what an app with no such plugin does. It is not an error and
        not a missing feature — it is the ordinary case.

        **Named `substrate_override` since `plugin-host-protocol`/T3.** It was
        `substrate`, which collided with the *storage in effect*: the host's
        member is the slot, and the engine's resolved value is the answer, and
        ten call sites had to reach through the engine to tell them apart.
        One name each now.

        Deliberately **here rather than discovered by `_primitives`**. The one
        decision lives in `substrate_for_project`, which may not import
        `_plugins` or `_config` — they are peer layers. So the composition
        root chooses, and the engine is handed the answer, the same way
        :attr:`fresh_root` works.
        """
        ...

    @property
    def fresh_root(self) -> Path:
        """Where this project's derived run state (fingerprints, history,
        workflow scopes) lives.

        One answer to a question three places in the kernel used to answer for
        themselves by asking the operating system — and answering it
        differently, which is why the durable run layer could not simply be
        added on top.
        """
        ...

    @property
    def max_invoke_depth(self) -> int:
        """The deepest chain of nested ``invoke()`` calls allowed.

        A property because it is resolved from configuration *after* the app
        exists, and the engine must see the resolved value rather than the
        constructor default it was built with.
        """
        ...

    @property
    def event_bus(self) -> Any:
        """The app's structured event bus, for ``RunContext.emit``/``on_event``."""
        ...

    def live_zone(self, request: Any) -> Surface | None:
        """The surface that should host ``Live`` constructs for ``request``.

        Top of the pushed stack wins among surfaces bound to the request's
        lineage, then the first registered live-capable surface. None means
        ``Live`` no-ops, which is the correct answer in the kernel and on any
        surface without a live region.

        ``request`` is the run's ``RunRequest``; ``None`` (no run) sees
        registered zones only.
        """
        ...

    def collector(self, request: Any) -> PromptCollector | None:
        """The one surface that should answer ``request``'s prompts, or None.

        None is not an error: it is what turns a would-be hang into a typed
        ``InputNotAvailable`` at the call site. ``request`` is the run's
        ``RunRequest``, whose interaction grant decides eligibility; ``None``
        (no run) means headless collectors only.
        """
        ...

    def push_surface(self, surface: Surface, *, lineage: object) -> None:
        """Push a phase-scoped surface onto the stack, bound to a run lineage.

        Only runs of ``lineage`` select it to answer prompts or host ``Live``.
        Paired with :meth:`pop_surface` so a crashing phase still unwinds
        before the next one starts. ``lineage=None`` records an unbound entry
        that answers no run.
        """
        ...

    def pop_surface(self, surface: Surface | None = None) -> None:
        """Pop that surface again — tolerant of an already-empty stack."""
        ...

    @property
    def run_log(self) -> Any:
        """The run-log subscriber, or None if nothing is collecting events.

        `durable-run-layer`/T4. The engine buffers nothing itself: it pushes and
        pops the run id so the subscriber can attribute an event, and asks the
        host to flush when the run ends. `None` is the ordinary answer for a
        bare engine in a test, and is what makes AC-6 true — a run with no
        subscriber costs no additional write.

        A property rather than a method because it is state the host holds, not
        a question it answers.
        """
        ...

    def scope_for(self, scope_id: str) -> Any:
        """The `WorkflowScope` named by ``scope_id``, created if it is new.

        The engine mints a scope for every run that arrives without one, which
        is where state lives — but *which* scope objects exist, and the
        `ON_SCOPE_CREATED` hook that announces a new one, are the host's
        business. Minting behind the host's back skipped the hook and left the
        app's registry empty, so a plugin watching for scopes saw none.

        Idempotent by id: asking twice returns the same object, which is what
        lets two runs naming one scope share it in-process.
        """
        ...


class AgentCapability(StrEnum):
    """A constraint an executor promises it can enforce on a step's behalf.

    Declared by the executor, required by the step, and compared **before the
    walk starts**. A step whose requirement the executor cannot honour is
    refused rather than run, because running it would leave the constraint
    silently unenforced — a workflow that appears to have restricted tools it
    left wide open.

    A ``StrEnum`` rather than ``(str, Enum)`` for the same reason
    :class:`~functualize._types.outcome.Family` is one: the contracts spell it
    ``(str, Enum)``, and on this interpreter that is the same type with a
    ``UP042`` warning attached.
    """

    ENFORCES_TOOL_ALLOWLIST = "enforces_tool_allowlist"
    PRESERVES_ACTIVE_TIME_BUDGET = "preserves_active_time_budget"
    SUPPORTS_VISIBLE_OUTPUT = "supports_visible_output"


def capability_value(capability: object) -> str:
    """The wire name of a capability, whatever spelling it arrived in.

    **Compare capabilities by value, never by member.** A plugin's executor is
    duck-typed — the registry accepts anything satisfying `AgentStepExecutor` —
    and the docs publish the bare strings, so a plugin declaring
    ``frozenset({"enforces_tool_allowlist"})`` is a legitimate executor. Set
    arithmetic between members and strings happens to work today only because
    :class:`AgentCapability` is a ``StrEnum`` and the ``str`` mixin's ``__eq__``
    and ``__hash__`` win the MRO. Under a plain ``Enum`` the same comparison
    reports a **false refusal** for a capability the executor did declare, and
    every test double in the suite uses the enum, so nothing would catch it
    (asp M-4).

    So the base stops being load-bearing: this function says what is meant, and
    a change to how the enum is spelled cannot silently invert a refusal.
    """
    value = getattr(capability, "value", capability)
    return value if isinstance(value, str) else str(value)


@dataclass(frozen=True)
class AgentStepContext:
    """Everything an executor is given to perform one agent step.

    It **carries** the run's :class:`~functualize._types.run_request.RunRequest`
    rather than restating its fields: the request already holds where the run
    came from and what it was asked for, and a second shape for those would be
    a second answer to where a run came from.

    Attributes:
        request: The request the run reaching this step was built from.
        step_name: The declaring node's name — the step being executed.
        instructions: What the step asks the agent to do.
        tools: The tool allowlist the step declared, normalized to a tuple. An
            empty tuple means the step declared no constraint, which is not the
            same statement as "this step may use no tools".
        inputs: The values the step binds into the agent's work.
            **TRANSITIONAL(workflow-graph-semantics)** — always empty today.
            The port's single construction site passes an empty mapping,
            because binding an upstream node's output into a downstream step is
            the typed-outcome plumbing that feature builds; there is no other
            source for it. An executor may read it and will get nothing (asp
            M-3). Declared now rather than added later so the payload shape a
            plugin compiles against does not change under it.
        time_budget_s: The step's active-time budget in seconds, when it
            declared one.
    """

    request: RunRequest
    step_name: str
    instructions: str
    tools: tuple[str, ...]
    # TRANSITIONAL(workflow-graph-semantics): populated by nothing yet — see the
    # attribute note above.
    inputs: Mapping[str, Any]
    time_budget_s: float | None


@dataclass(frozen=True)
class AgentStepResult:
    """What an executor returns for one agent step.

    Attributes:
        value: The step's result, recorded as the step's outcome.
        tool_calls: The tool invocations the agent reported, in order. Empty
            for an executor that does not surface them — an audit trail, not a
            contract, so nothing may require a non-empty tuple.
            **TRANSITIONAL(durable-run-layer)** — the walker takes
            ``result.value`` and drops this, so an executor that fills it is
            writing the audit trail into nowhere. It lands when there is a run
            event stream to write it to; recording it in the step record first
            would put an unbounded, agent-controlled payload in the scope store
            (asp M-3).
    """

    value: Any
    # TRANSITIONAL(durable-run-layer): read by nothing yet — see the attribute
    # note above.
    tool_calls: tuple[Mapping[str, Any], ...] = ()


@runtime_checkable
class Notifier(Protocol):
    """Protocol for delivering a workflow `Notify`.

    Registered by an app method — ``app.extensions.register_notifier`` — and
    **never auto-discovered**, for `AgentStepExecutor`'s reason: auto-discovery
    is how a surface acquires behaviour nobody declared, and this one sends
    something to a human.

    **Two members, and that is the point.** A name to be resolved by, and one
    call that delivers. No acknowledgement, no result, no retry policy and no
    routing — `to` arrives exactly as it was declared and this port never looks
    inside it. The moment it does, the port owns a broker (**N8**).

    ``deliver`` may raise; the walk logs it and carries on. A notification that
    could not be sent must not turn a workflow that succeeded into one that
    failed, and it must not stop the walk it is reporting on.

    Implementations are checked with ``isinstance``; ``issubclass`` raises
    ``TypeError`` on this Protocol, because ``name`` is a data member.
    """

    #: The name a `Notify` refers to this notifier by, and the key it is looked
    #: up under in ``_engine.notify_providers.NOTIFY_PROVIDERS``.
    name: str

    def deliver(self, notification: Notification) -> None:
        """Send ``notification`` to its declared target."""
        ...


@runtime_checkable
class AgentStepExecutor(Protocol):
    """Protocol for running a workflow step by delegating it to an agent.

    Registered by an app method — ``app.extensions.register_agent_step_executor`` — and
    **never auto-discovered**: auto-discovery is how a surface acquires
    behaviour nobody declared. ``GateResolver`` is the template, down to the
    registration door.

    The engine asks an executor only for steps that named it, or for every
    agent step when exactly one executor is registered. Nothing falls back to a
    different executor, and nothing falls back to a human.

    ``capabilities`` is a promise, and a missing flag is a **refusal**, not a
    default: a step requiring
    :attr:`AgentCapability.ENFORCES_TOOL_ALLOWLIST` from an executor that does
    not declare it fails validation, because running anyway would grant every
    tool the step meant to leave out.

    Implementations are checked with ``isinstance``; ``issubclass`` raises
    ``TypeError`` on this Protocol, because ``name`` and ``capabilities`` are
    data members — a fact no type checker will point out at the call site.
    """

    #: The name a step refers to this executor by, and the key it is looked up
    #: under in ``_engine.agent_providers.EXECUTOR_PROVIDERS``.
    name: str

    #: What this executor can enforce. Every flag absent from this set is a
    #: capability a step requiring it will be refused for.
    capabilities: frozenset[AgentCapability]

    def execute(self, ctx: AgentStepContext) -> AgentStepResult:
        """Perform one agent step.

        Args:
            ctx: The step, its inputs, and the request that reached it.

        Returns:
            The step's result.

        Raises:
            Exception: Any exception fails the step. How a failure is routed
                around a step is not this port's business, and no exception
                here is answered by asking a human instead.
        """
        ...


Revision = NewType("Revision", str)


@dataclass(frozen=True, slots=True)
class Stored:
    """A document read back out of a substrate, with the revision it was at.

    The two travel together because compare-and-swap cannot work if they can
    disagree: a caller that read the document in one call and its revision in
    another has a window between them in which someone else wrote, and would
    then pass an ``expect`` that describes a document it never saw.

    Attributes:
        data: The document. A mapping, always — a substrate that finds
            anything else raises rather than coercing.
        revision: An opaque token identifying *this* content. Compare it, pass
            it to :meth:`StoreSubstrate.write`; do not order it or do
            arithmetic on it. A filesystem derives one from the bytes, a remote
            store from its own row version, and neither meaning survives the
            other.
    """

    data: dict[str, Any]
    revision: Revision


@runtime_checkable
class StoreSubstrate(Protocol):
    """Where functualize keeps its own bookkeeping.

    Six members, deliberately. The tempting port is the union of what the
    stores already do — ``get_scope``, ``record_step``, ``append_event``,
    ``put_fingerprint`` — which is an interface with one implementation that
    every new store verb widens. What the stores actually need from storage is:
    *give me this document*, *put this document back*, and *stop anyone else
    while I do both*. The discard rules, the caps and the record shapes are
    decisions about **meaning** and stay on the store; ``scopes.json`` refusing
    an unreadable file while ``fresh.json`` degrades to empty is not a fact
    about storage and must not move here.

    **A key is not a path.** ``"fresh"``, ``"scopes"``, ``"runs"``,
    ``"scope-state/<scope-id>"`` — a substrate over SQLite or S3 maps those
    however it likes. They are stable because they are what the store already
    calls the thing.

    **Two ways to be safe, because backends differ.** A filesystem gets mutual
    exclusion from ``flock``; a remote store often cannot offer it and needs
    compare-and-swap instead. Both live in the port from the start so a remote
    implementation does not have to invent a second method later, and so
    :meth:`write` reports refusal rather than assuming a lock was held.

    **Six members, not three**, which is a revision of spec AC-1 made while
    building it. The three beyond read/write/lock each have exactly one caller
    that a three-member port would strand on the filesystem: :meth:`clear` is
    ``func builtin data clear``, the documented way out of a document that
    cannot be read; :meth:`delete` is the scope purge, which must not keep a
    copy; :meth:`describe` is ``func builtin data show``, which exists to tell
    a person where their data is. A store that is substrate-agnostic except for
    its purge and its two operator commands is not substrate-agnostic.
    """

    def read(self, key: str) -> Stored | None:
        """The document at ``key`` and its revision, or None if never written.

        None and an empty document are different answers — nothing has been
        stored here, versus something empty was — and stores rely on the
        distinction: a missing ``scopes.json`` reads as "no scopes", an
        unparseable one refuses.

        Raises:
            SubstrateUnreadableError: The document exists and could not be
                decoded. The *store* decides whether that is fatal.
        """
        ...

    def write(
        self, key: str, payload: dict[str, Any], *, expect: Revision | None = None
    ) -> bool:
        """Replace the document at ``key``. False when ``expect`` did not match.

        Atomic in the sense that matters: a reader sees either the previous
        document or this one, never half of one.

        Args:
            key: The document to replace.
            payload: Its new content.
            expect: The revision the caller last read, or None to write
                unconditionally. Passing None on a read-modify-write is safe
                only while holding :meth:`lock`.

        Returns:
            True when the write landed. False when ``expect`` was given and the
            stored revision has moved since — the caller re-reads and retries.
            A failed compare-and-swap is an ordinary outcome, not an error.
        """
        ...

    def lock(self, *keys: str) -> AbstractContextManager[None]:
        """Exclusive access to every key given, where the substrate offers it.

        **Variadic, and that is load-bearing.** A substrate handing out a lock
        *per key* reproduces the lock-order inversion this port exists to
        remove: a record write inside ``state.batch()`` takes state then
        scopes, while a state write inside ``store.batch()`` takes scopes then
        state, and no store can fix it because the *caller* chooses which batch
        to open first. Being able to say "one lock covering everything this
        substrate holds" removes it by construction rather than by asking
        callers to be careful.

        May be a no-op for a backend that offers no mutual exclusion, which is
        why :meth:`write` takes ``expect`` and returns a bool.
        """
        ...

    def clear(self, key: str) -> str | None:
        """Move the document aside **without reading it**, or None if absent.

        The escape hatch from a document :meth:`read` refuses, reached by
        ``func builtin data clear``. Not reading is the whole point: it has to
        work on exactly the content that cannot be parsed.

        Aside rather than deleted, because the runs inside a scope file someone
        cannot load may still be wanted.

        Returns:
            A human-readable account of where it went — a path, a backup key, a
            snapshot id — or None when there was nothing there.
        """
        ...

    def delete(self, key: str) -> bool:
        """Remove the document. True if there was one.

        Distinct from :meth:`clear`, which keeps a copy. A purge runs whenever
        a scope record goes, so keeping a copy each time would accumulate
        forever — and there is nothing to recover: the record that referenced
        this document is already gone.

        A failure to remove must **not** be reported as "there was none". That
        made a purge which could not delete look like one with nothing to
        delete.
        """
        ...

    def describe(self, key: str) -> str:
        """One line a person can read: where this document lives, and its size.

        ``func builtin data show`` is the command someone runs to find out what
        is wrong, and "where is my data" is most of that answer. A substrate
        that could not be asked would confine the command to one backend, so
        this is a port member rather than a filesystem detail the CLI reaches
        around the port for.

        A key ending in ``/`` names a **namespace** rather than one document
        — ``"scope-state/"`` is every scope's state — and is described in
        aggregate. Scope state is one document per run, so a line about the
        single document ``scope-state`` would describe nothing that exists; the
        half of the store that actually grows would stay invisible, which is
        the failure this line is here to prevent.

        Prose, not structure: a path and a byte count mean nothing to a
        substrate backed by a table.
        """
        ...


__all__ = [
    # Protocols
    "AdapterPlugin",
    "AgentStepExecutor",
    "Notifier",
    "EngineHost",
    "FormatProvider",
    "JobProvider",
    "JobTransform",
    "ModulePreFilter",
    "PluginWithShutdown",
    "Source",
    "StoreSubstrate",
    "Vault",
    "VaultPushResult",
    "VaultKeyInitializer",
    "VaultKeyProvider",
    "VaultKeyProbe",
    "VaultKeyUnlocker",
    "VaultReaderFactory",
    # The probe port's answer vocabulary
    "KeyAvailability",
    # Agent step port payload vocabulary
    "AgentCapability",
    "AgentStepContext",
    "AgentStepResult",
    "capability_value",
    # Store substrate port payload vocabulary
    "Stored",
    # Re-exports from functualize._types.interactivity
    "InputNotAvailable",
    "PromptChoice",
    "PromptCollector",
    "PromptIntent",
    "PromptRequest",
    "PromptResponse",
    "PromptSeverity",
    "Surface",
]
