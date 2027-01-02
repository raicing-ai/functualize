# Status — Active Work and Contribution Guide

Functualize is pre-release (Alpha). Breaking changes are free until v1.0.0.

## Two-way team vault push

Durable contract record migrated from the cleared `.spec/features/team-vault-push/contracts.md`
(clauses C1–C7). Complete feature artifacts are recoverable from commit
`c1045503ff8bbed4acc4ea09d3f097b8ebad8238` (`git show c1045503:<path>`); the
approved shape is at `7869cde80238f12728d969f816ea1336fb391e80`.

**C1 — `WritableProvider` and optional extensions (`src/functualize/_config/protocols.py`).**
Optional `@runtime_checkable Protocol` beside `RemoteProvider` (duplicate in
`_config/sources.py` removed). Existing read-only providers continue to work
unchanged:

- `WritableProvider`:
  - `current(reference: str) -> str | None`: return the current remote value, or
    `None` when absent.
  - `store(reference: str, value: str) -> None`: update only the addressed field
    of an existing remote item.
  - `create(reference: str, value: str) -> str`: create the item named by
    `reference` (no `container` parameter; destination placement lives inside
    `reference` in the provider's own grammar) and return its canonical ID-based
    reference.
  - Core inspects providers structurally and treats providers that do not
    satisfy `WritableProvider` as read-only (`not writable`).
- Optional extensions:
  - `ResolvedWriteProvider(WritableProvider)`: optional batch pinning via
    `current_destination(reference) -> tuple[str, str | None]` and
    `commit_destination(reference, resolved_reference, value, *, write) -> None`.
  - `CreateDestinationProvider(WritableProvider)`: optional creation status via
    `create_destination(reference, value) -> tuple[str, bool]`, returning
    `(canonical_reference, wrote)` so equal-value reuse reports `unchanged` with
    zero remote writes.

**C2 — Provider write outcome marker (`src/functualize/_config/protocols.py`).**
A provider exception class or instance may define `vault_write_outcome` set to
one of:

- `"refused"` — the backend denied the write;
- `"conflict"` — the backend reported a write conflict;
- `"missing"` — the addressed destination does not exist;
- `"invalid_destination"` — the address cannot be used for this operation (for
  example, missing placement option on create, or malformed query).

Any other exception maps to `"failed"`. Core echoes only the provider
identifier, structural outcome, and exception class name — never provider
exception message text. A structural attribute marker is used instead of shared
base exception classes because credential plugins do not import from core.

**C3 — `SecretsVault.adopt_provider` and confirmation (`src/functualize/_config/vault.py`, ADR-052 amending ADR-023).**
Contract signature on `SecretsVault`:

```python
def adopt_provider(
    self,
    key: str,
    *,
    provider: str,
    source: str,
    synced_at: str,
) -> None: ...
```

Runs in a single SQLite transaction, called **only after** the backend confirms
a write or confirms the same value is already stored. Transitions the entry
origin from `DIRECT` to `PROVIDER` with the encrypted value unchanged, recording
`provider`, `source` (`annotation`), and `synced_at`, and writes an `audit_log`
row with `action = "push"`. Mirrors `SecretsVault.supersede`.
`SecretsVault.put` continues to raise `VaultOriginConflictError` on any origin
change in either direction.

Extensions on the same confirmation path: optional version-bound confirmation
(`expected_version` on `adopt_provider` and `record_push`; `expect_absent` with
`INSERT OR IGNORE` on late inserts in `store_pushed_value`) preserves concurrent
local writes and refuses mismatched vault keys with `VaultDecryptionError`.
Read-only planning and preflight (`peek_for_push`, `opens_with`,
`list_entries`, `audit_records`) use `_read_only_session()` and coherent live
WAL snapshots so refusals leave vault bytes and directory state unchanged.

**C4 — CLI (`func builtin vault push`).**
`func builtin vault push --group G [--job J] (--field F | --all) [--replace] [--yes] [--json] [--to <address>]`.
Shares the `@_scoped` targeting decorator with `vault put`; registered under
`vault`; no `--in` flag or other provider-specific flag exists in core.
Diagnostic outcomes: `pushed`, `unchanged`, `replaced`, `differs`, `refused`,
`conflict`, `missing`, `invalid destination`,
`declared for another environment`, `not writable`, `no declaration`,
`no destination`, `chain: name one address with --to`, `confirmation_required`.
`--json` emits **one JSON record per entry** containing identity, destination,
outcome, and environment metadata — never secret values or keys. TOML
declaration write-back validates bytes before decoding, preserves existing mode
(and respects caller umask on new files), replaces atomically, and returns a
partial-success block on YAML/JSON/write failure.

**C5 — Job capability `Vault.push` and `vault_publish_destinations`.**
On the `Vault` protocol in `src/functualize/_types/protocols.py` (beside `read`):
`push(self, group: str, field: str, value: Secret[str] | str, *, replace: bool = False) -> VaultPushResult`
(accepting `Secret[str]` or `str`; raising `VaultPushError`, lazily re-exported
from `functualize.job`). Destination comes solely from the matching
`[[vault_secret]]` block in the active environment; without a matching block,
`push` refuses. A job never creates a remote item and never holds a provider
client (write implementation is injected at boot through the composition root in
`_app/boot.py` → `_app/vault_reader.py` so `_app/` never imports `app/`).
Public lookup `vault_publish_destinations(app: Any, address: str)` in
`src/functualize/app/vault.py` returns the active environment's
`[[vault_secret]]` blocks matching that group or subject address (for hosts with
a pre-run plan such as `rise up` to render "may publish to"); core adds no
separate CLI listing command.

**C6 — `bwpm://` address grammar, revision 2 (breaking).**
`bwpm://<item name or ID>/<field>[?collection=<name or ID>][&organization=<name or ID>]`
and `?vault=personal`. `<field>` is one of `password`, `username`, `totp`,
`notes`, `uri`, or `field:<custom name>`; any unknown query key is refused. Path
and query values are percent-decoded (`%25` for literal `%`). Item UUIDs refuse
any query option because the ID is already exact.

- **Secure notes:** `bwpm://my-note/notes` addresses the whole note body, and
  `bwpm://my-note/field:API_KEY` addresses one named custom field. Individual
  lines inside a note cannot be addressed.
- **Read by name:** query options narrow the lookup. Because `bw list items`
  combines collection and organization filters with OR, the plugin applies both
  filters itself as logical **AND** over the returned items (`collectionIds`,
  `organizationId`). `vault=personal` retains only items with no
  `organizationId`.
- **Create:** requires either `collection=<name or ID>` or `vault=personal`.
  Without one, push refuses with outcome `invalid_destination` and creates
  nothing. `password`, `username`, `totp`, or `uri` creates a login item;
  `notes` or `field:<name>` creates a secure note with custom fields marked
  hidden. Retries reuse an exact same-name match in scope without duplication.
  The declaration written to `config.<env>.toml` uses the canonical ID form
  `bwpm://<item ID>/<field>`.
- **Write operations:** `current` runs `bw get item` (after `bw sync`); `store`
  fetches the item, modifies only the addressed field, pipes through
  `bw encode`, and runs `bw edit item <id>`; `create` runs `bw create item` with
  `organizationId` and `collectionIds` populated from the resolved collection
  (or omitted for `vault=personal`). `BW_SESSION` travels strictly through the
  subprocess environment, never in `argv`.

**C7 — `bws://` address grammar, revision 2 (breaking, read-only).**
`bws://<secret id or name>[?project=<name or ID>][&organization=<ID>]`.
`?project=` accepts a project name as well as a project UUID (a name matching
multiple projects is an error). Secret names and query values follow the `%25`
percent-decoding rule. Writing to `bws://` is out of scope because `bws`
authenticates as a machine account and Bitwarden cannot attribute writes to an
individual person. `SecretsManagerProvider` does not implement
`WritableProvider`, so `func builtin vault push` reports `not writable`.

**Evidence.** Covered across `tests/config/test_writable_provider.py`,
`tests/config/test_vault_adopt.py`, `tests/app/test_vault_push.py`,
`tests/app/test_vault_push_create.py`, `tests/cli/test_vault_push_cmd.py`,
`tests/job/test_vault_push_job.py`, `tests/test_public_api_surface.py`,
`examples/vault_sync_journey/test_vault_sync_journey.py`, and the Bitwarden
plugin suites (`test_pm_reference.py`, `test_pm_provider.py`, `test_pm_push.py`,
`test_grammar_properties.py`, `test_reference.py`, `test_provider.py`,
`test_journey.py`, `test_integration_vaultwarden.py`). Docs in
`docs/guides/vault.md` and
`plugins/credentials/functualize-secrets-bitwarden/README.md`; changelog
fragments in `changelog.d/+vault-push.added.md` and
`changelog.d/+bitwarden-address.changed.md`. Follow-up outside this repository:
Rise `rise up` integration consuming C5 after release.

## Inline TUI panel print capture

Durable contract record migrated from the cleared `.spec/features/panel-print-capture/contracts.md`
(clauses C1–C3). Complete feature artifacts are recoverable from commit
`aa5a9e82ec905f4d2af70f740f45ddca1fb12257` (`git show aa5a9e82:<path>`); the
approved shape is at `03700ff08ef7ecd486b8cbe5058f64882b423570`.

**C1 — `PanelPrintCapture` (`src/functualize/_cli/tui/panel_print_capture.py`).**
Exports `__all__ = ["PanelPrintCapture"]` and `WAIT_SECONDS: float = 2.0`. Class
interface: `__init__(self, app: FunctualizeInlineTUI) -> None`,
`open(self) -> int`, `close(self, token: int) -> None`, and
`post_message(self, message: Any) -> bool`. It is a print target, not a widget,
implementing the `post_message(message)` target contract expected by Textual's
`App.begin_capture_print`.

- **`open() -> int`:** Serialized under `self._lock`. Increments monotonic
  integer `self._token`, flushes any residual partial lines of the previously
  active session into `self._pending` (`stdout` before `stderr`), moves
  `self._pending` into the single FIFO `self._outbox`, advances `self._handed`,
  sets `self._active = token`, and resets `self._buffers = {False: "", True: ""}`.
  Releases `self._lock` and calls `self._deliver_until(target)` so any earlier
  session's output (including output already being written on the app thread)
  finishes before `open()` returns (bounded by `WAIT_SECONDS` when waiting
  off-thread). Returns the unique session token `int`.
- **`close(token: int) -> None`:** Serialized under `self._lock`. If
  `self._active != token`, returns immediately (inert for stale, duplicate, or
  post-takeover closes). Otherwise flushes residual partial lines (`stdout`
  before `stderr`), sets `self._active = None`, hands `self._pending` into
  `self._outbox`, advances `self._handed`, releases `self._lock`, and calls
  `self._deliver_until(target)`. Never raises.
- **`post_message(message: Any) -> bool`:** Reads
  `text = getattr(message, "text", None)` and
  `stderr = bool(getattr(message, "stderr", False))`, returning `False` if
  `not isinstance(text, str)`. Under `self._lock`, returns `False` if
  `self._active is None`. Splits `self._buffers[stderr] + text` on `"\n"`,
  retains the trailing fragment in `self._buffers[stderr]`, and appends
  `(stderr, line)` for each complete line to `self._pending`. When
  `self._pending` is non-empty and `not self._scheduled`, marks
  `self._scheduled = True` and calls `self._app.call_later(self._drain)`; if
  `call_later` returns falsy or raises, clears `self._pending` and resets
  `self._scheduled = False`. Returns `True` when accepted into the active
  session. Never touches widgets or waits on the event loop while holding
  `self._lock`.
- **Single ordered delivery path (`_outbox`, `_handed`, `_done`, `_written`):**
  `_drain()` moves `self._pending` to `self._outbox` under lock and invokes
  `_deliver_until(target)`. `_deliver_until(target)` returns immediately when
  `self._done >= target`. On the app thread (or when
  `getattr(app, "_thread_id", None) is None`), it calls `_flush_on_ui()`
  directly. Off the app thread, it checks `loop = getattr(app, "_loop", None)`;
  if `loop is None or loop.is_closed() or not loop.is_running()`, it calls
  `_discard_app_gone()` and returns. Otherwise it schedules
  `loop.call_soon_threadsafe(self._flush_on_ui)` (calling `_discard_app_gone()`
  and returning on any exception such as `RuntimeError` or `CancelledError`)
  and waits on `self._written.wait_for(lambda: self._done >= target, WAIT_SECONDS)`.
  On timeout, it stops waiting without discarding queued output or disabling
  capture; the queued callback delivers in FIFO order when the app thread
  catches up.
- **`_flush_on_ui()`:** Loops while `self._outbox` is non-empty: snapshots and
  clears `batch` under lock, releases the lock, looks up
  `self._app.query_one("#output-log")`, and writes
  `Text(line, style="red" if stderr else "")` literally for each
  `(stderr, line)` in `batch`. On any exception from `query_one` or `write`,
  drops only the failing batch (never writes to `self._app.log` or stdlib
  logging; reports only the exception class name to `sys.__stderr__` via
  `_report_capture_failure`) and keeps capture usable for subsequent lines and
  sessions. Under lock, increments `self._done += len(batch)` and calls
  `self._written.notify_all()`.
- **`_discard_app_gone()`:** Under lock, clears `self._pending` and
  `self._outbox`, sets `self._done = self._handed`, and calls
  `self._written.notify_all()`. Never sets a permanent disabled latch.

**C2 — App lifetime subscription (`src/functualize/_cli/tui/app.py`).**
In `FunctualizeInlineTUI.__init__`, immediately after
`self._func_app = func_app` (before Textual redirects process streams),
constructs `self._panel_print_capture = PanelPrintCapture(self)` and calls
`self.begin_capture_print(self._panel_print_capture, stdout=True, stderr=True)`
once. No other call to `begin_capture_print` or `end_capture_print` exists
anywhere in `src/functualize/_cli/tui/`.

**C3 — Execution bracket (`src/functualize/_cli/tui/job_execution.py`).**
Inside `execute_job_sync`, inside `with _panel_live_zone(app, job_name, lineage):`,
reads `capture = getattr(app, "_panel_print_capture", None)`; when present,
brackets `app._func_app.execute(request)` with `capture_token = capture.open()`
and `finally: capture.close(capture_token)`. This runs inside `_panel_live_zone`
and strictly before the `✓ Done`, `✗ Failed`, and `✗ Error` footer writes,
preserves execution outcome and return code unchanged, and keeps the edit
minimal and local around `app._func_app.execute(request)`.

**Evidence.** Covered by `tests/tui_audit/test_panel_print_capture.py` (20
protected tests, byte-for-byte unchanged) and
`tests/_cli/test_panel_print_capture_regression.py` (27 regression tests
covering pre-start sessions, panel write errors, modal screen stacking,
shutdown, slow UI, stalled/closed loops, takeover barriers, single-outbox
ordering, serialized ownership, and non-recursive diagnostics).

## Adapter result fidelity (HTTP, Lambda, MCP)

Durable external contract for HTTP, Lambda and MCP return values and failed-run
reporting.

### 1. Public export — `functualize.types.json_safe`

```python
from functualize.types import json_safe

def json_safe(value: Any) -> Any: ...
```

The one conversion rule. Implemented in `functualize._types/return_wire.py`;
`functualize/types/__init__.py` re-exports it and adds it to `__all__`
(allowlisted in `tests/test_public_api_surface.py`). Public-API rule:
`contributor/guides/adding-public-api.md` step 8 — exercised by an example
under `examples/standalone/` (`examples/standalone/return_wire/`) and by the
adapters' regression tests.

Conversion table (`Enum` is checked before primitive scalars so `StrEnum` and
`IntEnum` unwrap to plain `str`/`int` values):

| In | Out |
|---|---|
| `None`, `str`, `int`, `float`, `bool` | itself |
| `Enum` | its `value`, converted by the same rule |
| `datetime`, `date`, `time` | `value.isoformat()` |
| `list`, `tuple` | list of converted items |
| `dict` | dict with `str(key)` keys and converted values |
| Pydantic v2 model (anything with a callable `model_dump`) | its `model_dump()`, converted |
| dataclass instance | its field dict, converted |
| anything else | `str(value)` |

### 2. HTTP — `POST /jobs/<name>/execute`

Response body `return_value` is `json_safe(result.return_value)` instead of
`HttpServerCore._serialize_return_value`'s output (method deleted). The two
disagree exactly on: Pydantic models, dataclasses, dates/times/datetimes, and
enums (previously `str(value)`; now fields / ISO string / value, recursive).
Everything else — plain values, dicts with `str(k)` keys, `str` fallback for
unconvertible objects — is byte-identical. `status`, `duration_ms`, `error`,
and the WIRE status code table are unchanged.

### 3. Lambda — `_response`

`body` is `json_safe(result.return_value)` instead of the raw
`result.return_value`, so a returned model makes the proxy response
`json`-encodable. `statusCode`, `status`, and `error` are unchanged.

### 4. MCP — `run_job`

Reply for a finished run, per the one shared rule in
`functualize_mcp/_run_outcome.py` (`ERROR_STATUSES`, `is_failed_run`,
`wire_status`, `wire_metadata`, `outcome_envelope`):

- status in `{invalid, failure, timeout}`: the tool answers `isError: true`;
  structured reply is the shared envelope
  `{status, return_value, duration_ms, metadata}` plus `error: str(exception)`
  (never a traceback); text content is the reason.
- other statuses (`success`, `blocked`, …): `isError: false`, envelope
  unchanged from today.
- `execution_error` (exception escaping the engine): `isError: true`,
  structured reply unchanged (nested `error.code: "execution_error"`), text
  content is the message.
- Unchanged, `isError: false`: `job_not_found`, `job_not_accessible`,
  `job_not_runnable`, `tool_not_permitted`, `scope_cancelled` (nested `error`
  shape as today), blocked workflows.

### 5. MCP — `get_execution_status`

When the polled run has ended with status in `{invalid, failure, timeout}`:
`isError: true`, text content is the recorded reason, structured reply
unchanged from today's body (including `error` once async recording fills it).
While running, and for success, blocked and cancelled: `isError: false`, body
unchanged.

### 6. MCP — async recording

`_run_async_worker` records `str(result.exception)` into the execution's
`error` when the run ended in an error status and carries an exception.
`execution_not_found` is unchanged.

### 7. Changelog

Two entries under `## [Unreleased]`: delivery-adapters return values (HTTP +
Lambda), and MCP `run_job`/`get_execution_status` failure reporting.

**Evidence.** Real-adapter regressions live in `tests/types/test_return_wire.py`,
`tests/adapters/test_http_adapter.py`, `tests/adapters/test_lambda_adapter.py`,
`tests/adapters/test_result_fidelity_cross_adapter.py`,
`plugins/adapters/functualize-mcp/tests/test_run_outcome.py`,
`tests/plugins/test_mcp_tools.py`, and
`examples/standalone/return_wire/tests/test_return_wire.py`. The feature's
branch spec artifacts remain recoverable from the parent of the pull request's
cleanup commit (`e6a0b644^`).

## One job, one identity, through every door

**Identity contract.** Every run of a job function takes one name,
`identity(fn)`, whichever door starts it: the project door, the script door
(`func <file.py> <job>`, and `func <file.py>` with a PEP 723
`[tool.functualize] job`), `rc.invoke`, the adapters and the TUI. The name is
chosen in this order:

1. the registered name of a job defined at the same site, meaning the same
   resolved file and Python name, never the module spelling;
2. otherwise, the function's canonical name, which is its declared group joined
   to the normalized function name, for example `ship_by_string` →
   `ship-by-string`, `name_` → `name`, and `provision_db` under
   `JOB_GROUP = "infra"` → `infra.provision-db`;
3. otherwise, when a job at a different site already holds the canonical name,
   `normalize_name(<file stem>.<canonical>)`. This collision name runs the
   file's own code, under its own env prefix and config section
   (`DEPLOY_DEPLOY_<FIELD>`).

The name does not depend on the working directory, on the spelling typed (the
script door accepts every spelling `resolve_name` accepts), on the path form
(relative, `..`, symlink) or on whether the discovery cache is warm. Every
observable carries it: the registry key and `rc.name`, the run record and
`--emit-format json`, the validation panel title, the env hint and the variable
that resolves, the config section, the vault entry read and the key `vault sync`
writes, the fingerprint, freshness and history keys, hook and event `job_name`,
`builtin info`, and completion. A class job reads its group's section.

**`invoke(fn)`.** A live registration matches by identity or `__wrapped__`. A
lazy registration with a filesystem source matches by definition site. Only a
lazy registration with no filesystem source (`<entry_point>`, `<dynamic>`) falls
back to module + qualname, and never after a site miss. More than one match in
either pass raises the existing `AmbiguousJobError`; no match raises
`JobNotFoundError`.

**Unchanged.** The script door still discovers the project from the working
directory, and the documents that said it bypassed the project were corrected.
These stay byte-identical: the `func <file.py>` listing, the unknown-function
message, the group-crossing and unknown-command refusals, and every project-door
spelling and alias. Values stored under a name that changed (`deploy.deploy`,
`ship_by_string`, `provision_db`) are not migrated, and the user re-syncs.

**Evidence.** `tests/surfaces/test_job_identity_parity.py` is the identity
matrix. One declaration table (`tests/surfaces/_job_identity_project.py`)
generates one project. The real `func` runs in a subprocess, cold then warm,
and a probe plugin dumps every observable. One comparison covers the whole
matrix: doors × working directory × file location × job shape × collision ×
cache. Each cell is green, a refusal asserted by its exact text, unreachable
with a stated reason, or the strict xfail for a class method through the script
door. The observable oracle compares each carrier with an explicit table of
registered identities, never with another carrier. Its negative cases (a wrong
but internally consistent identity, missing or raised carriers, a missing or
unexpected registration) are red against a checker that compares carriers with
each other.

With redirected streams, a missing required value shows the field validation
panel (`Validation failed for push-release`, `PUSH_RELEASE_<FIELD>`), as the
terminal-eligibility contract above requires. The resolving variable,
`PUSH_RELEASE_API_KEY`, is proven by a resolved value. Further evidence:
`tests/execution/test_lazy_materialization.py` and
`tests/execution/test_get_job_fallback.py` cover the `invoke(fn)` site and
provenance passes, including a still-lazy entry-point registration.
`tests/cli/test_single_file_name_collision.py`,
`tests/cli/test_single_file_cwd_isolation.py`,
`tests/cli/test_single_file_in_own_directory.py`,
`tests/config/test_env_name_rule_parity.py`, `tests/config/test_vault_identity.py`
and `tests/discovery/test_class_identity.py` cover the remaining rules. Seven
recorded sabotages each turned their named rows red. The feature artifacts are
recoverable from the parent of the pull request's final cleanup commit.

## Registered file door and explicit input preparation

The script door reaches the registered tree; the decision record is
`contributor/adr/049-explicit-input-collection.md` (explicit `PromptIfMissing`
collection, the run-scoped `RunRequest.input_collector`, one effective input
contract, the single `accepted_spellings` spelling rule and the
Functualize-owned command grammar with Click as a thin shell). This section
keeps what the ADR does not.

**What it changes in the identity section above.** A file is a source filter
over the registered tree, not a second identity. `func <file.py> <group> <job>`
uses the same canonical command tokens as the project door, including class
methods (`func jobs/db.py pg start-up` runs `pg.start-up`) and nested or dual
job/group nodes. The bare method spelling (`func jobs/db.py start_up`) refuses.
Retired raw, dotted, camel and underscore selectors refuse with the canonical
spelling, and the file listing shows the file's registered tree. These
replace the earlier "class method through the script door is a strict xfail"
and "the `func <file.py>` listing and spellings stay byte-identical" records.
Identity itself, `invoke(fn)`, the collision name and the unchanged-values
rule stand as written above.

**Prepared inputs and catalog generation.** Preparation resolves every source
once into a private, one-use token that is disposed on every exit; a stale or
reused token refuses that submission with `prepared_token_invalid`, with no
reread, no retry and no job body or effect. The application host owns an
opaque, monotonic catalog generation. It advances only on a committed semantic
change made through registration, replacement or refresh. It does not advance
for lazy materialization of the same admitted definition, a rejected
registration, an ordinary read, or a failed refresh that leaves the old
catalog installed. The engine reads the generation at preparation and again at
use, on the normal `app.execute(request_for(...))` path; a fresh invocation
prepares again against the new generation. A refresh concurrent with an
execution keeps its documented restriction.

**Reconciled repair decisions.**
- Workspace isolation: the warm loader and the discovery import set aside a
  sibling module cached from another project root while importing from a
  root, and restore it afterwards, so two roots in one process each run their
  own code cold and warm. Standard-library and installed modules are never
  displaced.
- Direct application callers keep the typed vault refusal: `app.execute`
  resolves sources strictly, so an inline credential declaration raises
  `ValueError` and an unreadable vault raises `VaultEntryUnreadableError`. The
  CLI refuses with exit 3 and a redacted remediation; wire surfaces keep their
  structured envelopes; there is no fallback and no provider contact.
- The composition example's `lab.release` workflow injects `LabOptions`, so
  `func lab --strict release` has a consumer. A walk's steps still do not
  inherit a mid-path flag, and the unused-group-option refusal is unchanged.
- The skill-router evaluation keeps the v2 lock, scenarios and notes as an
  unaltered historical record, pinned by digest like v1; the v3 freeze is the
  live lock for the current skill catalog.

**Documentation correction.** `func deploy web run v1 --env prod` is valid and
runs with `env = prod` (`docs/guides/group-options.md`); the group-options
shell scenario asserts that success and keeps the sibling-group refusal.

**Open.** The consolidated cross-family review of this work was performed from
the medium reviewer tier and discloses that gap; a heavy-tier re-review is
the maintainer's call and is not waived. Terminal-host switching and
simultaneous terminals remain a later-release obligation.

**Evidence.** The feature records are recoverable at commit `1b6809ce`
(`git show 1b6809ce:<path>`): `.spec/features/script-class-job-door/` holds
the shape, spec, contracts, plan and task graph, and `matrix/` holds the
baselines, the host and grammar checkpoints, `verification.md` (the A1–A14 /
D01–D32 obligation ledger and the M1–M16 mutation ledger),
`combined-proof.md` (the parent's acceptance rows on the combined head),
`reconciliation-baseline.md` and `reconciled-proof.md` (the reconciled
repairs, the 21 historical mutations re-run red and restored, and the final
combined verification). The parent's records are under
`.spec/features/single-file-job-identity/` at the same commit. The original
inputs remain on `sdd/script-class-job-door` (`760c59cf`) and
`sdd/single-file-job-identity` (`4ddbef73`); the parent's pull request is
#167.

## functualize-secrets-aws Tier 1 contracts

**Clause inventory.** The archived `contracts.md` (revision 2) carries nine
clauses, and every one is carried here without narrowing: C1 the public Python
surface of `functualize_secrets_aws`; C2 the `aws-sm://` / `aws-ssm://` reference
grammar the user's config speaks; C3 the entry points and package metadata; C4
what `func builtin vault` shows, observed and owned by core; C4b core's
`RemoteProvider` protocol text; C5 the environment variables the plugin and its
tests read; C6 the published example commands; C7 the scenario manifest; C8 the
CI job row. The binding surface is the approved `shape.md` at
`9f74b81df432ea3dd552dc73e6803c3247a8838e`.

**C1 — Public Python surface contract.** Kept names (member decision D4), every
one with a caller under `examples/`, are `HONOURED_KEYS` (tuple of `"account"`,
`"profile"`, `"region"`, `"role"`), `AccountMismatchError` (a `RuntimeError`
subclass), `AwsReference` (frozen dataclass: name, profile, region, role,
account; `.identity_key`), `InvalidReferenceError` (a `ValueError` subclass),
`ParameterStoreProvider` (a `RemoteProvider` whose `identifier()` is
`"aws-ssm"`), `SecretNotFoundError` (a `KeyError` subclass),
`SecretsManagerProvider` (a `RemoteProvider` whose `identifier()` is
`"aws-sm"`), and `parse_reference((reference: str) -> AwsReference)`.
Removed (D4b): the module function `clear_credential_cache()`, which emptied a
module-level cache (a forbidden pattern) and had no caller outside the package.
Provider members are `__init__(self) -> None` with no arguments (core
instantiates the entry point), `identifier(self) -> str`, `is_ready(self) -> bool`
(meaning tightened by spec B4), `fetch(self, reference: str) -> str`, and
`clear_credential_cache(self) -> None`, which drops this provider's cached role
assumptions only. Reaching that method from an app in a long-lived process is
`app.config_registry.list_remote_providers()["aws-sm"].clear_credential_cache()`;
the same method exists on the `aws-ssm` provider, and it does not erase the
local vault, change a profile, revoke AWS credentials, or clear another
provider's or app's cache, the cache key being `(profile, role, region)`.
Importing the package and instantiating either provider does not import
`boto3` or `botocore` (spec B10), and `boto3` is imported on the first `fetch`.
Names added by this feature, binding under the approved shape, are
`UnknownOverrideError(InvalidReferenceError)` for an unknown override key,
`BinarySecretError(ValueError)` for an SM secret holding `SecretBinary`,
`CredentialsNotFoundError` for no credentials in any chain,
`SsoSessionExpiredError` for an SSO token expired and not refreshable,
`RegionNotSetError` for no region from reference, profile or env,
`EndpointUnreachableError` for a failed connection to the AWS endpoint, and
`AccessDeniedError` for AWS refusing the call (`AccessDenied*`). Each is in
`__all__`, in the README's failure table with cause and remedy, and has an
example caller; existing classes keep their names and bases;
`BinarySecretError` identifies a valid reference whose stored value is binary
and is not an `InvalidReferenceError`; and messages name the entry and the
remedy and never contain a value or a credential.

**C2 — Reference grammar contract.** The user's config surface is one
`[[vault_secret]]` table with `job = "<job>"` and/or `group = "<group>"`,
`field = "<secret-marked field>"`, and
`source = "aws-sm://<secret-id>[?<key>=<value>[&...]]"`,
`source = "aws-ssm://<parameter-name>[?<key>=<value>[&...]]"`, or the pipe form
`"<source> | <source> ..."` (core's fallback chain, up to 5).

| Key | Value shape | Meaning |
|---|---|---|
| `profile` | non-empty | named profile from the shared AWS config; replaces the ambient chain for this value |
| `role` | `arn:aws[-partition]:iam::<12 digits>:role/<name>` | role assumed from the profile or ambient identity |
| `region` | region-shaped (`us-east-1`, `us-gov-west-1`, …) | client region |
| `account` | 12 digits | assertion against the resolved identity; never a selector |

The optional `?` is present only when at least one complete `key=value` entry
follows it; refused before any AWS call are an empty name, a trailing `?`, an
empty entry (`&&` or trailing `&`), an empty key or value, a repeated key, a
missing `=`, an unknown key, and a malformed `account`/`region`/`role`. `+` is
literal and `%XX` decodes. The README's tables and examples use only this form;
the inline `field = "aws-sm://…"` form is not published anywhere in the package.

**C3 — Entry points and package metadata contract.** The entry points are
`aws-sm = "functualize_secrets_aws:SecretsManagerProvider"` and
`aws-ssm = "functualize_secrets_aws:ParameterStoreProvider"` in the
`functualize.remote_providers` group. `dependencies` carries
`functualize>=0.5.0,<0.6.0` as released in 0.5.0, set in the release PR beside
the version bump (D3c), so on this branch it stays
`functualize>=0.1.0,<1.0.0`, and `boto3>=1.34.0`, tested at that floor.
Classifiers are `Development Status :: 3 - Alpha` (unchanged), Python 3, 3.11,
3.12, 3.13, and `Typing :: Typed`; `license = "Apache-2.0"` with no
`License ::` classifier. The wheel contains
`functualize_secrets_aws/py.typed` and the licence files. The distribution
name, import name and entry-point names are unchanged, and the package is not
in `[all]` and not in the standalone binary.

**C4 — `func builtin vault` contract (observed, owned by core).** The plugin
does not render these surfaces; it must make them true: `vault status` lists
`aws-sm` and `aws-ssm` under `Providers:` when installed; `vault sync` prints
one line per failed entry naming the provider identifier and the failure and
exits `ExitCode.REFUSED` when anything did not land
(`src/functualize/app/utils.py:2121` today prints
`<provider>: <ExceptionClass> during fetch`), and this feature leaves that
rendering alone while making `<ExceptionClass>` one of C1's names for every
failure `spec.md` B8 lists; `vault status`, `vault list` and `vault inspect`
omit synced values and credentials in both plain and `--json` output, the same
holding for stdout, stderr, log records and exception text at default and INFO
logging; and at DEBUG `vault sync` passes botocore request headers and response
bodies through unchanged, which may contain values and an access-key ID — the
approved exception, not a clean-DEBUG guarantee.

**C4b — Core's `RemoteProvider` protocol text contract (D8).** The signature is
unchanged (`identifier`, `is_ready`, `fetch`), and the docstrings say that
where credentials come from is each provider's business (environment, a
per-value override in the reference, a local CLI session) and that whatever the
source, a provider never writes a credential to disk or into the vault and
never puts one in an exception message; `is_ready()` answers, cheaply and
without network calls, whether the provider can attempt a fetch at all,
returning `False` only when no fetch could succeed and, when readiness depends
on the reference, returning `True` and letting `fetch()` raise a specifically
named exception, because `vault sync` reports a failure by exception class name
only.

**C5 — Environment variables contract.** The plugin and its tests read exactly
these: `AWS_ENDPOINT_URL`, read by botocore (not the plugin), pointing every
client at an emulator; the standard AWS chain (`AWS_PROFILE`,
`AWS_ACCESS_KEY_ID`, …, shared config files, SSO cache), read by botocore, as
the ambient identity when a reference names no `profile`; and
`FUNCTUALIZE_REQUIRE_EMULATOR`, read by the plugin's test fixtures only, where
`1` turns "no emulator reachable" from a skip into a failure (shared with the
bitwarden feature, D1).

**C6 — Published example commands contract.** `examples/vault_sync_journey/`
publishes the README's steps — export a vault key, `func builtin vault sync`,
then the job command — and needs the emulator (`AWS_ENDPOINT_URL`) or real
AWS; `examples/check_references/` publishes one command that checks a config
file's `aws-sm`/`aws-ssm` sources offline and prints one line per problem, and
needs nothing, no network; `examples/README.md` names both and gives each
command.

**C7 — Scenario manifest contract.** One file in the plugin package, in the
format of `examples/docs/scenarios/*.toml` (`[scenario]`, `[source]`,
`[[steps]]` with `engine`, `command`, `expected`), lists every command
published by the README, `examples/` and the docs sections that name this
plugin; each step is either run in CI or names its owning developer-run tier
(`credential-live` for separately authorized real AWS), and an unrun live step
is recorded as not run and does not fail the PR or tag gate.

**C8 — CI job row contract (shared shape, D1).** The row is
`plugin-credentials`, marked `TRANSITIONAL(plugin-suites matrix)`, with
`needs: spec-only-change`, the name
`plugin-credentials (${{ matrix.plugin }}, ${{ matrix.python }})`, and
`strategy.fail-fast: false` over `matrix.python` `["3.11", "3.12", "3.13"]` and
`matrix.plugin` including `functualize-secrets-aws`, whose `include` entry pins
the emulator `floci/floci@sha256:<pinned>` with a readiness check and
`AWS_ENDPOINT_URL`; the row sets `FUNCTUALIZE_REQUIRE_EMULATOR: "1"`; every
row's steps are identical — plugin tests, examples, `mypy <pkg>/src`, and
`build` → `twine check --strict` → fresh-venv wheel install with entry-point
load and `pip check` — with the emulator start the only row-gated step
(`if: matrix.plugin == ...`); and no repository secret and no real AWS
credential is referenced.

The feature artifacts are recoverable from the parent of the pull request's
final cleanup commit with
`git fetch origin refs/pull/155/head && git show FETCH_HEAD^:.spec/features/secrets-aws-tier-1/contracts.md`.

## Terminal eligibility for prompt collectors

**Collector contract.** The host routes prompt requests through
`FunctualizeApp.collector()` to `_engine/surface_routing.py:active_collector()`.
A human terminal is available only when both stdin and stdout are TTYs; an
`isatty` probe that raises counts as unavailable. A controlling terminal behind
a redirected standard stream does not make the run interactive. The router
applies that condition to both pushed and registered collectors. A collector
can declare `needs_terminal = False` to remain eligible off-terminal; an absent
attribute means `True`. This optional declaration does not become a required
`PromptCollector` protocol member. Among eligible collectors, the existing
topmost-pushed, then first-registered, then stdin-fallback priority remains.
Event fan-out is unchanged.

**Job-author contract.** The existing `Prompt.ask(PromptRequest)`,
`Prompt.text`, `Prompt.confirm`, `Prompt.choice`, and `RunContext` prompt
signatures and `PromptRequest` fields remain. With no eligible collector, a
required prompt without a default raises `InputNotAvailable` and a job-body
failure exits 1. A declared default yields
`PromptResponse(value=<default>, source="default")`. EOF, an empty string, or
pipe bytes never become an inferred answer. The rule covers destructive and
neutral confirmation, text and secret input, selection, multi-selection, and
acknowledgement. No ineligible path calls `input`, `getpass`, or a console read,
consumes or closes stdin, or emits a password echo warning. A job may read all
of its piped stdin after a defaulted prompt. A collector explicitly declared
headless may answer under its own contract.

**Existing refusal contracts.** A required Pydantic config field absent from
all sources retains its original field-level validation panel, config-source
hint, and exit 2 on every route; the job body never starts. This is the
approved D1=A behavior. A missing shell sudo password retains
`MissingValueError` and exit 2. With both streams on a TTY, a typed response
remains effective, a secret remains masked, and typed destructive confirmation
can succeed. Redirecting stdout from an otherwise terminal-run command now
causes terminal-dependent prompts to refuse.

*Superseded in part by* **Typed prompt answers and run-scoped prompt
authority** *below: the terminal pair is now the run's own (stdin with stdout, or
with stderr under machine formats), authority comes from the run's grant, and
the stdout surface answers by intent.*

**Boundary.** This change is the eligibility decision in `active_collector`,
scripted test collectors that declare headless operation, and its public-route
matrix. It does not change `StdoutSurface` intent semantics on a terminal,
consult `/dev/tty`, edit the inline plugin, add MCP or HTTP headless collectors,
or change existing message wording. It introduces no CLI flag, environment
variable, public exception, event payload, API response type, or schema. The
only production dependency remains `_engine` → `_types` and `_engine` →
`_engine`; `executor.py` is unchanged.

**Evidence.** `tests/execution/test_surface_routing.py` covers stream probes,
default-terminal declarations, explicit headless opt-out, and stack/registry
priority. `tests/integration/test_noninteractive_prompt_refusal.py` runs
core-only and inline-plugin `func` processes with isolated HOME and XDG roots,
a disabled keyring, and bounded stream probes. Its off-terminal matrix spans
data-pipe, closed, and TTY stdin against piped or TTY stdout, seven intents,
and absent or declared defaults. Separate sharp cells prove missing-secret
validation, no destructive pipe confirmation, no password fallback, intact
stdin after a default, live-job refusal, sudo refusal, and masked interactive
secret plus typed confirmation on tty/tty. The tty/tty coordinate is excluded
from the off-terminal matrix because it is interactive and is exercised by
those separate tests. The feature artifacts are recoverable from the parent
of the pull request's final cleanup commit.

## Typed prompt answers and run-scoped prompt authority

Decision record: `contributor/adr/048-a-run-owns-its-prompts.md`. This section
carries the durable half of the feature's spec, contracts and acceptance
evidence; it supersedes, in part, *Terminal eligibility for prompt collectors*
above (the pair is now the run's own, and the stdout surface's intent semantics
did change).

**Answer contract (job-facing).** `rc.prompts.ask/confirm/choice/text`
signatures are unchanged, and `PromptRequest`, `PromptResponse`,
`PromptIntent`, `PromptChoice` and `InputNotAvailable` are unchanged
(`_types/interactivity.py` has no diff). On every terminal route — the stdout
surface of a `live: Live` job (cold and warm), the TUI's stdout handoff, and the
stdin fallback — the response comes from `_primitives/prompt_answers.py`:

| Intent | Typed | Empty (Enter) |
|---|---|---|
| neutral / proceed confirm | `y`/`yes` → `True`; else `False` (`user`) | declared default (`default`); `True` (`user`) with none |
| destructive confirm | `yes`, any case or spacing → `True`; else, incl. `y` → `False` | `False` (`user`) |
| select | an enabled choice's number → its `value` (`user`); unknown/disabled → asked again under one deadline | declared default (`default`); none → asked again |
| multi-select | numbers → enabled values in choice order (`user`); select-none → `[]` (`user`), overriding any default | declared default (`default`); `[]` (`user`) with none |
| text / secret | the text (`user`) | declared default (`default`); `""` (`user`) |
| acknowledge | `True` | `True` |

Cancel/EOF → `(None, "cancelled")` even with a default; elapsed `timeout` →
`(default, "timeout")`. The plain presentation spells select-none `-`; that
spelling is not product grammar. A `SELECT` default must be an enabled choice
and every `MULTI_SELECT` default item too, else `ValueError` naming job,
question, default and enabled values, raised by `validate_request` before
anything is drawn, paused or read, on every path. A secret has echo turned off
before the question is written and restored on every exit; a terminal that
cannot hide input is never read (`no_owner` with the secret reason). On Windows
`getpass` is used only when `sys.stdin is sys.__stdin__`, it is a console, and it
is this run's stdin, with `GetPassWarning` escalated to a refusal. The refusal
text is `Job '<job>' cannot ask '<question>': <reason>. Pass default= …` with
reason `no terminal owner`, `terminal busy with another prompt`, or the secret
reason; it never carries the default. An explicit in-job required prompt refused
off a terminal fails the job (exit 1, as before); the missing-config refusal
keeps exit 2.

**Authority contract (internal, delivery-facing).** `RunRequest.interaction`
(`InteractionGrant(terminal, lineage)`) is resolved by
`resolve_interaction(request, *, ambient=None)` from each door's
`SurfacePolicy.prompt_authority` — `terminal`: `func.*`, `app.cli`,
`app.execute`, `func.builtin`, `tui.*`; `headless`: `mcp.*`, `http`, `lambda`,
`event.job-submit`; `inherit`: `invoke`, `invoke.parallel`, `engine.step`,
`engine.dependency`, `app.parallel`. It only lowers; it is outside equality,
hash, `repr` and every wire payload; `nested_request` copies it;
`interaction_scope`/`current_interaction` are the `ContextVar` re-entry scope set
by `engine.run`. `app.execute_parallel` gives its batch one grant (the caller's,
or a fresh `app.execute` grant outside any run). Public reach:
`functualize.app.utils.with_interaction(request)`. Host protocol:
`collector(request)`, `live_zone(request)`, `push_surface(surface, *, lineage)`;
`None` means headless only. `stdout_live_session(app, descriptor=None, *,
request)` takes its stream from `request.output_format` and binds to its
lineage. A terminal collector eligible under `json`/`ndjson` exposes
`prompt_output` on stderr; the legacy inline plugin does not and keeps only
normal-format eligibility.

**Ownership contract.** One `TerminalOwner` per app (`_primitives/terminal_owner.py`):
an in-app single flight plus a POSIX non-blocking `flock` on a fresh open of the
terminal device; `claim()` yields `acquired`/`busy`/`unavailable` and releases
only what it acquired. The router wraps every terminal-dependent selection in
it. A second simultaneous terminal prompt — same app, another app, another
process on the same terminal — resolves busy without drawing or reading.
Windows: one application per process prompting at a time. On the stdout surface
one prompt owns the presentation window; event lines and writes are held and
written once each in order afterwards, with one final live frame; producers never
wait.

**Streams.** Under `--emit-format json|ndjson` the live zone, scrollback lines
and every prompt are on stderr and stdout carries only the document, with stdout
redirected or on a terminal. The stdout surface's Rich `Live` redirects stdout
only when it draws on stdout. Restriction: a process emitting a machine document
must not run concurrent normal-format runs that write stdout themselves.

**Acceptance evidence** (all in the tree): answer table and validation —
`tests/primitives/test_prompt_answers.py`, `test_prompt_request_validation.py`,
`test_plain_prompt.py`, `test_plain_prompt_secret.py`; collectors —
`tests/engine/test_stdin_collector_shared.py`, `tests/ui/test_stdout_surface_ownership.py`;
grant and engine — `tests/types/test_interaction_grant.py`,
`tests/engine/test_interaction_resolution.py`, `tests/app/test_with_interaction.py`,
`tests/app/test_execute_parallel_authority.py`; routing and ownership —
`tests/primitives/test_terminal_owner.py`, `tests/app/test_app_terminal_owner.py`,
`tests/execution/test_prompt_eligibility.py`,
`tests/execution/test_routing_authority_integration.py`,
`tests/execution/test_tty_live_lineage.py`, `tests/execution/test_prompt_paths.py`,
`tests/execution/test_prompt_authority_concurrency.py`; end to end through real
`func` processes, cold and warm (`slow`) — `tests/e2e/test_stdout_prompt_intent_pty.py`,
`test_machine_format_prompt_streams.py`, `test_handoff_prompt_pty.py`,
`test_prompt_eligibility_plugin.py`, `test_secret_prompt_pty.py`,
`test_run_scoped_ownership.py`, `test_machine_purity_concurrency.py`,
`tests/integration/test_stdout_prompt_redirect.py`. The harness
`tests/e2e/_prompt_e2e.py` honours `PROMPT_E2E_MODULE=1` (run `func` on the
current interpreter), which is how the Textual floor 8.0.0 and latest 8.2.8 were
each run green over the interactive selection. Twelve sabotages (raw stdout
answer; surface opened on stdout under json, cold door and warm door; pair TTY
check dropped; fallback off the presenter; owner released before collecting;
`no_owner` without validation; fallback stream fixed per process; stream check
skipped; grant ignored; lineage ignored; supplied grant not intersected;
fallback unwrapped) each turned named tests red and were restored. The feature
artifacts are recoverable from the parent of the pull request's final cleanup
commit.

**Open, carried.**

- *Windows console witness* for secret prompts (no echo, restore) on a real
  console: owner-deferred and non-blocking; CI's `keyring-platforms` Windows leg
  runs the substituted-console units and a ConPTY attempt that reports only.
- *Spec wording*: the acceptance text said a refused required in-job prompt exits
  2; it exits 1 as before (exit 2 is the missing-config path's). Under `func`,
  cold and warm runs both reach the eager door (`click_params`); `lazy_command`
  serves an embedded app's own CLI for deferred-import jobs.
- *Measurement convention*: the `FunctualizeApp` budget is the executable-line
  count of `tests/test_facade_loc_limits.py` (316 of 320 before and after this
  change), not a plain line count of the class.
- Two pre-existing timing tests (`test_invoke_capture`'s timed-out child,
  `test_walk_claims_through_the_port`'s slow claim) failed once each under
  `-n auto` load and pass alone.

## Host-owned terminal prompts

Terminal prompt routing is part of core. The direct CLI, its STDOUT live zone,
the inline TUI, and a mounted job-owned `TextualApp` each attach a collector
only for the window in which they own the terminal. The innermost attached
window answers, and each host answers only the run whose lineage it was
attached for (ADR-048). `surface_gate.terminal_host(app, descriptor, request, *,
uses_live)` is the one direct-run door decision for cold dispatch, warm
dispatch, and a TUI handoff; it opens the host from the run's own request. Its STDOUT predicate covers `live: Live`, an
eligible ambient construct, and an explicit STDOUT preference. An EXCLUSIVE
job does not get a competing STDOUT zone. Gate prompts use these same routes.

**Job-author contract.** `RunContext`, `TTY`, and `Live` remain the job-facing
types. `rc.prompts.confirm(question, *, destructive=False, default=None,
context_message=None, context_data=None) -> bool`,
`rc.prompts.choice(question, choices, *, default=None,
context_message=None) -> str`,
`rc.prompts.text(question, *, default=None, secret=False, placeholder=None,
validator=None, context_message=None) -> str`, and
`rc.prompts.ask(request: PromptRequest) -> PromptResponse` retain their
signatures, defaults, and exceptions; `tty.run(app) -> Any` does too. What
changes is the answering host. A `tty: TTY | None` job started from bare
`func` is handed the real terminal and a live handle; it never runs in PANEL.
Calling `tty.run` makes that window EXCLUSIVE. Without a terminal it receives
`None` and takes its non-TTY path. A job that stays in the panel declares
`live: Live` and uses `live.panel`. A required `tty: TTY` job refuses before
the body off-terminal with `ExitCode.REFUSED` (3).

**Shared types and answer meanings.** `PromptIntent` retains all eight
members: `CONFIRM_DESTRUCTIVE`, `CONFIRM_NEUTRAL`, `CONFIRM_PROCEED`, `SELECT`,
`MULTI_SELECT`, `TEXT_INPUT`, `SECRET_INPUT`, `ACKNOWLEDGE`.
`PromptRequest` retains every field, including `source_job` filled by
`Prompt.ask`. `PromptResponse` retains `value`,
`source ∈ {"user", "default", "timeout", "cancelled"}`, and
`was_cancelled`, `was_timeout`, and `is_user_input`. `PromptCollector.collect`
blocks its caller until answered, timed out, or cancelled. `Surface`,
`LiveConstruct`, and `needs_terminal` are unchanged. No new exception type is
introduced: a required prompt with no default and no eligible collector raises
`InputNotAvailable`.

The inline widget, panel collector, job-owned modal, and plain stdin fallback
share these value and source semantics:

| Intent or event | Answer contract |
|---|---|
| Destructive confirm | Only an explicit `yes`, in any case or spacing, gives `True`; anything else, including empty input, gives `False`. One keypress cannot confirm it. |
| Neutral or proceed confirm | `y` or `yes` gives `True`, anything else `False`; empty input uses an explicit default with `source="default"`, or `True` without one. |
| Select | Returns the value of exactly one enabled choice; empty input uses an explicit default with `source="default"`. A disabled choice is never returned. |
| Multi-select | Returns enabled choice values in choice order; empty input uses an explicit default with `source="default"`, or `[]` without one; an explicit select-none gives `[]`. |
| Text or secret input | Returns the entered text; empty input uses an explicit default with `source="default"`. A secret is never echoed or put in a snapshot, transcript, log, or event. |
| Acknowledge | Returns `True`, including on empty input. |
| Cancel key, Ctrl-C, or EOF during a prompt | `PromptResponse(value=None, source="cancelled")`; the job continues and a confirm reads `False`. It never invents a default. In PANEL, only the prompt closes. |
| Timeout | `value=request.default`, `source="timeout"`, then the prompt closes. The plain stdin fallback honours this on POSIX; where its read cannot be bounded, the prompt and docs say so. |

**Plugin and embedder contract.** `FunctualizeApp.push_surface(s, *, lineage)`
and `pop_surface(s)` are ADR-048's. A pushed collector answers only in its
window and only for the lineage it was pushed for, and the innermost wins. `app.extensions.register_surface(s)` also
keeps its signature. Registered Surfaces still receive events; a registered
collector answers only when no host attached a collector for that run, so it
cannot pre-empt the CLI, TUI, or job-owned app. An unclaimed interactive
embedder at a TTY uses a fresh `StdinCollector`; no module-level collector
singleton persists. Without a terminal owner, a prompt returns its default
with `source="default"` or raises `InputNotAvailable`. If a host is already
showing a prompt, a second concurrent prompt is busy and takes that same
no-owner result; it is not stacked, queued, or nested, and the first prompt
is unaffected. The `InputNotAvailable` diagnostic names, in this order, the
job, the question, the reason (`no terminal owner` or `terminal busy with
another prompt`), and the remedy (pass `default=` or run at an interactive
terminal), with no secret value.

**Observable host matrix.**

| Context | Collector and boundary |
|---|---|
| Direct `func <job>`, stdin and stdout TTYs, no STDOUT zone | Core inline Textual prompt from `functualize.ui`; one inline widget per prompt, no full-screen takeover and no `input()` fallback. |
| Direct CLI with a STDOUT zone | `StdoutSurface` prompt, with live refresh paused for the answer and resumed in the same run; no competing Textual app. An explicit STDOUT hint without `live` uses this row. |
| Direct CLI with either stdin or stdout redirected, or in CI without a PTY | No terminal collector: default or `InputNotAvailable`; no stdin read and no Textual app. |
| Bare `func` to a PANEL job | In-panel collector of the running inline TUI; the TUI stays mounted and responsive, with no second app or stdin read. Live updates remain in the panel and resume after the prompt. |
| Bare `func` to a STDOUT handoff | After the TUI exits, the same collector as the matching direct-CLI row; TUI draws nothing during the run, then may return. |
| Bare `func` to a required `tty: TTY` job | Its job-owned `TextualApp` modal while mounted; TUI neither draws nor collects during the run. |
| `tty.run(TextualApp(...))` | That app's modal only while its window is mounted; an unmounted app never answers. |
| MCP, HTTP, Lambda, CI, or another headless adapter | Nobody unless the adapter supplies a headless policy; no Textual or `input()`. |
| A second concurrent prompt to a busy host | Default or `InputNotAvailable`, without stacking or nesting a prompt. |

`NO_COLOR` changes colour only. A 40-column terminal still shows the question
and choices. `TERM=dumb` on a TTY uses the plain presentation with the same
answers. `CI` with a real PTY does not itself change ownership. With
`--emit-format json` or `ndjson`, stdin and **stderr** determine ownership:
prompts and any STDOUT live zone render on stderr, while stdout remains a
parseable document without prompt text, ANSI, or box drawing. A redirected
stdin or stderr makes that format headless. A piped direct CLI required prompt
fails promptly with `InputNotAvailable` on stderr and a nonzero exit; a
required `tty: TTY` job uses its existing refusal text and exit 3.
An ordinary TTY `func <job>` keeps the job's exit code as before this change.

**Public UI and kernel boundary.** `functualize.ui` exports `MODAL_CSS`,
`Display`, `FuncEvent`, `PromptDock`, `PromptModal`, `StdoutSurface`,
`TextualApp`, `inline_prompt_session(app, *, request)`, and
`stdout_live_session(app, descriptor=None, *, request)`. `PromptDock`
is a `PromptCollector` Textual widget for prompts within any layout; the TUI
panel uses it. `PromptDock` and `inline_prompt_session` each have an
`examples/` caller. The inline collector class and per-intent presentation
remain internal. Kernel layers (`functualize.app`, `functualize.job`, and the
underscore-prefixed layers) import no Textual. A host collector is detached
at the end of its run window, including errors; no collector instance outlives
that window. Prompt routing depends on the attached host for that run, not
module state or installed plugins. One PANEL job at a time remains the rule.
This feature adds no session store, pending-prompt persistence, or event run ID.

**Packaging and retirement.** `functualize[cli]` still supplies
`textual>=8.0`, `textual[syntax]>=8.0`, and
`textual-autocomplete>=4.0.0`; its floor and latest Textual release are test
targets. `[all]`, `[tool.uv.sources]`, the plugin catalog, and the
`full-interactivity` scaffold no longer install or declare the old inline
plugin. The scaffold's prompt comes from `[cli]`. The old
`functualize.plugins` entry point named `inline` is absent from the workspace.
The loader skips an installed retired `functualize-inline` distribution (any
version, including the full `0.5.0` and `0.5.1`) before importing any of its discovered or domain-provider entry
points, logging once: "functualize-inline is retired; its prompts are built
into functualize[cli]. Run `pip uninstall functualize-inline`." This keeps
its old fallback from reading piped stdin. No new CLI flag, setting, or
environment variable accompanies the routing change.

The old package remains only as a code-free
`TRANSITIONAL(retire-after-tag)` tombstone (metadata, README, LICENSE,
NOTICE): a version above the full `0.5.1` already published, `Development Status :: 7 - Inactive`, a
dependency on `functualize[cli]>=<that core release>`, and no entry point.
Its README points readers at `functualize[cli]` for prompts and tells them to
uninstall `functualize-inline`.
The next core release publishes it once through the existing workspace build.
After that tag, the first commit removes the tombstone and reduces the
publishing counts; the project owner archives its PyPI project and removes
its trusted publisher. Old pinned releases are neither yanked nor deleted.

**Evidence.** Acceptance requires pexpect PTY
transcripts for direct `func <job>` and bare `func` answering by keystrokes.
The scripted pexpect conversations in `tests/e2e/test_prompt_routing_pty.py`
and `tests/e2e/test_tui_prompt_routing_pty.py` are the intended transcript
checks. The branch also carries Textual snapshots of the shared intent
presentations at 80 and 40 columns (without secrets), headless and busy
refusal tests, and cold/warm dispatch parity. No new
user-facing runtime file is written. ADR-048's shared answer table, which this
work builds on, gave the STDOUT zone typed answers: a choice is picked by its
number and a secret is not echoed. Picking a STDOUT choice with the arrow keys
is not supported and stays a strict xfail. This section preserves
the contracts from the branch artifacts after their required pre-merge
removal; the PR's earlier commits retain the original review record.

## Selected domain providers are activated at boot

**The job-author contract.** A job declares `ai: AI` (from `functualize_ai`) or
`tasks: Tasks` (from `functualize_tasks`). Both are the existing importable
classes, and both are injected parameters. Neither adds a command-line option,
a positional value, or a schema property, on any surface. Supplying either name
at the call door is refused like any framework-supplied argument: `Argument 'ai'
is supplied by the framework, not the caller. Remove it from the call`.

**Selection is project configuration, and nothing else.**

- `[ai] provider = "<name>"` / `[tasks] provider = "<name>"` chooses one
  installed implementation. `<name>` is the entry-point name in the group that
  the domain's metadata names: `functualize.ai_providers`,
  `functualize.tasks_providers`.
- Omitting the key chooses the only installed implementation.
- Omitting it with several installed is ambiguous.
- There is no job-level selector: no `@job` keyword, and no second `Annotated`
  marker beside `Provide`.
- Two installed providers with none configured, or a configured name that is
  not installed, activate nothing and log a warning that names the key. An
  unknown or ambiguous selection never becomes a silent default.

**Boot order.** Domain metadata is read from `functualize.domains`. Each record
names its provider entry-point group and its job-facing capability class.
Domain selection runs as boot step 4a, *before* the plugin loader (step 4).
`DomainRegistry.active_entry_points()` hands the selected entry points to
`PluginLoader.load_all(domain_providers=...)`. They then register through the
normal plugin host, like any `functualize.plugins` entry point:

- `disabled` matches either the entry point's name or the plugin's name;
- their ready hooks run before `APP_READY` completes and before the DI registry
  freezes, with resolved configuration available.

Before this change the selection ran after the loader and was reporting-only,
so `ai: AI` and `tasks: Tasks` were always refused.

**Admission and execution use one binding.**

- A job that needs a domain capability is admitted only if its job-facing type
  has a DI binding after the ready hooks. The engine resolves that same binding
  when it invokes the job.
- `functualize-tasks-local` binds `Tasks` (over its `LocalTaskProvider`) as
  well as `TaskProvider`.
- `functualize-ai-pydantic` binds `AI` as a singleton factory. The ready hook
  binds once per app, so a replayed hook is a no-op. The provider, `pydantic_ai`,
  `AIConfig` and the in-memory-budget advisory all arrive with the first
  resolution. A project with no AI job therefore gets an empty stderr and a
  plugin import of ~13 ms, and a provider that fails to build fails the call
  that resolved it. The concrete `PydanticAI` type is not bound.
- Cold and warm boots make the same decision, from the installed entry points
  and project configuration as they are now. The descriptor cache layout is
  unchanged: availability is admitted at every boot, never cached.

**A refusal says what to do, and the CLI exits nonzero.**

- No AI provider: the reason includes `Install functualize-ai-pydantic`.
- No Tasks provider: the reason includes `Install functualize-tasks-local`.
- Several AI providers and no selector: the reason includes `[ai] provider = "<name>"`.
- Several Tasks providers and no selector: the reason includes `[tasks] provider = "<name>"`.
- A configured name that is not installed: the reason includes that name and
  its key, e.g. `` `[ai] provider = 'nope'` ``.

The package names are literals in `_app/boot.py`, because a package that is
not installed cannot describe itself. Every other class keeps the generic
refusal. The remedy is added to the admitted contract, so the boot report, the
engine's bind refusal and a refused CLI command all carry the same reason.

**Where it is proven.**

- Activation: `tests/integration/test_domain_provider_activation.py`.
- Refusals: `tests/integration/test_domain_provider_refusals.py`.
- Parity: `tests/integration/test_domain_capability_parity.py`. Its doors are
  `func file.py job`, `func job` from the CWD (on the `func` and app-script
  surfaces) and `FunctualizeApp.execute`, each on cold and warm boots. The AI
  job reaches PydanticAI's `TestModel`.
- Single-file mode writes no discovery cache, because the named file is
  imported explicitly on every run. Its warm row is therefore a second,
  cache-independent run.
- Laziness: `plugins/domains/functualize-ai-pydantic/tests/test_plugin.py`.

**The two examples.**

- `plugins/domains/functualize-tasks/examples/todo`: `plan_release(tasks: Tasks, rc)`
  receives `Tasks` by injection and no longer builds `MockTasks()` inside the
  job. Its test runs it as a unit with `MockTasks` and through a `FunctualizeApp`
  with the local provider.
- `plugins/domains/functualize-ai-pydantic/examples/travel_plan`:
  `test_travel_plan.py` runs the documented `func travel_plan.py run --city Tokyo`
  offline (`AI_MODEL=test` selects `TestModel`). It reaches the model and gets a
  structured `TravelPlan`, and `--help` offers no `--ai`.

**Open, not this feature's.**

- `PydanticAIPlugin` resolves `[ai]` (for example `model`) only from the
  environment rung (`AI_MODEL`). `[ai] model` in `.functualize.toml`,
  `functualize.toml`, `pyproject.toml [tool.functualize.ai]` or
  `.functualize/config.toml` does not reach it (measured). Domain selection,
  meanwhile, reads `[ai] provider` from `.functualize.toml`.
- CI collects neither `plugins/domains/*/examples` directory.

The branch artifacts remain recoverable after merge from the parent of the
cleanup head: `git fetch origin refs/pull/151/head && git show
FETCH_HEAD^:.spec/features/domain-capability-injection/contracts.md`.

## One parameter contract behind every surface

Discovery classifies every job parameter and every config-model field once,
into a parameter contract that the descriptor cache stores. The contract says
what kind of input the parameter is: a caller input, a wire-only input, a
config field, something the framework supplies, or refused. It also carries
the parameter's value shape, its command-line spelling and its JSON Schema.
Every surface reads that one decision, on cold and warm boots alike and
under `from __future__ import annotations`: the click command, completion, the
SmartBar and the inline TUI, `func builtin info schema`, MCP, HTTP, Lambda,
and the AI tool scope. Calls bind at one door in the engine before dependency
injection: a value is converted to the declared type or refused, the caller
never reaches an injected parameter, and a refused call ends `Invalid` (exit 2,
HTTP and Lambda 400, MCP `isError`).

A declaration nothing can supply is refused at discovery, not at call time:
`REJECTED_DISCOVERY` is decided from the declaration, and provider
availability is admitted at every boot. The answer therefore does not depend
on which boot path or config source asked. A field no CLI flag, environment
variable, config file or `.env` can fill is refused for all of them alike. The
job stays listed, the refusal is reported once per declaration as
`UnsupportedParameter`, and every call is refused with its reason (ADR-018). A
config field resolves through the ladder CLI → environment → config file →
default. A `.env` file is loaded into the process environment at boot without
overriding variables already set, so its values take the environment rung and
outrank the config file. The click option carries no default of its own, so
the ladder's precedence holds on every boot.

An app-script command for a refused lazy job returns the shared refusing
command before Click parses arguments. Every non-help call exits 2 with one
`Error:` line naming the job, parameter and remedy, without a traceback. The
design was approved before implementation. The branch artifacts
remain recoverable after merge from the parent of the cleanup head:
`git fetch origin refs/pull/144/head && git show FETCH_HEAD^:.spec/features/refused-lazy-app-command/spec.md`.

`info schema`, the MCP tools and their schema exports, and the app-wired AI
tool scope publish `job_input_schema`, with cached group options merged once
([ADR-010](../contributor/adr/010-job-schema-in-core.md)). The AI tool scope
now offers a job's inherited group inputs when the app has their declarations;
its published schema matches `func builtin info schema` and MCP `tools/list`
for that job. Removing `FieldDescriptor.type_annotation` and its `type`
alias from `functualize.types` is a free pre-release break:
`FieldDescriptor.contract` replaces both, and the cache stores the type only
there. The parameter parity test pins the shipped behaviour on ten surfaces:
`--help`, bash and zsh completion, the SmartBar, the inline TUI, `info`, the
MCP schema and MCP call, HTTP and Lambda. It does not cover the AI tool scope;
the group-options surface parity suite covers that cell. Its declaration matrix
also renders the *Which parameters are inputs* table in the jobs guide.

The app-injected `AI` keeps the app's job registry and group declarations as
optional values on the base class, their single owner; `PydanticAI` forwards
both to it. At app readiness, the provider plugin supplies that registry and
reads the group declarations from the app-fingerprinted discovery cache through
public core functions. An app-injected `ai.run(prompt, tools=scope)` therefore
offers matching app jobs without a caller `job_registry=` argument.

`ToolScope.to_tool_defs(job_registry, *, group_context=None) -> list[ToolDef]`
accepts those cached declarations without a new required argument or a
missing-context error. With context, it passes the declaration map and its
group-options class names to the core `job_input_schema` renderer. Without
context, job schemas remain descriptor-only and function tools retain their
existing behavior; `to_tool_defs([])` offers no job tools. A directly
constructed `AI` with neither optional value set retains that result.

`AI.run(prompt, *, tools=scope, job_registry=registry)` gives an explicitly
supplied registry priority, including `[]`; otherwise it resolves against its
stored app registry or `[]`. It always passes its stored group context to
scope resolution. `PydanticAI._resolve_tool_defs(scope)` uses the same pair
through the base resolution path. Standalone
`AI.run(..., job_registry=registry)` remains valid and descriptor-only without
group context. For app-wired jobs with cached inherited `GroupOptions`, the AI
`ToolDef.parameters_schema` equals the `inputSchema` from
`func builtin info schema` and MCP `tools/list`: inherited fields appear in
`properties`, never in `required`; injected group-instance parameters are
excluded; and a job's own field wins a name collision. The core renderer
determines the exact JSON Schema fragments. The AI guide and changelog record
the restored call shape.

## Scope-targeted walk-log append

The walker's `workflow.*` bus events carry the generation it holds. The
walk-log subscriber passes the scope and generation to `EventWriter.append`
without an empty state write, and the stored payload keeps neither routing
field. Both runtime stores fence a positive generation at the append: the
document store checks under its held scope mutation, and SQLite checks before
staging and predicates the `INSERT` so a takeover before commit lands no row.
Generation 0 remains the unfenced default for hand-built events; inferred
routing for append calls naming no scope remains available. The durable
contract is in ADR-033 and the persistence data-model reference. Conformance
tests cover stale, current-holder, and generation-0 appends on both stores;
the SQLite writer suite covers the commit race.

## Credential plugins and the portable bundle

The next release publishes all fourteen built distributions, including
`functualize-secrets-aws` and `functualize-secrets-bitwarden`. Each project,
along with `functualize-decision-jev`, needs an ordinary PyPI trusted publisher
for the `raicing-ai/functualize` `release.yml` workflow and `pypi` environment
before tagging. The old `functualize-aws` and `functualize-bitwarden` names
are not published; already released `functualize[all]` metadata at 0.3.0 and
0.4.0 remains immutable. The next resolution anchor is 0.5.0.

`functualize[all]` contains the CLI and keychain extras plus eleven plugins.
Both credential plugins are opt-in. This keeps AWS's boto3 footprint out of
the default bundle and avoids Bitwarden SDK wheel gaps on musl targets. The
standalone binary bakes `[all]`, so it does not include the `aws-sm://` and
`aws-ssm://` providers by default. Users can add AWS with
`func builtin plugin install functualize-secrets-aws`. An optional `[aws]`
extra remains undecided.

The `functualize-secrets-aws` package declared `Typing :: Typed` while its
nine-file wheel omitted `functualize_secrets_aws/py.typed`. Its wheel and source
distribution now carry the 0-byte marker. Removing that marker restores the
nine-file build and makes a consumer's mypy report `[import-untyped]` and treat
the API as `Any`; with it present, projects importing the package may see type
errors previously hidden by `Any`. `functualize-secrets-bitwarden` still lacks
the marker, and `plugins/PUBLISHING.md` still describes both credential plugins
as unmarked; that shared statement is corrected once both fixes are published.
The feature artifacts remain recoverable from the cleanup head's parent with
`git fetch origin refs/pull/148/head && git show FETCH_HEAD^:.spec/features/secrets-aws-py-typed/spec.md`.

The `functualize-secrets-bitwarden` package declared `Typing :: Typed` while its
eleven-file wheel omitted `functualize_secrets_bitwarden/py.typed`, so a
consumer's mypy reported `[import-untyped]` and typed the API as `Any`. The
0-byte marker now lives inside the package at
`plugins/credentials/functualize-secrets-bitwarden/src/functualize_secrets_bitwarden/py.typed`,
where every other plugin and core keep theirs, and there is none at the plugin
root. The package's `pyproject.toml` wheel target is
`packages = ["src/functualize_secrets_bitwarden"]` with no
`[tool.hatch.build.targets.wheel.force-include]` table: an earlier placement
mapped a root-level marker through one, the only `force-include` in any
`plugins/*/*/pyproject.toml`, and ADR-009 sanctions that escape hatch only where
a second consumer needs the canonical file at the repository root. No public
API changes; no module, symbol, signature, entry point or dependency moved. The
distribution layout is the whole surface, and all three forms carry the marker
at the same package path: the 12-file wheel lists
`functualize_secrets_bitwarden/py.typed` at 0 bytes in `RECORD`
(byte-identical to the `force-include` build), the sdist lists
`functualize_secrets_bitwarden-0.4.0/src/functualize_secrets_bitwarden/py.typed`
and nothing at its root, and the editable install from `uv sync --all-packages`
resolves to a package directory that contains the marker. `plugins/PUBLISHING.md`'s
`test -f plugins/<name>/src/<package_name>/py.typed` check passes for it. With
the wheel installed, mypy reveals
`def () -> functualize_secrets_bitwarden.PasswordManagerProvider`; projects
importing the package may see type errors previously hidden by `Any`, as the
`[Unreleased]` changelog entry states. `plugins/PUBLISHING.md` keeps the plugin
at Tier 2 because it has no `examples/` directory, no longer because of a
missing marker. No test yet pins the marker in the built wheel. The feature
artifacts remain recoverable from the cleanup head's parent with
`git fetch origin refs/pull/149/head && git show FETCH_HEAD^:.spec/features/secrets-bitwarden-py-typed/spec.md`.

## Next Cut — 0.1.1

A patch cut. Scope is one correctness bug found while reviewing an examples
defect, plus the two guards that would have caught the examples defect itself.
Everything here is verified by execution against `0.1.0`, and the reproductions
are written out in full so nobody has to take this on trust.

### The finding: the job metadata cache is not filter-aware

`exclude_patterns` and `--exclude` are **silently ignored against a warm cache**,
and the failure runs in both directions. Minimal reproduction — a directory
containing exactly `alpha.py` (job `alpha`) and `test_beta.py` (job `beta`), no
config unless stated, `func builtin cache clear` before each sequence:

| | Sequence | `func builtin info` lists | |
|---|---|---|---|
| **X1** | cold cache → `--exclude 'test_*.py'` | `alpha` | correct |
| **X2** | one plain run → `--exclude 'test_*.py'` | `alpha`, `beta` | **exclusion ignored** |
| **X3** | plain run → add `[discovery] exclude_patterns` to `.functualize.toml` | `alpha`, `beta` | **ignored until `cache clear`** |
| **X4** | `--exclude 'test_*.py'` once → then **no flag at all** | `alpha` | **`beta` gone for good** |

**X4 is the one that matters.** A single `--exclude` invocation removes a job
from the CLI permanently — no flag set, no config entry, no diagnostic — until
the user knows to run `func builtin cache clear`. The job is not shadowed or
deprioritised; `func beta` answers `Unknown command 'beta'`. X3 is the milder
half of the same bug and is the likelier one to be hit, because it is the
ordinary path: use the tool, then add a filter to the config.

**The filter machinery is not at fault.** Probing
`GlobExcludePreFilter.should_import` (`_primitives/pre_filter.py:472`) on a cold
run shows it firing correctly — `alpha.py -> True`, `test_beta.py -> False` —
and `func builtin config show` resolves the setting correctly
(`exclude_patterns = ["test_*.py"]  # source: project`). The defect is entirely
at the cache boundary.

**The mechanism is visible in the cache file.** Its header
(`_primitives/cache_format.py:271` resolves the path;
`~/.cache/functualize/<project_id>/cache.json`) fingerprints four things and not
the fifth that matters:

```json
{"version": 15, "functualize_version": "0.1.0", "python_version": "3.13.13",
 "deps_hash": "sha256:...", "generated_at": "...",
 "pre_filter_decisions": {".../test_beta.py": {"eligible": false, "source_mtime": ...}}}
```

Format version, package version, Python version and dependencies are all
fingerprinted. **The effective discovery configuration is not.** And
`PreFilterDecision` (`_primitives/cache_format.py:99-114`) persists negative
pre-filter decisions — by design, per its own docstring: *"Only negative
decisions (eligible=False) are persisted"* — with no record of which filter
produced them. The next run replays that `eligible: false` regardless of what
the caller asked for. That is X4. X3 is the same gap from the other side: a file
already cached as a positive descriptor entry is returned without the pre-filter
being consulted again.

The filters are built once at boot from `_discovery_config`
(`_app/boot.py:470`) and handed to the provider, so a single header field is
enough to invalidate correctly — there is no per-directory or per-filter
partition to reconcile.

### How it was found, and why nothing caught it

Review of an examples defect: `examples/plugins/file_based_plugin` shipped no
`.functualize.toml`, so `func greet` — the one command its README publishes —
failed with `Unknown command 'greet'` while the three functions in its own
`test_file_plugin.py` registered as jobs and were invocable. Fixed by `7f09be4`
(the anchor file, now tracked); the earlier `055310b` had restored the plugin
file git had never tracked. Both were `git ls-files` defects, not code defects.

The cache bug surfaced because the natural completion of that fix —
`exclude_patterns = ["test_*.py"]`, to keep the example's test suite out of the
user's command namespace — did not work.

Two guards were missing, and either would have caught the examples defect at
`055310b`:

- **No doc-verify scenario for the example.** `examples/docs/scenarios/` has 16
  scenarios covering 13 doc pages; none covers this example.
- **`uv run pytest examples/` never invokes the CLI here.**
  `test_file_plugin.py` tests the plugin object and the loader in-process. No
  test asserts the README's `func greet` runs.

### Ship-blocking — landed, but the cut is **HELD**

Items 1-6 and 9 are landed on `release/0.1.1`; item 7 was deferred to a shape intent
and has since shipped — see [ADR-016](../contributor/adr/016-remote-source-activation.md);
item 8 was already fixed. The decision and its reasoning are in
[ADR-010](../contributor/adr/010-discovery-cache-filter-awareness.md).

**Both tranches have landed. 0.1.1 is ready to tag.** An adversarial review of
`c1b6c26..c9d47e4` confirmed the headline fix — X1-X4 are closed, reproduced
against `c1b6c26`, full suite 8820 passed / 9 skipped — and found nine things,
three of which are behavioural defects the fix left open or introduced. Work is
split across two feature directories:

- [`features/0-1-1-review-followups/`](features/0-1-1-review-followups/) —
  **Tranche A**, docs / dead code / disclosure. No behaviour change.
- [`features/discovery-fingerprint-completeness/`](features/discovery-fingerprint-completeness/)
  — **Tranche B**, the three behavioural defects. Blocks the tag.

| F | Finding | Verdict | Where |
|---|---|---|---|
| F1 | `jobs_directories[0]` (`base_dir`) decides what `exclude_patterns` matches and is **not fingerprinted** — two orders give mirror-image correct contents under an identical digest, so the warm transition serves the stale one | confirmed, **blocks tag** | Tranche B / B1 |
| F2 | `cache rebuild` unlinks the file then builds a bare provider, so it writes `discovery_hash: null` and the next command discards its work with a WARNING — in every project. New at HEAD | confirmed, **blocks tag** | Tranche B / B2 |
| F3 | `find_functualize_dir` walks upward, so a child writes into the **parent's** cache file and the parent invalidates on every boot forever. Warning new at HEAD; the mutual clobbering pre-dates it | confirmed, **blocks tag** | Tranche B / B3 |
| F4 | The `None`-fingerprint *adoption* branch is dead code — full suite byte-identical without it, and its one would-be caller deletes the file before reading | confirmed | Tranche A / A1 |
| F5 | Two example READMEs still publish the retracted `cache clear` workaround (`discovery_lab`, `config_lab`) | confirmed | Tranche A / A3, A4 |
| F6 | `TestPreBootRoutingReadHonoursTheFingerprint` names wiring `b5f918e` removed, and claims bare `func` renders without booting — it boots | confirmed | Tranche A / A2 |
| F7 | `docs/cli/discovery.md` (`c9d47e4`) was outside every `[F]` list in `release-0-1-1-blockers/tasks.md` — the one undisclosed scope slip, and where the incomplete doc sweep lived | confirmed, disclosed here | — |
| F8 | `discovery_lab` step 6 names a decorator (`job_metadata`) that exists nowhere in the example; the real one is `@job`. Broken at `c1b6c26` too | confirmed | Tranche A / A3 |
| F9 | `docs/cli/discovery.md:114` documents matching "relative to the scanned directory"; the code matches relative to `jobs_directories[0]` | confirmed | Tranche B / B1 |
| F10 | `test_get_plugin_raises_key_error_for_unregistered` assumed only against the names *it* registered, so Hypothesis could propose an auto-registered entry-point plugin (`mcp`) as "unregistered" and the lookup rightly did not raise. Latent since before this branch; surfaced by a full-suite run and then persisted in `.hypothesis/`, so it would have failed CI deterministically | confirmed, fixed | Tranche A |
| F11 | `tests/test_packaging.py` hardcoded `0.1.0` in two assertions, so the version had a **fourteenth** declaration site that no release checklist named — bumping the documented thirteen and running the suite landed red. Now derives the expected value from `pyproject.toml` | confirmed, fixed | Tranche A |

Two review claims did **not** survive testing, and are recorded so they are not
re-litigated:

- **No non-booting surface serves stale names.** Every surface swept against a
  poisoned cache — `--help`, `builtin info`, `cache show`, `cache check`,
  `shell-init`, `mcp`, `mcp tools`, `func <job>`, `func <group>`,
  `func <group> <job>`, bare `func`, standalone and declared-project — served the
  correct listing and repaired the cache, asserting on **stdout only**. Every
  `func builtin` command boots a full app in the `cli_app` callback. `b5f918e`'s
  revert was right.
- **The `None`-*skip* guard is load-bearing**, unlike the adoption branch beside
  it: forcing `None` to compare makes
  `test_cache_show_leaves_a_matching_cache_byte_identical` fail. The mid-execution
  re-scope from "filtered cache" to "matching cache" was the correct call.

#### Final gates (2026-08-29, both tranches landed)

| Gate | Result |
|---|---|
| Full suite `HYPOTHESIS_PROFILE=ci --run-slow -n auto` | **8832 passed, 9 skipped, 0 failed** (baseline 8820 + 12 new) |
| `pytest examples/` | 139 passed |
| All 11 plugin suites | 245 passed |
| `ruff check` (src, tests, examples, plugins) + `format --check` | clean, 1096 files |
| `mypy src/` | 0 errors, 295 files |
| `lint-imports` | 5 kept, 0 broken |
| doc-verify shell tier | 7 passed, 0 failed, 10 skipped (docker/pty, as CI) |
| clean-clone CI job, simulated end to end at HEAD | both example commands PASS |
| Review repros X1-X4, F1, F2, F3 | all produce the correct answer |
| Version | 13/13 sites at `0.1.1`; `func --version` -> `functualize 0.1.1` |

**Not tagged.** The tag is pushed after this lands on `master` and CI is green on
the merge commit: `verify-ci` looks for the run that commit got when it landed,
and `ci.yml` never runs on tags.

| # | Item | Commit |
|---|---|---|
| 1 | `discovery_hash` in the cache header | `8c42743`, `ddfd18f` |
| 2 | `CACHE_VERSION` 15 -> 16 | `8c42743` |
| 3 | X2/X3/X4 warm-cache regressions | `0785866`, `b992d14` |
| 4 | `file_based_plugin` publishes only `greet` | `384b946` |
| 5 | doc-verify scenario for that example | `6941aa4` |
| 6 | clean-clone CI guard | `2b941e2` |
| 9 | doc-verify's own `--timeout` docs | `688f8e2` |

Gates: full suite under `HYPOTHESIS_PROFILE=ci --run-slow -n auto`; `pytest
examples/` 139 passed; doc-verify shell tier; `lint-imports` 5 kept 0 broken;
mypy 0 errors over 295 files; ruff clean including `examples/`.

**One claim did not survive.** The first implementation also taught the pre-boot
routing read (`read_routing_names_from_cache`) the fingerprint, on the reasoning
that routing resolves job names before the app boots. Sabotage refuted it:
removing the argument left every assertion green, including a bare-listing pair
added specifically to catch it, because a routing miss falls through to a path
that boots anyway. Reverted in `b5f918e` rather than shipped — it cost a
`resolve_cli_config()` call inside a read documented at a ~3ms budget for
behaviour no test could observe.

#### New follow-ups this work produced

- **`func builtin cache rebuild` rebuilds unfiltered.** It is unfiltered today and
  this change did not widen to fix it. Under the new semantics it writes no
  fingerprint and the next boot invalidates and rebuilds correctly, so it
  self-heals rather than poisons — but its own "Cache rebuilt with N entries"
  line reports an unfiltered count.
- **Child-project providers (`_app/boot.py:888`) receive no discovery config**, so
  they skip the fingerprint check. Unchanged by this work; they have none plumbed.
- **`read_group_options_from_cache` cannot honour the fingerprint.** No call site
  can supply it (`_dispatch_group` has no config in scope), so a group's declared
  flags can be served from a cache written under a different filter set for one
  invocation. Milder than the job case and self-healing on the next boot.

### The original findings, as recorded

1. **Fingerprint the discovery config into the cache header.** Add
   `discovery_hash` beside `deps_hash` in `_primitives/cache_format.py` —
   sha256 over the normalized effective filter fields (`exclude_patterns`,
   `require_file_*`, `require_job_*`, `extra_directories`). Treat a mismatch as
   a full invalidation, the same path a `CACHE_VERSION` mismatch already takes.
   Whole-file invalidation is what makes this sufficient rather than partial: it
   discards `pre_filter_decisions` along with `entries`, closing X4 and X3 with
   one field.

2. **Bump `CACHE_VERSION` to 16** (`_primitives/cache_format.py:93`). Not
   cosmetic — anyone who ran `--exclude` on 0.1.0 has a poisoned cache on disk
   right now, and without the bump the fix does not reach them until something
   else forces a rebuild.

3. **Regression tests for the warm-cache transitions.** X2, X3 and X4
   specifically: warm-then-filter, config-added-after-warm, and
   filtered-then-unfiltered. The existing filter tests all run cold, which is
   exactly why this survived to 0.1.0.

4. **Decide the example's test-function question.** Once (1) lands,
   `exclude_patterns = ["test_*.py"]` in
   `examples/plugins/file_based_plugin/.functualize.toml` will work; re-add it.
   If the example should not depend on the fix, move `test_file_plugin.py` into
   a `tests/` subdirectory instead — no config, no filter, and it matches the
   layout every other example already uses. Either way the example currently
   publishes four commands, three of which are its own test suite.

### Worth doing, cheap

5. **A doc-verify scenario for `file_based_plugin`.** Five shell lines: `cd`,
   `func greet`, assert `stdout_contains = "[run-notifier] greet succeeded."`.

6. **A clean-clone guard.** Both `055310b` and `7f09be4` were files that existed
   locally and not in git. A CI step that clones into a temp directory and runs
   each example's README command closes the class, not the two instances.

### Done while scoping this cut

- **Silent skips in `doc-verify` — fixed.** `--engine` marked non-matching steps
  `skip`, a scenario whose steps all skipped rolled up to `skip`, and the exit
  gate only looked for `fail`. So the per-PR job reported green while 10 of 16
  scenarios and 38 of 81 steps ran nothing — installation, scaffold, quickstart,
  discovery, MCP and the whole TUI surface among them.

  `run-scenario` now exits **3** when any scenario executes zero steps, prints a
  **NOT VERIFIED** table naming each unverified scenario, its doc page, and the
  tier that owes it, and repeats that list on stderr. `--allow-skips` accepts the
  narrowing deliberately; `ci.yml` passes it with a comment saying exactly what
  is being given up, so the gap is declared in the workflow file instead of
  hiding in a skip count. `SKILL.md` gains it as hard rule 5, with the tier
  table: `shell` = per-PR CI, `docker` = nightly/release-tag + release gate,
  `pty` = local only (`CLAUDE.md:11`).

  Verified: docker-scenario-under-`--engine shell` exits 3; the same plus
  `--allow-skips` exits 0; an all-shell scenario is unaffected.

- **The docker tier works.** `examples/docs/scenarios/installation.toml` — three
  steps in a clean `python:3.11-slim` — passed **3/3 in 43.7s** on first run
  here. The expectation that it would fail on harness problems before reaching
  real drift was wrong; it needed no fixing at all.

  Two facts worth keeping. The runner prefers **podman** over docker
  (`run-scenario:212-216` tries `podman` first), so `docker images` is the wrong
  place to look for evidence of past runs — check `podman images`. And the image
  was already in the local podman store from 2026-07-25, so the docker tier has
  been exercised on a developer machine before, just never in CI.

### Sequencing

`7f09be4` is on `fix/docs-example-parity`; the cache fix touches
`_primitives/cache_format.py` and the provider read path — a different blast
radius than an examples-only branch. Cut the cache fix as its own branch off
`master` and land it first, then rebase the example config change on top, so
item (4) can go in the same commit that makes it work.

### Not claimed

An earlier pass of this review read the `require_*` filters as also broken
against a warm cache. **That reading was a shell-quoting artifact** — a loop
variable passed unsplit, so `func` received `"--require-job-prefix al"` as a
single argument and printed no table. Re-run with correct quoting,
`--require-job-prefix al` returns `alpha` on a warm cache, correctly. Only
`exclude_patterns` / `--exclude` is proven defective; whether the other filter
families share the gap is untested, and the fix in (1) covers them regardless
because it invalidates on the whole config.


### From the adversarial review of `fix/docs-example-parity` (2026-08-29)

An independent review of `73f811a..8739ddd` run against the tree, not read off
it. Numbering continues from (6) so the items can be merged into the lists
above without renumbering. Each carries the command that demonstrates it — a
claim with no command is not a finding.

The review reproduced two of the five recorded sabotage checks and both matched
their recorded counts exactly, so the sabotage discipline on this branch is
sound and does not need re-auditing. What follows is what it did **not** cover.

#### Ship-blocking

7. **CLOSED (2026-09-06) — the shape intent was resolved the "wire it" way.**
   See follow-up **16** below and ADR-016. Both docstrings this entry names are
   corrected: `presets.py` states the real chain, and
   `_cli/tui/panels/config_table.py:50` said `CLI -> Env -> File -> Remote ->
   Default`, which was never the order and is now `CLI -> Env -> File ->
   Default` with the vault noted between CLI and Env. Re-running the gate
   **without** `--include="*.md"` is what found the second one. The deferral
   and the finding as originally written follow, unchanged.

   **DEFERRED to a shape intent (2026-08-29), resolved 2026-09-06.** Taken out
   of the 0.1.1 cut by decision; the full evidence and the two coherent end
   states lived in a shape intent (since implemented and superseded by
   [ADR-016](../contributor/adr/016-remote-source-activation.md)). The finding as originally written
   follows, unchanged.

   **The `remote_first` gate is scope-blind; the stale promise survives in the
   public docstring.** The recorded gate,
   `grep -rn "→ Remote\|Remote →" --include="*.md" .` → 0 hits, is true. The
   `--include="*.md"` scoping is what makes it true. Dropping it:

   ```
   src/functualize/app/presets.py:97:    """CLI → Remote → Env → Files → Defaults.
   src/functualize/_cli/tui/panels/config_table.py:50:    CONFIG: ... (CLI → Env → File → Remote → Default).
   ```

   `grep -rn "RemoteSource(" src/` returns **zero construction sites**, and
   `presets.py:99-101` still tells the reader the boot path "can wire up
   RemoteSource and FileSource". That is the docstring of the very function the
   feature declared dead, reachable from `help(remote_first)` and every IDE
   hover. Six markdown copies were removed and the authoritative one was left.

   **Fix**: correct the docstring to say the preset resolves as `classic()`, or
   delete `RemoteSource`. Then re-run the gate **without** the `--include`
   filter — the scoping is the defect, the markdown copies were the symptom.

8. **`ENGINE_TIER` names a nightly job that does not exist.** The new tier table
   in `run-scenario` and the `ci.yml` comment both assign the docker tier to a
   "nightly + release-tag job". There is no such workflow:

   ```
   $ grep -ln "schedule:\|cron" .github/workflows/*.yml
   .github/workflows/security.yml
   ```

   The docker tier's only real owner today is the manual release gate
   (`release/SKILL.md` Phase 4b). Shipping a table that points at a job nobody
   has written is the same drift class this feature was built to kill, and it
   would be introduced by the fix for it.

   **Fix**: add the nightly workflow, or name the release gate as docker's sole
   owner. Do not leave the forward reference standing.

9. **`--timeout` is documented as an override it no longer is.** `4b9d429`
   changed the semantic to `timeout = int(step.get("timeout", timeout))`, which
   is correct and fixed a real bug — 64 declared per-step timeouts were dead.
   The argparse help and the docstring were updated.
   `.agents/skills/doc-verify/SKILL.md:264` was not, and still reads
   "*global timeout override (seconds, default 120)*". It is now only a default:
   any step declaring its own ignores the flag, so a run can no longer be
   shortened from the command line.

   Adjacent and pre-existing, missed by the parity pass:
   `references/format-spec.md:67` claims per-engine defaults of "60 for shell,
   120 for docker, 30 for pty". The actual default is `args.timeout` = 120 for
   all three engines.

   **Fix**: one line each. Both files are the harness's own documentation, which
   is the one corpus a documentation-parity feature cannot afford to leave stale.

#### Worth doing, cheap

10. **`h-workflow` step 7 asserts global state through a fixed `/tmp` path.**
    The final step runs `func builtin workflow list` with
    `stdout_not_contains = "blocked"`, **unfiltered by scope** — unlike steps 3
    and 4, which correctly `grep` the minted id. Any other blocked scope in the
    shared state store fails it for a reason that has nothing to do with the doc
    it cites. Separately, `/tmp/doc-verify-h-workflow-scope` is a fixed path, so
    two concurrent runs clobber each other's id.

    Latent, not active: the scenario passed **3/3 consecutive runs**, so the
    single-use-scope design works. **Fix**: scope the last assertion to the run's
    own id, and mint the file with `mktemp`.

11. **The `doc-verify` job syncs `--all-extras` alone.** The skill's own
    precondition section states a run needs all three flags
    (`--all-packages --all-extras --group docs`), because they prune each other.
    The job uses one. Green today only because the six shell scenarios import no
    workspace package — but `j-dev-contrib` runs the test suite, and the first
    shell scenario to touch an AI or plugin example will fail on a missing
    package **and be reported as documentation drift**, which is precisely the
    failure mode that precondition exists to prevent.

    **Fix**: add `--all-packages` to that job's sync. One word.

    **Fixed (2026-08-29).** The job now syncs `--all-packages --all-extras`.
    `--group docs` is deliberately not part of it: the one step that needed
    mkdocs was `j-dev-contrib`'s `mkdocs build --strict`, and that step has
    been removed — it cited `docs/contributing.md:370-494`, a range whose file
    never mentions mkdocs at all, so it asserted a command no documented line
    contains. `docs-build` owns that command with the right group synced. The
    third flag remains necessary for a *local* run of the whole suite, as the
    skill's precondition says.

#### Judgment call, not a blocker

12. **`test_a_closed_pipe_exits_zero_and_quietly` flakes under load.**
    `tests/pipeline/test_exit_codes.py:131` asserts `result.stderr.strip() == ""`
    while `_plugins/loader.py:448-452` hardcodes a 50 ms plugin-load budget and
    writes the advisory to **stderr**. On a contended runner the budget is
    exceeded and a performance advisory fails a correctness test:

    ```
    E  AssertionError: WARNING:functualize._plugins.loader:Plugin 'functualize-http'
       took 55ms to load (budget: 50ms).
    ```

    Measured here: `HYPOTHESIS_PROFILE=ci uv run pytest --run-slow -n auto -q`
    → **1 failed / 8788 passed** when run against competing load, and
    **8789 passed / 0 failed** on a quiet machine. Serially,
    `tests/pipeline/test_exit_codes.py --run-slow` → 12 passed. So the
    8789-passed figure recorded for this branch is correct and reproducible, and
    the "load-induced" diagnosis is right.

    It is still worth closing: GitHub runners are more contended than a
    developer machine, and the documented CI command is `-n auto`. Pre-existing,
    unrelated to this branch. **Fix**: log the advisory at `DEBUG`, or route it
    off stderr. Two lines, removes a class of CI flake permanently.

#### Deferred past 0.1.1

13. **`executor.py:1018` passes a dead argument.** `config_class=entry.config_class`
    at the workflow `run_step` seam has no observable effect: setting it to
    `None` left all 276 `-k workflow` tests and all 61 combination-matrix tests
    green, because `execute()` re-derives it at `executor.py:290`
    (`entry.config_class or detected_config`). `src/` cleanup with no user
    impact; wants its own change with the workflow suite as the gate.

#### From the docker tier's first full run (2026-08-29)

Prompted by the skip fix: with skips no longer invisible, the docker tier was
run end to end for the first time. **688s wall, 3 scenarios passed, 3 failed.**
Re-running each failure alone splits them:

| Scenario | In the batch | Alone | Verdict |
|---|---|---|---|
| `i-mcp` | FAIL | pass (3/3) | interference |
| `g-discovery` | FAIL | pass (45s) | interference |
| `c-scaffold-project` | FAIL | **FAIL** (277s) | **real** |

14. **`docs/cli/scaffold.md:197` documents a filename the scaffolder does not
    write.** The doc states that in a project context `scaffold add tui-screen`
    produces `src/<package>/screens/<name>_screen.py`. `generator.py:341-342`
    writes `f"{file_name}.py"` with no suffix. Reproduced directly:

    ```
    $ podman run --rm -v "$PWD:/src:ro" python:3.11-slim bash -c \
        "pip install '/src[cli]' && functualize builtin scaffold init my-app3 \
         --template simple && cd my-app3 && \
         functualize builtin scaffold add tui-screen dashboard && find src -type f"
    src/my_app3/screens/dashboard.py      # not dashboard_screen.py
    src/my_app3/screens/dashboard.tcss    # matches
    ```

    The command exits 0 and the `.tcss` name matches; only the `.py` name does
    not. `_screen` appears nowhere in `src/`. **The doc is the wrong one**:
    `tests/scaffold/test_cli.py:198,215` and `tests/test_integration.py:369` all
    assert the unsuffixed name. The doc most likely generalised from the *class*
    name, which does carry the suffix (`generator.py:350-355` → `DashboardScreen`).

    Worth noting what could not have caught this: pytest asserts what the code
    does, so it agrees with the code and stays green; the shell tier never runs
    the scenario; CI has never run the docker tier. Only a scenario encoding the
    *doc's* claim fails — which is the design working.

    **FIXED.** `docs/cli/scaffold.md:197` now documents `screens/<name>.py`, and
    `c-scaffold-project.toml:104` follows it. The doc was corrected rather than
    the code because the tests, which are the only other executable statement of
    the contract, already agreed with the code.

15. **Doc-verify scenarios collide across concurrent runs.** `i-mcp` and
    `g-discovery` failed in the batch and passed alone. The batch ran beside a
    second session's `--run-slow -n auto`, so **CPU starvation and shared fixed
    paths are both live hypotheses and this run cannot separate them.** The
    shared-path one is concrete and already half-recorded as item (10):
    `h-workflow` steps 1-3 read and write `/tmp/doc-verify-h-workflow-scope`, a
    **fixed** path. Two runs overlapping between step 1 and step 2 give step 2 a
    scope id the other run already consumed — and step 1's own description is
    "a used one can never block again". That is very likely what turned
    `h-workflow` red in one shell-tier run here while three consecutive runs
    elsewhere were 7/7.

    **FIXED for the shared-path half.** `run-scenario` now creates one scratch
    directory per invocation and exports `$DOC_VERIFY_SCRATCH` and
    `$DOC_VERIFY_RUN_ID` into every step's environment, on all three engines;
    `h-workflow` and `j-dev-contrib` address it instead of fixed `/tmp` names.
    The directory is removed on a clean run and **kept, with its path printed to
    stderr, when anything failed** — a scenario that hands a value between steps
    leaves it there, and that value is the first thing wanted when the step that
    read it failed.

    Step 7 was scoped at the same time (this is item (10)): it asserted
    `stdout_not_contains = "blocked"` over the whole global `workflow list`, so
    any unrelated blocked scope failed it. It now greps for this run's scope id
    and asserts the scope has left the listing.

    Proof, same machine, same moment, only the scenario file differing — three
    concurrent runs each way:

    | Version | Result |
    |---|---|
    | `HEAD` (fixed `/tmp` path) | **3 of 3 runs FAIL** (exit 1) |
    | with scratch | **3 of 3 runs pass** (7/7 steps, exit 0) |

    **Still open: the CPU-starvation half.** The batch that produced the original
    `i-mcp` and `g-discovery` failures ran at load 25.8 on 12 cores. Those two are
    docker scenarios whose `/tmp` writes are container-internal and whose port
    9090 is never published to the host, so the shared-path fix does not touch
    them. Re-measure the tier on a quiet machine before wiring any job.

16. **Only `installation` is CI-ready today.** It passed in three separate runs
    and costs ~95s, so it fits as a second step in the existing `doc-verify`
    job — no new runner slot, and no `needs:` serialising the `test-full`
    matrix behind it. The rest of the tier waits on (15).

#### Verified clean — do not re-audit

Re-running these is wasted effort unless the code under them moves.

| Claim | Command | Result |
|---|---|---|
| No `src/` behaviour change | `git diff 73f811a --stat -- src/` | empty |
| Sabotage 4.2 (workflow seam) | direct call at `executor.py:1012` | **13 failed**, as recorded; restore clean, 185 passed |
| Sabotage 5.2/5.3 (showcase) | `Secret[str]` → `str` on `api_key` | **3 failed**, same three by name; restore clean, 33 passed |
| Matrix reaches the real seam | the above | confirmed — it is not bypassed |
| Masking tests order-independent | `pytest examples/ -q`; `pytest group_options_lab showcase -q` | 139 passed; 48 passed |
| `h-workflow` determinism | 3 consecutive runs | 7/7 steps each time |
| Import contracts | `uv run lint-imports` | 5 kept, 0 broken |
| Shell tier | CI's exact invocation | 6 passed, 0 failed, exit 0 |
| Docs build | `uv run mkdocs build --strict` | exit 0 |
| Phase 4b's "134 blocks, 16 scenarios" | `run-scenario --audit` | 134 and 16 |
| Index parity | 6 dirs in `examples/standalone/`, 6 table rows | matches |
| `7f09be4`'s cold/warm claim | `func greet` in `file_based_plugin`, twice | both exit 0, plugin announces |
| Undisclosed scope creep | `git diff 73f811a --stat` vs the union of `[F]` lists | none found |

`k-group-options` and `l-secrets` were read for vacuity and are not vacuous:
`k` asserts both must-error **messages** rather than merely a non-zero exit, and
`l` asserts the `sort_key` decoy, which is the one assertion that separates
"detection works" from "everything is masked".

#### Corrections this review owes

- It first reported the recorded 8789-passed figure as unreproducible and the
  "load-induced" explanation as not honest. **Both were wrong**, and the
  retraction is item (12): a clean re-run produced exactly 8789 passed, 0
  failed. The first run had been launched alongside `lint-imports` and a
  repo-wide `grep`.
- A first probe of the workflow seam set `config_class=None` and found nothing
  red. That proved nothing about the tests — it is item (13), a property of
  `src/`. The recorded sabotage, run afterwards, turned 13 red.

#### One process note

The `[F]`-list discipline held: no undisclosed scope creep was found, which is
unusual. The gap is that findings carried to `STATE.md` as follow-ups get fixed
in commits no task gate covers — `7f09be4` is correct, but correct by the
author's care rather than by a gate. Both files it added sit outside every
task's `[F]`, and outside the "34/34 tasks, 16/16 acceptance criteria" claim.


## Shape Intents (Specified, Not Yet Implemented)

Design documents with per-assertion PASS/GAP verification against the current codebase,
written up at the point something is specified but not yet decided or built. **As of
2026-09-16 these are no longer committed to `.spec/shape-intents/` in this repo**, so an
open design question doesn't sit as a stale file on whichever branch specified it. This table
is the public summary; ask a maintainer in an issue if you need more. `remote-config-source` and
`eager-boot-uses-the-provider-it-builds` are omitted from this table on purpose: the former
shipped (see below) and the latter is fully written up in follow-up #30, so neither needs a
separate pointer.

| Shape intent | Scope |
|---|---|
| Builtins as Jobs | Whether first-party CLI commands (`skills`, `scaffold`, …) should be implemented as functualize jobs rather than click callbacks, so terminal ownership is declared on the function instead of duplicated on a registry entry. **Undecided — B1 open**: convert anything at all? |
| A GitHub Action for functualize | Whether to ship a `setup-functualize`-style GitHub Action now that standalone binaries exist (ADR-015), versus documenting the two-line `uv tool install` recipe. **Undecided — B1 open**: is the non-Python-repo CI audience real? |
| Output-Flag Normalization | Six builtin commands answer "text or JSON?" with two spellings (`--json` / `--format`) and three different behaviors. **D1 open**: which spelling and vocabulary wins across all six. |
| Run Tags From Every Settings File, on Every Surface (approved 2026-11-10) | Project settings files become run-tag sources on the ordinary ladder (`global < farthest project file < … < nearest project file < FUNCTUALIZE_RUN_TAGS < --run-tag`), and the file and environment layers reach every door that opens a run, `FunctualizeApp.execute` included. A malformed project tag refuses at boot. **Parser placement, recorded 2026-11-11:** the binding rule is one strict grammar as the only parser of every tag source, never the generic list reader (the shape page's §7). Its location is the spec's to choose (§6.1, §7 "Provisional"). Because `_cli/` may import public folders only and the kernel never imports `_cli/` (`.spec/CONSTITUTION.md` → *Layer Dependency Rules*, rows `_app/` and `_cli/`), the grammar and the layer resolver leave `_cli/run_tags.py` for an internal module the kernel already reaches (`_config/`, as `app/core.py:43,263` reads `_config.settings_resolution`), re-exported to `_cli/` through a public folder. No amendment to the shape was needed. Waves 0–10 complete on the feature branch: CLI and app-door defaults, standard-boot refusal, surface evidence, ADR-040 amendment and the feature checkpoint. Independent review and verification pending. |
| Workflow Run Parameters | **The silent-drop half shipped 2026-09-03** (`feat/workflow-run-params`): a `@workflow` job now refuses a launch argument its signature cannot accept before the graph walks, so the approval is no longer spent on a run that was never going to succeed. **What remains is the run-scoped parameter layer**, and it is a correctness defect on its own: no per-run channel exists, so a value set for a walk does **not survive a gate** — re-measured 2026-09-08, `LAB__STRICT=true` walks to the gate with `strict=True` and the resume in a shell without it runs `check.signoff`, the step whose whole purpose is to apply strict mode, with `strict=False`. One `scope_id`, two answers, selected by the resuming shell. The three trigger plugins can parameterize a single job and not a walk. Implement a run-scoped layer or declare walks unparameterizable and enforce it. |

## Open Features

Full specifications and atomized task lists for these features exist in the maintainer's working branch. Contact a maintainer to get the detailed breakdowns before starting work.

| Feature | Scope | Description |
|---------|-------|-------------|
| TUI Shell Completion Types | 5 phases | Shell mode in the inline TUI gets four upgrades: (A) type-aware tokenizer distinguishing executables (green), directories (blue), flags (dim), and pipes (boundary); (B) a coloured token highlight bar below the input; (C) a preflight mirror row showing the resolved command with description; (D) background `--help` caching for command descriptions. ~8 new files in `_cli/completions/` and `_cli/tui/`. |
| Interactive Gate Prompt | Draft | Three coordinated CLI flags for workflow gates: `--prompt-gates` (prompt inline on TTY, complete walk in one invocation), `--scope-id` (resume existing blocked scope from the CLI), and `Gate(strategy=...)` (declare preferred resolution strategy per gate, overridable by flags). Touches: `_cli/` dispatch, `_engine/`, `_workflow/`. |

### Lambda events refuse unknown keys — implemented, review pending

**What a caller sees.** A Lambda event may carry only `job`, `arguments`,
`group_option_values`, `scope_id` and `force`, on the fat handler
(`LambdaAdapter.run`) and on a thin one (`make_handler(job)`, which accepts and
ignores `job`). Any other top-level key is refused before the job starts:
`400`, `status "Invalid"`, `body null`, and an `error` that names every
rejected key, points at `arguments` and lists the accepted set. A wrong-typed
envelope field gets the same `400 Invalid`; it was `500`, or `200` with the
job's defaults when the value was falsey (`[]`, `0`, `False`, `""`), because the
shared parser reads `field or {}` before checking the type. The adapter checks
those two object fields first; `null` still means "not given". Before this, the
legacy `{"job": "greet", "kwargs": {"name": "Old"}}` answered `200 Success` and
ran with the job's defaults.

**Where it lives.** The allow-list is `functualize_lambda._EVENT_KEYS`, beside
`_envelope`; the shared core parser `request_from_envelope` is unchanged, so
HTTP still ignores unknown body keys. That gap belongs to the HTTP plugin's
envelope-grammar work, which would also be the place to move the key set into
core. Both handlers answer through one `_deliver`, and the refusal is rendered
by `_response` from an `Invalid` result, so it cannot drift from an engine
refusal. This departs from ADR-042's warn-and-continue rule on purpose: that
rule covers settings files read on every run, and an event is one call, like
the unknown argument the engine already refuses.

**Not covered yet.** Real AWS event shapes (API Gateway proxy, EventBridge), an
RIE container test and the cold-start budget remain post-release work for the
Lambda plugin. A thin handler behind an AWS trigger now needs a constant input
(`{}` or `{"arguments": {...}}`).

### A job reads a group's secret through `Vault` — implemented, review pending

**What a job author sees.** `from functualize.job import Vault`; a job declares
`vault: Vault` and calls `vault.read(group, field)` with a group path or subject
address chosen at run time, and gets `Secret[str]`. The lookup is the existing
group lookup — active environment exact group then nearest ancestors, then the
shared slot in the same order — and the first **stored** entry wins. Nothing
stored anywhere, or no vault file, raises the new `VaultEntryMissingError`; a
stored entry that cannot be opened raises `VaultEntryUnreadableError` or
`VaultDecryptionError` and stops there. All three are importable from
`functualize.app.vault`. The read never falls back to env, files or defaults,
never contacts a provider, and is not an invocation input; ordinary config
resolution keeps its fall-through on a vault miss. Guide:
*Reading a group's secret from a job* in `docs/guides/configuration.md`.

**How it is wired.** Typed ports `Vault` / `VaultReaderFactory` in
`_types/protocols.py`; `_app/vault_reader.py` makes one
`VaultSource.get(field, group, scope="group")` call per read over the app's live
chain (or the source boot builds when the chain has none); `build_engine` hands
the factory to the engine; `_engine/capabilities/vault.py` registers the
capability with no `RunContext` accessor. Decision record: ADR-044. Proofs:
`tests/integration/test_group_vault_read.py` (real jobs on both boot paths and
both CLI surfaces, one test per acceptance criterion) and
`tests/app/test_vault_reader.py`.

**Known limits.** A value read this way is masked in every rendering of the
wrapper, but is not added to the run's output-redaction set the way a secret
config field is, so text a job builds from `get_secret_value()` is not
scrubbed from `Stdout`/`Shell` output. A user type named `Vault` used as a job
parameter annotation is now read as the capability. The `examples/` caller these
names owe lives in `examples/standalone/secrets_lab/jobs/publish.py`: it reads a
run-time-chosen target's group credential and hands the `Secret` to the function
that uses it, and `tests/test_group_vault_read.py` pins all three failure kinds.

### Rise / RiseKit foundation — revision 7 specified, Execute gated on a released 0.5.0

**What it is.** Rise defines typed operational subjects, contracts,
observations, dependency routing, and convergent operations. RiseKit supplies
reusable authoring bases and contract checks. A provider package owns
contracts and implementations. Functualize discovers, configures, and runs
ordinary jobs. A Cloudflare Worker plus D1 provider is the forcing case. The
boundary is recorded in
[ADR-043](../contributor/adr/043-rise-is-a-convention-on-the-public-api.md);
selection, registry, and the `func rise` commands in
[ADR-044](../contributor/adr/044-the-repository-says-what-the-cloner-decides-how.md).

**Source and workspace (decided 2026-11-12).** Rise's source lives in its
own repository, not in this one. This repository keeps the convention's
durable record and the public API that Rise depends on. No build, test, CI
job or dependency here reaches the Rise repository. See
[ADR-043 → *Addendum — where Rise's source lives*](../contributor/adr/043-rise-is-a-convention-on-the-public-api.md).

**Authority.** The Rise design is approved. The owner confirmed its three
post-approval changes on 2026-10-19 and decided the six restatement
deviations on 2026-10-30. ADR-043 and ADR-044 record the result.

**Entry gate.** A **released** Functualize 0.5.0 must include class-based
discovery and scoped vault v3. The public resolved-secret
read is F6, a generic core amendment whose spelling belongs to the vault owner.
Run tags are a separate core feature. Before Execute: verify the released 0.5.0
against those prerequisites and capture actual call shapes (an unmet item
returns the feature to Specify rather than gaining a workaround), then re-plan
`tasks.md` into ordered waves with a parseable dependency graph and review the
task list and surviving smells. The revision 6 tasks still name
`rise validate`, `rise diagnose`, `--scope`, and a single-candidate router;
they are not executable as r7.

**Acceptance, re-derived against released APIs before any Execute task
closes.** AC-1 boundary ADR and no core Rise import; AC-2 concrete
`@job(group=...)` subjects work without Rise; AC-3 addresses, `Ref`,
`[rise] default` overlays, field precedence and subject-address vault reads;
AC-4 `config` findings and referential `ps --format json` NDJSON with masked
secrets; AC-5 dependency-ordered, idempotent `up` with `--force-reconcile`,
`--dry-run`, `--no-deps`, `--wait`; AC-6 binding stability and selection order;
AC-7/7a registry search, refusal before installation, explicit `add`, HTTPS,
disk and Git/GitHub sources; AC-8 exit codes, `start`/`stop`, v1 `down`
refusal, offline Cloudflare Worker plus D1 forcing case; AC-9 live Cloudflare
tier only with credentials, confined to a `rise-test-` prefix.

**Not this feature.** Instance routes, `Setting()` markers, run-record source
provenance, Gate resolution from ordinary jobs, and person-required mechanics
have separate owners. Approver authentication, Merge/Deploy authority, OAuth,
Worker secret delivery/runtime integration, target preview, destructive
adoption, registry signing, trust policy, and publishing are outside this
foundation. PR #73 (`feat/rise-risetkit-foundation`) is the older revision 6
lineage. Its topology proposal is now recorded in the ADR-043 addendum, and
its in-tree `plugins/` placement is superseded.

The full revision 7 record (spec, contracts, plan) is recoverable at
`673d2fc9`, the reviewed head before the clearing:
`git fetch origin refs/pull/132/head && git show 673d2fc9:.spec/features/rise-risetkit-foundation/spec.md`.

### Unknown settings keys are reported, from one declaration — delivered on PR #130, two criteria with the maintainer

**What a user sees.** A key in a settings document that no setting declares is
named where configuration is inspected, and is never fatal.
`func builtin config path` lists exactly the layers resolution uses: the upward
walk stopped by `root = true`, plus the expected locations that are not layers,
global first, nearest project file last. Each line carries `✓ used` (supplies a
value in effect), `○ found` (exists, supplies none — a marker-only
`root = true` file reads this way) or `✗ missing`. A file with
unknown keys gets ` — unknown key "roots" (did you mean "root"?); unknown key
"cli.outptu" (did you mean "cli.output"?)`. `func builtin info --json` always
carries `config.unknown_keys` as `{file, key, suggestion}` records, `[]` when
clean. Exit codes do not change, nothing is printed on an ordinary run, and a
warm `func <job>` never imports the check. The global file's old per-run warning
is gone. There is no `config check` command; `config path` and `info` are the
two surfaces. Recorded in
[ADR-042](../contributor/adr/042-an-unknown-settings-key-is-reported-never-fatal.md).

**The rule underneath** ([ADR-041](../contributor/adr/041-a-setting-is-declared-once.md)).
Every setting is declared once, as a `Setting` in `FUNCTUALIZE_SETTINGS`. An app
adds its own through `extend()`, which refuses a name already declared. One
layer list and one resolver produce a frozen `ResolvedSettings` snapshot with
provenance. The CLI before boot, the app, the engine, the TUI and the builtins
all read that snapshot. There is no process registry and no import-time
registration. The job `ResolutionChain` resolves no declared settings section.

**Reserved settings-section names.** A word that names a declared settings
section (`aliases`, `cli`, `discovery`, `plugins`, `shell`, `tui`, `vault`)
is reported when it is also used for something else. Both cases use the
existing discovery-failure channel, with `error_type` `ReservedSectionName`
(`RESERVED_SECTION_NAME`, `_types/discovery_report.py`), and both are advisory.

- *A job or group named after a section.* `func builtin info --json` lists the
  finding in `discovery_failures`, naming the address, the section and the
  source file. A dotted group is reported on its reserved segment. The job
  **still registers and runs**: the finding only says that a `[shell]` table
  is read as settings and never reaches that job's configuration
  (`_discovery/collisions.py`, `reserved_section_name`).
- *A settings table inside a job config file.* A top-level table named like a
  section in `config.*.toml`, such as `[shell] program = …` in
  `config.base.toml`, is reported with the file and the document it belongs
  in: `.functualize.toml [shell]`, or `[tool.functualize]` in
  `pyproject.toml`. The finding appears in `discovery_failures` and as a
  `Discovery failure:` line under `func builtin config path`. The table
  **still merges** into the job chain exactly as before
  (`_config/sources.py`, `_report_reserved_section_tables`;
  `reserved_section_table`).

`tests/discovery/test_reserved_section_names.py` pins both cases, including
the still-registers and still-merges halves.

**Rules that outlive the feature:**

- A new setting is a declaration edit, never a string read elsewhere. The
  check, the generated root flags, the pre-boot early-flag scan, `config show`,
  the TUI settings panel and the docs reference all derive from the
  declaration.
- A settings-backed root flag exists because its setting declares `cli_flag`.
  `func` and an embedded app generate the same options from their own schema.
  `phase="early"` flags are read before boot by the public
  `functualize.app.adapters.early_setting_flags(schema, argv)` and enter the
  first snapshot as its flag layer.
- Each setting has exactly one environment name, `AppSettingsSchema.env_var_for`.

**Ratchet state at the closing push.** `tests/spec/test_settings_ratchet.py`
guards:
- AC12 (no collection literal repeating declared names outside the
  declaration, `test_declared_names_are_not_repeated_as_collection_literals`);
- AC18 (no job-chain read of a declared section, no second settings-file
  reader);
- AC20 (no process registry);
- AC22 (one schema source for generated flags);
- AC30 (one owner of the surface vocabulary);
- AC31 (the nine retained public→`_cli` delivery imports, pinned).

`tests/config/test_settings_pin.py` pins the declared vocabulary and resolved
values. **AC13 has no ratchet:** zero config-key string literals in read
position outside the declaration and the resolver. Its read-position definition
is with the maintainer. The gate-1 review counted 36 such literals still
present at `413679fa`.

**Known limitation — AC5 is with the maintainer.** At `8f979601`,
`[plugins] disabled` and `[discovery] jobs_directories` are reported as
unknown, though AC5 calls both known and the runtime honours them. The second
also gets the suggestion `discovery.extra_directories`. Both are declaration
gaps. The check reports them faithfully.

**Task graph, terminal state.** `tasks.md` Revision 8, waves 0–9: every row
complete except 8.1 (Ratchets), which stays open on AC13 alone. Row 9.2 was
added late: the doc-verify scenario for the hosting guide still asserted the
retired PEP 723 `skill` key, because neither the page nor the scenario was in
any row's file list.

**Owned elsewhere.** `JobExecutionEngine` and `FunctualizeInlineTUI` are each
over the constitution's ~500-line limit. They were **maintainer-accepted for
this merge only**, with PR 2 named as the owner. PR 2 on this branch line
decomposes both classes, the long functions in the files this feature edited,
and the nine delivery imports. It starts after PR #130 merges, with its
own architecture pass. The advisory dead-code delta leaves
`func_settings.tui_settings` and `FuncSettingsStore.set_cli_override` reachable
only from tests.

The full feature record (spec, contracts, plan, tasks) is gone from PR #130's
head, which is past the clearing commit. It stays recoverable at
`fe1eae887f50`, the commit before the clearing:
`git fetch origin refs/pull/130/head && git show fe1eae887f50:.spec/features/config-unknown-keys/spec.md`.

### Lease heartbeat — implemented, review pending

A claimed workflow walk renews its 300-second lease once when it starts, before
any step, and then every 60 seconds, including while a step executes and while
the walk reports its end. A walk whose first renewal finds the scope taken runs
nothing. The per-walk heartbeat
stops and joins before the claim is released on completion, failure, or an
exception. Renewal extends expiry without changing the generation. A transient
storage failure is retried at the next interval; a stale generation means
another runner claimed the scope, even after expiry, so the old walk suppresses
its normal end report and its next write is fenced. On the SQLite store that
holds for a takeover that commits between the renewal's fence check and its
conditional update too: the update matches no row and the transaction raises
the stale generation at commit, so the walk is told at once rather than one
interval later.

Expiry makes a still-`running` scope claimable but neither proves the old work
stopped nor interrupts it. An ordinary second walker is refused while the
first keeps renewing, including after the first claim's original expiry. This
also holds for two walks with the same process owner on SQLite; the second may
claim once the lease expires. The
operator-facing account is in `docs/cli/workflow.md`; the two-walker and
cleanup proofs are in `tests/engine/test_walk_claims_through_the_port.py` and
`tests/engine/test_timeout_is_lease_expiry.py`.

### Gate interactions, evidence, and the transactional outbox — delivered

Delivered on `feat/gate-interactions-outbox` (ADR-034): a gate request and its
candidates are first-class rows with causal run/workflow/step/generation
identity; every candidate carries resolver class and channel, schema identity
and version, payload hash, supersession and evidence by reference plus digest
(`EvidenceRef`, no bytes in any runtime row); every acceptance records one
`GateDecision` naming the policy identity and version and the exact candidate
ids it observed; and on a store whose profile declares `durable_outbox=True`
the acceptance and its `gate.accepted` effect intent commit in **one**
transaction, delivered **at least once** with consumer dedup on
`gate.accepted:<request_id>` — claimed under a lease, redelivered after a lost
acknowledgement, recovered by the next boot (proven against a real `os._exit`
in `tests/workflow/test_gate_outbox_recovery.py`).

The answer surfaces (`answer`, `resume`, `--wf-input`, the MCP gate tools)
address the **selected** store through `selected_workflow_store`; on SQLite
nothing reads `scopes.json`, and the document backend serves the same one
answer path through its own record seam. `Notify` keeps its record-first,
at-most-once rule and is documented as deliberately not the outbox.

AC-3 of interaction-evidence is satisfied by this slice: interaction evidence is durable and
readable independently of the scope document. The legacy
`_record_port_input` path is removed.

The maintainer approved D-1 through D-5 as Option A:

| Decision | Recorded answer |
|----------|-----------------|
| D-1 | Merge the parallel request/candidate behavior once green while AC-3 and the interaction-evidence issue remain open. |
| D-2 | This branch owns the input recorder, walker request/candidate wiring, and deposit behavior. durable-interaction retains the outbox, evidence by reference and digest, redelivery, durable implementation, and migration of answer surfaces to the selected `RuntimeStore`; refine its task list at that work's premise rebase. |
| D-3 | Keep `ScopeStore.deposit_gate_payload` for existing test callers, with no production caller; it is a declared surviving smell, not the new answer path. |
| D-4 | The durable `InputRequest` transition table must allow `accepted → cancelled` when reopen supersedes a request. |
| D-5 | Record invalid submissions as candidates rather than discarding them. |

The enduring transition-ownership decision is [ADR-029](../contributor/adr/029-gate-resolution-is-recorded-not-recomputed.md), under ADR-025's engine/storage boundary.

### Decision gates — delivered, provider originally experimental

`Gate(decide=ChoiceDecision(...))` is delivered on `sdd/decision-provider-seam`:
a provider-neutral `DecisionProvider` seam in core, the `decision` gate strategy
(`DecisionGateResolver`) applying the workflow's `accept_at`/`min_margin` to the
proposal's distribution, the rule in the graph digest, and a first provider,
the originally **experimental** `functualize-decision-jev` plugin (then needing
`OPENCODE_API_KEY`). Its current Tier 1 contract is recorded below. The public
names were **provisional** at this seam's delivery. The decision and its
rejected alternatives are [ADR-030](../contributor/adr/030-decisions-are-candidates-not-authority.md);
the behaviour is documented in `docs/guides/workflows.md` → *Decision gates*.

Still open, and deliberately not part of this delivery:

- **The rule is fenced, not yet recorded on the request.** It joins the graph
  digest, and since the hermetic router its digest rides in each decision
  rung's evidence; storing it structurally on the gate request waits for the
  durable request/evidence work above.
- **Margin comparison is exact.** Probabilities arrive with two decimals, so a
  lead printed as `0.10` can fail `min_margin=0.10`. Rounding before comparing
  would change the rule and needs a maintainer decision.
- **The live provider test was not run against the service** in CI at this
  delivery; the current release-time interface is recorded below.
- **Release hygiene at the original delivery** — the plugin was `0.1.0` while
  every other package shared one release version, had no `LICENSE`/`NOTICE`, and
  was baked into every standalone binary through `[all]`. The Tier 1 branch
  fixes the package contents; its version joins the release train. Of the eight new public names,
  the hermetic router example now calls seven; `ChoiceRequest` still has no
  `examples/` caller.

### Jev decision provider — Tier 1 contract on the implementation branch

`functualize-decision-jev` is promoted to Tier 1, **Published**, while remaining
in core's `[all]` extra and the standalone binary. The package now carries a
Tier 1 README, sibling-identical `LICENSE` and `NOTICE`, a runnable parcel-route
example and package-local config, provider, wire, boot and live tests. The old
root `tests/plugins/test_jev_*.py` copies are removed rather than mirrored.
The README has the Installation, Quick Start, Features, API Reference and
Development headings, a parseable public-API Python example, a configuration
section, the opencode System One and 0.1.0 upgrade instructions, and the
documented example command. `plugins/PUBLISHING.md` lists Jev as `1 — Ready`;
the package description, plugin catalog, workflow guide, architecture overview
and `[Unreleased]` changelog reflect its new status and credential. The
package's version and classifiers are unchanged by this feature branch: the
release train moves it from `0.1.0` to `0.5.0`.

**Public Python and configuration contract (C1–C2).** The package root exports
exactly `JevConfig` and `JevPlugin`. `JevConfig` is a frozen Pydantic model that
ignores unknown keys. Its `[jev]` fields, defaults and chain environment names
are `endpoint: str = "https://api.typesafe.ai/v1/systemone"`
(`JEV_ENDPOINT`), `model: str = "jev-1.13-free"` (`JEV_MODEL`),
`timeout_seconds: float = 30.0` (`JEV_TIMEOUT_SECONDS`) and
`api_key: Secret[str] | None = Field(default=None,
json_schema_extra={"secret": True})` (`JEV_API_KEY`). The secret type is
`functualize.types.Secret`; the explicit field marker makes
`functualize.app.utils.is_secret_field(JevConfig.model_fields["api_key"])`
true even though the annotation is optional. Its representation and JSON dump
mask the value (`api_key=Secret('•••')`). Keyword construction and existing
attribute access remain available. `JevPlugin.name` is `jev`; its version is
unchanged here, its description no longer says “Experimental,” and its
`__call__(app: PluginHost)` registers the `decision` strategy at `APP_READY`.
`JevDecisionProvider`, `JevTransport`, `UrllibTransport` and `WireResponse`
remain private. The provider keeps a keyword-only `credential` supplier as a
test seam; by default it reads `config.api_key`.

The plugin resolves only those four declared fields once at `APP_READY`, after
plugins load. `[jev]` lives in project `config.base.toml`, can be overridden
in `config.<env>.toml`, and follows the configuration chain through environment,
vault and CLI. `credential_env` and `JEV_CREDENTIAL_ENV` do not exist. Every
other key supplied by a file or `JEV_*` variable, including a typo, is ignored
silently, does not
discard declared values and does not trigger a fallback. An invalid
`timeout_seconds` logs one boot `WARNING` on
`functualize_decision_jev._plugin` and resets the **whole** section to its
defaults, including a resolved key; the warning names `[jev]` and the invalid
field locations, never an input value. The app still boots and registers the
strategy. A literal `api_key` in a config file is accepted by the chain, but
the README directs users to an environment variable, uncommitted `.env` or
configured vault and never to commit a key. This feature does not promise a
`vault put` command that provisions plugin-section credentials.

**Refusal and wire contract (C3–C4).** With no or an empty key,
`choose` sends nothing and raises
`DecisionUnavailableError(kind=DecisionFailure.NOT_CONFIGURED,
provider="jev", detail="JEV_API_KEY is not set", status=None)`; its text is
`jev not_configured: JEV_API_KEY is not set`. The gate records that failed
rung and takes its declared fallback, or blocks for a person when no fallback
was declared. With a key, there is one `POST` to the configured endpoint per
`choose`, carrying `Authorization: Bearer <api_key>`, JSON content type,
`User-Agent: functualize-decision-jev/<installed version>`, and a body shaped
as `{"model": <request.model or [jev] model>, "state": <text>,
"questions": {"decision": {"type": "choice", "instructions": <str>,
"criteria": {<option>: <meaning>}}}}`. A `200` choice union yields a
candidate; `429` yields `rate_limited` with `Retry-After`; other HTTP statuses
yield `refused`; non-JSON or off-shape `200` yields `malformed`; no response
yields `unreachable`. Response-derived details are redacted. The existing
choice/noul/score wire union, `User-Agent`, gate thresholds, margin and
fallback semantics are unchanged. Jev proposes a declared option; the gate,
not the provider, decides whether it passes.

**Package, example and live interfaces (C5–C7).** The package layout keeps
`src/functualize_decision_jev/` with `py.typed` and adds `_config.py`,
`LICENSE`, `NOTICE`, `examples/README.md`,
`examples/parcel_route/{parcel_route.py,test_parcel_route.py}` and `tests/`
with `conftest.py`. The `functualize.plugins` entry point remains
`jev = "functualize_decision_jev:JevPlugin"`. The example uses public imports,
a real workflow gate, the installed entry point, provider, wire and HTTP
transport against a loopback server serving recorded Jev bodies. It covers an
accepted proposal, threshold fallback and no key without an external host.
Its output reports `route=<declared option>  decided_by=<decision|fallback>`;
only the no-key case adds `detail=jev not_configured: JEV_API_KEY is not set`.
Removing the installed entry point makes all three tests fail. The package
suite passes without a credential and skips its one live test with a reason
that names `JEV_API_KEY`; its autouse fixture removes `JEV_*` and
`OPENCODE_API_KEY`. Real-boot tests cover the bearer key and endpoint,
no-key detail, secret redaction, silent unknown keys and invalid-timeout
warning. The live test is a **release-time operator-host** check, not a PR
secret or scheduled CI job: `JEV_API_KEY` supplies the key, `JEV_ENDPOINT`
defaults to the typesafe URL, and `JEV_MODEL` defaults to `jev-1.13-free`.
The opencode form sets the endpoint to
`https://opencode.ai/zen/v1/systemone`; the test checks answer shape rather
than a winning option, skips on `429`, and never prints the key. A default-host
live run remains not run until a host-issued key exists.

**Documentation and CI surfaces (C8).** The contract appears in
`plugins/PUBLISHING.md`, `src/functualize/_cli/data/plugin_catalog.toml`,
`docs/guides/workflows.md`,
`contributor/architecture/codemaps/overview.md`, the package README and
`CHANGELOG.md` `[Unreleased]`. The `OPENCODE_API_KEY` migration is explicit:
the old variable and host are no longer an implicit fallback; an existing
0.1.0 user exports the key as `JEV_API_KEY` and sets the opencode endpoint to
keep the old service. A single hand-written `plugin-decision-jev` CI job runs
the package tests and examples with no secret until the shared generated
plugin-suite matrix replaces it; it carries a `TRANSITIONAL` marker.

**Boundaries and release evidence.** Core gate semantics, the Jev wire, a
second provider, the generated plugin-suite matrix, the credential value and
vault provisioning for plugin sections are outside this change. Core's
declared-field resolution and unknown-key inspection are separate work. The wider
plugin test standard, including recorded-wire fixtures for every response
class, a scenario manifest and every-example uninstall sabotage, remains
post-release work. AC-11 is release-time, not a PR gate. **AC-5's PyPI row is
open, pending the release:** core and `functualize-decision-jev` ship in the
same `0.5.0` release with no guaranteed upload order. The release branch sets
the plugin's core dependency to `functualize>=0.5.0,<0.6.0`; this feature
branch makes no dependency-range change. AC-5 is not passed until a clean,
PyPI-only install of `functualize-decision-jev==0.5.0` resolves core
`functualize==0.5.0` and loads the Jev entry point. If only part of the
release reaches PyPI, retry missing uploads from the same verified tag run;
a partial upload is not a pass. Preserving this contract does not itself close
the independent verification task.

**Hermetic router — delivered** on `sdd/hermetic-router`. A decision may
declare `ChoiceDecision(fallback=...)`, one of its options, taken when no
proposal is accepted: such a gate is walked `decision` → `resolve`, the
registry seeds the decided field with the fallback and forces the decision
rung, so a miss is answered by the existing `resolve` rung and the walk never
blocks at the router. A default on the decided field is refused at import, and
the fallback joins the graph digest. Every ladder rung gets its own write-once
`RungEvidence` sink, and the decision rung records one `decision-evidence/1`
mapping on its candidate (`CandidateEvaluation.evidence`; the builder is
`_gate/decision_evidence.py`, apart from the rule module, which still never
names `confidence`). The **provisional** `decision_record(store, scope_id,
gate)` in `functualize.app.utils` reads a routed gate back as route,
`decided_by`, reason and evidence. `examples/standalone/hermetic_router/` is
the one reference workflow — one gate, four routes, a `human_review`
fallback, no effecting step, no model client. No new node kind, walk outcome,
evaluation outcome or strategy name was added; gates without a fallback keep
the Phase 1 ladder and blocking, and gain evidence only. The decisions and the
rejected alternatives are ADR-030's addendum.

Still open after the hermetic router:

- **Monetary cost** is not recorded — token usage only; pricing is Phase 3's.
- **Evidence's SQL home.** Evidence is stored with the candidate inside the
  gate record (`TRANSITIONAL(durable-interaction)`); its `input_candidates.evidence` column
  waits for runtime-schema-migrations's tables and durable-interaction's interaction/evidence slice.
- **Margin comparison is still exact**, as above — unchanged by this work.

### Hermetic evaluation — delivered

Phase 3 of the decision-layer experiment. The instrument is `tests/hermetic_eval/`:
one frozen corpus replayed through three comparators over the same gate, rule and
fallback, ending in a boundary and a computed verdict. The method, the protocol
and both commands are `contributor/reference/hermetic-evaluation.md`. Corpus `v1`
is `tests/hermetic_eval/corpus/v1/` — 40 scenarios, 10 per route, frozen in
`corpus.lock.json` at digest
`466245291d9b94428a4984f216e57f654d946764522cbef6fc09ab694cf21872`, with the
maintainer's label approval (D-4) recorded before the freeze. The measurements
themselves are held by the maintainer, outside the repository (B-25); the
computed verdict is a recommendation. Still open: the verdict's disposition is
the maintainer's, and Phases 4–5 remain.

### Skill router evaluation — delivered

Phase 4 of the decision-layer experiment. The instrument is
`tests/skill_router_eval/` with three downstream arms in `evals/`: one frozen
corpus replayed through one five-option selection gate against four comparators,
five agent tasks run under three skill-loading arms, and a computed verdict. The
method and the commands are `contributor/reference/skill-router-evaluation.md`.
Corpus `v1` and `v2` (`tests/skill_router_eval/corpus/v1/`, `v2/`, 40
scenarios each) are byte-pinned historical records. Corpus `v3`
(`tests/skill_router_eval/corpus/v3/`, frozen 2026-12-14 against package 0.4.0)
is the live freeze. Its results, ledgers and verdict for `v1` are the `SD` page
*Skill Router — Corpus v1 Results*; the computed verdict is a recommendation.
Release 0.5.0 ships the four skills at `metadata.version: "0.4.0"`, the package
version `v3` was frozen under, rather than restamping them to 0.5.0: the lock
digests every `SKILL.md` whole, and a frozen corpus is not re-frozen. The
exemption is `_HELD_AT_FROZEN_CATALOG` in `tests/skills/test_frontmatter.py`,
which fails the moment a held skill's bytes leave the frozen catalog; it goes,
and the labels move with it, when the next corpus version lands. Still open:
disposition of the v1 verdict is the maintainer's, Phase 5, and two-skill
requests (`TWO_SKILL.md`), which the single-skill label set does not score.

### Gate-name resolution — delivered

Gate references resolve once per public entry via `resolve_name` against the
scope's gate keys, so a gate declared `approve_refund` answers to that
spelling, `approveRefund`, `Approve_Refund` and the canonical
`approve-refund` alike. An unknown gate in an addressed scope **raises**
`GateNotFoundError` (D1, member 2026-10-01) and each surface translates it:
the CLI prints the `Error:` line naming the gates that exist and exits 1,
and the MCP gate tools return `gate_not_found` carrying that roster. Survey
paths keep their envelopes — the gate-only form of `resolve_gate` and
`list_scopes(blocked_on=...)` filter by the same resolution without ever
raising. Result `gate` fields carry the canonical spelling, and a gate the
declaration no longer carries reports declaration drift by name instead of
an `AttributeError` text. `gate: str` and `deposit_gate_input` were kept by
member decision. Delivered on `fix/gate-name-resolution`; the surface
behaviour is documented in `docs/guides/workflows.md` → *Gate answering*,
and `examples/standalone/gate_refusal/` is the reference caller.

### Optional parameter CLI flag — delivered

A job parameter declared `X | None` or `Optional[X]` now gets the same CLI
option as a plain `X`. Before, the annotation failed the CLI-compatibility
check and the parameter was silently dropped from the command: `func greet
--greeting hi ada` answered `No such option '--greeting'`, and leaving the
value out was the only way to pass it.

**The classification rule.** CLI compatibility, DI-type and config-model
checks are judged on the unwrapped inner type, through the one optional rule
the config layer already had (`_config/job_config.py` `_unwrap_optional`,
reached by `_cli` as `functualize.app.utils.unwrap_optional_type`), while
`AnnotationInfo.base_type` keeps the declared annotation. Explicit `Provide`
and CLI markers keep their precedence. `RunContext | None`
and `TTY | None` stay injected and take no option. A parameter without a
default is unchanged, and an inner type with no CLI form of its own gains none
through `Optional`.

**`bool | None` is a tri-state.** Absent gives `None`, `--loud` gives `True`,
`--no-loud` gives `False`. When a sibling parameter is literally named
`no_loud`, it owns `--no-loud`, and `loud` keeps only a bare `--loud` with an
absent value of `None` — the approved degradation: that command has no
`False` spelling for `loud`.

**What pins it.** `tests/cli/test_optional_parameter_cli.py` drives `func` and
an embedded `FunctualizeApp` through both optional spellings, the tri-state,
the `no_loud` collision, the documented optional `RunContext`/`TTY` examples
and warm cached discovery. `tests/adapters/test_click_params_parity.py`
freezes `job_plain`'s new `--path` row. The plan's two surviving smells were
accepted by the maintainer as follow-up work: see *Potential Follow-ups* **35**.
The full spec, contracts, plan and task graph are recoverable from the pull
request's last commit's parent:
`git fetch origin refs/pull/141/head && git show FETCH_HEAD^:.spec/features/optional-parameter-cli-flag/plan.md`.

### persistence-port-status-typing — designed, not implemented

Recorded here because `.spec/features/persistence-port-status-typing/` is deleted before merge,
and it is the only written home of the implementation plan that
[ADR-031](../contributor/adr/031-persistence-port-status-is-typed.md) authorizes: the ADR says
the implementation's "tasks carry the file scopes and gates". The decision itself — the field
census and the enum for each field, `RunState`, the `StepStatus` promotion, the attempt→run
derivation as data, the strict parse at the read projection, the unchanged choke point, and what
implementers owe — is in ADR-031, which extends
[ADR-026](../contributor/adr/026-persistence-ports-need-no-new-layer.md). Nothing in `src/` has
changed yet. Line numbers below are at `master` @ `ba36b85`.

**The task plan — 8 tasks in 4 waves.** Waves are binding. Green-form gates pass before and
after; red-form gates give the hit count measured when the gate was written, and close at zero.

| Wave | Task | Files | Gate | Production call path |
|---|---|---|---|---|
| 0 | **1.1 `RunState` and the re-derived run table** — `RunState` (`StrEnum`, nine stored spellings); `RUN.states` derives from it, `RUN.absorbing` through `RunStatus[s.name].terminal`; total-mapping test (`RunState` names == `RunStatus` names) and absorbing-set equivalence test; the `_RUN_STATES`/`_RUN_TERMINAL` lower-casing derivation is deleted | `_types/lifecycle.py`, `tests/types/test_lifecycle_tables.py` | green: `uv run pytest tests/types/test_lifecycle_tables.py tests/primitives/test_transitions.py tests/primitives/test_run_transitions.py -q` | `RunStore.open_run`/`close_run` (`_primitives/run_store.py:237,265`) read `RUN`'s sets on every stored run write; the read side via `_run_view` (`_primitives/document_store.py:258`). Sabotage: drop `refused` from the absorbing derivation → `tests/primitives/test_run_transitions.py` fails |
| 0 | **1.2 `StepStatus` promoted to `_types`** — moves from `_engine/frontier.py:113` to `_types/lifecycle.py` as a `StrEnum`, values byte-identical; `frontier.py` imports it from `_types`; `workflow_walker.py`'s import follows (`_SCOPE_STATUS_FOR` otherwise untouched). Deliberately not a fifth `Machine` | `_types/lifecycle.py`, `_engine/frontier.py`, `_engine/workflow_walker.py` | green: `uv run pytest tests/engine/ -q` plus `uv run lint-imports` | `WorkflowWalker` writes step markers through `ScopeStore.record_step` and maps step → scope status through `_SCOPE_STATUS_FOR` (`workflow_walker.py:998`) on every failed/cancelled node; `_note_the_step_that_went_silent` writes `StepStatus.TIMED_OUT`. Sabotage: change one member's value → `tests/engine/test_workflow_walker*.py` fails |
| 1 | **2.1 The port's ten annotations** (after 1.1, 1.2) — ten fields typed, defaults become members; the module imports the enums from `_types.lifecycle`; no `__all__` change, no new declarations | `_types/persistence.py`, `tests/types/fixtures/runtime_store_conformance.py:43` (gate target, no edit expected) | red → green: the AST census of status fields reports zero `str` annotations (pre-state 10). Green: `uv run mypy src/` and `uv run pytest tests/types/ -q` (mypy over the conformance fixture, zero errors) | the port module is the vocabulary every layer imports |
| 2 | **3.1 Recorders hand over members** (after 2.1) — `step_completed` params → `StepStatus`/`ScopeStatus` with member defaults; `opened`/`suspended` `scope_status` → `ScopeStatus`; `finished` `status` → `AttemptStatus` | `_engine/recording/workflow_recorder.py`, `input_recorder.py`, `run_recorder.py` | green: `uv run mypy src/`; `uv run pytest tests/engine/test_walk_claims_through_the_port.py tests/workflow/test_gate_drafts.py -q` | `opened` is live — the walk's gate path (`_engine/frontier.py:523`) and the answer surface (`app/_workflow_answer.py:331`). `step_completed`/`finished` have **no production caller** (`_engine/executor.py:264`); their reachability rides the T11 wiring |
| 2 | **3.2 Document backend: strict parses and the derivation fix** (after 2.1) — `_run_view`/`_workflow_view` parse strictly (`RunState(value)`, `ScopeStatus(value)`, refusal names value and vocabulary); `request_for` parses `InputRequestStatus(_status(record))`; `_resume`/`_cancel` stamp members instead of `"running"`/`"cancelled"`; `_finish_attempt` records the attempt with `AttemptStatus`, transitions the attempt machine, and derives the run outcome via `ATTEMPT_TO_RUN` (added to `_types/lifecycle.py`: `succeeded→success`, `failed→failure`, `skipped→skipped`, `cancelled→cancelled`) plus the record's cancellation flag instead of forwarding `cmd.status` to `close_run`; `InputRequestNotOpenError.status` becomes `InputRequestStatus` | `_types/lifecycle.py`, `_primitives/document_store.py`, `_primitives/gate_requests.py`, `_types/errors.py`, `app/_workflow_resume.py:55` (reads `request.status`, no edit expected) | red → green: `rg -n '"running"\|"cancelled"' src/functualize/_primitives/document_store.py` restricted to the `_resume`/`_cancel` bodies returns nothing (pre-state 2 hits, `:930`, `:967`). Green: `uv run pytest tests/primitives/test_document_runtime_store.py tests/primitives/test_gate_requests.py tests/types/ -q`; sabotage: restore `close_run(cmd.status)` → `tests/primitives/test_run_transitions.py` fails on `succeeded` | read projections via the `RuntimeStore` readers (walk resolution `_engine/frontier.py:572-575`; resume envelope `app/_workflow_resume.py:55`); the apply path via the walk's claim/suspend/consume transactions. `_finish_attempt` itself has no production caller (T11) |
| 3 | **4.1 The walk and the answer surface pass members** (after 3.1) — `open_request`'s `scope_status` becomes `ScopeStatus = ScopeStatus.BLOCKED` (the `WalkState.BLOCKED` default goes; `WalkState` stays); the answer surface's `opened(...)` call needs no edit unless mypy demands one | `_engine/frontier.py`, `app/_workflow_answer.py` | green: `uv run pytest tests/engine/test_walk_claims_through_the_port.py tests/integration/test_crash_and_resume.py -q`; `uv run mypy src/` | live — every gate a walk suspends on (`frontier.py:523` → `tx.workflows.suspend` → `_suspend` → `set_scope_status`) and every reopen (`app/_workflow_answer.py:331`) |
| 3 | **4.2 Fixtures and typed assertions** (after 3.2) — `InputRequest(..., status=InputRequestStatus.OPEN)` (`test_gate_resolution_values.py:87`); an `is InputRequestStatus.ACCEPTED` form beside `error.status == "accepted"` (`test_runtime_store_port.py:134`); projection assertions for the strict parses | `tests/types/test_gate_resolution_values.py`, `tests/types/test_runtime_store_port.py`, `tests/primitives/test_document_runtime_store.py` | green: `uv run pytest tests/types/ tests/primitives/ -q` | tests only |
| 3 | **4.3 Reference doc points at the resolution** (after 3.2) — see below | `contributor/reference/runtime-persistence-data-model.md` | green: `uv run pytest tests/test_contributor_docs.py -q` | none (reference prose) |

**2.1 may merge only in the same change as 3.1–3.2.** Typing the port alone makes
`document_store.py`'s reader returns type-incorrect until 3.2 parses strictly, so 2.1 and 3.2 share
one completion gate and 2.1 stays unchecked until then (*Transitional Changes*).

**The ordering: this typing → T11 recorder wiring.** ADR-031 does not record it.
The typing lands **before** the port's recorder wiring (T11, the gap that `step_completed`,
`suspended` and `finished` have no caller): wiring the recorders first would create production call
sites passing literals, which this work would then have to convert. sqlite-runtime-provider's relational writer is not
a later step: it has shipped (`sqlite-runtime-provider`, under *Recently Completed*), ahead of this
typing, so it did not inherit typed reads. Its readers hand back the stored status strings
(`plugins/substrates/functualize-substrate-sqlite/src/functualize_substrate_sqlite/_readers.py:57`, `:134`, `:196`), and its writer
derives between the run and attempt vocabularies with tables of its own (`_run_sql.py:43-60`).
Typing the port (2.1) therefore reaches a second implementer that the task table above does not yet
scope; scoping it is this plan's open revision, not settled here. The runtime-schema work already
landed (T1 tables, T4 refusal, T6 store writers) is untouched.

**Declared out of scope.** The engine's own store-level scope-status writers — `workflow_walker.py`
(`:451`, `:567`, `:757`, `:998`, and `_SCOPE_STATUS_FOR` at `:1083`), `frontier.py`'s entry stamps
(`:373`, `:375`, `:439`), `executor.py:1068`, and `app/_workflow_control.py:446` (literal
`"cancelled"`) — write the same stored column but never a port field; the choke point guards them.
Their vocabulary cleanup, and retiring `WalkState`, are engine-internal work with no port surface,
and this feature does not pay for them. `RunQuery`/`WorkflowQuery` have no construction site, so
their typing rides the annotations alone. A run-close command for `blocked`/`timeout`/`refused` was
left to the relational writer, which shipped without one: it accepts those as a run-vocabulary
`FinishAttempt.status` and derives the attempt's status from it (`_run_sql.py:43-60`), the reverse
direction of ADR-031's attempt→run data.

**`IllegalTransition` keeps its `str` fields.** It reports the *pair* the store held, which may be
any text, including a value no vocabulary names — so it is deliberately not typed.

**Pending reference-doc update (task 4.3).** In
[`runtime-persistence-data-model.md`](../contributor/reference/runtime-persistence-data-model.md),
§1.1's conflation paragraph ("`FinishAttempt.status` speaks the run-outcome vocabulary …
`_finish_attempt` never transitions the attempt machine") gains its resolution pointer — the
derivation lives in `_types/lifecycle.py` (`ATTEMPT_TO_RUN`) and the backend transitions the attempt
machine. §1.1's sentence placing `ATTEMPT` enforcement "where the relational writer lands" is no
longer part of this task: the relational writer's own record already rewrote it to name
`_run_sql.py`'s `require_transition(ATTEMPT, …)` calls. §1.2's lower-casing note gains the
`RunState` pointer.

### Skill router — specified, not implemented

Phase 4 of the decision-layer experiment. The package is
`.spec/features/skill-router/` on `sdd/skill-router`: `spec.md` (behaviour and
the scope guard), `contracts.md` (C-1…C-11, including the catalog declaration
and the selection result), `plan.md` (alignment to the approved shape,
BEFORE/AFTER, surviving smells) and `tasks.md` — 16 atomized tasks in 12
binding waves — with `research.md` carrying the measured reality. Scope after
the approved shape: everything is contributor tooling —
`tests/skill_router_eval/` holds the instrument and `evals/` the downstream
arms, no shipped file and no `examples/` change — and the selection proposes
exactly one of `functualize`, `functualize-app`, `functualize-cli`,
`functualize-skill` or `none`, one `ChoiceRequest` through the unchanged seam.
Nothing in `src/` has changed. Execute is not yet authorised: wave 0 waits on
the maintainer's P-1 (downstream task list), P-2 (verdict constants) and S-1
(Duplicate Code instead of editing Phase 3). The implementation lands on the
same branch and pull request; the spec artifacts are cleared in that branch's
last commit (T16), when the delivered state is recorded under its own entry.

The package review at `d34b70d3` required four repairs. The revised package
unwraps the native provider's `output` and pins its three-turn call config,
prices native USD from the provider's reported cost, locks the selection rule
and measuring code along with the corpus, and records the Plan retrieval over
the reviewed commit. These are specification repairs only; P-1, P-2 and S-1
remain open for the maintainer, and Execute remains unauthorised.

## Deferred

Specified work that is not being picked up yet, and what it is waiting on.

### #40 · Aliases resolve on `func` and not on an app's own entry point

Found by `surface-request-parity`/T6, whose brief says a row of the surface
matrix that resists being expressed as a test is **recorded, not dropped**. This
is the one row that resisted and was not already declared deliberate somewhere.

```
# .functualize.toml
[aliases]
g = "greet"

$ func g                 # GREETED
$ python main.py g       # Error: Unknown command 'g'.  Did you mean: greet
```

**Why.** Aliases are resolved in `_cli/dispatch.detect_mode`, the bare CLI's
*pre-boot* routing: it reads `[aliases]` from the merged config and rewrites the
first positional before anything is built. An embedded `main.py` never runs that
routing — click resolves its own command tree — so the alias is an unknown
command with a suggestion.

**Why this is a finding rather than a boundary.** The neighbouring divergence
(row 15, `--exclude` and `[discovery]`) *is* deliberate and says so in two
places: `test_cache_filter_awareness.py` records it, and reading a project file
behind an app author's back would override what they wrote in code. Aliases have
no such argument — a short name for a job is a convenience the app author
configured in the same file, and nothing in the code or in
`docs/cli/aliases.md` states that it stops at `func`. It reads as an accident of
where the resolution happens.

**Not fixed here.** Closing it means either teaching `CliAdapter` to read
`[aliases]` and register the fallbacks, or moving alias resolution to something
both doors run — the second is the `RunRequest`-shaped answer and is bigger than
this feature. Either way it is a behaviour change on the app surface that nobody
has asked for, and `surface-request-parity` is scoped to *request* parity.

Today's behaviour is pinned by
`test_surface_feature_matrix.py::TestRowsThatNeededTheirOwnDoor::test_an_alias_is_not_resolved_on_an_apps_own_entry_point`,
so closing the gap fails that test and points back here — which is how a
recorded gap should be retired.

| Item | Waiting on | Notes |
|------|-----------|-------|
| **`func watch`** | The daemon feature | Deferred by decision. Two things about this are worth knowing before it is picked up again, because both cut against the deferral as written. |

**`func watch` does not, as specified, need a daemon.** Its own proposal lists
"the daemon watcher stays external (polling fallback only)" as an explicit
*non-goal* (`matrix-watch-dryrun/proposal.md:70`), and the spec says the same
(`spec.md:43`): the scoped feature is `watchfiles` plus a debounce setting, in
the invoking process. So deferring it on a daemon either means a **different,
richer watch** than the one specified — one backed by a persistent process — or
the two were conflated. If the former, the existing spec does not describe the
feature that is wanted and needs revisiting rather than resuming.

**The daemon has no spec.** `persistent-process.md` and
`kernel-persistent-process-api.md` no longer exist anywhere in the repo. The
only surviving trace is `scrutiny-reports/standalone-distribution-2026-07-18.md`
(C5), which found `func self daemon *` to be "contingent on an undecided
proposal" and recommended marking those lines contingent — that adjudication
never happened. Until a daemon spec exists, this deferral has no unblocking
event: nothing can be observed to land.

The 2026-08-27 revision of that document resolved its half by **removing** the
`func self daemon *` subcommands rather than carrying them as contingent lines,
and the work shipped without them (see Completed, and
[ADR-015](../contributor/adr/015-standalone-distribution-and-self-management.md)).
So standalone distribution never depended on a daemon, and its shipping did not
unblock `func watch` either.


## Dropped

Decisions recorded so they are not re-proposed. Removing an item from the plan is not
the same as removing it from the code — where a declaration surface still exists, that
is called out.

| Item | Why |
|------|-----|
| **Fix Engine Group Resolution Leak** | **The defect no longer exists.** `JobExecutionEngine.execute()` (`_engine/executor.py:140`) has no `job_group` parameter, there is no `_resolve_job_group` method anywhere in `src/`, and `executor.py` never references `job_registry`. `job_group` does not appear in `_engine/` at all — the group-options kernel work replaced it with `group_option_values`. The spec also names `execution/engine.py`, `context/runcontext.py`, `core/app.py` and `standalone/cli.py`, none of which exist; it predates the current layout. |
| **`@job(matrix=...)` expansion** | Dropped by decision, not obsolescence. It expands one job into N descriptors, which forces fan-in semantics onto the dependency graph: the ratified proposal's §D.4 has plain `Deps(deploy)` fanning in over every instance while `Deps("deploy[env=dev]")` selects one. That is a real widening of the DAG's contract for a feature nothing currently needs. |
| **Dry-run end-to-end wiring** | Dropped with the matrix work it was bundled with. The engine seam and `--dry-run`/`--explain` plumbing stay as they are (`_engine/scheduler.py`, `_cli/dispatch.py`); nothing is removed. |

### Live code surface left by the matrix decision — REMOVED

Resolved on `fix/pipeline-readiness`. The surface described here — the `matrix=`
parameter, the `JobDeclaration` field and its validation, both serializer keys,
and `NodeKind.MATRIX` — is gone, and `@job(matrix=...)` now raises `TypeError`.
`CACHE_VERSION` went 17 → 18 because `from_dict` reads keys by name, so an
unbumped cache would have raised `KeyError` rather than degrading. `README.md`
no longer advertises matrix parameterization.

The **decision** above is unchanged: matrix expansion stays dropped. What was
removed is the declaration surface it left behind, which was accepted and
validated and read by nothing — the worst of the three states, because a user
who wrote it got neither an error nor an expansion.

## Completed

### The Usage Modes guide documents the HTTP route the server serves (2026-11-28, docs only)

**The decision worth keeping.** *A request the docs print is a request someone
sent.* `docs/guides/modes.md` printed `POST /jobs/deploy/run` with a flat body,
a route `HttpServerCore.handle_request` never served (`404`). The guide now
prints `POST /jobs/<name>/execute`, the name rule (`GET /jobs` lists it;
`<group>.<job>` for a grouped job) and the `request_from_envelope` envelope
(`arguments`, `group_option_values`, `scope_id`, `force`). Each request it
prints was sent to a live `HttpAdapter` and answered as printed. Docs only.

**Open, for the plugin's docs and wiring work:**

- `HttpServerPlugin` registers `serve`, but the `functualize.plugins` entry
  point loads `HttpAdapter`, so `func serve` is `Unknown command` with the
  plugin installed. The guide says HTTP is started from Python. Wiring or
  deleting the class is a maintainer decision.
- The plugin README still documents `HttpServerPlugin` as a CLI plugin, and
  `examples/http_service/README.md` sends a flat body to `/execute` (its keys
  are not arguments).
- No doc-verify scenario covers HTTP, so nothing stops this page drifting again.
- The `/execute` response carries `status`, `duration_ms`, `return_value` and
  `error`, but not the run's metadata, so a caller cannot read back the scope
  id of a gated workflow it started without naming one.

### `root = true` ends the project for every walk (2026-10-28, `sdd/project-root-bounds-sources`)

**The decision worth keeping.** *A project file that declares `root = true`
ends the project for everything a walk resolves, and one primitive owns that
answer.* Before, four upward walks each had their own stop and only the
settings merge read the marker, so a nested root still listed and ran an
ancestor's jobs, imported its library, loaded its convention plugins, used its
state and project mode, took job-config values from its `config.base.toml`,
and showed its settings file in the TUI — while `builtin config path` showed
none of it. Now `_primitives/project_root.py` holds the derived candidates,
`is_root_config`, `find_project_boundary`, walk C (`find_functualize_dir`,
bounded inclusive) and `project_identity_dir`; walk A is the one function
`_config/project_dirs.py::project_config_layers`; walk B's two stages share
`_app/boot.py::_job_config_stop`. The project file list is declared once, in
`_types/settings.py` (`PROJECT_FILE_NAMES`, `PROJECT_FILE_SECTION_PREFIXES`),
and `SettingsSources.project_file_names` defaults to it. User-facing rules and
the migration steps are in `docs/guides/configuration.md` § *Project
boundaries and `root = true`*; rationale and rejected alternatives in
[ADR-043](../contributor/adr/043-root-true-bounds-every-project-walk.md).

Decisions taken on the way (maintainer, 2026-10-21 to 2026-10-28): **D1 (a)**
the settings catalog and its write targets list only the bounded project files
plus the global file; **D2 (b)** walk C stops at the root, and a root without
its own `.functualize/` is standalone with the root directory as its one
identity, ancestor data untouched and never copied automatically; **D3 (b),
design B1** both job-config stages stop at the root; **D4 (a)** an explicit
`--config-directory` layers up to the boundary of the directory it names;
**D5 (a)** `builtin config path` lists the bounded project files that apply and
the expected candidates around them — global first, nearest project file last,
`✓ used` / `○ found` / `✗ missing`, unknown keys in place; smell 2
(the project file list written out six times) fixed in scope.

**Rules that outlive the feature:**

- **Never write a fifth walk.** Anything that asks "which project files
  apply" reads `project_config_layers`; anything that asks "where is
  `.functualize/`" or "what is this project's key" asks `project_root.py`.
  A loop over `resolve_all_candidates(PROJECT_CONFIG_CANDIDATES)` outside
  `project_config_layers` is the defect this fixed. The one allowed
  difference is the settings store (`_config/settings_layers.py`): it probes
  each schema's own `project_file_names` and stops on the same
  `is_root_config` predicate, because a second app declares its own names and
  section prefixes and the store needs each file's text to write an edit back;
  `builtin config path` renders that snapshot.
  `tests/config/test_settings_layers.py` pins its files and order to walk A's
  for a marker-only root.
- **Only boolean `true` is a root.** `root = "true"` does not stop anything;
  `is_root_config` is the one predicate, and `merge_config_layers` asks it for
  the default key.
- **Walk C is bounded inclusive.** A `.functualize/` *in* the root directory is
  the project's; one above it is another project's.
- **Identity order is fixed:** `.functualize/`'s parent, else the root
  directory, else the start. The vault key lookups (`vault status`,
  `vault sync`, the remote-first source) take the same identity as the vault
  file. Child projects keep `ancestor_search=False` (ADR-011).
- **Walk B never widens.** The boundary applies only when it is reached
  before `~`; a boundary above `~` leaves `~` as the stop.
- **`cache_format` and `fresh_format` bind `find_functualize_dir`
  unqualified** — `tests/conftest.py::_isolate_state_root` patches
  `fresh_format`'s binding.
- **The project file names have one spelling**, in `_types/settings.py`.
  `_cli/pep723.py`'s `[tool.functualize]` (a script header) and the TUI's
  legacy job-config name `functualize.toml` are different file kinds and stay
  literals.

**Known limitations and findings left open:**

- `tests/cli/test_root_boundary_migration.py` replays the migration against
  the pre-fix tree of `f30285c`, a branch-only commit. After the squash merge
  a fresh clone lacks it and the test **skips with its reason**; re-pin
  `PRE_FIX` to a commit on `master` that predates the fix to keep it running.
- Pre-existing, measured 2026-10-21 and out of scope: a nested `.functualize/`
  with no project config file, run from a subfolder, loses the nested
  project's own convention jobs (they are collected only at walk-A hit levels
  plus cwd). Also measured 2026-10-20: `auto_discover` computes an
  `exclude_patterns` list from the raw layers that nothing reads.
- `tui.*` settings register only when `functualize._cli.tui` is imported, so
  `test_func_settings_store.py::TestChainPrecedence::test_default_when_nothing_sets_it`
  fails when run without that import (inherited from `master`).
- `functualize.app.utils.project_config_file_table` is a new public export
  without an `examples/` caller.
- The remote-first vault source's key id under a root, and the `vault sync`
  migration step (it needs a provider), have no end-to-end test.

Pinned by `tests/cli/test_root_boundary_sources.py` (jobs, directories, lib,
cold/warm cache, settings layers), `tests/cli/test_root_boundary_identity.py`
(plugins, mode, shared identity, ancestor hashes),
`tests/cli/test_root_boundary_job_config.py` (both walk-B stages, overlay,
global, explicit directory, programmatic app on boot and `refresh()`),
`tests/cli/test_root_boundary_migration.py` (both migrations with real data),
`tests/primitives/test_project_root.py` (marker forms, derived candidates,
identity), `tests/config/test_project_dirs.py` (`project_config_layers`),
`tests/app/test_project_root_identity_wiring.py` (state and cache identity
through `boot_standard`) and `tests/cli/test_config_builtin.py`
(`config path`).

### Run tags label every run, are fixed when it opens, and filter the run log (2026-10-29, `sdd/run-tags`)

**The decision worth keeping.** *A run tag is an observation about one run,
never an input to it.* A `key:value` label comes from the user's global config
(`[run] tags`), `FUNCTUALIZE_RUN_TAGS` or the repeatable global `--run-tag`,
merged per key with the later source winning, and completed **before boot** —
a malformed or in-source-duplicated tag is a `RunTagError`, exit 2, before any
job module is imported. The map rides on `RunRequest.run_tags`, is copied
unchanged to every child run, and is written onto the run record when the run
opens. It is not in the request hash or `args_hash`, and it never reaches the
job's arguments, `RunContext`, return value or exit code. Every run row (`run
list`, `run show`, `--format json`, the MCP run tools) carries `run_tags`, and
`run list --tag KEY:VALUE` keeps a run only when every given pair matches
exactly. The SQLite store gains schema revision **5**, a `run_tags` table. The
surfaces: `_cli/run_tags.py` (the one grammar), `_cli/main.py` (the pre-boot
merge, the read of `[run] tags` off the global layer, and the forward to every
run-building door), `_types/run_request.py`, the request builders,
`_engine/executor.py` (the record), both stores, `app/_run_view.py` (the
projection and filter) and `_cli/builtins/_run.py` (`--tag`, the table and `run
show`). Rationale in
[ADR-040](../contributor/adr/040-run-tags-are-an-observation-fixed-when-the-run-opens.md).

**Rules that outlive the feature:**

- **No tag is parsed after boot.** The merge runs right after the pre-boot
  global options are extracted and before discovery; a new door that builds a
  run must take the merged map from `main()`, as `force` does, including the
  UNKNOWN fallback — a cold discovery cache otherwise drops it silently.
- **Tags never change what a run computes.** Keep them out of `args_hash`,
  the request hash, job kwargs and `RunContext`; a tagged and an untagged
  invocation must share a cache entry.
- **A run's tags are fixed when it opens.** Nothing rewrites them; a record
  without the key reads as `{}` and is never rewritten to add it. On SQLite,
  `start_attempt` must stage the tag rows before attempt 1, because the
  revision-5 triggers refuse a tag insert once the run has an attempt, and
  refuse any update or a delete while the run exists.
- **A tag filter is exact, conjunctive, and runs before the limit**, on both
  stores and in the projection; the conformance BASELINE's
  `run_tags_round_trip` holds every store to it.
- **`run show` keeps untagged text output unchanged.** A nonempty tag map is
  printed after `parent_run_id` when that field is present; an empty map has
  no tag line. This follows the external run-view contract. The archived
  implementation task's instruction to print `run_tags: -` was inconsistent
  with that contract and is superseded here.
- **Only the `func` CLI accepts tags.** HTTP, Lambda and MCP take no tag input
  and the TUI starts untagged runs; a job's declared `@job(tags=[...])` is a
  separate vocabulary that `--tag` never matches.

**Known limitations.** The engine mirrors run starts and terminal attempts
from the run log to a selected relational runtime store using the same run id;
the document runtime store already shares the log and needs no second write.
`run_tags_lookup` does not serve `recent()`'s correlated probe (the primary
key does), and the document-to-SQLite importer does not copy tags.

Pinned by `tests/cli/test_run_tags.py` (the grammar), `tests/cli/test_run_tags_pre_boot.py`
and `tests/cli/test_run_tags_layers.py` (merge, refusals, every door),
`tests/engine/test_nested_delivery_inputs.py` and
`tests/engine/test_run_record_run_tags.py` (inheritance, the record, the
cache), `tests/integration/test_run_view.py` (projection and filter),
`tests/cli/test_builtin_commands_read_the_installed_substrate.py` (`--tag`,
`run show`), `tests/plugins/test_mcp_workflow_tools.py`, the SQLite plugin's
`test_migrations.py`, `test_run_sql.py` and `test_readers.py`, and
`tests/conformance/test_baseline.py` over both stores.

### An interrupted effecting step stops in doubt, never re-run without a decision (2026-10-20, `sdd/effecting-step-recovery`)

**The decision worth keeping.** *A `Step(effecting=True)` whose runner died
mid-run is never re-run on the resume's own authority.* Before the job is
handed control, the walk commits an `attempting` record through the scope
transaction — the attempt number, the start time, `effecting: true`. Every
ending replaces it (`success`, `failed`, `cancelled`, a routed failure, a
fingerprint skip; a `BLOCKED` ending is an ending, not doubt). A resume that
finds `attempting` cannot know whether the effect happened, so it refuses to
guess: it records `in_doubt`, stops the scope `blocked` on the derived
recovery gate `<step>-in-doubt` — the reason beginning `in_doubt:` and naming
the step, the attempt and the start time — and runs nothing downstream until
the gate is answered. The delivery boundary, stated honestly: attempts are
**at least once** (the effect may have happened before the crash), and
execution becomes **exactly-once only through the recorded decision**. Nothing
observes an effect from outside the store — any write after the effect can be
lost in the same crash — so the engine records the one fact it can know, that
control was handed to the job, and asks when that fact is not enough.

**Rules that outlive the feature:**

- **The attempt precedes the job, in the same durable channel.**
  `EffectRecovery.begin` writes `attempting` through the walk's scope
  transaction before the job callback runs; there is no window where the job
  holds control without a recorded attempt.
- **Nobody answers by default.** The recovery gate's answer is
  `{"outcome": "ran" | "did_not_run"}` with an optional `value`, and
  `outcome` has no default. The gate is never answered by the config chain
  (`resolve`), an AI strategy, a decision provider, a cancelled or empty
  prompt, or a timeout — it has none. Ctrl+C and no-TTY leave it pending.
- **The verdict is binding and per-doubt.** `ran` completes the step without
  calling the job; without a `value` the return is marked not reusable, so a
  downstream `FromJob`/`FromStep` on the step fails loudly instead of reading
  an invented value. `did_not_run` discards the attempt and runs attempt
  *n+1* — a repeat by explicit choice, the only way the at-least-once
  delivery shows as one. An answer is keyed to its `(attempt, iteration)`;
  after `did_not_run`, a second crash asks again and never replays the first
  answer.
- **A raise is the job's own account.** Failure routing is unchanged: an
  effecting job that raises after its effect happened must say so itself.
  Doubt is for interruptions, not raises.
- **Pure steps pay nothing.** A step that declares nothing records no attempt
  and replays exactly as before; a workflow with no effecting step digests
  byte-for-byte as before. Declaring the flag changes the shape and the graph
  digest (the flag plus the recovery gate), so a scope parked under the old
  digest is refused once with the existing graph-changed error — the pre-1.0
  stance. `effecting=True` on a step whose job is itself a workflow is
  refused at boot validation, and a declared node named `<step>-in-doubt` is
  refused at declaration time.

**Known limitation.** `Notify(on="blocked")` is keyed per declaration and
scope, so an earlier blocked stop may swallow the notification for a later
in-doubt stop in the same scope. The stop is not hidden: `status` and
`blocked_reason` still expose it.

Pinned by `tests/workflow/test_effecting_recovery.py` (the attempt, the
verdict, per-pass doubt, the no-strategy refusal) and the real-`SIGKILL` suite
in `tests/integration/test_crash_and_resume.py` (kill inside the effect before
the step returns; a killed effect never enters again without a verdict; a kill
in child work stops the effecting parent at doubt). Recorded in
[ADR-035](../contributor/adr/035-an-interrupted-effecting-step-stops-in-doubt.md).
The full feature record (spec, contracts, research, plan, tasks) stays
recoverable from the branch history at `ab69419a^` (PR #120).

### The freshness key counts resolved group options (2026-10-14, `fix/freshness-key-group-options`)

**The decision worth keeping.** *A resolved `GroupOptions` value belongs in the
fingerprint key, as its own payload field.* It is injected, so the
injected-set subtraction dropped it, and it resolves against the **group's**
config scope — never the job's config model — so nothing about `config`
carried it either. Both halves of the key (writer and reader) were option-blind
in agreement: a changed option replayed the previous run's record, and a
`FromJob` consumer received a value recorded under a different option
(`REPORT target=b scanned=a`, exit 0). The derivation now lives in
`_engine/freshness_key.py` (`FreshnessKeys.for_run` writer,
`for_job` reader) with the corrected five-kind design table in its module
docstring.

**Rules that outlive the feature:**

- **`compute_args_hash(config, args, group_options)` gains its payload field
  only when the job declares options.** A job without `GroupOptions` keeps a
  byte-identical key, so records written before the change still match. Jobs
  *with* options miss once, deliberately — the old records were written under a
  key that could not tell options apart.
- **A reader that cannot resolve an option hashes `None` into its slot**, never
  an option-blind key: the option-blind key is the one pre-change records
  answer under, and falling back to it would resurrect this defect.
- **Every reader uses the consumer's option layer** — the same
  `RunRequest.group_option_values` the dependencies ran under (after the
  delivery fix, `206e42de`). `func builtin why` explains the flagless run,
  matching its standing behavior for job config.
- **`Exec(run="once")` deduplication keys the same way.** Two calls differing
  only in a resolved group option are no longer duplicates — the same defect
  through a second consumer.
- **Secret group options hash by their resolved value, not their display
  mask.** `Secret[str]` intentionally serializes to the same mask for every
  value in JSON mode (ADR-008 §A3). The key derivation keeps the JSON shape
  for ordinary option fields, overlays secret leaves from the Python-mode
  model only in transient memory, and stores only the resulting SHA-256
  digest. Both the writer and `FromJob` readers use it; the regression checks
  changed-secret misses, same-secret hits, dependent values, a read-only
  consumer, and absence of plaintext in the stored fingerprint record.

**Surviving smells, accepted.** *Parallel derivation*: `for_run` and `for_job`
both assemble "config + args + options" (one reads live values, the other
re-resolves); they sit side by side in one module and a test asserts the
reader's key equals the writer's. *Middle Man / Inappropriate Intimacy* on
`FreshnessKeys`' engine back-reference, per the `DependencyRunner` extraction
precedent. None need maintainer review.

**Open.** `func builtin why` accepts no group-CLI layer, so it explains the run
a plain `func <job>` would make; a run launched with typed flags records under
a key `why` does not reconstruct — the same limitation `why` already has for
job-config CLI flags.
### Decorated run middleware runs (2026-10-14, `fix/run-middleware-registration`)

**The decision worth keeping.** *One run-middleware store, read by the engine.*
`@app.hooks.run_middleware` (bare and `priority=` forms) and
`app.hooks.register_run_middleware(fn)` now all register through
`register_run_middleware` into `ExecutionMiddlewareChain`, the chain
`build_engine` hands to `JobExecutionEngine`. Before, the decorator wrote only a
`MiddlewareRegistry` that no runtime code read, so the same middleware ran or
was silently inert depending on how it was spelled. The inert registry is no
longer constructed: both boot paths in `_app/boot.py` bind
`_middleware_registry` to the same object as `_execution_middleware_chain`.

**Rules that outlive the feature:**

- **Priority is ascending.** Lower priority runs first; equal priorities keep
  registration order; post-yield code unwinds in reverse
  (`ExecutionMiddlewareChain.get_sorted()` sorts by `(priority,
  registration order)`). The `register_run_middleware` docstring said the
  opposite and was corrected.
- **Inspection is an alias, never a second store.** `_middleware_registry`
  stays as a private name for `has_middleware`/`get_sorted()` inspection; it is
  the chain itself. Code asserting `isinstance(..., MiddlewareRegistry)` on it
  now sees `ExecutionMiddlewareChain` — the repository's own inspection test
  was migrated deliberately.
- **Prove registration by a run, not by the registry.** The integration test in
  `tests/integration/test_plugin_config_flow.py` registers bare, parameterized
  and function-form middleware, runs a real job and asserts the observed state
  and order; it failed on the old code with `decorator_state=None` and again
  when the decorator's registration call was removed.
- **Unchanged on purpose.** The decorator still rejects a non-generator
  function (`_app/decorators.py`); job middleware in
  `_engine/job_middleware.py` is a different registry and was not touched.

**Surviving smells, accepted.** `_middleware_registry` is a duplicate
reference to one object, not duplicated state. The dead-code delta reports the
two boot aliases `TESTS_ONLY` (read by the inspection test) and the
dynamically registered `parameterized` test middleware `NEW_DEAD`; the run
assertion proves it executes. Advisory findings, not unconnected production
code.
### Lazy job imports serialise on sys.path, process-wide (corrected 2026-10-15)

**The decision worth keeping.** The lazy wrapper's insert → import → remove
region on `sys.path` is guarded by one module-level re-entrant lock in
`_discovery/lazy_wrapper.py` (`_IMPORT_LOCK`). Two jobs of one module are
two `LazyJobFunction` proxies, so only a process-wide guard can stop a
warm-cache `invoke.parallel` batch from
reading a half-initialized module (CPython publishes it to `sys.modules`
before its body runs) or importing against a directory another thread just
removed. Failure mode filed three times; the deterministic reproduction
paces the two threads with marker files and fails on the pre-guard code.

The initial guard was nested inside each proxy's separate mutex. Importing
module code could materialize another proxy while a second thread held that
proxy mutex and waited for the import mutex: a cross-thread lock-order cycle.
The correction uses `_IMPORT_LOCK` as the sole first-materialization guard,
including publication of the resolved callable and config class. An already
materialized proxy keeps its lock-free fast path. The nested-import test runs
in a timed child process, so the former deadlock fails without hanging the
test runner.

**Rules that outlive the feature:**

- **The lock is not state.** The Constitution bans global mutable state
  because it breaks testability and DI; a lock has no value to reset, no
  data to read, and resolves through no registry. The argument lives at
  its definition site — a future edit that widens it into state must
  re-argue it, not inherit it.
- **The guarded resource decides the guard's scope.** `sys.path` is
  interpreter-global; no instance-scoped owner spans every caller
  (proxies are per-descriptor, and the entry-point provider calls
  `_import_real_function` with no proxy at all). A guard narrower than
  its resource is the bug, not the design.
- **The synthetic-source helper branch does not edit `sys.path`.**
  `<entry_point>`/`<dynamic>` direct helper calls remain outside the mutex;
  first publication through a lazy proxy is serialized by the common guard.
- **One acquisition order.** Every proxy takes the import mutex before its
  first import. No second proxy mutex exists, so imported module code can
  materialize another proxy on the same thread without a cross-thread cycle.
- **Adjacent same-shape regions are not covered.** `_discovery/registry.py`
  and `_discovery/sync.py` insert/remove on the cold scan path, where no
  engine worker threads exist. If either ever becomes reachable
  concurrently with lazy materialisation, take the same lock there rather
  than adding a second one.

**Surviving smells, both accepted.** **Mutable Data (Global Data)**:
`sys.path` itself remains a shared global; the lock removes the race, not
the global, and the global is the interpreter's. Serialised first imports
across *different* modules (a throughput ceiling, not a correctness one):
paid once per module per process.

### Parallel child failures reach the parent (2026-10-12, `fix/parallel-child-failure`)

**The decision worth keeping.** *A failed child fails a parent that ignores the
batch's return value.* `Invoke.parallel` raises `RuntimeError` by default, after
the whole batch has been collected, so siblings still run. The error names every
failed position, job and status, and chains the first available exception. The
failure set is the existing `Family.TOOL` policy in `_types/outcome.py`, so
`BLOCKED` and `SKIPPED` do not raise. `raise_on_failure=False` returns every
result instead. The contract is documented in `docs/api/context.md`
§ `invoke.parallel`.

**Rules that outlive the feature:**

- **The knob belongs to the batch only.** `rc.invoke_parallel(jobs)` keeps the
  safe default and takes no option. Partial recovery injects `Invoke`. Extending
  the facade's signature was deliberately left out.
- **The top-level batch opts out explicitly.** `_app/impl.py:execute_parallel`,
  behind `func builtin parallel`, passes `raise_on_failure=False` so it still
  reports every job. Never vary the default by delivery surface.
- **Raising adds no wait.** The pool still shuts down with `wait=False` outside
  a `with` block. A timed-out child raises at the deadline while its thread may
  keep running.

**Surviving smells, both accepted.** **Middle Man**: `WiredInvoke.parallel`
delegates to the private `_ParallelBatch`, and it remains the public capability
seam. **Long Method**: `_ParallelBatch.run` keeps submission, deadline sweep and
nonblocking shutdown together to preserve the timeout ordering. The maintainer
approved this tradeoff with the task graph on 2026-10-11. Extracting the batch
was what brought `WiredInvoke` back under the god-object ceiling (658 to 439
lines).

**Open.** Job-name resolution does not apply the NFKC normalisation Python
applies to identifiers, so a job defined with an NFKC-unstable name (`def
job_ǆ`) is registered as `job_dž` and cannot be reached by its written name.
The input-order property test now draws only NFKC-stable names. The production
gap is tracked as its own issue.

### An optional Stdin parameter never blocks on a silent pipe (2026-10-10, `fix/optional-stdin-silent-pipe`)

**The decision worth keeping.** *A `Stdin` parameter takes piped content, never
a silent wait.* Rule 3 reads stdin only when it is a pipe that already carries
data or has reached end-of-stream: a silent pipe (write end open, nothing
written) and an empty stream both resolve **no value**, so the signature default
survives — Rule 4 reachable outside a terminal for the first time. The two
"nothing there" shapes stay distinguishable in the reader's accounting
(never-read vs read-and-found-empty) and in the tests. A deliberately empty
flag (`--data ""`) is an explicit value and still wins (Rule 1). Real piped
data passes through unchanged — multi-line and non-default `encoding` intact.

**Rules that outlive the feature:**

- **"Pipe present" is not "data available".** `is_stdin_available()` means
  "non-TTY and content ready (or EOF)"; readiness is one zero-width probe
  (`_stdin_data_ready`: a test double's `data_ready()`, else a zero-timeout
  `select.poll` probe). The POSIX probe handles fds above FD_SETSIZE and EOF;
  an unprobeable stream fails loudly instead of entering a blocking read.
- **A streaming annotation is the documented opt-in to waiting.** `list[...]`
  / `Iterator[...]` parameters keep the ungated lazy hand-over: row-wise
  pipelines must deliver first rows however late the upstream starts.
- **Never fabricate an empty value.** An empty stream is "no value", not `""`;
  a required (no-default) `Stdin` parameter on an empty stream fails the
  ordinary missing-argument way. An explicit `""` is the only way to mean empty.
- Both halves of interactivity state one rule: the prompt half
  (`StdinCollector.is_available()` — no prompting on a non-interactive run) and
  the parameter half agree that a run blocks on a human or on data only when
  the human or the data is actually there.

Pinned by `tests/cli/test_stdin_integration_unit.py` and
`tests/engine/test_run_request_stdin.py` — wall-clock silent-pipe tests over a
real `os.pipe()` with the write end held open, so a blocking-read regression
fails the `join(timeout)` instead of hanging the suite — sharing the
`tests/_support/stdin_fakes.py` seam. Full feature record (spec, contracts,
plan, tasks) recoverable from PR #105.

### The vault key from an unlocked keyring, never a prompt from a run (2026-10-03, `sdd/vault-keyring-unlock`)

**The decision worth keeping.** *A run never asks the keyring to unlock.* The
key is read lazily — only when a run opens a stored vault entry — from
`$FUNCTUALIZE_VAULT_KEY`, else from the OS keyring **silently, whether or not
stdout is a terminal**: an unlocked keyring answers, a locked one refuses the
run at once (exit 3) with no dialog and no wait. `func builtin vault unlock`,
run by a person, is the only thing that asks a keyring to unlock, and it waits
for the dialog's own outcome. `vault init` reads and stores silently too: on a
locked keyring it refuses (`key_locked`) and points at `vault unlock` — the
first review caught it unlocking and writing through `keyring.set_password`.
Recorded in ADR-016 §5's "Amended by" note.

**Rules that outlive the feature:**

- **Never end an active unlock prompt from the client side.** On gnome-keyring
  50, a client that abandoned a prompt — a deadline followed by exit, Ctrl-C,
  SIGTERM/SIGKILL, an agent killing its child, `Prompt.Dismiss` — crashed the
  daemon (`perform_next_unlock: assertion failed (!self->current)`), systemd
  restarted it, and **every keyring came back locked**. Cancel *inside* the
  dialog is safe. So no code path may create a prompt it might walk away from;
  `vault unlock` holds on the first interrupt and stops only on a second.
- **`keyring.get_password` is not a silent read.** On Linux its Secret Service
  backend unlocks a locked collection first (a blocking prompt); on macOS it
  reads with user interaction allowed. Reads go through a per-platform adapter
  (`_config/vault_keyring*.py`): Secret Service via `secretstorage` (check
  `Locked`, never `unlock()`, never create a collection), macOS with
  interaction disabled (`-25308` -> locked), Windows Credential Manager (no
  lock model). A `keyring` backend not proven silent is not read by a run.
  Writes go through the same adapters (`store_silent`); `keyring.set_password`
  is not silent either.
- **macOS's interaction switch is one flag per process, so its guard is too.**
  `SecKeychainSetUserInteractionAllowed` is the only thing that silences a
  locked file keychain — the per-call `kSecUseAuthenticationUIFail` query
  option is **not** honoured there (a CI read with it hung on a dialog). A
  lock per adapter let a second adapter in the same process turn interaction
  on mid-read; the flag is switched only under one process-wide lock in
  `vault_keyring_macos.py`, a deliberate exception to the no-module-state rule
  (the state it guards is the OS's, and process-wide by nature).
- **The TTY gate was a proxy.** "Needs a person at this terminal" and "may
  block on a backend" are different; only the first is terminal-gated now.
- **The test suite must fence the real keyring.** Once reads stopped being
  gated on a TTY, any test resolving a key without the env var would have read
  the developer's Secret Service; `tests/conftest.py::_isolate_os_keyring` is
  that fence — keep it.

**Evidence.** Live check on a real Arch/niri desktop (gnome-keyring 50.0):
unlocked + piped silent; locked + piped refused in process start-up time with
no dialog; `vault unlock` answered and cancelled both behave; parallel locked
runs raise no dialog; `Login` lock state, coredump count and daemon PID
unchanged. CI (`.github/workflows/keyring-platforms.yml`, not yet a required
check): on real macOS a locked keychain answers `locked` in about 0.2 s with
no dialog, for a read and for a store; on Linux (private `dbus-run-session`) a
locked collection is reported, for a read and for a store, with no prompt
object created; Windows reads, stores and reports "nothing stored".

**Open.** macOS and Windows are checked on CI runners, not yet confirmed on a
user's own machine (manual checklist in the PR's `live-check.md`). A headless
"unlocked elsewhere" step works on macOS (`security unlock-keychain -p`) and
not on Linux (a second `gnome-keyring-daemon --unlock` left the collection
locked). The `keyring_timeout` default (30 s) now only bounds a keyring that
does not answer; 5-10 s may fit better.

### `perf_budget` reds carry their host load (2026-10-01, `fix/perf-budget-load-guard`)

A serial `-m perf_budget` run on a shared 6-core host went red at 0.55–0.7×
cores with no code cause (`boot.total` 614 ms against 500 ms, one run of
three). The load guard in `tests/conftest.py` still skips only above
`_MAX_LOAD_PER_CORE = 2.0`; every budget failure now carries the host load it
ran at, and above `_CONTENDED_LOAD_PER_CORE = 0.5` says the load may explain
it. The red stays a red.

- **Why the skip did not move.** A serial pytest alone puts a 2-core CI runner
  near 0.5×, so a lower skip would stop the budgets on CI, the only place they
  are enforced.
- **Worth knowing before tuning the 0.5× mark.** Busy-loop CPU load did not
  reproduce the red: six serial runs at 0.56–0.74× (three before the change,
  three after) passed all 11 budgets, and a forced red read `boot.total`
  49 ms at 0.70×. The 614 ms red came from something the load average
  under-reports here — I/O, memory pressure or hypervisor steal are candidates,
  none measured — so the note is a pointer, not a diagnosis.
- `perf_budget` is still not a local gate (`.agents/skills/test-tiers/SKILL.md`);
  CI's `test-fast` job enforces it.

### Declared plugin directories (2026-09-19, `feat/plugin-host-protocol`)

`[tool.functualize] plugins_directories` had been documented since `0.2.3` and
**never worked**. Not partially — the code reading it was unreachable:
`PluginLoader._resolve_plugin_directories` guarded on
`hasattr(app, "_resolution_chain")`, `load_all` has one production call site
(boot **step 4**), and the chain is built at **step 6**. Loading plugins first
is deliberate (ADR-007), so the attribute could not exist yet and the branch
never ran. Discovery fell through to an exact match on
`Path.cwd()/".functualize"/"plugins"`, and **nothing said so** — at
`--log-level debug` the string `plugins_directories` never appeared once.

**The shape of the fix is one reversed arrow.** The loader stopped reaching for
ambient state and now *receives* a `list[str]` from the composition root, which
reads the project once at a new boot step 3.5. That is house style already
stated in `docs/contributing.md:224` and prescribed for the same smell in
`contributor/architecture/audit-engine-encapsulation.md` §Cause 2.

| | |
|---|---|
| New | `_config/project_dirs.py` (the one resolver), `_plugins/file_source.py`, `_plugins/metadata.py` |
| Removed | `_resolve_plugin_directories`, `_discover_from_files`, two always-`False` guards, a hard-coded `Path.cwd()` config path |
| `PluginLoader` | **595 → 436 LOC**, under the constitution's ~500 bar |
| Final | root suite **10,771 passed**, examples 212, 12 plugin packages 447, mypy 360 files, lint-imports 7/0 |

**Decisions worth keeping:**

1. **Convention directories anchor on walk C** (`find_functualize_dir`), not on
   walk A's convention collection. Measured: walk A only collects convention
   directories at levels that produced a *config hit*, so a directory holding
   `.functualize/plugins/` but no config file is invisible to it — which was
   exactly the reported layout. The two walks held different definitions of
   "this level is the project"; fixing either alone would not have closed it.
   This also bounds the search at the project root rather than at `/`, which is
   what keeps an upward search from executing arbitrary Python out of any
   ancestor.
2. **`[<domain>] provider` reads File + Convention + Global, not CLI or Env.**
   Those rungs live on the chain, which cannot exist at step 4b. The value was
   `None` *always* before, so every project gains and none loses.
3. **`app.before_job` → `app.hooks.before_job` stays, with no shim** (maintainer,
   2026-09-18). Pre-1.0. The harm was that `0.3.0` shipped it undocumented; the
   CHANGELOG now carries the migration with the error text.
4. **`load_all(directories=None)` scans nothing.** Previously the equivalent call
   reached `Path.cwd()`, quietly coupling ~38 unit-test call sites to the
   working directory.

**Open, not this feature's:**

- **Plugins have no cross-process cache, and one plugin dominates boot.**
  Measured with `--perf-report`: `boot.plugins` is **15.6 ms of 1320 ms (1.2%)`,
  `boot.app_ready.SQLiteSubstratePlugin` **~480 ms (37%)**,
  `boot.config_entry_points` **247 ms**. Jobs have a persisted `cache.json`;
  plugins have only a per-process entry-point snapshot, so every boot imports
  and executes every plugin module and runs every APP_READY hook. Candidate
  feature.
- **A bare-string `jobs_directories` / `import_libs` is still silently dropped.**
  `plugins_directories` was fixed (Verify found the regression against
  `contracts.md` §1.1); the same footgun remains for the sibling keys, and
  widening the rule was out of this feature's mandate.
- ~~**The warm-command startup budget fails on a slow host**~~ — **resolved
  2026-09-19, maintainer: loosen for slow-host CI.** `BUDGET_WARM_COMMAND_MS`
  1800 → **4000 ms**, ~1.5× the worst of eight measured medians (2193–2692 ms;
  one individual run spiked to 4262 ms and the median-of-three absorbed it).
  Deliberately *not* the file's 2× convention — 2× would be 5400 ms and would
  stop catching anything. The pre-feature control measured 2053–2203 ms on the
  same host, so the hardware moved, not the code. Two notes added to the
  constant for whoever reads it next: this test spawns the real console script
  four times and is therefore host-bound (`BUDGET_TOTAL_BOOT_MS`, 500 ms
  in-process, is what actually guards our boot), and `perf_budget` tests are
  **skipped under xdist**, so `pytest -n auto` reporting `0 failed` says nothing
  about it.
- ~~**No example declares `plugins_directories`**~~ — **filled 2026-09-19**:
  `examples/project/shared_plugins/`, the monorepo layout from the bug report.
  Two sibling apps under one root, one declaring an extra directory and one not,
  so the contrast carries the lesson. Three tests, all three indexes updated.

  <details><summary>original finding</summary>

  **The warm-command startup budget fails on a slow host, and `-n auto` hides it.** `test_a_warm_func_job_stays_within_budget` measures ~2.2 s against an
  1800 ms budget here, with and without `declared-plugin-directories` (six
  alternating samples). It spawns the real console script four times, so it is
  really measuring process-spawn speed. It is **skipped** under `-n auto`
  (`perf_budget` + xdist guard), so the usual parallel run reports `0 failed`
  while never exercising it — and `examples/docs/scenarios/j-dev-contrib.toml`
  runs the serial form, so doc-verify fails on such a host. Either the budget
  needs a slow-host allowance or the scenario needs to say which hosts it
  assumes; both are someone's call, not this feature's.

  </details>
- **`_collect_convention_directories` is still fed only config-hit levels** in
  `auto_discover`, so `jobs_directories` convention collection keeps the
  narrower definition of "the project". Correct for this feature (plugins no
  longer use that path) and a latent inconsistency for the others.

Durable rules migrated to `contributor/guides/wiring-discipline.md` — **17** (a
mock that supplies what production withholds turns a dead branch into a covered
one) and **18** (a grep gate matches its own documentation; a gate is not a gate
until it has been seen to fail).

### Discovery correctness and job parameter types (2026-09-08, `feat/discovery-and-parameter-fixes`)

Five features, one branch. The `.spec/features/` artifacts are cleared; the
durable half is here and in
[ADR-018](../contributor/adr/018-unsatisfiable-jobs-are-reported-not-fatal.md).

Closes **#30**, **#32**, the `eager-boot-uses-the-provider-it-builds` shape intent
(see #30 below), and the remainder of **#18**.

| Feature | What it closed |
|---|---|
| `job-name-collisions` | #32, plus a same-name-in-two-files half and a **non-deterministic winner** |
| `eager-boot-provider` | #30's four defects, plus three found while fixing them |
| `parameter-type-support` | a `Path`/`UUID`/`date`/`Decimal` parameter was unusable and took the CLI down |
| `public-provider-seam` | `StaticProvider` is public; the Subjects guide landed |
| `discovery-failure-surfaces` | a missing job now says why, on every surface a user looks at |

#### The root cause worth remembering

**Six separate classifiers of a job signature, each with its own answer.** A
`Path` parameter was a CLI value to one, a dependency to inject to another, and
`str` to a third. The consolidation is `_primitives/parameter_types.py`
(`is_cli_value_type`, `has_explicit_cli_marker`) and
`_discovery/collisions.py` (`resolve_name_collisions`), and both are imported
by every path that used to decide for itself. `tests/cli/test_parameter_types.py`
drives the outcome through the real CLI so a seventh cannot appear quietly.

#### Four defects found that nothing had recorded

1. **A newly added job module could be invisible to discovery.** `pkgutil` reads
   directories through `FileFinder`, which re-reads only when the directory
   mtime changes, so a file added in the same tick was absent from the scan
   while importing it directly worked — the exact case `refresh()` exists for.
   Fixed with `importlib.invalidate_caches()` in `_discover_module_files`.
2. **The collision winner was never deterministic.** Two files claiming one job
   name gave `b b a b b a a a` over eight cold boots of unmodified 0.2.3 — the
   *surviving* job's behaviour changed with nothing changing on disk. The
   acceptance criterion "preserve today's winner" was therefore unsatisfiable as
   written; the entry key is now sorted, which makes it well-defined and
   preserves the case that was deterministic.
3. **`exclude_patterns` was silently ignored for a relative scan root**, on both
   paths. `Path.relative_to` is textual, so a relative root can never contain an
   absolute candidate; `func --exclude` was unaffected only because the CLI
   resolves its roots first. This is the remaining half of #18.
4. **The two providers disagreed on a grouped job's name** — bare `provision`
   vs `infra.provision` — because each carried its own extraction pass.

#### Behaviour changes

**DI failures no longer raise at boot** — see ADR-018. A library host catching
`DIValidationError` around `FunctualizeApp(...)` now meets it at first use.

**`CACHE_VERSION` 19 -> 20.** The cached entry key became
`source_file::python_name`; an unbumped cache would have kept collapsing
collisions by name.

**Log output carries no logger prefix on either surface.** Both `_cli/main.py`
and `app/adapters/cli.py` set `format="%(message)s"`, so a job's `log()` reads
as the program talking. The app surface was fixed second, after the first pass
left `func` bare and a project's own `main.py` printing
`INFO:functualize.job.lab.report:...` for the same call.

#### Two things worth knowing about the gates

**A relaxed assertion can pass vacuously.** The unknown-command tests were
relaxed enough to run on both surfaces and passed on the app surface by
matching the *discovery warning line* instead of the explanation. They are
`surfaces("func")` now, with the gap recorded as #37 rather than papered over.

**The discovery warning never proved the log format.** It is emitted during app
construction, before either entry point configures logging, so
`logging.lastResort` prints it bare on both surfaces regardless. Only a job's
own `log()` goes through the configured handler, which is what the two-surface
test asserts on now.

### Standalone distribution and self-management (2026-09-04, `feat/standalone-distribution`)

The `standalone-distribution` shape intent is **implemented**, and its artifacts
have been cleared from `.spec/`. The durable
design decisions are in
[ADR-015](../contributor/adr/015-standalone-distribution-and-self-management.md);
this entry records what shipped and what the work turned up.

**What shipped.** A pre-baked standalone binary for seven targets, built in
`release.yml` with checksums attached to the release, plus `install.sh` /
`install.ps1`. Five new `_cli/` modules — `runtime.py` (detection),
`manifest.py` (the voluntary registry), `package_ops.py` (command planning,
reconciliation, the uv receipt merge, and the single execution seam),
`self_cmd.py`, `plugin_cmd.py` — giving `func builtin self
doctor|update|install|python|uv` and `func builtin plugin
list|install|uninstall`. `builtin info` gained install mode and owner. Suite
7893 → **8298 passed**.

**Seven defects the tests found, none of which code review had.**

1. **Atomic writes do not prevent lost updates.** Twelve concurrent
   registrations produced a file containing three. `os.replace` prevents a
   *torn* file, not a lost one, and verify-and-retry does not close it either —
   the verification is itself racy. Serialised with an `os.mkdir` lock
   directory, chosen over `flock` because the binary targets Windows.
2. **`sys.argv[0]` is not a stable identity.** `uv run func` gives the bare
   name, a direct call gives an absolute path; one installation registered
   twice, and the bare-name copy then reported as stale.
3. **The first-run hint corrupted `--perf-report json`** on stderr. Now
   TTY-gated.
4. **`self doctor`'s own boot probe registered a phantom installation**, so the
   registry grew every time doctor reported on it.
5. **Doctor's boot probe answered a question nobody asked.** It built a bare
   `FunctualizeApp`, which boots with none of the CLI's discovery config, and
   so reported "the app starts" in a project where `func builtin version` in
   fact died. It now drives the real entry point.
6. **`owned_python()` followed the venv symlink** out to the base interpreter,
   handing back a Python that sees none of the environment's packages. Found by
   running the command, not by a test. The symlink *is* the environment.
7. **The uv receipt merge refused every path install.** `uv tool install
   "/src[cli]"` writes a `directory` key nothing in the unit tests had. Found by
   running `plugin install` in a real container. The refusal was correct
   behaviour — which is why it surfaced as a clear message rather than a silent
   reinstall from the index — but `directory` is renderable and was not being
   rendered. Fixing it exposed a second latent bug: the owning distribution was
   matched against the *rendered* string, so a path install would never have
   been recognised as the owner.

**Four vacuous tests, all found by sabotage rather than by review.** Two
asserted a name was *absent* from a list, which holds trivially when nothing is
recorded at all — deleting the entire bookkeeping call left them green. One
asserted terminal ownership against the root command object, which is not the
production path (`app/commands.py` resolves per family). One asserted a
handoff by the *absence* of a success line, which a command running on the
worker also produces.

**Two tests could not fail against the live environment**, and were fixed by
making the code take its input as an argument — the same constraint `detect()`
already carried. Nothing in this checkout publishes under `functualize.jobs`, so
the test asserting that group is filtered out passed with the filter deleted.

**Process note, recorded because it happened three times.** `git checkout --`
during a sabotage cycle discarded uncommitted work — twice in task 6.1, once in
7.1. The rule that actually works is *commit, then sabotage, then restore*,
after every change to the file rather than before the first.

**Verified in containers**, not only in pytest: every install mode detected
against a real install of that kind (settling the `tool_pipx` signal no earlier
audit host could check), a second plugin install leaving the first present, and
the install script picking musl and refusing a tampered archive before
unpacking it.
### Boolean flag negation (2026-09-03, `feat/workflow-run-params`)

The `boolean-flag-negation` shape intent is **implemented**. A boolean set
`true` in a config file can now be turned off from the command line, on both
surfaces. The config ladder promised CLI > env > file; for booleans it was
three-quarters true and nothing said so.

**Four decisions were taken by the maintainer before specifying**, which is why
the shape intent sat unimplemented:

| | Question | Decision |
|---|---|---|
| D1 | Do config booleans gain a negative form? | **Yes** — `--x/--no-x` |
| D2 | What wins when `--no-foo` is ambiguous? | **The literal field `no_foo`.** `foo` then renders with no negative form |
| D3 | May the frozen typer snapshot change? | **Yes**, recorded as deliberate |
| D4 | `--flag=value` for a boolean? | **Refused on both surfaces** |

**One rule, two surfaces.** `negative_flag_for` (`_types/naming.py`, re-exported
through `app.utils`) decides the spelling for both the click builders and
`func`'s pre-boot parser. If they decided independently, `--no-cache` would mean
different things depending on how the program was invoked — the divergence class
that already produced three disagreeing dependency resolvers here.

D2's guarantee is **determinism, not detection**: click raises nothing for a
`cache`/`no_cache` collision and binds by declaration order, so the same two
fields gave opposite results depending on which was written first. Asserted with
the fields declared in **both orders**.

Before / after, on a project whose config sets both booleans `true`:

| | Before | After |
|---|---|---|
| `func deploy run --no-verbose` | `No such option` | `verbose=False` |
| `func deploy --no-strict run` | `unknown option` | `strict=False` |
| `func deploy --strict=false run` | **worked** (only here) | error naming `--no-strict` |
| `python main.py deploy --strict=false run` | error | error (click's own) |
| neither flag | from the file | **unchanged** |

The third row is the only invocation that stops working. It worked on exactly
one of four combinations and was the parity defect, not a feature: `func`'s
parser never asked whether the flag was a boolean, while click always refuses an
inline value on a flag.

#### Five findings, all from running rather than reading

1. **There are five flag-rendering sites, not the four the plan named.**
   `_option_from_marker` was missed: a bool declaring a short form routed down
   it and silently lost its pair. Found by the test.
2. **The TUI readiness evaluator had the same bug shape** — `bar.py` added
   `no_<name>` only for a bool *without* a short flag, mirroring the builder
   defect. `TestReadinessAgreesWithClick` caught it immediately because it
   derives its expected set from the param builder rather than a table. That is
   the design from ADR-009 working exactly as intended.
3. **The surface-parity harness read `--no-dry-run` as an extra *field***. It
   now folds a negative onto its positive only when the positive is also
   present — precisely right under D2, since a field literally named `no_cache`
   appears alone and must survive as itself.
4. **`_group_flag_tokens` had no sibling list**, so the emitter could not reach
   the verdict dispatch would on the way back in. Threaded through, or
   `emit(resolve(text)) == text` breaks in the one case D2 exists for.
5. **A wave gate was weaker than CI's.** `tests/group_options/` was run without
   `--run-slow`, so a second pinned test sat in the skip count and only
   surfaced in the full suite. **`--run-slow` belongs in any gate that claims a
   directory is green** — the same lesson `Potential Follow-ups` #7 records
   ("green at `default` is not green at `ci`"), reached from a different angle.

#### Two tripwires fired, and both were inverted rather than deleted

- `test_a_groups_negative_boolean_spelling_is_not` ended with *"Whether group
  booleans should gain the pair is a dispatch-level question this feature does
  not answer. **If they ever do, this test is the one that will say so.**"* It
  was the single failure across the group-options and TUI suites when dispatch
  learned the spelling.
- `test_the_group_listing_documents_its_options` has now moved **twice, in
  opposite directions, for the same reason each time**: the listing must say
  what the parser accepts. #13 inverted it to the positive form only, because
  the builder advertised a negative the parser never recognised — and recorded
  the gap it could not close. This feature closed that gap, so the listing
  advertises the pair again, and this time it is true. Its docstring now names
  the invariant that survived both moves rather than the spelling.

#### Gates

| Gate | Result |
|---|---|
| Full suite `HYPOTHESIS_PROFILE=ci --run-slow -n auto` | **9351 passed, 102 skipped, 1 failed** |
| That one failure | `test_a_closed_pipe_exits_zero_and_quietly` — the known load flake, *Potential Follow-ups* **#12**. **12 passed serially**; a doc-verify run was concurrent |
| `pytest examples/` | 187 passed |
| All 11 plugin suites | 245 passed |
| doc-verify shell tier | 9 passed, 0 failed, 10 skipped (docker/pty, as CI) — 95 steps |
| `ruff check` + `format --check` | clean, 1226 files |
| `mypy src/` | 0 errors, 305 files |
| `lint-imports` | 5 kept, 0 broken |

#### Known cost, accepted

Help output changed for every boolean config field (`--dry-run` becomes
`--dry-run / --no-dry-run`). Eleven such fields ship in `examples/`. Measured
rather than estimated: of 74 `-k help` candidates and 23 tests naming a boolean
flag, **three** actually moved, and all three were pinned tests that moved
deliberately.

### Workflow launch validation (2026-09-03, `feat/workflow-run-params`)

The first acceptance item of the `workflow-run-parameters` shape intent is **implemented**. A `@workflow` job now refuses a launch argument its
signature cannot accept **before the graph walks**, instead of running every
step, blocking at a gate, waiting for a person to approve, and failing at the
epilogue — spending the approval on a run that was never going to succeed.

The shape intent's Assertion 3 called this "not an option: leaving it as it
stands", and its fix is the same under either design option, so it lands ahead
of the run-scoped parameter decision rather than waiting on it. **No run-scoped
parameter layer was built**: no `Param` marker, no `RunParamSource`, no
`scope["params"]`, and `step_key`'s empty `args_hash` is untouched.

**The rule is Python's.** `Signature.bind_partial` already splits exactly the
right way — it rejects a keyword the signature cannot accept, tolerates the
parameters DI has yet to fill, and honours `**kwargs`. `unexpected_keyword_error`
(`_engine/validation.py`) adds only the `fn()` prefix `bind_partial` omits, so
the message is byte-identical to a real call's. The parity test compares against
an actual call rather than a frozen literal.

**Reproductions**, from `tests/workflow/test_launch_validation.py`:

| | Before | After |
|---|---|---|
| `execute('walk', zzz=1)` | `BLOCKED`; 4 step records + a published gate | `FAILURE`; state store untouched |
| the same on an approved, blocked scope | advanced the run | scope record byte-identical, still resumable to `SUCCESS` |
| `execute('lab.parse', zzz=1)` (plain job) | `FAILURE` | unchanged |

A1 asserts the **state store**, not the status: both behaviours return a status,
so a status assertion would pass against an implementation that walked the whole
graph and failed afterwards.

#### Four defects this work found in its own gates

Worth recording because three of the four were invisible to gates written during
the Plan phase, and all four are the same class: **a gate derived from prose
rather than run at authoring time is not a gate** (`CONSTITUTION.md` →
*Acceptance Gates*).

1. **A gate that did not observe the line its task changed.** The context-move
   task's gate (`-k workflow` + the combination matrix) stayed **70 passed**
   under sabotage. Widening to `tests/engine/ tests/config/ tests/execution/`
   turned 7 red — one being `test_lifecycle_order.py`, which was **already red
   against the unsabotaged change**: moving `ExecutionContext` above the
   `@workflow` prelude reorders steps 2 and 3 of a pinned twenty-step contract.
   The move is correct and stands; `contributor/reference/execution-lifecycle.md`
   and the test's `_DOCUMENTED_ORDER` moved with it, as that test's own failure
   message demands. **Step 2's constraint column was `—` and now states one.**

2. **A task whose `[F]` named no test file** while its acceptance criteria could
   not be met without one.

3. **Two test files with the same basename** (`test_launch_validation.py`) in
   `tests/engine/` and `tests/workflow/`, neither carrying an `__init__.py`, so
   pytest refused to collect both. The first task's isolated run could not see
   it; renamed to `tests/engine/test_unexpected_keyword.py`.

4. **Config-model fields were refused as unknown launch arguments** — caught by
   the full suite, not by the feature's own tests. `func trip-planner --city
   Tokyo` failed with `trip_planner() got an unexpected keyword argument
   'city'`, because `city` is a field of the job's config model and
   `_resolve_config_model` pops those names out of `call_kwargs` *later*.

   The research note asserting "membership in the signature is the whole
   question" was **wrong**, and is corrected in the feature's `research.md`
   rather than left standing. The acceptable set is the signature **plus what
   later stages consume**; `also_accepts` carries it and both sides read
   `model_fields`, so it stays one decision. Group options are genuinely not in
   that set — `_resolve_group_options` reads the dedicated `group_option_values`
   parameter, never `call_kwargs` — and that was checked after the failure
   rather than assumed before it.

   **The reasoning error is the reusable part:** the note correctly ruled out
   reusing the engine's own `ResolutionPlan` classifier, then read that as "no
   other stage matters". Ruling one candidate out is not an enumeration.

   Every A1–A5 fixture declared a DI-only workflow with no config model, so the
   one shape that mattered was the one shape absent.

#### One design departure, and one risk that did not materialise

- **`_failure_before_execution` is extracted and shared** by the launch refusal
  and the existing `ValidationError` handler. The plan said only "return through
  the established refusal shape"; copying ~28 lines to do that would have made a
  second implementation of an invariant that matters — the exception is
  *returned*, never raised, which is what lets the CLI render a failure panel
  instead of a traceback.
- **RK1-B was not needed.** The fallback (refuse without firing `AFTER_FAILURE`,
  avoiding the context move) stayed unused: the move landed, and hook parity
  with a plain job's `TypeError` — which reaches `AFTER_FAILURE` through
  `_execute_with_lifecycle` — is intact.

#### Gates

| Gate | Result |
|---|---|
| Full suite `HYPOTHESIS_PROFILE=ci --run-slow -n auto` | **9326 passed, 101 skipped, 0 failed** |
| `pytest examples/` | 187 passed |
| All 11 plugin suites | 245 passed |
| `ruff check` + `format --check` (src, tests, examples, plugins) | clean, 1222 files |
| `mypy src/` | 0 errors, 305 files |
| `lint-imports` | 5 kept, 0 broken |

Still open from the shape intent, and untouched here: Assertion 2 (a value set
for a walk does not survive a gate), Assertion 5 (no per-run channel that is not
process-global), Assertion 6 (the trigger plugins cannot parameterize a walk),
and Assertion 7 (step replay identity). The design question — a run-scoped
parameter layer, or declaring walks unparameterizable — is still open.

### TUI panel support for GroupOptions (2026-08-28, `feat/tui-group-options-panels`)

`shape-intents/tui-group-options-panels.md` is **implemented**. Its stale
tally — "30 (4 pass, 26 gaps)" — was wrong twice over: the real split was
12 PASS / 18 GAP, and the feature was not merely unimplemented. The TUI was
**actively broken** for any project declaring a `GroupOptions` subclass.

**One cause, nine defects.** S6b wired the mid-path resolver into the TUI's
*read* paths and left every *write-back* path parsing the bar's first token as
the job. For the canonical text `deploy --env prod web run v1.2`, that token is
the **group**. Editing a field truncated the command to `deploy`; the
pending-sync emitted a dotted spelling its own resolver refuses; group
overrides vanished; a path segment bound to the job's first positional
(`image = "web"` — silent data corruption); Ctrl+S saved a shortcut naming a
group, which is not invocable; panels were built for the group and so never
appeared; readiness was evaluated against the group node, so the bar read READY
regardless of what the job was missing; missing-args detection returned "not a
command"; and completion's argument slice under-cut by two per mid-path flag,
spilling path segments and a deeper group's flags into the job's own.

Nobody had hit any of it, because **no example project declared a
`GroupOptions` subclass** — the trie was always `None` and every defect dormant.
`examples/standalone/group_options_lab/` is the fixture that arms them, and
`tests/tui_group_options/` holds the regressions.

What shipped:

- **One emitter.** `build_command_line` (`_cli/tui/sync.py`) turns "which job,
  which values" back into a line the user could have typed, placing each group
  flag beside the segment of the group that declared it. Every producer — the
  config-table sync, the pending sync, the pre-flight header, Ctrl+S — routes
  through it, so `emit(resolve(text)) == text` holds by construction rather
  than by four implementations agreeing.
- **Two levels declaring one name.** The values dict is flat by design
  (`_engine/executor.py`), so one value means one place to write it: the
  **outermost** declaring level. `PendingExecution.group_option_paths` records
  the attribution the flat dict cannot carry, and the snapshot and diff both
  read it.
- **Group options render as the path's, not the job's.** A dimmed `[deploy]`
  prefix in the Config Table, the pre-flight and the diff; rows after the job's
  own, outermost group first; filterable by group as well as by field name.
  The Job Browser now shows `deploy web run`, and its filter takes dots,
  spaces or hyphens.
- **A group's credential masks.** `FieldDescriptor.secret` reaches a group
  option through the cache for free, and the panel `FieldDef`s carry it —
  sabotage-checked in both renderers, from the `Secret[str]` declared in the
  example rather than from a stub (`wiring-discipline.md` §8).
- **An unknown job flag stops READY.** Position is what separates a group's
  flag from the job's own, so `deploy web run --env prod` is a job flag named
  `env` and there is none. The bar says so instead of sending the user to a
  click error unannounced.
- **A seventh probe in `tests/group_options/test_surface_parity.py`.** The
  harness previously drove the TUI's *resolver*; a field's kind is decided
  again on the way to the screen, which is how two of the five recorded leaks
  got past it. The render surface now partitions like the rest.

**X.3 held throughout**: an ungrouped job renders byte-identically, verified
live against the example's `status` control at every checkpoint.

#### Scrutiny pass (2026-08-28) — eight more defects, and why the suite was green

The work above was reviewed against its own intent and its own ADR. Eight
further defects surfaced, six reproduced against a running app; all are fixed
and pinned. What is worth recording is not the list but the **four shapes** the
suite could not see, because each one recurs:

1. **A test that builds its own fixture stops tracking the builder.**
   `test_d1_editing_a_field_keeps_the_whole_command_path` hand-built a
   two-row `FieldDef` list, deliberately, to isolate D1 from D6. Once D6 was
   fixed and `build_command_panels` began emitting a *second kind* of row, the
   stub could not grow a `group_path` and the test went on passing over a shape
   the panel no longer produces. The live path — edit `[deploy] --env`, write
   the bar back — emitted the flag at the **job's** position, the walk returned
   no group value, the bar read READY, and the job ran on the unedited value.
   This is `wiring-discipline.md` §8 ("start from the real declaration, not a
   stub") applied to a field that is not a secret. The replacement,
   `TestThePanelTheBuilderActuallyProduces`, drives `build_command_panels` and
   walks **every** row it emits.

2. **A rule enforced by prose is not enforced.** ADR-009 claimed the
   `tokens[0]` grep gate made the root-cause class "mechanically detectable";
   it was a bash snippet in a guide and nothing ran it. Meanwhile the same
   branch had three more unenforced rules — one emitter, one tokenizer, every
   `FieldDef` carries its wires — and a defect behind one of them. All four are
   now `tests/tui_group_options/test_write_back_gate.py`, which caught a real
   violation within an hour of being written.

3. **A behaviour gated on a condition needs the *other* feature's tests re-run
   under that condition.** Readiness was rewritten to resolve through the trie.
   Every group-options fixture arms the trie and types a *job*; every
   pre-existing readiness test runs where the trie is `None`. Nothing typed a
   **builtin** with the trie armed — so `builtin env` greyed out in any project
   declaring a `GroupOptions` subclass, and `action_execute` (gated on READY)
   made Enter a silent no-op. The X.3 control proves an ungrouped *job* is
   unaffected and says nothing about a builtin.
   `TestBothSidesOfTheTrieGate` parametrises over both sides.

4. **A one-off manual audit produces no artifact.** Two assertions were closed
   by reading rather than by testing, and both were wrong for a shape the
   reader did not have in front of them:
   - "which flags does this job accept?" was compared by hand against `--help`
     for the jobs that happened to exist, so a **positional** (a click
     `Argument`, no flag spelling) and a **bool with a short flag** (no `--no-`
     half) both slipped through. `TestReadinessAgreesWithClick` now derives the
     answer from `build_click_params_from_fields` itself, over a fixture
     carrying every shape the builder branches on.
   - `CF.1–3` was discharged "by audit only" and was right for one level of
     grouping and wrong for two.

   The same shape covers the two remaining defects: the fixed point was tested
   over a hand-written table of four whitespace-free lines (the emitters quote,
   every reader called `.split()`, and a value with a space resolved to *no
   job*), and "CLI parity" was six probes over one CLI — so nobody noticed that
   an app's **own** entry point answered `No such option '--env'` while `func`
   ran the same line. `tests/group_options/test_adapter_entry_point_parity.py`
   is the seventh CLI probe.

Recorded as ADR-009 decisions 9–11 and amendments to decisions 1 and 7.

**Known gap, left deliberately**: `get_missing_required_args`
(`_cli/tui/missing_args.py`) was fixed and still has **no production call
path**. Kept rather than deleted — see *Potential Follow-ups* item 8 for what
it would take to wire it up.


### Secrets and config unification (2026-08-27, `feat/secrets-and-config`)

ADR-007 and ADR-008 are **accepted and implemented**. A scrutiny pass executed
every claim in both drafts against a running process rather than against the
source, and found that both described a system less wired than they assumed —
17 verified defects, recorded with reproduction commands in
ADR-007 and ADR-008 (see ADR-008's Addendum for what the implementation and
its review amended).

What shipped:

- **One resolver, where one resolver is possible.** Four independent
  implementations of "what value will this field have?" disagreed about values,
  not just formatting. `ResolvedField` / `resolve_job_fields` in
  `_config/resolved_field.py` is the single answer for `info --job` and
  `func builtin env`. The **TUI panels deliberately do not read it**: the seam
  needs a live Pydantic class, so reaching it would import the job module on
  every panel refresh and forfeit true-lazy boot. They share the *detector*
  instead — `secret`/`required`/`default` carried through the discovery cache —
  and read values from the same `ResolutionChain`. See ADR-008 Addendum A1; the
  residual risk is cache drift, guarded by
  `tests/config/test_descriptor_cache_fidelity.py`.
- **One env spelling.** `JOB__FIELD` and a bare, unprefixed `FIELD` are deleted;
  `JOB_FIELD` is the only form. Group options keep `SCOPE__FIELD`, which is a
  different feature with a real disambiguation reason.
- **One secret detector, one mask predicate.** `is_secret_field` decides
  secretness and `display_value` decides rendering, on all five sinks. A
  name-based regex is gone.
- **`Secret[str]` is usable as a config field type** — pydantic core and JSON
  schema, so the declaration marker and the value wrapper are one mechanism.
- **TOML alone by default**, with `func builtin config migrate` and a
  plugin-based escape hatch that is tested end-to-end.

Four pieces of **dead wiring** surfaced, which is the recurring theme:
`preflight_widget.py` had no mount points (deleted), `_collect_job_secrets`
always returned an empty set, `migrate_ini_to_toml` had no callers (the module
is now deleted — see below), and ADR-007's own documented escape hatch did not
work. Guarded now by `tests/config/test_secret_surface_parity.py`, which fails
if any surface drifts from the others.

Not done, and deliberately: `[secrets]` (withdrawn), `--template` (unnecessary —
the default `builtin env` output *is* the skeleton), and `func builtin config
migrate` (built during implementation, then **removed** — a conversion command
exists to carry a user population across a break, and pre-1.0 there is none to
carry, so it was `migrate_ini_to_toml`-with-no-callers one level up. The
warning on an unreadable config file names conversion and the plugin escape
hatch instead, and `tests/config/test_legacy_ini_project.py` proves following
it works).

## Potential Follow-ups

0. **The install registry records binaries that cannot exist, permanently.**
   Found by `plugin-taxonomy`'s Verify phase, 2026-09-18; not that feature's to
   fix.

   `_cli/main.py` resolves the record's `binary_path` from `argv[0]`, and when
   that has no path separator it *synthesises* one:

   ```python
   else:
       binary_path = str(Path(sys.executable).parent / argv0)
   ```

   Run functualize as `python -c "from functualize._cli.main import main; main()"`
   and `argv[0]` is `-c`, so it registers `<venv>/bin/-c` — a path that has never
   existed. There is a second such branch just above: an empty `argv[0]` records
   `binary_path = ""`.

   The registry is **append-only by design**, and `self doctor` reports a record
   whose binary is missing as a WARNING with the remedy *"This binary no longer
   exists. The record is kept because the registry is append-only."* So a single
   run through an embedded launcher leaves a permanent warning that no command
   can clear, and `doctor`'s worst status is WARNING from then on. It is not
   hypothetical: it happened here, and the record had to be deleted by hand.

   **The fix is a guard at the call site** — do not register unless the path is
   a real file:

   ```python
   if not binary_path or not Path(binary_path).is_file():
       return
   ```

   Measured against both registries on this machine: **13 of 13 legitimate
   records survive** (`.venv/bin/func`, `.venv/bin/functualize`,
   `src/functualize/__main__.py` across four checkouts) and only the synthesised
   one is rejected. Note `Path("").exists()` is `True` — it is `Path(".")` — so
   the emptiness check is load-bearing and `is_file()` rather than `exists()` is
   what rejects it.

   A test-side rule for the same trap is now in
   `contributor/reference/testing-strategy.md`, but that only stops *our tests*
   polluting *our* registry; the user-facing half is this guard.

   **The guard does not cover the worse case, which is already fixed
   separately.** `tests/_cli/test_self_doctor.py::test_a_recognised_installation_
   reports_ok` asserted `report.worst is OK` while reading the *shared* registry
   under `_isolate_home`'s fixed fake home. Every record there was written by a
   real binary that existed at the time — so no registration guard would have
   helped. Deleting a worktree is what makes those records stale, and the file
   is append-only, so **deleting any worktree you had run tests in turned that
   assertion red in every checkout, permanently.** It happened during this
   Verify phase: `feat-local-vault-access` was removed and the suite failed from
   then on, remediable only by hand-editing a file under `/tmp`. Fixed in
   `6fcea19` by pinning `XDG_CONFIG_HOME` to `tmp_path`, which was the test's
   unpinned third axis — it already pinned mode and owner and documented why.

   The lasting point for this follow-up: the registry is a **shared mutable
   fixture**, and a test that asserts a global "worst status" over it is
   asserting something about the machine's history rather than about the code.


37. **The unknown-command explanation does not reach a project's own
    `main.py`.** `explain_missing_job` (`_cli/info.py`) is called from both
    reporters — `func`'s unknown-command path and the CLI adapter's
    `_show_command_not_found` — but a project's own entry point invokes click
    in standalone mode, so an unrecognized name is rendered by click's
    `UsageError` before either runs. `func` users get "needs_dep.py failed to
    load, so the job it defines is missing"; an app user gets click's "No such
    command".

    Per `contributor/architecture/surface-boundary.md` this is a *program*
    concern rather than a *how you reach the program* concern, so the two
    should align. The fix is an error boundary around the adapter's click
    invocation, which is a wider change than the surface it would fix.
    `tests/cli/test_discovery_failure_surfaces.py` marks the affected tests
    `surfaces("func")` rather than relaxing them — a relaxed assertion passed
    vacuously on the app surface by matching the discovery warning line
    instead of the explanation.

38. **An `Enum` job parameter arrives as its member's `str` value, not the
    member.** `_click_type_for` renders `click.Choice` of member values and
    nothing converts back, so `def paint(c: Color)` invoked as `func paint
    red` receives `"red"` rather than `Color.RED`. Pre-existing, and left
    alone by `parameter-type-support` deliberately: a job comparing against
    the string works today and would break. The choice validation is correct,
    so the surface is right and only the conversion is missing.

39. **`tests/_cli/test_self_doctor.py::test_a_recognised_installation_reports_ok`
    fails on any machine whose global install manifest holds stale records.**
    It reads the real `~/.config/functualize/install.json`, so a developer with
    deleted worktrees registered there sees a failure unrelated to their
    change. Verified failing on `master` at `78d9ff4`, independent of any
    branch. The test's own docstring says it pins `argv[0]` precisely to avoid
    environment dependence; the manifest is a second source of it.



Items identified during development that are worth doing but not yet designed:

1. **Autocomplete placeholder crashes instead of degrading** — a missing `textual-autocomplete` optional dep takes out every Pilot test instead of silently skipping. Fix: make the fallback a real Widget or skip it in `compose()`.
2. **Preset awareness in Config Files panel** — the panel assumes a classic config chain with file sources. If the app uses `env_only()` or `twelve_factor()`, the panel shows an empty file list. Fix: read the active preset and hide/adapt the panel.
3. **Settings with no consumers** — `execution_mode`, `history_retention`, `completion_debounce_ms`, `signature_enabled`, `show_session_stamp`, `default_override_target` all resolve truthfully in the Settings panel but nothing reads them yet. Wire each to its consumer one at a time. (`sensitive_keywords` was on this list and has been **removed** rather than wired — see *Completed* below; masking follows the model, never a name.)
4. **Shell completion model unification** — SmartBar completion and `func builtin shell-init` both consume the same trie and descriptors but compute their partition independently. A shared model (`_cli/completions/shared.py`) would prevent the two from drifting.
5. **`builtin parallel` items missing from history** — parallel batch items run at invoke depth 1 and the history filter only records depth 0. Explicit recording in `parallel` itself would fix this.
6. **`RunContext.log()` bypasses the injected `Log`** — **resolved** (`fix/runcontext-log-di`). `RunContext` now holds the live per-invocation capability map (the `TTY` pattern) and `log()` takes its sink from it, so `rc.log(...)` and a `log: Log` parameter are the same instance. The DI registry is deliberately not consulted — the engine skips it for `Log` too, so reading it would make the two disagree. A job with no `Log` falls back to the `functualize.job.<name>` logger, unchanged. Level validation moved into `log()` (and `CapturingLog`) so an invalid level fails identically on both paths.
7. **~~The slow test tier is red~~ — DONE (2026-08-19, branch `fix/run-slow-tests`).**
   82 failures / 14m36s → green on both Hypothesis profiles (`default` 5m11s, `ci` 9m33s;
   8,407 tests at `-n 10`). All five CI gates verified. The tier found **two real product
   bugs shipped in 0.1.0**, both now fixed:
   - `NamespaceTransform` canonicalized the prefix when *writing* names but matched the raw
     spelling when *reading*, so every namespaced job was unreachable by its only published
     name (`8922756`).
   - Multi-word `JOB_GROUP` failed registration — `qualified_name` validates its group as a
     Python identifier *by design*, so it must see the raw group, but `registry.py` and
     `sync.py` normalized first. `JOB_GROUP = "data_ops"`, this project's own documented
     example, raised `ValueError`. Single-word groups worked, which is why the fixtures
     missed it (`584d04c`).

   Two claims in the original write-up of this item were **wrong** and are corrected here:
   - *"`--run-slow` is not in the release checklist's gates."* It was — gate 6 in
     `.agents/skills/release/SKILL.md` since v0.1.0. The gate existed and still failed,
     for two reasons now fixed: it ran the `default` profile rather than CI's `ci`, and
     with no `-n auto` it could never finish inside the skill's own 300s per-command
     timeout, so it reported BLOCKING on every release and was waived by habit.
   - *"Canonical-identity … may be a product question."* It is not. `normalize_segment`
     strips trailing hyphens deliberately; the tests encoded the pre-normalization world
     and were wrong, the policy was not.

   Lesson worth keeping: **green at `default` is not green at `ci`.** The `ci` profile
   draws 200 examples to `default`'s 100 and found two further failures after the tier had
   already been called green. Verify with `HYPOTHESIS_PROFILE=ci`, never bare `--run-slow`.

   **Carried forward, not done by this work:** the `entry_points()` caching it measured
   (#9), the load-sensitive `test_blocking_worker` assertion it identified (#10), and the
   question of gating `release.yml` on CI (#11). A further ~47 `@given` tests still draw
   only from finite strategies (`sampled_from`/`booleans`/`just`/`none`) and could become
   exhaustive `parametrize` — but that is a search hint, not a work item: the same pass
   established that static counts misclassify property tests in both directions, so never
   bulk-convert on one.

8. **`skip-existing` masks trusted-publisher misconfiguration** — `release.yml` passes
   `skip-existing: true` to `pypa/gh-action-pypi-publish`, which makes twine call
   `Repository.package_is_uploaded()` *before* attempting the upload
   (`twine/commands/upload.py:193`, then `continue`). That check is client-side — it
   reads PyPI's JSON API — so when a version is already on the index **no POST is made
   and no authorization happens**. A green publish job therefore proves only that the
   OIDC mint succeeded, i.e. that *at least one* of the twelve projects trusts
   `(raicing-ai, functualize, release.yml, pypi)`. It proves nothing about the other
   eleven individually.

   This was confirmed empirically during the 0.1.0 release: a `workflow_dispatch` run
   skipped all 24 artifacts, and the log timings show why — the 12 wheels are spaced
   ~40 ms apart (one JSON fetch per project) while all 12 sdists are skipped within
   6 ms of each other, served from twine's `_releases_json_data` cache.

   Consequence: 0.1.0 published its twelve projects by one-time token upload, so its
   own tag run verified nothing. **0.1.1 is the first release that genuinely exercises
   trusted publishing on all twelve**, because it posts files that do not yet exist —
   a project with a missing or wrong publisher will fail there with a 403, not a 400.
   Expect that as a plausible 0.1.1 release failure and check the publishing settings
   first if it happens.

   To verify ahead of a release without spending a version, run twine once per package
   *without* `--skip-existing` and read the status: `400 already exists` means the
   publisher works, `403` means it is missing.

9. **`FunctualizeApp()` calls `entry_points()` seven times** — **RESOLVED**
   (`perf/slow-tier-followups`). Once per entry-point
   group (`plugins`, `domains`, `ai_providers`, `state_providers`, `tasks_providers`,
   `format_providers`, `remote_providers`), and each call rescans every installed
   distribution from disk. Measured over 16 interleaved runs against master on a
   215-distribution environment: median construction **111.9 ms -> 73.3 ms, a 34%
   reduction** (an earlier single instrumented run suggested 60%, but the
   instrumentation inflated the per-call timings; the paired figure is the real
   one). The call sites are
   `_config/registry.py:169,193`, `_plugins/loader.py:326`,
   `_plugins/domain_registry.py:155,245`, `_discovery/providers.py:775`, and
   `_cli/tui/display_provider_discovery.py:79`; none is cached. One scan feeding all
   seven group lookups is the obvious fix. Left alone so far because this is the boot
   hot path and every surface pays it, so it needed its own verification pass rather
   than a drive-by patch. That pass is done: the seven now share one snapshot taken on
   first use, in `_primitives/entry_points.py`.

   The verification that mattered was ordering, since the snapshot is a real behaviour
   change — the stdlib does see a distribution added to `sys.path` mid-process, so a
   later lookup used to pick one up and now would not. Nothing mutates `sys.path`
   inside the 68 ms window the seven lookups span; `--import-lib` paths are applied at
   `_cli/main.py:268`, explicitly *before* app construction; the `_discovery`
   insertions add job-module directories, which do not carry `.dist-info`; and the one
   plugin hit for `sys.path` is inside a `-c` string for a child process. The TUI
   display-provider lookup keeps the stdlib call (it is off the boot path, and `_cli`
   may not import `_primitives`), so it always reads fresh.

10. **`test_blocking_worker` asserts an absolute tick count against wall clock** —
    **RESOLVED** (`perf/slow-tier-followups`).
    `tests/tui_audit/test_blocking_worker.py::test_thread_worker_keeps_event_loop_responsive`
    required `ticks_during_work >= 3` with `BLOCK_SECONDS = 0.4` and
    `TICK_INTERVAL = 0.05`, so the ceiling is ~8 ticks and the margin is thin. It is the
    same class as Hypothesis's `deadline` and the stale `test_config_resolution_budget`
    threshold: **the assertion times the machine, not the code**, and CI runs ~2.5x slower
    than a workstation. Lowering the threshold trades one arbitrary number for another —
    the fix is a *relative* assertion (thread worker vs. the async-blocking control in the
    same file), which is what the test actually means to prove. Untouched since v0.1.0.

    Turned out to be wider than written here: `RESPONSIVE_THRESHOLD = 3` was in **three**
    modules across five assertion sites, not the one test named. `tests/_responsiveness.py`
    now measures the same loop idle, immediately before the real measurement, and requires
    a third of that ceiling. Checked that it still discriminates rather than merely passing:
    the pre-fix pattern scores 0 ticks against an idle ceiling of 8 and a floor of 2. Only
    the `>=` assertions changed — an upper bound is already safe under load, because load
    pushes the count further into passing.

11. **`release.yml` does not require CI green on the tagged commit** —
    **RESOLVED** (`perf/slow-tier-followups`). The job graph was
    `build -> publish -> github-release` with no `workflow_run` or check-suite dependency,
    so a tag pushed at a red commit published to PyPI regardless. Deferred once
    deliberately; revisited because the `v0.1.0` tag turned out to sit at
    `cb94db5`, two commits *after* the source that was actually published on 2026-08-06
    (both CI-only, so nothing shipped wrong — but the tag does not mark the release, and
    it is immutable under the `release tags` ruleset). Two separable changes: gate the
    publish on CI, and tag before publishing rather than after. See also #8, which covers
    the `skip-existing` half of this workflow's problems — still open.

    A `verify-ci` job now finds the run the tagged commit got when it landed on master
    (`ci.yml` never runs on tags) and refuses to publish unless it concluded successfully.
    No run at all fails immediately, an all-completed-without-success set fails immediately
    rather than waiting out the timeout, and an in-flight run is waited on for up to 45
    minutes. CONTRIBUTING carries the two consequences a releaser needs before tagging.

12. **CLOSED (2026-09-06) by `discovery-and-gate-defects`/4.1 and /4.2.**
    A job module with a `SyntaxError` no longer vanishes silently.

    `func builtin info --json` carries `discovery_failures` — always present,
    `[]` when there are none — with `{module, path, error_type, message}` per
    entry, and the plain rendering prints them above the job list. Both stages
    that can reject a module now record: the AST/pre-filter pass (where a
    `SyntaxError` actually lands) and the import pass.

    The original framing was half the problem. Covering imports alone would
    have published `discovery_failures: []` for a syntactically broken tree — a
    report that actively says "nothing is wrong", which is worse than the
    silence it replaced. A `SyntaxError` never reaches the import path; it was
    swallowed earlier, at eight sites (seven in `_primitives/pre_filter.py`,
    one in `_discovery/ast_extractor.py`). All eight still swallow — a broken
    module must stay non-fatal to the scan — they just stop being invisible.

    Verified against the shipped `func` on a real tree: one healthy job
    discovered, one `SyntaxError` and one `ModuleNotFoundError` reported. See
    #27 for the one case that is still invisible.

13. **A second, unreachable "what's missing?" implementation** —
    `get_missing_required_args` (`_cli/tui/missing_args.py`) answers "which required
    arguments has the user not supplied yet?" and **nothing calls it**. Its only
    references in `src/` are the import and `__all__` entry in `_cli/tui/__init__.py`;
    its only callers are two test modules. The live answer comes from
    `SmartBar.evaluate` (`_cli/tui/bar.py`), a separate implementation that walks the
    tokens itself.

    Kept rather than deleted (maintainer decision, 2026-08-28), because it returns
    strictly more than `evaluate` does: field **descriptors**, not just names. That is
    enough to render "Missing: `image` (str) — Image tag to deploy" where the bar today
    can only say "Missing: image". Wiring it up is that feature, not a cleanup.

    Both were repaired during the GroupOptions panel work (2026-08-28) — each matched
    the bar's first token against the job list, which under a group is the *group*, so
    `missing_args` returned "not a command" for every grouped job. The two agree today;
    the standing cost is that a reader must work out which one runs.

    To wire it: give `evaluate` the result instead of recomputing it, and delete the
    duplicated token walk — they must not both survive, or they will drift. Note it is
    `async` and `evaluate` is not, so the call has to move to where the app already
    awaits (`on_input_changed`), with the result passed in. One more cost found in the
    2026-08-28 scrutiny pass: its repair calls `build_group_option_trie` on every
    invocation, unmemoized, where the app holds a cached property — harmless while it
    is dead, and a per-keystroke cache read the moment it is not.

14. **`omit_defaults` is API surface ahead of a caller** — `build_command_line`'s
    keyword is specified, documented (ADR-009 decision 3) and tested, and nothing
    passes it `True`. Either find the caller it was designed for — a snapshot restore
    handing the emitter fully *resolved* values, where every field is present and most
    are defaults nobody chose — or delete it. It is cheap to keep and cheap to remove;
    what it must not do is sit unexplained.

15. **The shell has no round-trip fuzz** — the fixed point `emit(resolve(text)) == text`
    is asserted over a hand-written table plus a handful of value shapes. Both defects
    the 2026-08-28 pass found on that property were *outside* the table (a group row
    edited in the panel; a value containing a space). A generator over
    {path depth} × {which levels declare flags} × {value shapes: empty, spaces, quotes,
    leading dash, unicode} would have found both without anyone having to think of them.
    The example project and `collision_tui` already supply the project shapes; what is
    missing is the value axis.

16. **CLOSED (2026-09-06) by ADR-016 / `remote-source-activation`.**
    `remote_first()` now builds CLI -> Vault -> Env -> Files -> Defaults, and
    **raises** at construction when no remote provider is registered rather
    than degrading to `classic()`. `parse_annotation` has a production caller
    (`_config/annotations.py`), the encrypted per-project vault and its key
    seam exist, `func builtin vault sync|list|status|clear|keygen` fill and
    inspect it, and `functualize-secrets-aws` / `functualize-secrets-bitwarden` provide
    `aws-sm`, `aws-ssm` and `bws`. The decision the entry asked for was made
    the "wire it" way; see `contributor/adr/016-remote-source-activation.md`.

    Two contracts found on the way and **not** closed, carried forward as
    follow-up **26** below. The finding as originally written follows,
    unchanged.

    **`remote_first()` is a public preset that resolves nothing remotely.** The
    preset is exported, documented and unit-tested, and the boot wiring behind it
    does not exist. `remote_first()` returns `config_resolution_chain=None`, which
    `app/config.py:74-77` documents as boot building the *classic* chain — so it is
    `classic()` with a different file pattern and `dotenv=False`. A reader choosing
    it for Vault or AWS Secrets Manager gets local file and environment resolution,
    silently.

    **Built and unit-tested**: `RemoteSource` (`_config/sources.py:246`),
    `ProviderRegistry.register_remote_provider` / `get_remote_provider` /
    `list_remote_providers` (`_config/registry.py:69,117,147`), the
    `functualize.remote_providers` entry-point group (`:193`), and
    `manifest.parse_annotation` for `provider://reference` (`_config/manifest.py:37`).

    **Missing**: the boot wiring, and only that. `boot.py` constructs no
    `RemoteSource` — `grep -c remote src/functualize/_app/boot.py` returns **0** — and
    `manifest.parse_annotation` has **zero production callers** (the `parse_annotation`
    hits in `src/` are the unrelated `_cli/annotation_utils` function of the same name).

    **The decision to make**: deprecate and remove the preset, or wire it. Either needs
    an ADR, because it is public API surface (`app/__init__.py:29,57`, and
    `tests/test_public_api_surface.py:49` pins it).

    **Why it went unnoticed**: `test_app_presets_properties.py:124` asserts that
    `remote_first()` returns `config_resolution_chain=None` — it tests the stub, and it
    tests it faithfully. Shipped, unit-tested, unreachable; the failure class
    `AGENTS.md:82` names. The docs that promised remote resolution have been corrected
    to say it is not wired, so no user-facing claim now depends on this decision.

    Related to follow-up **2** above: that one is about presets the Config Files panel
    cannot see, this one about a preset that does not do what it says. Both would be
    touched by any work that makes presets legible at runtime.

17. **`rc.invoke` cannot pass group options; `app.execute` can.** Surfaced by the
    `docs-example-parity` combination matrix. The engine's
    `execute(..., group_option_values=...)` is the documented channel for "a surface
    passing on the flags it parsed" (`app/core.py:592-598` names two fillers, the CLI
    and MCP). `app.execute` exposes it. `RunContext.invoke`
    (`_engine/capabilities/runcontext.py:365-374`) and both `Invoke.__call__`
    overloads (`_engine/capabilities/invoke.py:84,282`) do not — their `**kwargs` go
    to the job function's own parameters — so a job invoking a grouped job cannot set
    its group options at all.

    There is **no workaround through the override layer**: group options resolve
    against a view built fresh for the group path (`executor.py:2065`,
    `self._make_config_view(group_path)`), while `rc.config.set()` writes to the
    *job's* view. The only two channels are the group's config section and its
    environment variable.

    **The work is small; the surface is the question.** Threading one keyword through
    four call sites (`runcontext.py:365` and its pass-through at `:374`, both
    `Invoke.__call__`s, and the `self._engine.execute(...)` calls at `invoke.py:399`
    and `:593`) is mechanical. But `Invoke` is a public capability exported from
    `functualize.job` with a shipped double (`testing/doubles.py:71`, `MockInvoke`),
    so widening it changes a published protocol — which is what needs the ADR.

    **Why it is not simply a bug to leave closed**: the boundary that *should* exist
    is against implicit inheritance — a flag typed at `deploy.web` silently steering
    a job under `deploy.worker`. An explicit `group_option_values=` argument is the
    caller naming values deliberately, the same thing `app.execute` already permits,
    so the design reason for the boundary does not argue against it. The concrete
    gap: a job deploying to staging and then production cannot invoke one grouped job
    twice with different `env` without mutating `os.environ` mid-run.

    The boundary as it stands is pinned by
    `tests/group_options/test_combination_matrix.py` and stated in
    `docs/guides/group-options.md`, so the documentation is correct either way — this
    is a capability decision, not a drift fix.

18. **RESOLVED — `exclude_patterns` cannot reach any scan root but the first.**
    Closed in two halves: [ADR-011](../contributor/adr/011-discovery-fingerprint-completeness.md)
    gave `GlobExcludePreFilter` every scan root (deepest containing root wins),
    and `job-name-collisions`/`eager-boot-provider` resolved both sides of the
    comparison, without which a relative root such as `directories=["jobs"]`
    matched nothing and every pattern was ignored. One construction site
    (`_discovery/filter_factory.py:96`), and it passes the roots.

    The original finding, as recorded. Surfaced while
    giving `examples/plugins/file_based_plugin` the config file its README assumed.
    The setting is documented as "exclude files matching glob patterns before any
    other filter runs" (`docs/cli/discovery.md:101-114`), with the qualifier that
    patterns match "the file's path relative to the scanned directory" — singular,
    and that is the bug: there is more than one scanned directory, and the filter
    only ever knows about one of them.
19. **The workflow hooks have no committed tests** — `.claude/hooks/{spec_gate,agent_contract,plan_context,bash_audit}.py` were verified exhaustively at authoring time (deny/pass/exemption/staleness/dedup/symlink-containment/fail-open, against real captured harness payloads), but those matrices were throwaway scripts. `grep -rn '.claude/hooks' tests/` returns **0**. Nothing catches a regression if someone edits a validator. This is the repo's own reachability rule pointed at itself: the declared surfaces in the feature's `contracts.md` are exercised by no committed test. Fix: a `tests/harness/` tier feeding recorded payloads to each script and asserting on stdout and exit code — never calling internals, since the hook's public entry point *is* stdin/stdout.
20. **User-scope `~/.claude/commands/agentic-*.md` shadow the project copies** — all five diverge, and two still name `ROADMAP.md` / `PROJECT.md`, files this repo removed. A maintainer with those personal copies gets the stale command; a fresh clone gets the correct one. Hooks hot-reload mid-session, but command definitions resolved this way do not. Fix: delete the user-scope copies so the project versions apply, or keep them deliberately and accept that project-level command fixes will not reach you.

    `boot.py:469` picks `base_dir = Path(app._jobs_directories[0])` and hands it to
    `build_pre_filter_from_config`. `GlobExcludePreFilter.should_import` then
    relativizes each candidate against that single directory and, for anything
    outside it, returns `True` — "File is not under base_dir — cannot match, allow
    through" (`_primitives/pre_filter.py:474-478`). Meanwhile the CLI boots the app
    over *every* scan root and appends the CWD unconditionally
    (`_cli/main.py:476-484`, `:1174-1177`, `:1292`), so a project with
    `jobs_directories = ["jobs"]` scans both `jobs/` and the root while the filter
    can only see `jobs/`.

    **Concretely**: `exclude_patterns = ["**/test_*.py"]` — the exact line
    `docs/cli/config.md:53` and `docs/cli/discovery.md:108` both print as the
    canonical example — silently fails to exclude a `test_*.py` at the project root.
    That is where the pattern is most obviously aimed, and where it does nothing.
    Observed, not inferred: adding it to that example changed no listing.

    **Why it went unnoticed**: `tests/test_pre_filter.py:436`,
    `test_file_outside_base_dir_allowed`, pins the allow-through as deliberate — and
    at the primitive level it is correct, because a filter that cannot relativize a
    path has nothing to match. The defect is one layer up, in choosing a single
    `base_dir` for a scan that spans several roots. Every test of the primitive
    passes and will keep passing after a fix.

    **The decision to make**: whether the filter is per-scan-root (build one
    `GlobExcludePreFilter` per directory, each with its own `base_dir`) or
    anchor-relative (one filter based at `discovery_result.anchor`, so patterns read
    against the project root the way a `.gitignore` does). The second matches what a
    reader writing `**/test_*.py` already assumes and keeps one filter instance; the
    first is closer to the current structure. Either way `docs/cli/discovery.md`'s
    "relative to the scanned directory" needs to become true rather than
    approximately true.

    No user-facing claim is currently *wrong* in a way that misleads about behaviour
    the docs promise elsewhere, so this is a defect to schedule, not a drift fix to
    rush. But it is the failure class `AGENTS.md:82` names: shipped, unit-tested,
    and unreachable on the path that matters.

21. **CLOSED (2026-09-06) by `remote-source-activation`/4.2.** Both trigger
    plugins now read the one `RunStatus` -> HTTP table
    (`functualize.types.http_status_for_status`, declared in
    `_types/http_status.py`), parameterized over every enum member so a tenth
    status fails rather than defaulting. `functualize-http` had the same defect
    in a subtler form — its JSON body said `"status": "failure"` while the
    status *line* said `200 OK`, so anything reading only the line saw success.
    Its reason-phrase map knew four codes and would have emitted
    `HTTP/1.1 202 Unknown`; it now covers every code the table can produce.

    Four `FakeJobResult`s typed `status` as a `str` is why this could hide, and
    one test asserted `response["status"] == "success"` when the real value is
    `"Success"` — documenting the fake rather than the wire. The finding as
    originally written follows, unchanged.

    **`functualize-lambda` reports every failure as HTTP 200 with a null body.**
    The generated handler
    (`plugins/functualize-lambda/src/functualize_lambda/__init__.py:126`) does

    ```python
    result = app.execute(job_name, **job_kwargs)
    return {"statusCode": 200, "body": result.return_value}
    ```

    `result.status` is never read. A job that fails validation, fails its guards,
    or raises — anything that comes back as a `JobResult` rather than an escaping
    exception — returns `{"statusCode": 200, "body": None}`, which is
    indistinguishable from a job that succeeded and returned nothing. Only an
    exception that escapes `execute()` reaches the `except` branch and becomes a
    500, and the engine's whole design is that failures *do not* escape: they are
    returned so the CLI can render them instead of a traceback. So the branch that
    reports failure is the one the engine tries hardest never to take.

    Contrast `functualize-http`, which surfaces `result.status` in its response
    body (`__init__.py:175-181`) and is correct today. Two trigger plugins,
    one `JobResult`, two answers.

    Surfaced 2026-09-02 while writing contracts for
    `.spec/features/workflow-launch-validation/` — a refused workflow launch is a
    `FAILURE` result, and tracing where each surface would show it found this. It
    is **pre-existing and unrelated to that feature**, which is why it was
    recorded rather than folded in; the launch-validation contracts note it so a
    reviewer comparing surfaces does not read it as newly introduced.

    **Fix**: map `RunStatus` to a status code the way the HTTP plugin does, or at
    minimum carry `status` in the body. Wants a decision on what a Lambda caller
    should see for `BLOCKED` — a gated workflow reached through Lambda is neither
    a success nor an error, and that is the case the mapping has to name rather
    than round off.

22. **RESOLVED — the direct-run surface reads the declared setting.**
    `tui.default_surface` now comes from the app's resolved settings snapshot,
    independently of whether the TUI package was imported. The standalone
    surface-gate test and the root-stop fixture pin the result. The original
    finding follows for history.

    `tui.default_surface` is **not** in `_BASE_SETTINGS`; the shell registers it
    as an import side effect of `_cli/tui/__init__.py:88`, and a direct
    `func <job>` run under true-lazy boot never imports that package. So
    neither `FUNCTUALIZE_TUI_DEFAULT_SURFACE` nor a `tui.default_surface` line
    in a config file reaches the gate that exists to serve the direct-run path,
    and `_explicit_stdout_preference`'s broad `except Exception` hides the
    difference. Verified directly: with the env var set, the gate returns False
    in a clean process and True immediately after
    `register_settings(*tui_settings())`. Under `-n auto` xdist balances
    dynamically, so whether the worker had already imported the shell varied
    run to run — the sharding was the symptom, not the cause.

    `remote-source-activation`/4.2 made both tests state which catalog they
    mean and added
    `test_the_setting_is_inert_until_the_shell_registers_it`, which asserts
    against `_BASE_SETTINGS` so that **closing the gap fails the test** and
    prompts its deletion. A `strict=True` xfail was tried and rejected: it
    XPASSes once the shell has been imported, swapping one order-dependent
    outcome for another. The fix belongs to the surface/settings owner. The
    finding as originally written follows, unchanged.

    **`test_env_override_opens_the_gate` passes only under xdist sharding.**
    `tests/adapters/test_surface_gate.py::TestWantsStdoutSurface::test_env_override_opens_the_gate`
    **fails when `tests/adapters/` is run on its own** and passes in the full
    suite under `-n auto`. Verified against `f9fe1ba` in a throwaway worktree,
    so it predates the workflow-launch-validation and boolean-flag-negation
    work; found while chasing an unrelated red.

    It sets `FUNCTUALIZE_TUI_DEFAULT_SURFACE=stdout` with `monkeypatch` and
    asserts `wants_stdout_surface(...)` is true, so the likely cause is
    settings-store state that another test in the wider run happens to
    establish — meaning the test passes for a reason it does not state.

    Same family as #10 and as the F10 finding in the 0.1.1 review: a test whose
    result depends on something outside its own body. **Consequence:** anyone
    running `pytest tests/adapters/` while working on the adapters sees a red
    that is not theirs, which is exactly how a real regression gets waved
    through. **Fix:** make the fixture establish whatever the wider run
    supplies, or assert against an explicitly constructed settings store.

23. **`test_reentry_guard_ignores_second_trigger_while_running` flakes on
    Python 3.11.** `tests/_cli/test_job_execution_thread_worker.py:121` triggers
    `action_execute()` twice with an `await pilot.pause()` between them and
    asserts the re-entry guard swallowed the second
    (`_snapshot_store.record.call_count == 1`). It failed once on CI with
    `assert 2 == 1` on the **3.11** matrix leg while 3.12 and 3.13 passed in the
    same run; a rerun of the identical commit passed in 14m44s.

    Same family as #10 and #12: **the assertion times the machine, not the
    code.** If the first worker finishes before the second trigger lands, the
    guard legitimately never fires and `record` is called twice — a correct
    system failing a test that assumed a scheduling order. Python 3.11's asyncio
    differs enough from 3.12/3.13 for the race to land differently there.

    Ruled out as a cause, during PR #17: the test predates that branch
    (`84ed555`), the only change to `job_execution.py` was inside the
    `bad_flag is not None` early-return branch, which a bare `slowjob` never
    enters; the `bar.py` readiness change only alters the `known` flag-set for
    boolean fields, and its loop does not run for input with no `-` tokens; and
    the function-local `app.utils` import is a `sys.modules` hit, since
    `display_affinity.py` already imports that module at module scope. Locally
    on 3.13 it passed 3x serially and 6x under concurrent load.

    **Fix:** assert the guard's *state* rather than a post-hoc call count — hold
    the first worker open until the second trigger has been observed, instead of
    racing it. Lowering nothing and rerunning is what makes a flake permanent.

24. **An exemption used to silence the shell-write auditor instead of being
    recorded by it — FIXED.** `bash_audit.py` folded two questions into one
    predicate (*is there a task list?* / *is there an exemption?*) and returned
    early on either. So a shell write to gated code under an active
    `.spec/EXEMPT` was recorded **nowhere**: the `PreToolUse` gate never fires
    for a shell write, and the auditor stayed quiet because the exemption
    existed.

    **Declaring an exemption made a write less audited than not declaring one.**
    Reproduced before fixing — 0 ledger lines with an exemption, 1 without.
    `CONSTITUTION.md` calls that ledger "the entire mitigation for the fact that
    an agent can exempt itself"; a mitigation that skips the case it was built
    for is not one.

    Found during the 0.1.3 release prep: the bump to
    `src/functualize/__init__.py` went in by script under an exemption and left
    no trace, while the 0.1.2 release — which used the `Edit` tool — has its
    ledger entry. That asymmetry between two releases is what exposed it.

    `tests/harness/test_bash_audit_ledger.py` is the fix's gate and the **first
    committed test for `.claude/hooks/`**, so #19 is now partly discharged: one
    of the four validators has a test. The other three still have none.

25. **The release version count in this file is stale, and the release skill now
    says so.** Item #148 above records "13/13 sites at `0.1.1`" — true then, and
    it predates the four `skills/*/SKILL.md` frontmatter versions that ship
    inside the wheel. The real count at 0.1.3 is **seventeen**.

    The historical line is left as written rather than back-dated. The durable
    fix is in `.agents/skills/release/SKILL.md` Phase 0, which now enumerates
    the sites, gives the verification grep, and says plainly not to trust a
    count written in prose — including this file's.

26. **`RemoteProvider`'s docstring names two exceptions that do not exist, and
    a 12-factor clause one shipped provider cannot honour.** Found while
    building the two provider plugins (`remote-source-activation` 5.1/5.2) and
    deliberately not fixed there — both are core contracts, and a plugin task
    changing the protocol its own plugins implement is the wrong direction.

    - The docstring tells an implementor to raise `RemoteKeyNotFoundError` and
      `RemoteConnectionError`. **Neither exists.** Only `RemoteTimeoutError`
      does, and none of the three is publicly exported, so `functualize-secrets-aws`
      and `functualize-secrets-bitwarden` each define their own `SecretNotFoundError`.
      Two plugins, two private hierarchies, and a caller cannot catch "not
      found" generically. Either export the family or delete the promise.
    - *"Credentials MUST be resolved from environment variables only, following
      12-Factor App principles."* `functualize-secrets-bitwarden` honours it;
      `functualize-secrets-aws` cannot, because the maintainer's per-value override
      requirement (`?profile=`, `?role=`, `?account=`, `?region=`) is
      something environment variables cannot express — different secrets in one
      config file may need different accounts. The clause is now half-false by
      design and should say what it actually means: the *ambient credential
      chain* comes from the environment; an annotation may redirect which
      identity is used, and never carries a credential itself.

27. **A parse failure disappears on the second run.** The remaining half of
    #12, left open deliberately rather than missed.

    `discovery_failures` is **per scan**: it answers "what did this pass fail
    to read". The two stages behave differently under the cache, and only one
    of them keeps reporting:

    - **Import failures repeat.** A module that fails to import writes no cache
      entry, so it stays in the "new files" set and is retried — and reported —
      on every run.
    - **Parse failures do not.** `_should_import_with_cache` persists a
      *negative* pre-filter decision keyed by mtime, so a file rejected for a
      `SyntaxError` is judged once and skipped thereafter. A skipped file
      records nothing.

    Verified against the shipped `func` with a warm cache: run one reports both
    the `SyntaxError` and the `ModuleNotFoundError`; run two reports only the
    `ModuleNotFoundError`. So the operator most likely to be confused — someone
    who has run the tool before, fixes nothing, and runs it again — sees the
    typo reported once and then never again.

    Both behaviours are asserted in `tests/discovery/test_discovery_failures.py`
    so neither can change silently. Making the parse failure survive means
    writing it into the cache entry, which turns a per-scan report into a
    standing inventory of broken files — a different feature with its own
    invalidation question (when does a recorded failure stop being true?), and
    not one to fold into a defect fix.

28. **`l-standalone-binary` cannot pass: its own recipe has a broken `xargs`.**
    **FIXED 2026-09-07.** The recipe now resolves the interpreter in two
    statements — `python_bin=$(uv python find 3.12)` then
    `src_root=$("$python_bin" -c 'import sys; print(sys.prefix)')` — with an
    explicit non-empty check, so a future resolution failure says so instead of
    producing an empty `cp -a "$src_root"/.`.

    Verified in a real `rust:1-slim-bookworm` container up to the resolution
    step: `src_root` comes back as
    `/root/.local/share/uv/python/cpython-3.12.14-linux-x86_64-gnu` with an
    executable `bin/python`. The ten-minute `cargo install pyapp` beyond it is
    unchanged and still runs only on demand. Note the resolved prefix is the
    *patch-versioned* directory, which is why the next line copies
    `"$src_root"/.` rather than the symlink.

    The original finding follows.

    Found at the `discovery-and-gate-defects`/6.1 checkpoint, where the full
    scenario suite was run. 15 of 16 doc pages verified; this is the one that
    did not, and it fails for a reason inside the scenario rather than in the
    documentation it is supposed to check.

    `examples/docs/scenarios/l-standalone-binary.toml:56`:

    ```sh
    src_root=$(uv python find 3.12 | xargs -I{} {} -c 'import sys; print(sys.prefix)')
    ```

    In the `rust:1-slim-bookworm` container this prints
    `xargs: {}: No such file or directory` — the `-I` replacement is not applied
    to `argv[0]`, so xargs tries to exec the literal string `{}`. Under
    `set -e` the step exits **127** at ~21s, long before the ten-minute
    `cargo install pyapp` it exists to run.

    Reproduced directly: `uv python find 3.12` prints a valid path
    (`/root/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12`)
    and exits 0, and uv installs correctly — so neither the network, the
    image, nor `docs/getting-started/installation.md` is at fault. The string
    `xargs` appears **only** in the scenario; the documented commands do not
    use it.

    Consequence: `docs/getting-started/installation.md:52-155` is **not
    verified**, and has not been since this recipe was written. That is the
    same class of failure STATUS already records for this scenario — *"a
    verification step that has not been run is not evidence"* — recurring one
    layer down, in a step that now runs and fails fast rather than never
    running at all.

    Fix is one line: `src_root=$("$(uv python find 3.12)" -c 'import sys;
    print(sys.prefix)')`. ~~Left undone deliberately — it belongs to the
    standalone-distribution work, and verifying it costs a full ten-minute
    container build.~~ Done as above; verifying the *resolution* turned out to
    cost about a minute, not ten — only the `cargo` build beyond it is
    expensive, and the fix does not reach it.

29. **RESOLVED — removed, no consumer arrived.** The PEP 723 parser rejects
    `[tool.functualize] skill` as unknown and keeps `job`. The former
    accepted-but-unused behaviour follows for history.

    `[tool.functualize] skill` was accepted, validated, and read by nothing.
    Shipped knowingly by `third-party-host-seams`/1.2, and recorded here
    because that task required it to be — this is the fourth member of a class
    this file already calls *"the worst of the three states"*.

    `_KNOWN_TOOL_KEYS` now holds `{"job", "skill"}`, so a single-file script
    declaring the skill it belongs to no longer earns a warning on every run.
    `ScriptMetadata.skill` is parsed and exposed. **Nothing consumes it**, and
    `spec.md` puts consuming it out of scope.

    Shipping the key ahead of a consumer is deliberate: the file format should
    settle before anything depends on it, and a host package can start writing
    the field now. But the pattern has a track record here — `omit_defaults`
    (#14) and `remote_first()` (#16) are the same shape, and the second of
    those resolved silently as `classic()` for its entire shipped life. The
    difference is that this one is counted from the day it landed.

    The site is marked `# TRANSITIONAL(third-party-host-seams/1.2)`. Close this
    by wiring the value to whatever reads it, or by removing the key if no
    consumer arrives.

30. **RESOLVED 2026-09-08 by `eager-boot-provider`.** The eager boot path
    bypasses the provider it just built — four defects, one root cause.
    Supersedes the original narrower note. Audited 2026-09-07;
    every number below was measured, not inferred. The verified analysis is
    written out in full below (spec + contracts, no tasks — the work is
    **parked**, see the end of this entry). It previously lived under
    `.spec/features/`, then `.spec/shape-intents/` after that directory was
    cleared for the PR #29 merge, and was migrated here rather than deleted:
    the 13 acceptance criteria carry authoring-time measurements that would be
    expensive to re-derive. The `.spec/shape-intents/` copy was removed
    2026-09-16 once this entry was confirmed to carry the same content in
    full.

    `_app/boot.py` `boot_standard` builds a `DirectoryScanProvider` from the
    resolved `DiscoveryConfig` — with `pre_filter` and `job_filter` — and adds it
    to the pipeline (`boot.py:499`). `resolve_and_register_jobs` (`:1140`) then
    registers the eager path by a different route entirely,
    `JobRegistry.scan_and_register_headless`, which enumerates with
    `pkgutil.iter_modules` and takes no discovery filter. One provider is built
    and bypassed; a second scanner runs instead.

    **D1 — every job module is imported twice.** Whenever `provider_count > 1`
    the guard at `:1149` opens and `resolve_all()` calls `list_jobs()` on every
    provider, including the directory provider whose work has already been done.
    Measured with a module-level side-effect counter, two job modules, no
    `DiscoveryConfig`:

    | Second provider | `lazy=False` | `lazy=True` |
    |---|---|---|
    | none | 2 — correct | 2 — correct |
    | `functions=[...]` | **4** | 2 — correct |
    | a child project | **4** | 2 — correct |

    Import-time side effects therefore run **twice**, on the one path
    `contributor/architecture/developer-modes.md:48` documents as *"the escape
    hatch for users who need import-time side effects"*. It also doubles a path
    whose measured budget is already ~2000 ms against ~125 ms.

    **This regressed in this branch.** Before `1f24356`, `boot_standard` added
    exactly one provider (verified: no other `add_provider` call in that
    function), so the guard could never open without a child project.
    `wire_declared_job_sources` fixed `JobSources.functions` being silently
    ignored and, in doing so, gave `boot_standard` a second provider. The fix
    was right; this consequence was not noticed at the time.

    **D2 — `_registered_commands` is keyed by the Python name, and goes stale.**
    The eager path writes `f"{job_group or '__top__'}::{attr_name}"`. Every
    consumer expects the canonical descriptor name — `app/core.py:496`
    (`refresh()` eviction) and `app/adapters/cli.py:1262-1265`
    (`_show_job_config`). Measured for `deploy_thing` (canonical
    `deploy-thing`):

    ```
    lazy=False   descriptor: deploy-thing   key: __top__::deploy_thing
    lazy=True    descriptor: deploy-thing   key: __top__::deploy-thing
    ```

    Not unbounded growth — the write is idempotent — but staleness: after the
    job file is deleted and `refresh()` runs, `lazy=False` still reports
    `__top__::deploy_thing` while `get_jobs()` returns nothing. `refresh()`
    exists for exactly the long-lived consumers (TUI, MCP) that would see it.

    **D3 — discovery filters are ignored.** `exclude_patterns`, every
    `require_*`, and `DiscoveryConfig.pre_filter` have no effect.

    **D4 — …except partially.** With the guard open *and* a filter set, the
    provider half does filter (3 imports rather than 4, against `lazy=True`'s 1)
    but its descriptors are discarded by the `already_registered` dedupe. The
    filter changes which modules are imported and not which jobs exist — so the
    symptom depends on whether an unrelated second provider happens to exist.

    **Reach — narrower than first recorded.** `lazy` is a `JobSources` field and
    nothing else. All three `JobSources(...)` in `_cli` hardcode `lazy=True`
    (`main.py:509`, `:1210`, `:1330`); there is no flag, config key or env var,
    so the CLI's eight discovery flags only ever reach the *correct* path. And
    `app/core.py:169` is the sole assignment of `_discovery_config` in the tree
    — nothing merges `[tool.functualize.discovery]` into a library app. So
    D1/D2 need `lazy=False` alone; D3/D4 need `lazy=False` **and** a hand-passed
    `DiscoveryConfig`. **No `func` invocation can reach any of them.**

    **Why it is parked rather than fixed.** The obvious fix — route the eager
    branch through the provider — would delete the only place #32 below is
    caught, trading a CLI-invisible bug for the loss of a real diagnostic. It
    also has a second edge: `resolve_all()` raises on duplicate names across
    providers and the caller catches it and `return`s, so making eager purely
    pipeline-driven turns a name collision from "partial registration" into "no
    jobs at all". Both are solvable; neither is solved. Decide #32 first.


31. **`ModulePreFilter` ships as `should_import`, not `accepts` — RESOLVED
    2026-09-07, see [ADR-017](../contributor/adr/017-module-pre-filter-signature.md).**
    Decision: keep `should_import(source_file)`, reject `accepts(path, source)`.

    The sketch bundled a rename with a signature change, and they have opposite
    answers. `source` eliminates the redundant *reads* (0.6–7% of the measured
    cost) and leaves the redundant *parses* (27–91%) untouched, and an eager
    `source` would force every candidate to be read before any filter runs —
    inverting the cheapest-first ordering and making a filename rejection
    20–200× more expensive. The name keeps the `should_register` /
    `should_import` symmetry and names the consequence that matters: returning
    `True` runs a module's import-time side effects.

    The original finding follows.

    **`ModulePreFilter` ships as `should_import`, not `accepts`.** `third-party-host-seams`/`contracts.md` §S1
    sketches the promoted Protocol as `accepts(self, path: Path, source: str)
    -> bool`. What shipped is `should_import(self, source_file: Path) -> bool`.

    The implementation followed the code rather than the contract, deliberately
    and on the contract's own reasoning: §S1 says this seam *"promotes the
    existing shape rather than inventing one"*, and the existing shape is
    `should_import(source_file)` — the method all thirteen built-in filters in
    `_primitives/pre_filter.py` implement and every call site in discovery
    invokes. Shipping `accepts` would have meant either renaming thirteen
    filters and their call sites, or publishing a public method name that
    disagrees with every internal one.

    The `source` parameter is also absent: filters read the file themselves
    (and the AST ones parse it), so a caller-supplied `source` string would be
    a second, possibly-stale copy of what the filter is about to read.

    This is now the public surface, exported from `functualize.plugin` and
    documented in `docs/guides/jobs-discovery.md`. Renaming it later is a
    breaking change, so it is flagged here rather than left as an unremarked
    difference between the spec and the code. **No action needed if the shipped
    name is right; this exists so the choice is visible.**

32. **RESOLVED 2026-09-08 by `job-name-collisions`.** A job silently disappears
    when two functions normalize to the same name — on the *default* path.
    Found 2026-09-07 while auditing #30, and it is the only defect in that
    audit a `func` user can hit.

    Canonical identity lowercases and hyphenates, so `build_wheel` and
    `buildWheel` in one module both become `build-wheel`. The eager registry
    path detects that and raises. The provider path — which `lazy=True` uses,
    and `lazy=True` is what all three `JobSources(...)` in `_cli` hardcode —
    does not:

    ```
    build_wheel() + buildWheel() in one module

    lazy=False  ->  ValueError: Two jobs normalize to the same name 'build-wheel'
    lazy=True   ->  ['build-wheel']        # one job vanished, no diagnostic
    ```

    Measured on a cold boot in a fresh directory, so it is not a cache artifact.

    `_discovery/registry.py` carries the check and says exactly why it exists:
    *"Normalization can map two distinct functions onto one name … Without this
    the second silently replaces the first and one job vanishes with no
    diagnostic anywhere. Two functions cannot share an address, so this is an
    authoring error and says so."* That reasoning applies verbatim to the path
    that lacks it, and the path that lacks it is the one everybody runs.

    Note the *other* two registry-only behaviours turned out not to be losses,
    which is why this is the only entry: invalid `JOB_GROUP` warns and skips on
    **both** paths (verified by probe — a grep count suggested otherwise and was
    wrong), and `_config_validator` is dead code, never assigned anywhere in the
    tree.

    **Where the fix belongs.** `register_descriptors` (`_app/boot.py:1218`) is
    called by both boot paths, so putting the check there fixes `lazy=True` and
    simultaneously preserves the diagnostic the eager path already has — which
    is what unblocks #30, since routing eager through the provider would
    otherwise delete it. One change, two entries closed.

    Not done: the maintainer paused this work on 2026-09-07 to reassess
    priorities across all five defects rather than fix them in discovery order.

33. **`test_ui_stays_responsive_while_job_executes` was flaky on a loaded CI
    runner — FIXED 2026-09-07.** Two failures in three runs on PR #29, on
    Python 3.11: once with `got 0 polls`, once with `got 3 polls`, both against
    an idle ceiling of 20 and a floor of 6, with a clean pass in between on an
    unchanged tree.

    **Two causes, both measurement bugs rather than flakiness in the code
    under test.**

    *The window was not guaranteed to contain the job.* The test polled while
    `tui_app.workers` was non-empty, starting immediately after
    `action_execute()`. If the worker had not started, the loop never iterated
    and reported zero — the same observation a genuinely frozen loop produces,
    so the failure was indistinguishable from the defect the test exists to
    catch.

    The first repair waited for `_job_worker_running`, copying the pattern its
    neighbour `test_reentry_guard_ignores_second_trigger_while_running` uses.
    **That failed in CI too**, with *"the job worker never reached RUNNING"* —
    because the deadline for reaching RUNNING was `BLOCK_SECONDS`, i.e. a guess
    about how fast the machine starts a thread. That is precisely the class of
    assertion `tests/_responsiveness.py` was written to get away from, and
    swapping one arbitrary constant for another would have repeated it.

    The fix that held takes the signal from the job itself: `slow_job` sets a
    `threading.Event` as its first statement, and the test waits on that with a
    deliberately generous 10s startup budget. Worker state is never consulted.
    A job that never begins fails loudly; a job that begins late costs only
    startup time and does not distort the measurement, because the window is
    timed from the event.

    *The floor was compared against the wrong denominator.* `idle_polls` is
    measured over the full `BLOCK_SECONDS`, but the window actually polled
    starts when the worker is running and ends when it finishes — shorter, by a
    margin that varies with how quickly the machine got the thread going.
    Comparing a short window's count against a full window's ceiling asks the
    loop for more work in less time, which is how a responsive run reported 3
    polls against a floor of 6. The ceiling is now scaled by the observed
    elapsed time before `responsive_floor` is applied, so the comparison is
    between rates.

    **Verified not to be a weakening**, at both iterations. With the real defect
    reintroduced — the sync job called inline instead of through
    `run_worker(..., thread=True)` — the old and both new versions fail. The
    final one, at the current head, fails at the pre-check
    (`tests/_cli/test_job_execution_thread_worker.py:136`), not at the
    responsiveness assertion: the job body runs inline, so the start event is
    set and the job is done before the window can open — "the pre-migration
    block signature" — and the verdict names the missed window ("the
    measurement missed the job entirely"). The responsiveness assertion is
    exercised by a different control: a mid-window freeze — the window loop's
    tick sleep made synchronous across the measured window — which fails
    there ("the sync call is still blocking the event loop"). 5/5 clean runs
    locally.

    An earlier sabotage attempt (freezing the loop at dispatch while the thread
    also ran) passed against **both** versions — worth recording, because it
    means neither the old nor the new test covers a dispatch-time freeze that
    overlaps the job's own duration. That gap predates this fix and is not
    closed by it.

    Two sibling tests share the un-scaled comparison —
    `tests/_cli/test_display_refresh_thread_worker.py` and
    `tests/tui_audit/test_blocking_worker.py`. Neither is currently failing, so
    both were left alone; if either starts flaking, this is the reason.

    The original finding follows.

    Observed 2026-09-07 on PR #29: `test-fast` failed on Python 3.11
    with `got 0 polls ... against an idle ceiling of 20 (floor 6)`, then
    **passed on a re-run of the same commit**, with no code change between.
    The previous CI run had passed on a tree differing only in two unrelated
    test files, and it passes 3/3 locally.

    `tests/_cli/test_job_execution_thread_worker.py:87`. The test blocks a job
    for `BLOCK_SECONDS = 0.4` and polls the event loop every
    `TICK_INTERVAL = 0.02`, requiring a floor derived from an idle measurement
    taken on the same machine moments earlier — so it is already
    self-calibrating, and calibration is not what fails.

    **The failure mode is not the one the message names.** `ticks == 0` means
    the `while tui_app.workers and ...` loop never iterated *even once*, i.e.
    `tui_app.workers` was already falsy when the poll loop was reached. That is
    a race between the worker starting and the polling beginning, not the
    "sync call is still blocking the event loop" the assertion reports. A
    genuinely blocked loop would still tick at least once before the deadline.

    Not "fixed" by widening the tolerance: the property it guards is real and
    load-bearing (a sync job must not freeze the TUI, the defect the
    thread-worker migration exists to close), and a weakened assertion would
    stop catching it. The right repair is to make the test wait until the
    worker is observably running before it starts counting, so the measurement
    cannot begin after the work has finished. **Done, plus the rate scaling the
    second failure mode needed — see the head of this entry.**

    **Third occurrence (2026-11-01) — the wait above outlasted the job.** The
    `job_started` wait was the right signal but used `pilot.pause()` as its
    transport, and `pause(delay=None)` is `await wait_for_idle(0)`
    (`textual/pilot.py`), which under load runs to its one-second cap
    (`textual/_wait.py`) — 2.5x the entire 0.4s job. The test resumed after
    the job had finished: `got 0 polls ... elapsed 0.000s` on `01b3527f`
    (passed on re-run) and `64ac36ad` (3.13 leg `got 1 polls`; 3.12 re-run
    `got 0 polls`) — the window opened on the
    job's tail or not at all, and the assertion reported a blocked loop that
    never happened. Closed by rebuilding the window around the job: it opens
    on `job_started` polled with plain `asyncio.sleep` ticks (no idle
    heuristic on the critical path), closes on the job worker's liveness
    (`_job_worker_running`, not the shared `tui_app.workers` set, whose
    emptiness cannot distinguish "never started" from "already finished"),
    and a window that missed the job — worker already finished at open, or
    spanning less than half the job's own runtime — fails with its own
    wording per path ("the measurement missed the job entirely" when the
    worker was already finished at open; "a missed window, not a blocked
    event loop" when the window spanned less than half the job), never the
    responsiveness verdict. `BLOCK_SECONDS`, `TICK_INTERVAL` and the
    `tests/_responsiveness.py` calibration are untouched. Run evidence (20
    consecutive passes under load; negative control with a synchronous sleep
    on the loop still failing the responsiveness assertion) is with the pull
    request.

34. **The pre-filter stack parses each candidate file three to four times.**
    Measured while deciding ADR-017; recorded because the cost is real even
    though the protocol change proposed for it was the wrong fix.

    Seven of the thirteen built-in filters each do their own `read_text()` +
    `ast.parse()`, and the baseline stack — `AnyOf(AST, DisplayClass,
    GroupOptions)` at position 5 plus `AnyOf(Default, GroupOptions)` at
    position 2 — reaches the same file three or four times with no filter
    configured at all.

    | | small job file (905 B) | `_cli/builtins.py` (85 KB) |
    |---|---|---|
    | three filters, as shipped | 568.6 µs | 52,347 µs |
    | of which redundant reads | 39.7 µs — 7.0% | 303 µs — 0.6% |
    | of which redundant parses | 151 µs — **26.6%** | 47,473 µs — **90.7%** |

    **The fix is a parse memoized per `(path, mtime)`, not a protocol change.**
    Keyed that way it is correct across a `refresh()` (the file changes, the key
    changes) and needs no signature change, so it costs nothing at the public
    seam ADR-017 just settled. `mtime` alone is the same validity tier the
    discovery cache already trusts for its negative decisions, so it introduces
    no new staleness assumption.

    Deliberately not done, for two reasons worth stating rather than leaving
    implicit:

    - **It is a cold-boot cost only.** `CachedDirectoryScanProvider._list_jobs`
      runs the filter only for `on_disk - cached_files`, and rejections persist
      as decisions keyed by mtime. A warm boot over an unchanged tree parses
      nothing. The 90.7% figure is the worst case on the largest file in the
      repository, on the one path that already accepts a multi-second budget.
    - **The memo needs an owner and a lifetime.** A module-level cache would
      outlive a `refresh()` and leak across `FunctualizeApp` instances in a
      long-lived process (TUI, MCP server) — the same shape as #30's phantom
      entries. Doing it properly means threading a per-scan cache through
      `build_pre_filter_from_config`, which is a design change rather than an
      optimization.

    Close this by adding that per-scan memo, or by deciding the cold-boot cost
    is acceptable and saying so.

35. **`build_click_params` still mixes filtering with emission, and the
    optional rule still has four implementations.** Both were presented as
    surviving smells of the change that first gave an optional job parameter a
    CLI flag, and the maintainer accepted them as follow-up work rather than
    work for that change (2026-11-14).

    `src/functualize/app/adapters/click_params.py:708` `build_click_params` is
    204 lines and decides both which parameters become Click options and how
    each one is emitted; the flag change added four lines to it. The filter
    half and the emit half stay interleaved, including the marker precedence
    and the negative-flag sibling handling.

    The optional rule exists in three spellings that are not drop-in
    replacements for each other, plus one verbatim copy:

    - `_config/job_config.py:246` `_unwrap_optional` →
      `(tp) -> tuple[Any, bool]`, re-exported as `unwrap_optional_type` at
      `app/utils.py:23`. Its flag is read by config classification
      (`_is_supported_type`, `job_config.py:334`), config coercion
      (`coerce_value`, `:394`) and the Click optional-bool check
      (`click_params.py:885`).
    - `_config/job_config.py:466` — a nested copy of the same function inside
      `validate_job_config_types`, read at `:490`.
    - `_discovery/providers.py:397` `_unwrap_optional` → `(annotation) -> Any`
      (discovery).
    - `_discovery/schema_extractor.py:225` `_unwrap_optional_annotation` →
      `(annotation) -> Any` (schema extraction).

    Unifying them has to settle the return shape first — the two discovery
    helpers return only the inner type, while config and the Click renderer
    read the optional flag — which is why that did not ride along with the CLI
    fix, and why no new copy was introduced.

    **Closes when** `build_click_params` is split into a filter half and an
    emit half with `tests/adapters/test_click_params_parity.py` and
    `tests/cli/test_optional_parameter_cli.py` unchanged and green, and the
    unwrappers are either unified on one signature or documented as
    deliberately different. Each half needs its own tests.

## Recently Completed (2026-10)

| Feature | Description |
|---------|-------------|
| class-based-jobs | `sdd/class-based-jobs`: **a job class's public methods are its jobs.** `@job` on a `pydantic.BaseModel` subclass makes each public instance method one job, `<group>.<method>`, discovered from a job directory, a `functualize.jobs` entry point naming the class, or a `StaticProvider` item — the hand-written binding plugin the subjects guide used to show is no longer needed. The decisions a later change must keep: the opt-in is the class's **own** `@job` and is not inherited, so every concrete class names its own group; an abstract class is never a job class, and an abstract class carrying `@job` is a discovery finding naming its unimplemented methods; methods are read along the MRO and the **nearest definition decides**, so an override that is a `property`/`staticmethod`/`classmethod` removes the inherited method and nothing else; the class's fields resolve the `GroupOptions` way — `[pg]`, `PG__HOST`, one vault entry `--group pg --field password` — not the way a function job's config model does (`[pg.start]`), and `builtin env`/`info --job` read the section the run reads; any name with a class-method claimant is refused to **every** claimant, inside one scan and across providers alike (exit `2`, both definitions and their real files named, the rest of the project runs), while plain-function collisions keep their survivor rule; a second `@job` on one target is a `ValueError`; `JOB_TAGS: ClassVar[tuple[str, ...]]` contributes tags without opting in. No invocation input was added: a class job runs as `func <group> <method>`, `Invoke` or `app.execute`, and records carry nothing new. The admission pre-filter also admits a public class carrying a `job` decorator, so a class whose methods are all inherited is imported; an entry point whose module source cannot be read keeps its lazy descriptor and reports a class at first use — the one accepted limitation. Cache format version 25. Guide `docs/guides/job-classes.md`; decision record [ADR-039](../contributor/adr/039-class-based-jobs.md). |

## Recently Completed (2026-09)

| Feature | Description |
|---------|-------------|
| workflow-persistence-atomic | `feat/sqlite-runtime-provider`: sqlite-runtime-provider waves 5–6 — **the walk's own scope IO moves onto the selected store**. Only a walk's *claim* used to travel the persistence port (`_engine/frontier.py:224`); its entry, renewal, release, step records, branches, position, status, `State` and event log still wrote the legacy `ScopeStore` — **46 `self._store.*` call sites**, in `_engine/frontier.py`, `_engine/workflow_walker.py` and `_engine/workflow_runner.py`. On a store that is not the document backend the two paths never met: the claim landed in `workflow_scopes`, the release looked in legacy `documents`, found generation 0 / owner `nobody`, raised `StaleGenerationError`, and the walk stopped `SUPERSEDED` — so a workflow parked at a gate could not be finished, or picked up by another process, on the store it had selected. Six commands join the port (`StartWalk`, `RenewLease`, `ReleaseLease`, `RecordStep`, `RecordBranch`, `MoveScope`) and `CompleteStep` is widened to carry the step's outcome and markers, the first-time branch, position, status and the events; four the port already carried become the walk's only path rather than one of two (`ClaimWorkflow`, `StateBatch` for `State` inside a step, `SuspendAtGate`/`ConsumeInput`, `EventWriter.append`); and `WorkflowReader.step`/`.steps`/`.branch`/`.state` and `WorkflowView.graph_digest` are what it reads back, every one of them added to the conformance BASELINE so a store that implements the port and omits them is non-conformant rather than quietly partial. `tests/spec/test_the_walk_writes_only_through_the_port.py` is the enforcement: an `ast` sweep of every module under `_engine/` that allows **three functions** in `executor.py` and **one module** (`capabilities/state.py` — the non-walk `State`), each with its reason in the assertion message, and a second test that refuses an allowlist entry for a function that no longer exists. The relational store needs revision **`0002`** (`result_kind`, `result_type`, `effecting` on `workflow_steps`, forward-only and additive) so a step record keeps what the document records always kept. The operator surfaces (`list`, `show`, `cancel`, `reclaim`, and their MCP counterparts) read and write the same scopes the walk wrote, which is the maintainer's answer to the feature's open decision: move them onto the port, rather than refuse them on a store a user selected. Rationale in **ADR-033**; the command-by-command contract is the reference's §4. |
| sqlite-runtime-provider | `feat/sqlite-runtime-provider`: sqlite-runtime-provider — the relational runtime store, and the first store that is not the document backend. One config key selects it, `runtime_store.url` (read at boot step 6.5, `_app/store_selection.py`), so installing the plugin no longer changes where anything lives; `functualize-substrate-sqlite` **0.4.0** registers the `sqlite` scheme and `[plugin.substrate-sqlite] db_path` is gone. Revision `0001` (`_schema/0001_runtime_schema.sql`, frozen and checksummed) creates the fourteen §2 tables plus `runtime_cutover`, name for name, and `migrate()` refuses on a checksum mismatch, a gap, a ledger ahead of the code, runtime tables with no ledger and partial state; the same boot pass applies the relational retention statement. Three deliberate behaviour changes: boot **refuses** instead of falling back to documents (S-2); the `runtime_cutover` marker with provenances `documents` and `born-relational` (precedence G-1…G-4) decides whether a legacy database may open; the `functualize-sqlite-import` CLI is the only path in. The engine still writes legacy `documents['runs']`, so `tests/integration/test_substrate_durability.py`'s strict xfail stands, and H-3's observation limit is its own issue. Details below. |
| runtime-schema-migrations | `feat/runtime-schema-migrations`: runtime-schema-migrations — the four runtime state machines as data. Scope status was assigned at **thirteen production call sites across five modules** and validated in none; `_types/lifecycle.py` now holds `SCOPE`/`RUN`/`ATTEMPT`/`INPUT_REQUEST` (closed state sets, legal pairs, absorbing/evictable sets) as data with no logic, `_primitives/transitions.py` is the one refusal (`IllegalTransition`), and every stored writer calls it — `ScopeStore.set_scope_status` and `RunStore.close_run`, each reading the current value inside the batch it is already writing, plus `RunStore.open_run` on the creation edge, which checks the pair before it writes and so refuses without touching the file. Four transition pairs the table briefly needed are gone with the defect that produced them: a resumed walk left its parked status in place, so a walk that resumed and then finished wrote `COMPLETED` over a record that said `blocked`; every entry now stamps `running` (D2 = 1) and a gate resolved inline no longer parks a live walk. `_types/retention.py`'s `RetentionPolicy` replaces the three separate `500` caps. One behaviour loss is recorded rather than hidden: `completed` is evictable and `resume` accepts it, so an evicted scope's retry answers `workflow_not_found`. No public API change; the durable half landed in `contributor/reference/` because this tree is deleted at clearing. Details below. |
| vault-remote-redemption | `spec/vault-remote-redemption`: `func builtin vault share` / `redeem` / `show` — hand a working environment to a teammate, accountlessly, through the FuncCloud Vault (the wire and crypto contracts are frozen by the vault service and consumed here, never redefined). The EnvelopeV1 client is vendored into `functualize.app.vault_remote` (crypto + wire only), behaviour-faithful from the FuncCloud reference; the cross-language vector file is copied verbatim and sha256-pinned, and reproducing it byte-identically is the merge blocker. Local policy lives in the new `functualize.app.vault_handoff` and reaches the store only through `functualize.app.vault`. **Share** takes `--entry` selectors (`group`/`job`/`field`; a field-less `group=` takes its subtree), `--all`, or a checklist that starts empty, from the sender's active environment only; items are named by their `VaultIdentity` and the share is labelled `env:<environment>`. **Redeem** makes every check that can precede the burn first (project, a way to confirm, the share still live, the same environment, a vault key), then stores into the vault after a checklist with every new entry ticked, or with `-y` / `--only`; existing and `vault sync`-written entries start unticked and are replaced only when chosen (a synced one becomes direct, which `vault sync` then reports — ADR-023 §3). `--print-only` and `--dotenv` (0600, plain text) write the run-time variable names (`JOB_FIELD`, `SCOPE__FIELD`) and store nothing. A value the dotenv reader would substitute — it contains `${` — is refused: that entry is left out of the file, the rest are written, and the run exits 3 with `dotenv_interpolated`, after the one-time link is spent, so the remedy is a fresh share. Not checkable before the burn under wire v1: the link's own key and the bundle's contents — closing that needs a v2 wire format. Also on the branch: `FUNCTUALIZE_ENV=base` now addresses the shared slot (it stored a fourth environment), and `SecretsVault.supersede` / `vault_supersede_synced` / `vault_require_key`. Dropped along the way: `--set`, `--from-vault`, `--into-vault`/`--scope`, and the top-level `func vault` alias (vault commands stay under `func builtin vault`). CI runs against an in-process mock origin; a live tier behind `FUNC_VAULT_LIVE=1`. No new dependencies. Docs at `docs/cli/vault-share.md`; the decisions and rejected alternatives in ADR-045 (`contributor/adr/045-a-vault-share-carries-real-identities-checked-before-the-burn.md`); the feature spec was `.spec/features/vault-remote-redemption/` on the branch (cleared before merge). Full feature record (spec, contracts, plan, tasks) recoverable from PR #133. |
| substrate-capability-probe | `spike/substrate-capability-probe`: substrate-capability-probe's Wave 0 — `StoreProfile` was a set of assertions taken from vendor documentation, and this turned it into measurements before runtime-persistence-ports freezes the port. Ten fields across **eight columns** — the seven candidate backends plus Supabase Postgres — published at [`contributor/reference/substrate-capability-matrix.md`](../contributor/reference/substrate-capability-matrix.md): 80 cells, **76 measured** and **4 explicitly `NOT MEASURED` with their reasons**, all four in D1's column, whose evidence row states the split rather than stamping the column as measured. No `src/` or `plugins/` change at all — the diff to `master` is a probe suite under `tests/substrate_probe/`, one reference document, the durable-half rows it migrated (`CHANGELOG.md` and this file), and `.env.example`. The branch also carries one separately authored commit that is **not** this spike's work: `8300682`, the member's `ci:` governance change adding the `research-artifacts-cleared` gate, riding here with its landing decision still open. **All three open questions are answered**, each in its own section rather than inferred from a neighbouring column: Q1 — R2's conditional `PutObject` is atomic (one of eight writers won); Q2 — D1's REST latency is a measured distribution (plan against the p95, 516 ms); Q3 — retired at planning time, with a regression guard for the property. *(Corrected 2026-09-23 after the credentialed waves: this row previously said seven backends, 40 measured of 80, and two questions unanswered — the detail section below had already outgrown all three.)* Details below. |
| runtime-persistence-ports | `feat/runtime-persistence-ports`: runtime-persistence-ports — the engine is constructed *with* a `RuntimeStore` and has no path to storage it was not given. Sixteen tasks over eleven waves: the port vocabulary as values (`_types/persistence.py` — `StoreProfile`, 8 commands, 6 outcomes, 6 views, 10 protocols), the document backend that declares its real capability and refuses cross-aggregate atomicity, engine construction moved after configuration resolution, the walk claiming through the port with a lost claim as a *value* (`WalkOutcome.HELD`), and a cancel that now refuses rather than proceeding unclaimed. Four ADRs (025–028); the public API is unchanged. Merge gate at `93ecd18`: **11 103 passed / 1 601 skipped / 0 failed**. TD-1 and the durable reading are recorded below. |
| runtime-persistence-repair | `fix/runtime-persistence-defects`: four defects in the document stores, repaired before anything migrates them. A superseded runner was correctly refused on its *record* write and then overwrote the live holder's job state; two runners claiming one scope at the same instant could both be told they won; a storage plugin that could not open left the engine running on the filesystem substrate the operator had explicitly not chosen; and the TUI's `!` history wrote a backend the CLI never read. Claims are now compare-and-swap on both documents, every `rc.state` write is fenced through one seam, a failed substrate install fails boot, and `Stored.revision` is an opaque token. Cross-document atomicity is deliberately absent — it is runtime-persistence-ports's `RuntimeTransaction`. Details below. |
| local-vault-access | `feat/local-vault-access`: the encrypted vault was a cache for values fetched from a remote provider; it is now also somewhere to put one secret you already have. `func builtin vault init / put / inspect / remove`, the same lifecycle as public API in `functualize.app.vault`, and an ordinary `classic()` app reads a vault its project has. Store format gains provenance columns and upgrades in place; `keyring` becomes the `functualize[keychain]` extra. Three behavioural changes, all in [ADR-023](../contributor/adr/023-local-vault-access.md): a stored entry that cannot be opened refuses the run instead of falling through, one vault key per user rather than per project, and nullable provenance fields in `vault list --json`. See `.spec/features/local-vault-access/` on the branch (cleared before merge). |
| mcp-server-fixes | `fix/mcp-server-fixes`: `func mcp serve` crashed on grouped jobs with parameters — the plugin compiled `async def {dotted_job_name}(...)` via `exec`, a SyntaxError that killed registration (found live by the NOOA integration probe; verified against 0.2.3 and still present on master). Fix: codegen under a sanitized identifier, dotted name restored on the function object; descriptions attach as `__doc__` instead of being interpolated into source (a `'''` in a docstring broke compilation the same way). Server boots no longer run FastMCP's PyPI update check or print its banner unless `FASTMCP_*` env vars opt back in. `fastmcp` dependency bounded to `<5`. Regression net: unit + registration tests, a live subprocess stdio capability test, and a `grouped_tools` example with its own serve harness. Full plugin + examples suites green; ruff clean. See `.spec/features/mcp-server-fixes/` on the branch (cleared before merge). |

### The task-graph rule reaches the pull request (2026-09-27, `ci/spec-task-graph-gate`)

**A contract change merged with no task graph and no exemption — found after the
fact, and recorded here rather than amended away.** The post-merge review of
`fix/builtin-why-exit-codes` (PR #52, range `498a8a5..b36968d8`) found the range
changed ten files with no `.spec/features/**` anywhere in it. Three of the ten are
shipped code — `src/functualize/_app/impl.py`,
`src/functualize/_cli/builtins.py`, `src/functualize/_engine/explain.py` — and
`docs/guides/composition.md` carries the documented CLI contract the same range
changed (`func why` exits 0 on an answered verdict; the exit-4 claim retired).
`git ls-tree -r b36968d8` lists no `.spec/features/**`, and
`.claude/rules/spec-workflow.md` § *What is mechanically enforced* has required a
`tasks.md` carrying a wave graph for a change to those paths since the spec
workflow landed. The two commits that did the work (`87b390e`, `f8abb7d`) carried
none, and nothing failed.

**Why nothing failed.** The rule's only enforcement was
`.claude/hooks/spec_gate.py`, a `PreToolUse` hook — a property of one harness. It
fires for no other harness, and § *The shell boundary* excludes the shell from it
in writing. So the rule was a sentence with half a mechanism behind it, and the
uncovered half is the half that merges: a hook validates a worktree, and a merge
is a range of commits. `contributor/adr/010-spec-workflow-enforcement-point.md`
records the same shape of error one level up — prose was structurally unable to
carry this requirement — and this is its second instance, the first with a merged
change on the other side of it.

**What closes it.** `contract-diff-carries-task-graph` — workflow
`.github/workflows/spec-task-graph.yml`, script
`.github/scripts/verify_spec_task_graph.py` — refuses a pull request whose range
changes `src/functualize/**` or `plugins/**/src/**` without a
`.spec/features/*/tasks.md` carrying a parseable `## Task Dependency Graph` added
anywhere in that range. It extends § *What is mechanically enforced*, which
declared a rule with only the write-time half built: the CI counterpart imports
`is_gated` and `has_wave_graph` from the hook rather than restating them, so one
contract keeps one definition, and it reads the range rather than the worktree,
which is what makes the shell write of § *The shell boundary* visible to it. Run
against the range that got away, it reports the missing artifact and names the
three modules (`498a8a55634b..b36968d8`). The `.spec/features/` lifecycle is
untouched and so is the check that guards it: `spec-artifacts-cleared` refuses a
tree that still *keeps* the artifacts at merge, this refuses a branch whose
contract-bearing change never *had* them — two directions of one file. The job
reports on every PR and is **not yet a required context**; registering it
(ruleset `master`, context `contract-diff-carries-task-graph`) is a
repository-settings change, and until it lands the rule is watched rather than
enforced, as `research-artifacts-cleared` and `message-hygiene` were when they
landed.

**It adds no exemption, and none was available to add.** `.spec/EXEMPT` and the
`Spec-exempt:` line were removed on 2026-09-16 (`11d77f6`, with
`.spec/exemptions.log`, `bash_audit.py` and
`tests/harness/test_bash_audit_ledger.py`), and the token could not have covered a
branch in any case: it was honoured for one hour by file mtime inside a worktree,
which is not state a post-merge review can observe. The 2026-08 enforcement row
below still describes it ("Escape hatch is `.spec/EXEMPT`, logged to the committed
`.spec/exemptions.log`"), as does the comment on `.gitignore:20`; both are left in
place, because both are records of a past state and this entry is the correction.

**A consequence to read before cutting a release.** A mechanical version bump is a
contract-bearing change under this path rule: `9958bd0` (#48, 0.4.0) and
`a2f453d` (#27, 0.2.3) each changed `src/functualize/__init__.py` and no other
file under `src/`. A standalone `chore(release)` pull request is therefore refused
by the new check, while `AGENTS.md` § *Git discipline* and
`.agents/skills/release/SKILL.md` step 3 both already say the bump rides the
feature PR. Whether a cut is allowed its own PR without a graph is a member
decision, filed with the check rather than taken here; the check reports instead
of blocking until that lands.

### sqlite-runtime-provider

`feat/sqlite-runtime-provider`: sqlite-runtime-provider. Recorded here for the same reason as the two entries below —
`.spec/features/sqlite-runtime-provider/` is deleted as this branch's last commit, so the feature's
durable half is the reference's §2 and §7 (now landed) and this record.

**What landed.** A runtime store that is *selected* rather than installed. `runtime_store.url`
(`src/functualize/_app/store_selection.py`) is read at boot step 6.5, when the store is constructed and
before the engine is (ADR-027), so `functualize-substrate-sqlite` **0.4.0** registering the `sqlite`
scheme changes nothing on its own; `[plugin.substrate-sqlite] db_path` is gone, and a URL that names a
host is refused because SQLite is a local file. The store declares
`cross_aggregate_atomicity=True`, `fencing='cross-process'`, `versioned_migrations=True`,
`durable_outbox=True` and `multi_machine=False`. Revision `0001`
(`_schema/0001_runtime_schema.sql`, frozen and checksummed) creates the fourteen §2 tables plus
`runtime_cutover` under the reference's own names. `_migrations.py` applies it in one
`BEGIN IMMEDIATE` batch with its ledger row, and refuses on a checksum mismatch, a gap in the
sequence, a database ahead of the code, runtime tables with no ledger, and a partially applied
revision. The same boot pass applies the relational retention statement — `max_records=500`,
`evictable_only=True`, `max_age=None` — which is §6's target behaviour, not an eviction inside every
write. Relational writers cover `namespaces`, `runs`/`run_attempts`/`run_events`,
`workflow_scopes`/`workflow_steps`/`workflow_branches`/`scope_state`/`scope_events`,
`input_requests`/`input_candidates` and `outbox`; `artifact_refs` is DDL only. Fencing is per
statement rather than per store: every scope write carries the held generation
(`_transaction.py`'s `fence_sql` sub-selects `workflow_scopes.lease_generation`), which is the §5
predicate the reference had been holding open.

**What changed on purpose.** Boot **refuses** when a relational store is selected and the database
cannot serve (S-2) — there is no fallback to documents, because a silent fallback would leave half a
project's state in each backend. A legacy database opens only through an explicit cutover: the
`runtime_cutover` marker records a provenance of `documents` or `born-relational` (a database that
never held runtime documents is marked on creation), and precedence G-1…G-4 decides which row wins.
Importing is a separate CLI — `functualize-sqlite-import` (`--project`, `--db`, `--dry-run`, and
mutually exclusive `--resume`/`--rollback`) — so migration stays offline and the store's own boot path
never imports. `testing.conformance` gained the tier suite a store is measured by: a BASELINE tier
every store passes, higher tiers gated on the capability they need, so a store declaring a capability
`False` is neither run against it nor selected by a feature that needs it.

**The decision worth keeping.** Selection belongs to configuration and construction follows it
(ADR-027, exercised here by the first store that needed it), and a store that cannot keep a promise
declares it rather than approximating it. No `contributor/adr/031-*.md` was written: the decisions this
feature rests on are already recorded — ADR-022 (one seam), ADR-026 (module boundaries), ADR-027
(selection before construction), ADR-028 (storage is pluggable, execution is not) — and the rest is
contract, which is the reference's job.

**Verification at this wave.** At this branch's pre-deletion head the full suite is **12 157 passed /
1 630 skipped / 0 failed**; `ruff check` and `ruff format --check` are clean over
`src/ tests/ plugins/ examples/`; `mypy src/` is clean across 391 files; `lint-imports` reports
**7 kept, 0 broken**; and `mkdocs build --strict` builds. After the two deletion commits both artifact
gates are empty (`git ls-files .spec/features/`, `git ls-files contributor/architecture/research/`).

**Still open, none blocking.** The engine still writes legacy `documents['runs']` and scope records, so
`tests/integration/test_substrate_durability.py`'s strict xfail stands and the relational store is not
yet the only writer. H-3's atomicity observation limit — the tier reads the outcome through the ports,
so a commit split into batches whose leading batch writes no port-visible row is not observed — is its
own issue; H-7 (the fencing tier observes the outcome, not which guard held it) is reported
rather than gated. Two items the section below recorded as open move here: the generation arm is now
structural (above), and `INPUT_REQUEST` is still enforced by no stored writer — the relational writer
guards a request's `status` directly rather than calling `require_transition`. The outbox, the durable interaction slice, network stores and MCP
are out of scope.

**Corrective deviation from shape I-8.** The invariant was *"the SQLite work lives in the plugin and
`substrate.py`'s behaviour is unchanged"*, and contracts §6a leaned on the second half — *"the
substrate's own DDL creates `documents`, so the next statement is always valid; `substrate.py` stays
unchanged"*. Finding and fixing the at-rest defect (the two `CHANGELOG.md` `[Unreleased]` entries:
a connection outliving its owner, and the fold left to whoever closed last) required the opposite, so
`SQLiteSubstrate` now releases its connection when it dies, folds `-wal` at the end of a write that
changed a document and at the end of every outermost lock scope, and reports a fold that a reader
defers — a warning from the write path, plus the public retryable `checkpoint()` /
`SqliteCheckpointBusyError`. The deviation is exactly that behaviour change and nothing else: no
framework file changed, so the plugin boundary I-8 also states still holds. Its file-scope half was
already disclosed as falsified by S-1 (spec §2 ↔ plan *Findings* F-2, D-1); this is the half that
held until the defect contradicted it.

The alternative — breaking the store/reader ownership cycle in core so a substrate dies at refcount
time — was rejected: it moves `DocumentRuntimeStore`/`ScopeStore` lifetimes across ADR-022's
substrate/store boundary and expands the delta far past the defect. The plugin's write-path fold is
the settled design. A substrate in a reference cycle can still die at collection rather than at
refcount time; that lifetime is a stated limitation and does not carry the at-rest guarantee. A
concurrent transaction can defer the fold, which is warned on the write path and retryable through
`checkpoint()`. Recorded here because the feature's durable half is this record and the reference
(no ADR of its own — see *The decision worth keeping* above). No later step is claimed or pending.

### workflow-persistence-atomic

`feat/sqlite-runtime-provider`: sqlite-runtime-provider waves 5–6. Recorded here for the same reason as the entry above —
`.spec/features/workflow-persistence-atomic/` is deleted as this branch's last commit, so the feature's
durable half is ADR-033, the reference's §4, and this record.

**What landed.** A walk no longer writes its own scope anywhere but the selected store. `StartWalk`,
`RenewLease`, `ReleaseLease`, `RecordStep`, `RecordBranch`, `MoveScope` and a widened `CompleteStep` —
which carries the step's outcome and markers, the first-time branch, position, status and the events in
one command — are issued as `tx.workflows.*` inside `RuntimeStore.transaction()`, one command per
transaction, each carrying the held generation. The claim, `StateBatch` for `State` set inside a step,
the gate request and its answer, and the walk log were already on the port and are now the walk's only
path rather than one of two. The walk reads back through `WorkflowReader.step`/`.steps`/`.branch`/
`.state` and `WorkflowView.graph_digest`, and every added command and reader joined the conformance
BASELINE — so a store that implements the port and omits them is non-conformant rather than quietly
partial. `tests/spec/test_the_walk_writes_only_through_the_port.py` holds the line: an `ast` sweep of
every module under `_engine/` that refuses a `scope_store` import, a reach-through `.scopes`, a
`_scope_store(...)` call and a `ScopeStore`-only method name whose receiver is not the port, with three
`executor.py` functions and `capabilities/state.py` allowlisted, each with its reason in the assertion
message, and a second test that refuses an allowlist entry for a function that no longer exists.

**What changed on purpose.** On `runtime_store.url = "sqlite:"` a walk used to stop `SUPERSEDED`: the
claim was relational, the release was not, so the release read generation 0 / owner `nobody` from the
legacy document record and raised `StaleGenerationError`. A workflow parked at a gate now resumes in
another process, from another directory, and runs to its end;
`tests/integration/test_substrate_durability.py`'s strict xfail is deleted and the case passes. The
operators (`func builtin workflow list`, `show`, `cancel`, `reclaim`, and their MCP counterparts) read
and write the relational scopes when a relational store is selected, which is the maintainer's answer to
the feature's open decision — move them onto the port rather than refuse them on a store a user chose.
Revision `0002` (`0002_step_record_metadata.sql`) adds `result_kind`, `result_type` and `effecting` to
`workflow_steps`, forward-only and additive, applied at boot, so a step record keeps what the document
records always kept. With nothing configured, a document-store project writes the same files it wrote
before.

**The decision worth keeping.** One authority per scope fact — the rule ADR-022 records for storage and
ADR-025 for the transition. Leaving the walk's steps, branches and position on the legacy records while
its claim lived in `workflow_scopes` gave one scope two authorities, and a store-aware layer over the
port to hide that is the seam ADR-026 refused. ADR-033 records the decision with the boundary this work
did not cross: the `State` a job run outside a walk keeps, and `executor.py`'s close of such a run's
scope, stay on the legacy store; `ScopeStore` stays exported from `functualize.app.utils`; and gate
evidence, the outbox dispatcher, network stores and workspace persistence are later slices.

**Verification at this wave.** `pytest tests/spec/test_the_walk_writes_only_through_the_port.py` (2
tests) and `tests/conformance` (44) are green, and `tests/integration/test_substrate_durability.py
--run-slow` is green with 5 tests, the resumed-parked-walk case among them. The same head carries CI's
full matrix — lint, lint-imports, typecheck, test-fast, the three `test-full` legs, examples,
plugin-mcp, clean-clone-examples, doc-verify and docs-build — and both artifact gates go green only
after the deletion commit.

**Still open, none blocking.** The engine still keeps non-walk state in the legacy records: the `State`
of a job run outside a walk, run and attempt records, shell history and the freshness ledger. `State`
written inside a step now carries the walk's generation, so a superseded walk's state write lands
nowhere instead of on the live scope, and the rest of the engine's records stay where the store record
above describes them.

### runtime-schema-migrations

`feat/runtime-schema-migrations`: runtime-schema-migrations. Recorded here for the same reason as the ports entry below —
`.spec/features/runtime-schema-migrations/` is deleted at this package's clearing step, and the
feature trees of the packages this one adopted its tables from are already gone.

**What landed.** Scope status was assigned at **thirteen production call sites across five modules**
(four through `DocumentRuntimeStore`, nine direct) in **five vocabularies**, and validated at none of
them. That measurement is the package. `_types/lifecycle.py` holds the four machines as data — a
closed state set, the legal `(current, target)` pairs, and per-machine `absorbing`/`evictable` sets —
with no logic, so the run machine *adopts* `RunStatus` from `_types/enums.py` rather than redefining
it, and the three stored vocabularies are `StrEnum`s whose member **is** the text on disk.
`_primitives/transitions.py` is the one refusal — `require_transition` raising `IllegalTransition` —
and it is called at every writer that stores a status: `ScopeStore.set_scope_status` (`SCOPE`) and
`RunStore.close_run` (`RUN`), each reading the current value inside the batch it is already writing,
and `RunStore.open_run` for the run's creation edge, which checks the pair against `None` before it
writes. Each store has exactly one call except the run store's two, and `_types/persistence.py` is
unchanged at 700 lines.
`_types/retention.py`'s `RetentionPolicy(max_records=500, evictable_only=True, max_age=None)`
replaces the three `500` constants the scope ring, the per-scope event ring and the run log each
spelled for themselves; `EVENTS_PER_RUN_LIMIT` stays a constant `200`, because it is a depth rather
than a record count, so `max_records` reaches it only through the per-scope ring.

**Two behaviour changes, and the defect behind the first.** *Every entry into a walk stamps
`running`* (D2 = 1): the resumed branch of `FrontierWalk.start` used to leave the parked status in
place, so a walk that resumed and then finished wrote `COMPLETED` over a record that still said
`blocked`. Four transition pairs existed only as traces of that (`blocked → completed/failed`,
`failed → completed/blocked`) and are gone. *A gate the walk resolves inline no longer stamps
`BLOCKED`*: its slot goes through `record_gate`, so a live walk stops parking its own scope on its way
past — the second producer of `blocked → completed`, found by record-mode probing rather than by
reading. D1 = A is kept: a finished scope can be re-run, so `failed → running` and
`completed → running` stay legal, marked `# TRANSITIONAL(workflow-persistence-atomic)`; "terminal" is
split for scopes into **absorbing** = `{cancelled}` and **evictable** = `{completed, failed,
cancelled}`, and never used as a scope's word.

**D3 = B, and what stayed.** The relational tables, the migration runner (revision `0001`) and the
relational retention statement are `sqlite-runtime-provider`'s; this package kept the DDL and
migration *contract* — now §2 and §7 of the reference document — and the machines the DDL has to
match. One consequence is recorded rather than hidden: `completed` is evictable and `resume` accepts
a completed scope, so a project that evicts one loses the retry with it — `workflow_not_found`, the
same answer a scope that never existed gets.

**Where the durable reading lives:**

- [`contributor/reference/runtime-persistence-data-model.md`](../contributor/reference/runtime-persistence-data-model.md)
  — §1's four machines as the rule rather than the target (exhaustive pair tables, the four removed
  edges and their producers, the absorbing/evictable split, the derived statuses), §2's DDL contract,
  §6's retention policy and §7's migration discipline. It names the research study it was migrated
  from in words; that tree is deleted with the feature trees.
- [`contributor/reference/workflow-walker.md`](../contributor/reference/workflow-walker.md) §4 — a
  resumed walk says `running`, and what `list_scopes` / `advanceable_scopes` show because of it.
- [`contributor/architecture/dependency-graph.md`](../contributor/architecture/dependency-graph.md) —
  the lifecycle vocabulary's three modules, and why the refusal lives in `_primitives/` rather than
  `_types/` (ADR-026).

**Verification at this wave.** `tests/spec` **161 passed** (unchanged by this wave's tick — T8 has no
counted gate), and **172 passed** for `tests/spec` + `tests/test_contributor_docs.py` re-run after the
last edit to this file; the full suite, on the source and document edits, **11 301 passed / 1 621
skipped / 0 failed**; `ruff check` and `ruff format --check` clean, `mypy src/` clean,
`lint-imports` **7 kept, 0 broken**.

**Still open, none blocking.** The lease predicate that makes the generation arm structural is the
relational tables' (sqlite-runtime-provider). Collapsing `frontier.py`'s two entry stamps into one is refused on
purpose — one is an entry a `run_step` can witness and the other is not. Typing the port's
`status: str` fields with the lifecycle types is its own parked ticket. The document backend still
derives an input request's status instead of storing one, so `INPUT_REQUEST` is enforced where the
relational writer lands. And the port's own scope-status writers in `_primitives/document_store.py`
still have no production caller — the walk writes through `ScopeStore` — so the four status writers
there are vocabulary ahead of their caller.

### substrate-capability-probe

`spike/substrate-capability-probe`: substrate-capability-probe. A spike — the deliverable is measurements, not a
substrate. Recorded here because `.spec/features/substrate-capability-probe/` is deleted before
merge and would otherwise take all of this with it.

**The premise, measured rather than assumed: `StoreProfile` does not exist in this codebase.**
`rg -n "StoreProfile" src/ plugins/ tests/` returned **0** at planning time. runtime-persistence-ports has since frozen
it as `StoreProfile` in `src/functualize/_types/persistence.py` (ADR-028). That settles the boundary
question the whole ticket turns on: there is no remote substrate to measure *through*, so the probe measures
each backend **directly, through that backend's own client**, and reports what a future
`StoreProfile` would have to say. A probe routed through our adapter would measure the adapter,
which is how a spike quietly becomes the implementation of the next ticket.

The rule that keeps it honest is one command — only `tier_a.py` may import from `functualize`:

```bash
rg -n "^(from|import) functualize" tests/substrate_probe/ | rg -v "^tests/substrate_probe/tier_a.py"
# must be empty
```

`tier_a.py` is the deliberate exception: for the JSON filesystem and local SQLite the shipping
substrate *is* the backend under test, which is what makes a `measured (real service)` row
obtainable on a host with no cloud account at all.

**Four evidence levels, and no fifth may be minted.** `measured (real service)` |
`measured (emulator)` | `measured (fake)` | `NOT MEASURED`. Two consequences worth keeping:

- **An emulator row may never back a shipped field.** It is evidence about the stand-in. AWS S3
  and AWS DynamoDB were measured that way first and **re-measured against the real services on
  2026-09-23** (a dedicated probe account, `us-east-1`), so all four measured columns now carry
  `measured (real service)` and no column carries emulator evidence. The level is kept and kept
  defined: the emulator path is still reproducible through `AWS_ENDPOINT_URL`, and the next
  backend measured through one inherits the rule. Turso/libSQL, Cloudflare R2, Supabase
  Postgres and Cloudflare D1 joined them later on 2026-09-23, so **all eight columns carry
  measured cells** — D1's is the one mixed column, six of ten measured and four stated as
  unmeasured with their reasons.
- **A run that fits no level is refused, not filed under the nearest one.** The case this was
  decided for: an embedded libSQL database file is not Turso — the engine is genuinely libSQL so
  it is no fake, nothing is emulating so it is no emulator, and the service was never reached so
  it is emphatically not a real service. `tests/substrate_probe/tier_c.py` refuses to run without
  both a client and an account, and a test asserts no route through it reaches a measured cell
  otherwise. Adjudicated by the member's delegate 2026-09-22; a fourth level was proposed and
  declined.

**Shape: plain functions and frozen dataclasses, no base class.** A `ProbeBackend` ABC was
considered and rejected as a blocker rather than a preference — a shared base can only promise
what all eight backends do, which re-creates the intersection contract ADR-022 exists to forbid
(and `.spec/CONSTITUTION.md` lists ABC-for-ports under *Forbidden Patterns*). A backend is a
handful of functions returning `Answer`s; `harness.py` fills whatever a backend did not answer
with `NOT MEASURED`, so a blank cell and an unmeasured one cannot look the same.

**What the measurements changed.** The two shipping backends differ on exactly the two rows the
port exists to distinguish: local SQLite commits a state write and its outbox row as one unit or
neither, and the JSON filesystem does not. Against AWS, `TransactWriteItems` held under
contention — eight writers racing one conditional key while each carried a sibling write produced
**one** winner and **no** orphaned sibling — and a conditional `PutObject` serialised eight
concurrent creators down to one. DynamoDB's item cap was walked rather than quoted: 430 080 bytes
refused, 389 120 accepted immediately before it.

**Q1 is answered; Q2 remains open, and it cannot be closed by inference:**

- **Q1 — is Cloudflare R2's conditional `PutObject` atomic under concurrent writers?**
  **Answered 2026-09-23: yes, it is atomic.** Eight writers sent `PutObject` with
  `If-None-Match: *` for one absent key against R2 at once and **exactly one won**, the rest
  refused with `PreconditionFailed`; the survivor holds the winner's own bytes. The largest
  unknown the research identified, closed by its own measurement rather than by S3's adjacency —
  which is the mistake it invited, since R2 speaks S3's API and that says nothing about what
  collides inside a different vendor's engine. S3's own column was re-measured the same day and
  produced the same shape; the agreement is a finding about the two services, not the evidence.
- **Q2 — D1's absolute REST latency from a developer's machine.** **Answered 2026-09-23**:
  twenty-five timed `SELECT 1` round trips over stdlib `urllib.request` — deliberately no client
  library inside the measurement — give `min=230ms median=255ms p95=297ms max=326ms` on the run
  at the tip, and `p95=516ms` with a single 23 992 ms cold outlier on an earlier run of the same
  host. **Plan against the larger p95, 516 ms.** The vendor range was "50–500 ms", and at its
  top a 200-transition workflow that reads and writes per step spends over a minute in
  transport — the consequence runtime-persistence-ports designs around. D1's other measured answers: `BEGIN` was
  refused with `HTTP 400 code 7500`, so a transaction cannot be held open; and the 2 MB row cap
  was confirmed by a 4 194 304-byte write refused with 2 101 248 bytes accepted just before it.

**One thing the emulator could not have told anyone.** All twenty AWS values were identical
between floci 2.1.0 and AWS — a genuine endorsement of the emulator for these ten questions, and
not knowable in advance. What differed was latency: a round trip took **5 ms** against the
emulator and **105 ms** against AWS. The `remote` answer was right either way; its consequence —
what a read-modify-write loop pays per step — was out by twenty-fold, which is the difference
between one second and twenty-one across a 200-transition workflow. An emulator cannot measure
latency, and agreement on the other nine rows would never have revealed it.

**Q3 is answered and guarded.** Nothing in Python orders a revision or does arithmetic on one;
runtime-persistence-defects landed `Revision = NewType("Revision", str)` and the only two census hits are SQL text
against the sqlite plugin's own `revision INTEGER` column, stringified at the Python boundary. The
probe added a regression guard rather than a measurement
(`tests/primitives/test_substrate.py::test_a_revision_is_an_opaque_token` plus a census companion),
so the property cannot silently un-land when the first remote substrate arrives.

**Tier C keeps two causes apart — and Turso has since been measured (2026-09-23).** The rule
stands: a column is unmeasured for two distinct reasons, credentials absent and client
**undeclared by any first-party package**, and they cost different things to fix. The dependency
decision was taken on 2026-09-23 and it was *not* to declare either client; both arrive through
an ephemeral `uv run --with` overlay, so a host can measure without the project depending on
them. Supabase has since been measured too, on its own credential; on a **bare** host both Tier
C columns still state both causes, because both still apply there.

**Turso is measured, and the client is the finding worth keeping.** The probe originally drove
`libsql-client` 0.3.1 (archived upstream). Against Turso Cloud it fails its Hrana WebSocket
handshake — `WSServerHandshakeError: 400` — **and retries forever**, so the column *hung* rather
than failing and a `timeout` killed the run. The same credentials worked through the maintained
`libsql` 0.1.11, which is why this is a **client** finding and never a service one: the service
answered and the token authorised. Two durable consequences: a hang produces no error to read, so
it invites precisely the wrong conclusion; and **a probe run must terminate** — every remote call
in `tier_c.py` is now bounded with no retry loop anywhere in it.

The migration re-derived rather than ported, and **one answer reversed**. `libsql` 0.1.11 is
`sqlite3`-shaped with no `batch()`, so the old reasoning — *the atomic unit is one batched
request, therefore a transaction cannot be held open* — was an inference from a client's surface
rather than a measurement of the service. Measured directly, Turso's `interactive_transaction` is
**yes**: `BEGIN` opens a unit, a read inside it feeds a Python decision, the write is visible in
the same unit, and a rollback restores the prior value. Cross-key atomicity holds through explicit
transactions, with one sharp edge recorded beside it — a failed statement does not roll the unit
back by itself, so the guarantee is the caller's to invoke. A `SELECT 1` round trip from a remote host
to `aws-us-west-2` took **615 ms**, six times S3's 105 ms from the same host.

**Where the matrix lives, and why not where the scaffold said.** The pre-loaded plan named
`contributor/architecture/research/substrate-capability-matrix.md`. Nothing under
`contributor/architecture/research/**` may reach `master` under the standing merge rule, and
unlike `.spec/features/**` that tree has **no** CI gate to catch the mistake — publishing there
would have left the initiative's only measured artifact unmergeable. It lands in
`contributor/reference/` instead, which is the convention for a durable, citable reference, and
the later runtime-persistence features must be able to cite it from `master`.

**Reproducing it.** `uv run pytest -q tests/substrate_probe/` needs nothing — no network, no
Docker, no credentials — and must stay green. The six credentialed columns (AWS S3, AWS
DynamoDB, R2, Turso, Supabase, D1) each need their own credential and command; their
provenance, the least-privilege IAM grant and two things to know before re-running them are in the
matrix's *Provenance* section. The emulator path still works and needs the endpoint named
explicitly, because the probe will not adopt whatever happens to hold a local port:

```bash
docker run -d --name floci -p 4566:4566 floci/floci:latest
AWS_ENDPOINT_URL=http://localhost:4566 uv run pytest -q tests/substrate_probe/dynamodb.py tests/substrate_probe/s3.py
```

### runtime-persistence-ports

`feat/runtime-persistence-ports`: runtime-persistence-ports. Recorded here because `.spec/features/runtime-persistence-ports/`
is deleted before merge and would otherwise take the port vocabulary, TD-1 and this wave's own
reasoning with it — the ADRs keep the decisions, not the record of what was measured.

**What landed.** The engine is constructed *with* a store and has no path to storage it was not
given. `_types/persistence.py` is the whole contract as values — `StoreProfile`, **8** commands,
**6** outcomes, **6** views, **10** `@runtime_checkable` protocols, zero logic. `StoreProfile`'s
twelve members are two labels and ten *measured* capabilities, declared rather than probed, and
boot **refuses rather than degrades** when a feature needs what the selected store cannot promise
(`RuntimeStoreCapabilityError`). `DocumentRuntimeStore` (`_primitives/document_store.py`) wraps the
three document stores this page describes, states their real capability — `multi_process=False`,
`durable_outbox=False`, `cross_aggregate_atomicity=False` — and **refuses** a cross-aggregate
transaction (`CrossAggregateRefusedError`) rather than pretending to roll one back. Engine
construction moved after configuration resolution: boot step 6.5 selects and prepares a store, then
builds the engine with `build_engine(host, *, runtime_store, substrate)` (ADR-027). The walk claims
through the port (`_engine/frontier.py:206` → `_engine/workflow_walker.py:346`), and a claim it
loses is a **value**, not an exception: `WalkOutcome.HELD` carries the holder and the held
generation in `error`, and the cancel refuses rather than proceeding unclaimed. **The public API is
unchanged** — and `docs/guides/workflows.md:386` still names the private
`functualize._types.protocols.StoreSubstrate`, a surviving defect this wave did not fix.

**TD-1 — the install moment (decided 2026-09-24, durable past the branch; its only written home was
this feature's `plan.md`).** A storage plugin *offers* its backend from its registration call
(`PluginHost.offer_substrate`, the port's twelfth member) and `_select_runtime_store` *asks* for it
after configuration resolves and before selection — ADR-027's "split selection from construction",
not a config event, because `invoke_config_event` swallows and storage has no safe default.
`install_substrate` and `offer_substrate` are both claims; two claims refuse with
`SubstrateInstallError` naming every claimant, never "first wins". Every storage door is loud: the
post-selection install refusal is a `SubstrateInstallError` (so `APP_READY` loops stop swallowing
it) and both registration loops re-raise it. `JsonFileSubstrate.for_project` resolves its directory
on first document access, which keeps `boot_static` at zero filesystem IO.

**Where the durable reading lives**, now that the feature tree goes away:

- [`contributor/reference/runtime-persistence-data-model.md`](../contributor/reference/runtime-persistence-data-model.md)
  — the data model: the command vocabulary, the per-scope documents, gates and resume, the
  conflict/claim/lease distinction, the limits, and BLOB adjacency. It carries the research study's
  content forward without linking into `contributor/architecture/research/**`, which never merges.
- [`contributor/reference/state-store.md`](../contributor/reference/state-store.md) §9 — the
  document store's profile field by field, including why `multi_process` is `False` when the
  capability matrix's filesystem column reads `yes · real`.
- [`contributor/reference/workflow-walker.md`](../contributor/reference/workflow-walker.md) §10 —
  what a `HELD` refusal is, what it deliberately does *not* say, and which verbs answer the question
  it leaves open.
- [`contributor/adr/026-persistence-ports-need-no-new-layer.md`](../contributor/adr/026-persistence-ports-need-no-new-layer.md)
  → *What would reopen this* — the home of the `_types/persistence.py` size trigger, since the plan
  document that held it is deleted.
- The four ADRs of the wave:
  [025 engine owns transition meaning](../contributor/adr/025-engine-owns-transition-meaning.md),
  [026 no new peer layer](../contributor/adr/026-persistence-ports-need-no-new-layer.md),
  [027 engine construction moves after config](../contributor/adr/027-engine-construction-moves-after-config.md),
  [028 storage is pluggable, execution is not](../contributor/adr/028-storage-is-pluggable-execution-is-not.md).

**Which of this is actually wired.** The recorders in `_engine/recording/` build commands and hold
no store: `run_recorder.py` (`started`/`finished`) and `workflow_recorder.py` (`claimed`,
`step_completed`, `suspended`, `resumed`). Only `claimed` has a production caller
(`_engine/frontier.py:206`); nothing in `src/` constructs `RunRecorder` yet, because the executor
still writes its own run records. The remaining callers arrive with the outbox work (runtime-outbox), which
is why `durable_outbox=False` is declared rather than apologised for.

**Six surviving smells, all accepted.** Each is argued in
`.spec/features/runtime-persistence-ports/plan.md` → *Surviving smells* (deleted with the branch),
each is absent from the constitution's *Forbidden Patterns*, and all but the last need no
maintainer review: **Middle Man** (`DocumentRuntimeStore` — closed by sqlite-runtime-provider's
`SqliteRuntimeStore`); **Large Class, module-scale** (`_types/persistence.py` — the trigger migrated
to ADR-026); **Speculative member** (`PluginHost.install_substrate`, recorded in its docstring);
**Duplicated query** (two upward walks for the project directory, pinned by
`tests/primitives/test_substrate_root_is_lazy.py`); **Temporary Field**
(`app._registering_plugin`); and **a refusal narrower than the message it replaced** — a `HELD`
report names the holder and the held generation but not the expiry, because `Conflict` carries no
expiry field while both the `LeaseHeldError` it replaced and the `Claimed` value beside it do.
Closing that one is a port change, not this ticket's.

**Still open, none blocking.** **D-6** (`Attempt` as a first-class aggregate needs its own ADR
before anything renders it) and **D-9** (`StoreSubstrate` becoming public) remain the maintainer's.
Two smaller notes are recorded here because no artifact owned them: the **`EffectWriter.append`
rename** — three writer protocols name their single method `append` with three signatures
(`_types/persistence.py:556`, `:569`, `:586`), and the document backend's implementation of the
third raises `NotImplementedError` (`_primitives/document_store.py:786`) until an outbox exists,
which is honest but reads badly; and **`RuntimeStore.profile` is a mutable Protocol attribute**
(`_types/persistence.py:664`), which is invariant under structural typing — an implementer
annotates `StoreProfile` exactly, as `_primitives/document_store.py:1062` does — worth knowing
before a second implementer arrives.

### runtime-persistence-repair

`fix/runtime-persistence-defects`: runtime-persistence-defects's Wave 0 — the four defects above, repaired before
the later runtime-persistence features migrate these documents, because a corrupt source stays corrupt.

**Two decisions worth keeping.** Both were made by the member on 2026-09-22 and lived only in the
feature's `plan.md`, which the pre-merge cleanup deletes:

- **The failed-install repair is an error exemption, not a new boot step.** The research proposed
  moving substrate installation into a boot step that may raise; that carries runtime-persistence-ports's
  `RuntimeStoreFactory`/`StoreProfile` with it, so it was rejected for this ticket. The branch
  instead exempts `SubstrateInstallError` from the `APP_READY` swallow in **both** hook loops in
  `_app/boot.py`, and the SQLite plugin raises it from its own install path. What an `APP_READY`
  hook means for every other plugin is unchanged — and a test asserts exactly that, because the
  fix would otherwise have widened the hook contract to buy its own.
- **The fence is narrow: five write paths, not every method.** `set_state`, `delete_state`,
  `clear_state`, `state_batch` (entry *and* exit) and `discard_state` route through one
  `_fenced_state` seam; `get_state` and `state_snapshot` stay unfenced. This reverses a documented
  property — `_state_store`'s docstring promises "no read of `scopes.json`" — and the reversal is
  accepted on purpose: a stale runner overwriting live job state is a silent wrong answer, while
  unheld scopes (the CLI, a purge, a job outside a walk) still pay nothing.

**The design residue.** One seam per document — `_mutate` fences record writes, `_fenced_state`
fences state writes — because a per-method check fences eleven methods today and misses the
twelfth added next month. Two limits are stated in the code rather than assumed: `write(...,
expect=None)` is unconditional, so a never-written `scopes.json` cannot be compare-and-swapped
(the claim path is protected because `frontier` calls `ensure_scope` before `claim_scope`), and the
CAS retry bound (`_WRITE_ATTEMPTS = 8`) has only ever been exercised with two processes.
`WorkflowWalker.run()` catches `StaleGenerationError` around the whole walk, so a refusal inside a
walk surfaces as `SUPERSEDED` instead of at the `rc.state.set()` line — pre-existing T7 cancel
semantics, deliberately not translated.

**A standing merge rule, recorded here because it binds every later runtime-persistence branch**: nothing under
`.spec/features/**` or `contributor/architecture/research/**` may reach `master`. The first half is
enforced by `spec-artifacts-cleared`; the second is reported by `research-artifacts-cleared`, added
on this branch — `master` carried no gate for it at all, which is why the tree rode in
on `34455e5`.

### plugin-host-protocol

`feat/plugin-host-protocol`: plugins annotated the application `Any` in **40 of
44** parameters (91%), so nothing checked what a plugin reached for. Two shipped
plugins had reached past the facades into `app._di_registry`, and four `hasattr`
probes were permanently dead inside bare `except Exception: pass` — asking for
members (`app.resolve`, `app._tasks`, `app.resolve_model`) that are `False` on a
live app. Now `functualize.plugin.PluginHost`: a `@runtime_checkable` Protocol
of **11 members**, with five view protocols standing in for the facades.

**The decision worth keeping.** *The port lives in `_types/`, not next to the
facades it names.* `_app/host.py` was the obvious home and is wrong: `_types`
may not import `_app`, so `AdapterPlugin.__call__` — the framework's own front
door — could never have named the port, and the retype would have been
unreachable from the protocol that matters. Putting it in `_types/host.py` cost
five view protocols (the facades' concrete types are unnameable from that
layer) and bought a port the lifecycle protocols can actually declare.
`_types/protocols.py` was rejected too, at 882 lines and already diagnosed a
god module.

**Membership is measured, not remembered.** Members with ≥2 first-party plugin
clients, plus `hooks.on_ready` and the storage trio. `hook_registry` is
excluded because four of its seven methods *fire* lifecycle events — on the
port, any plugin could fire them. `event_bus` and `workflows` have **zero**
plugin clients. Both remain public on `FunctualizeApp`; a plugin that needs one
annotates the concrete app and says why (`contributor/guides/plugin-development.md`
→ *Observer Plugin*).

**Rules that outlive the feature:**

- **A retype with no static consumer is inert, and a green suite will not tell
  you.** `AdapterPlugin.__call__(app: PluginHost)` changes nothing on its own:
  reverted to `app: Any`, `uv run mypy` stays green on **all 364 files**,
  because the repository contains nothing that statically accepts an
  `AdapterPlugin` — its only consumer does a runtime `isinstance`, blind to
  signatures, and is called from tests only. The fixture
  `tests/spec/fixtures/adapters_against_the_port.py` is the missing consumer,
  and is what makes the declaration bite. Ask of any retype: *what would fail
  if I put it back?*
- **`isinstance` against a `@runtime_checkable` Protocol checks attribute
  presence, never signatures.** So conformance needs two tests, not one, and
  neither substitutes for the other.
- **An orphan scan lies about ported members** — new rule 16 in
  `contributor/guides/wiring-discipline.md`. Annotating a call site against a
  Protocol hides it from `find_referencing_symbols` on the concrete class, and
  it lies toward deleting reachable code.
- **`exclude_type_checking_imports = true` means import-linter cannot see a
  `TYPE_CHECKING` edge at all.** Measured: a live `_types → _app` deferred
  import leaves `lint-imports` reporting "7 kept, 0 broken". A layer rule that
  matters is enforced by a test that reads the import lines, not by the linter.
- **A reachability gate written at Plan time is a hypothesis, not a gate.** All
  **six** written for this feature were false when run: five named a test that
  did not cover the seam and whose sabotage passed, and twice the seam had no
  caller anywhere in the tree. Six greps also could not reach their stated
  target, and three counts were low because the path list omitted `examples/`.
  Write the gate at Plan time; **re-derive it at Execute time**, and never mark
  `[x]` on a gate that passed under sabotage.
- **`examples/` is part of the repository's call graph.** Three separate counts
  in this feature were wrong for leaving it out. It is pytest-collected, and a
  plugin under `examples/plugins/` is a real client.

**Known gaps, recorded not closed:** `MCPAdapterPlugin` claims `AdapterPlugin`
in its name, `adapter_type` and docstring but has neither `run` nor `shutdown`
(unchecked because `validate_adapter` is called from tests only);
`functualize-ai/_provider_discovery.py:205` still probes
`hasattr(app, "resolve_model")`, always `False`, so its `[ai]` section has never
been read there — fixing it changes behaviour; `functualize_ai/__init__.py`'s
lazy `__getattr__` table has no `TYPE_CHECKING` block, which is why
`ai-pydantic` sits at 47–48 mypy errors. All three are routed to
`.spec/features/plugin-taxonomy`, and **all three were closed by its PR-1**
(2026-09-18): `MCPAdapterPlugin` gained `run` and `shutdown` and the loader now
warns when any plugin declares `adapter_type` without satisfying the protocol;
the `[ai]` section is read for the first time, which is a behaviour change with
a CHANGELOG entry; and the `TYPE_CHECKING` block took `ai-pydantic` from 56
errors to 11. Separately, `scaffold add plugin` writes a
plugin where job discovery misreads it as a job (pre-existing, proven by
reverting the annotation). AC-18 asked for four adapters widened and two were:
`CliAdapter` reads `app.name` and `TuiAdapter` hands the app to
`launch_inline_tui`, neither on the port, and both core rather than plugins.

### plugin-taxonomy — PR-1 (2026-09-18)

`feat/plugin-host-protocol`: three entry-point groups were declared by shipped
distributions and read by **nothing**. `pip install functualize-state-sqlite`
registered a plugin into `functualize.state_providers`, no call site ever passed
that group to `entry_points()`, and the install succeeded while the plugin
loaded never. The only symptom was that nothing changed.

**The decision worth keeping.** *`functualize.<x>_providers` is a mechanism, not
a naming convention.* Such a group is scanned out of the `entry_point_group`
field of a live `DomainMetadata` published under `functualize.domains`. Exactly
two domain SDKs exist — `ai` and `tasks` — so a `_providers` group with no
domain behind it has no reader **by construction** and cannot be given one
without inventing the domain. Two successive spec revisions got this backwards:
revision 1 asked "cheap group or correct group?", revision 2 recommended
`functualize.substrate_providers` as "`IMPLEMENTATION` for free" — which would
have been exactly as dead as the group it replaced. Classifying a group and
loading it are different questions.

All three orphans went to `functualize.plugins`; `vault_key_providers` was
deleted rather than rehoused. `_primitives/entry_point_groups.py` now names the
seven groups core reads, and
`tests/spec/test_every_declared_group_has_a_reader.py` walks every shipped
manifest and fails **naming the file** when a declared group is neither in that
set nor a live domain's provider group.

**Making the plugins load exposed eight latent defects**, none reachable while
the plugins were inert. The two that would have hurt users:
`SQLiteStatePlugin._db_path` resolved from the cwd, and creating `.functualize/`
*is* the switch from standalone to project mode — so installing the plugin
promoted every directory you ran in and littered a database beside every loose
script. And five commands (`data show`, `data clear`, `run list`, `run show`,
`history`) built their stores from the filesystem while runs wrote to the
configured substrate, so `why` reported a project up to date while `data show`
reported *Fingerprints: 0* about the same project.

**The shape to watch.** Resolving storage from the cwd instead of asking the app
was found **six times** in this feature, and `store-substrate`/T7 had already
fixed a seventh (`builtin workflow`) in an earlier cycle. A seventh occurrence
deserves an ADR, not another one-off fix.

**`TaskDocument` was a middle man**, and deleting it closed three acceptance
criteria at once: `list()` fell from `1 + N` substrate reads to 1, mutations
became compare-and-swap with a bounded retry (the old code held a lock and wrote
with no `expect=`, which is safe only where `lock()` is real — the port
explicitly permits a no-op), and tasks stopped being JSON strings inside a JSON
document, so `data show` renders fields.

**Accepted in writing, and not fixed here:**

- **`functualize.plugins` classifies as `PluginKind.ADAPTER`**, so the substrate
  prints under *"ADAPTERS — add commands or a delivery surface"*, which is false
  for it. One config line decides both *loads* and *heading*; correctness won
  and the label was deferred. Maintainer decision, 2026-09-17.
- **The port cannot express "create if absent."** `write(expect=None)` is
  unconditional, so the *first* write to a fresh document cannot be
  compare-and-swapped. Pinned by a test that asserts the limitation rather than
  a guarantee. Carried to `sdd/substrate-conformance` as its Q2.
- **`tests/conftest.py` reaches into a plugin by filesystem path**, because a
  plain `uv sync` does not install workspace plugins. Paths updated, reach not
  removed.

**One acceptance criterion was mis-specified, and the E2E pass is what caught
it.** AC-7 read *"`func builtin data show` on a project with tasks renders task
titles, not escaped JSON"*. It cannot: `data show` reports five fixed stores —
freshness, scopes, scope state, runs, shell history — and never reads the
`tasks` document, before the feature or after. No command renders tasks;
`functualize-tasks` ships no CLI surface. The **defect** AC-7 was written
against is real and fixed — a task is now a nested mapping rather than a
`json.dumps` string inside a JSON value, proven by reading the SQLite document
directly — but the criterion named a door that does not exist. A gate should
name the storage shape, or name a command that would have to be written first.

**Process note — every reachability gate written during Plan was wrong when
run**, continuing the run recorded against `plugin-host-protocol`. T4's planned
sabotage scope was the wrong suite and nearly a false negative: `tests/plugins`
fails **1** with the group name typo'd while 687 pass, because they mock
`entry_points`. And an AC-5 concurrency test written during T7 **passed with
compare-and-swap removed** — its two writes were sequential and could never
collide. Write the sabotage before believing the test.

### local-vault-access

**The decision worth keeping.** *A stored entry is the intended value.*
Resolution is decided by **presence, not openability**: the vault holding
nothing for a key falls through as it always did, and the vault holding
something refuses when it cannot be opened. Falling past a stored value to an
environment variable hands the job a different secret than the one provisioned,
while the run reports success — the substitution ADR-016 exists to prevent,
reachable through the one door it left open. ADR-016 §7's fall-through is
unchanged for the case it was actually about: a *miss*.

**Rules that outlive the feature:**

- **A seam whose implementations disagree about scope has no scope.** The
  keychain key provider was project-scoped and the environment one user-scoped,
  so which applied depended on whether `$FUNCTUALIZE_VAULT_KEY` happened to be
  exported — non-interactive providers are consulted first. Exporting it once
  re-encrypted every project's store under the shared key, and unsetting it
  later stranded them all. Two guarantees that contradict each other are worth
  less than one.

- **Eligibility is what the system can deliver, not what it can name.**
  `job_input_schema` publishes `config_fields or parameters`, so a `Secret[str]`
  *parameter* appears in the published schema — while config resolution only
  ever walks `config_class.model_fields`. A path can be perfectly well-formed
  and structurally undeliverable; storing against one produces a secret that
  silently does nothing.

- **A refusal must reach the user as a line.** The vault refusal is raised
  during config resolution, outside the try that builds a `JobResult`, so it
  escaped to the process boundary as a ~20-frame traceback with exit 1 — every
  test green, because they assert the exception. This is the second time that
  has happened at this exact seam; `prelude_refusal`'s docstring already
  recorded the first, for the agent-step errors. **New error types raised below
  `engine.run()` need an arm there, and the way to find out is to run the CLI.**

- **An `Any` return annotation blinds the orphan scan.** `find_referencing_
  symbols` resolves call targets through return types, so `_open_store() -> Any`
  made `SecretsVault.delete` look like it had no production caller. The scan is
  a repo discipline; annotating concretely is what keeps it honest.

- **Write the migration test against the old schema written out in full.** A
  migration test whose "before" shape is generated by the new code drifts
  silently the moment the schema changes again, and asserts nothing about the
  upgrade it names.

**What sabotage caught that a green suite did not.** Three tests passed under
the very regression they claimed to cover: an upgrade guard whose removal
silently relabelled direct entries as provider-written (making them clobberable
by `sync`), a "validated before input is read" test that asserted only that no
file appeared, and a "without a rebuild" test that asserted only the version
stamp. All three were rewritten to fail under their own sabotage.


### workflow-continuation

Roadmap items 1–6 of the pi-workflows parity study, landed as `0.3.0`. The verbs
that drive a workflow now exist on every surface, and `--scope-id` is gone.

**The decision worth keeping.** *`answer` records. `resume` advances.* One
meaning each. Until this split, **every** verb called *resume* on every surface
was a deposit, and nothing anywhere advanced a blocked walk except re-invoking
the job process — which an agent driving the workflow over MCP cannot do. A
workflow could be inspected and answered by an agent and finished only by a
human at a terminal.

**Rules that outlive the feature:**

- **A capability that is "about the program" gets one spelling, reachable
  identically from every surface.** Which spelling can change — this feature
  deleted the fix that an earlier application of the same rule produced — but
  that there is exactly one does not. `contributor/architecture/surface-boundary.md`
  now carries the three-revision history as its worked example.
- **A verb that runs a job goes through the funnel, whatever surface it is on.**
  MCP enforced its gate-tool policy at `_execute_job`, "the one place a
  job-executing call cannot get past". Making the CLI's `resume` advance created
  a second such door, so the funnel and the policy moved into `app/`.
  A check a caller can skip by not calling it is not a permission.
- **…and the funnel's exemptions are as load-bearing as the funnel.** Passing
  the gate-tool policy to `resume` made every gate that declared `tools=[…]`
  refuse its own workflow — the walk that is the only way out of the block. The
  rule was already written down for the read tools; `resume` is the third member
  of that set.
- **One projection, plus a test that checks the callers against it.** Two
  projections of the same store existed in the same process and the poorer one
  faced humans. Lifting them into one function removes the drift; the test is
  what keeps it removed (`pitfalls.md` §6 — a registry nothing verifies is just
  another copy).
- **A parity test enumerates; it does not sample.** Both sets are derived from
  the live surfaces, so neither can grow a verb the other lacks without failing,
  and nobody has to remember to edit the test (`pitfalls.md` §19).
- **Ambiguity is listed, never guessed.** Zero candidates names the survey verb,
  one is used, several are listed and the call fails. Never "newest wins" —
  `blocked_at` resets on every re-block, so recency is not computable anyway.
- **A flag that may *create* state and one that may only *address* it are two
  flags.** `--scope-id` did both, so a typo silently became a blocked run under
  the typo. `--wf-run-id` may mint; `--wf-resume` may not.

**What writing the tests found that reading did not:**

1. The gate-policy-refuses-its-own-resume bug above.
2. `--reopen` could not address its own target: `resolve_gate` searched only
   *pending* gates, and an answered gate is by definition not pending.
3. The consumed-gate guard read a completed walk as "hasn't passed the gate",
   because a finished walk sets `position` back to `None`.
4. The parity test's own helper filtered parameters by *name* to skip variadics,
   and `call_gate_tool` has a real parameter named `args` — a false gap. A test
   that cries wolf is how a real gap later gets waved through.

**One roadmap item was withdrawn as false.** `04-mcp.md` §3 asked for per-job
tool descriptions to stop repeating examples "the schema already carries". The
schema carries no examples at all — `field_property` emits type, description,
default and enum, and `FieldDescriptor` has no `examples` attribute. Removing
them would have deleted the only copy and made tool selection worse.

**Known limitation, shipped deliberately:** concurrent `resume` is not fenced.
Two invocations against one scope both walk it; the file lock serializes writes
so nothing corrupts, but the second overwrites the first's step records. Making
`resume` easy makes the race easy. The fix is a lease with a fencing token,
which belongs with the durable run layer (roadmap item 8) rather than being
half-built here.

**Still outstanding from the roadmap:** Tier 2 — item 7 (agent-step port as a
Protocol with capability flags, gated on this feature), item 8 (durable run
layer: events, lifecycle verbs, leases, per-step timeouts, effects outbox), and
item 9 (loops, failure routing, watch, notify). The study lives in the
maintainer's pi-workflow-parity notes (not in this repository); their `CHANGELOG.md` §3 is the
do-not-re-litigate table.

### workflow-state-durability

Workflow scopes moved out of `.functualize/state.json` into
`.functualize/scopes.json`, with an independent format version and a
**fail-closed** read.

**The decision worth keeping.** Runtime persistence is two files, and the line
between them is the discard rule, not the subject matter:

| | `state.json` | `scopes.json` |
|---|---|---|
| holds | fingerprints, history, session cache | workflow scope records |
| is | **derived** — recomputable from the source tree | a **record** — recomputable from nothing |
| bad version / corrupt | degrades to empty | **refuses**, file left in place |

A `STATE_VERSION` bump — an ordinary release action — used to erase every
in-flight run, gate payloads and all, and so did `func builtin state clear`,
under help text naming only "fingerprints, history".

**Rules that outlive the feature:**

- **When adding a section to either file, pick the file first.** If losing it
  would upset someone it is not derived, and does not belong in `state.json`.
- **The scope file is the state file's sibling**, derived via `with_name`, never
  a second upward walk — two walks can disagree (`pitfalls.md` §22).
- **A fail-closed read must not move the file.** Refusing has to be repeatable;
  renaming aside makes the *next* run find nothing, read it as "no scopes", and
  start over silently — the failure the split exists to remove.
- **A refusal reports a count, never content.** Scope records hold gate payloads
  and step return values.
- **Both dispatch paths, or neither** (`pitfalls.md` §23). A sabotage check found
  the warm path (`lazy_command`) uncovered *after* the task, the code and the
  tests had all been written to prevent exactly that. A green suite never
  detects this; only breaking the call does.

**No migration**: scopes in the old envelope are lost once, on upgrade. Pre-1.0,
and a permanent read-time shim for a one-time transition is the two-store shape
the change exists to remove. Recorded in `CHANGELOG.md`, which is the only
warning anyone gets.

Reference: `contributor/reference/state-store.md` — marked "shipped", cited by
nothing, and already drifted before this feature touched it.

**Still open, deliberately out of scope:** the `--scope-id` removal and the
`--wf-*` verb surface (see the pi-workflow-parity notes, docs 05 and
12); `WorkflowWalker._key(name)` hashing args to the empty string; and the walk
rewriting a replayed step's `completed_at` without re-executing it.

## Recently Completed (2026-08)

| Feature | Description |
|---------|-------------|
| Spec-workflow enforcement | The spec-driven workflow is now mechanically enforced, not advisory. Four harness hooks in `.claude/hooks/`: a `PreToolUse` gate on `Edit`/`Write`/`NotebookEdit` that denies changes to `src/functualize/**` and `plugins/**/src/**` without a `tasks.md` carrying a wave graph; a `PreToolUse` rewrite that gives the built-in `Plan` agent the contract it cannot load; a `PostToolUse` injection of the execution contract at plan approval; and a `PostToolUse` `Bash` auditor that records shell bypasses. All fail open and resolve paths from the hook's `cwd`, so they validate the worktree rather than the session origin. Escape hatch is `.spec/EXEMPT`, logged to the committed `.spec/exemptions.log`. See [ADR-010](../contributor/adr/010-spec-workflow-enforcement-point.md) for why the gate fires on writes rather than at plan approval. |
| Spec-workflow document repair | The workflow documents referenced four files that never existed and were gitignored — `PROJECT.md`, `REQUIREMENTS.md`, `ROADMAP.md`, and the `.agentic-coding` marker — across 16 sites. `AGENTS.md` now supplies the project context anchor, Phase 0 keys on the committed `CONSTITUTION.md`, and Phase 5 targets `STATUS.md`. The `spec-driven-developer` tool list gained `Edit`, `Skill`, and `Agent`, without which three of its own instructions could not run. |
| `.spec/features/` lifecycle | Feature artifacts are tracked on the branch so the spec, contracts, plan and task ledger are reviewable, then cleared before merge by the required `spec-artifacts-cleared` check, so master carries none. Recoverable afterwards via `git fetch origin refs/pull/<N>/head`. |

## Recently Completed (2026-07)

| Feature | Description |
|---------|-------------|
| Shell and task runner | Stdout capability, builtin parallel/history/env/shell-init, group options kernel + TUI navigation, PEP 723 scripts, interactive prompting |
| CLI/Shell convergence | CLI namespace consolidation, shell mode, dynamic input bar |
| TUI source-chain detail | Config Files detail view, Settings panel, TOML edit/save |
| TUI app decomposition | Extracted 2393-line `app.py` business logic into focused modules |
| CLI config discovery consolidation | Unified config discovery, fixed XDG resolution bug |
| Release hardening | Mode D arg fix, dead code removal, interactivity plugin protocol |

## Contribution Entry Points

Good first issues for new contributors (ordered by complexity):

1. **Follow-up #2 (Preset awareness)** — small, self-contained TUI change in one panel (`panels/config_files.py`)
2. **Follow-up #3 (Settings consumers)** — wire resolved settings to their actual behavior, one setting per PR
3. **Follow-up #12 (SyntaxError vanishes silently)** — one diagnostic in discovery; the failure mode is easy to reproduce and the fix is contained
4. **Follow-up #14 (`omit_defaults` has no caller)** — small and self-contained; the parameter is specified and tested but nothing passes it

See `CONSTITUTION.md` for quality gates that apply to all changes.

## standalone-self-management — completed 2026-09-04

A standalone binary can manage itself. The design record is
`contributor/adr/015-standalone-distribution-and-self-management.md`, whose
**Correction** section explains why PyApp's own updater cannot be used and
supersedes the original decision; the two rejected `self update` shapes
(guidance-only, and re-enabling PyApp's updater) are recorded in that ADR's
**Alternatives Considered** table.

What building a real binary found that no gate had:

1. **A venv is not a distribution.** The bake produced `uv venv --relocatable`,
   whose `bin/python` is a symlink to the interpreter it was made from and
   whose stdlib lives in that interpreter's prefix. Unpacked elsewhere it
   contains no Python. Killed all seven v0.2.1 binaries.
2. **uv installs a workspace root as editable by default**, leaving a `.pth`
   pointing at the build machine and no package in site-packages — a binary
   that starts and then imports nothing. `--no-editable`, asserted in the bake.
3. **`uv python install` offers only the host libc's distributions**, so a musl
   target baked on a glibc runner embeds a glibc interpreter.
4. **`pyapp update` does not exist** on a pre-baked build: hidden without
   `PYAPP_EXPOSE_UPDATE=1`, refuses under `PYAPP_SKIP_INSTALL=1`, and would
   pip-install from an index if it ran.
5. **`argv[0]` is `-c`** inside a PyApp binary, which made every mutating
   command read as a degraded install and made the registry record
   `<prefix>/bin/-c` — a path that never existed and was reported stale on the
   run that created it.
6. **The size-measurement step failed six working builds.** `ls a b` exits
   non-zero when one of the two is absent, and `set -o pipefail` turned that
   into a failed job after a successful ten-minute build.

Process notes:

- **A verification step that has not been run is not evidence.**
  `l-standalone-binary.toml` was written to catch defects 1 and 2 and carried
  the same wrong recipe, because its build step is expensive and was never
  executed. Two releases were burned before it was.
- **A test that asserts on host state passes locally and fails in CI.** The
  missing-manager test patched `resolve_uv` while the mode used `resolve_pipx`,
  so it was really asserting "this machine has no pipx" — true on a laptop,
  false on a GitHub runner.
- **One new test was vacuous on first run**: it computed the expected checksum
  from the tampered archive, so it verified a checksum of the tampering.

---

## plugin-visibility-and-catalog — completed 2026-09-08

Reported as one bug: an installed `functualize-mcp`'s commands were missing
from the `func` TUI. The audit found the same omission repeating on four
surfaces, a precedence rule with three different answers, and a whole
entry-point group that nothing read.

### What was wrong

`build_command_tree()` — its own docstring calls it "the shell's **one**
command tree" — composed only job nodes and the reserved `builtin` subtree. No
file under `_cli/tui/` called `get_plugin_commands()` at all. Every surface
reading the tree inherited the hole, and the user-visible result was worse than
a missing list row: typing `mcp serve` into the SmartBar produced no
pre-flight, no error and no output whatsoever.

The other three were independent:

| Surface | Symptom |
|---|---|
| `builtin info schema` | 67 entries, 0 plugin commands — the surface every `--help` epilog advertises to agents as "all commands" |
| shell completion | `shell-init bash` emitted `deploy` 9×, `builtin` 14×, `mcp` 0× |
| `functualize.jobs` | `EntryPointProvider` was never instantiated in `src/` |

And precedence, for one job colliding with one plugin command:

- `func collide` → job won, plugin dropped, `logger.debug` only
- `app.cli_command` → **plugin won, silently** (click's `add_command`
  overwrites, and `__call__` registers jobs first)
- `CliAdapter.run()` → `ValueError`

`check_name_conflicts` also inspected only `namespace is None`, so a namespaced
collision went unchecked there while `_dispatch_group` checked exactly that
case.

### Decisions worth not re-litigating

**`func --help` stays a global-flags page listing only `builtin`.** Chosen
deliberately when the alternatives were offered. The command index lives in
bare `func`, `builtin info schema`, and `func <namespace>`. Pinned by
`tests/cli/test_help_surface_pinned.py`; a change that adds a row there is
contradicting a decision, not fixing an oversight.

*Superseded 2026-10-20.* The `job-name-command-path` decision below replaces
this one: `func --help` is now an inventory of the top-level nodes of the one
command tree, and the same test file pins that instead. The paragraph above is
kept for the reason the decision was originally taken, not as current behavior.

**Plugin kinds are derived from the entry-point group, never enumerated.**
`functualize.plugins` → adapter, `functualize.domains` → domain,
`functualize.*_providers` → implementation. Domains declare new provider groups
at runtime, so a name list would be stale on arrival. Lives in
`_primitives/plugin_kinds.py`, reached from `_cli` through `app.utils` — a
direct `_cli` → `_primitives` import breaks the contract, which was verified by
trying it.

**`functualize.jobs` is wired, and deliberately has no cache.** Enumeration
reads `EntryPoint.name`/`.value` — metadata — so it imports nothing and the
warm-boot-zero-imports guarantee survives. Re-reading the table each boot makes
cold/warm parity and no-ghost-after-uninstall true *by construction* rather
than by invalidation logic. `CACHE_VERSION` stayed at 19; the plan had called
for 20.

**`PluginCommand.needs_terminal` was not optional.** `func mcp serve` calls
`start_stdio()`, where stdout *is* the MCP protocol channel. Exposing plugin
commands in the TUI without a terminal declaration would have handed users a
way to hang their shell — the fix introducing the worse bug. Both transports
block in the foreground, so the flag selects the transport rather than whether
the command returns, and `CommandNode`'s plain bool survives.

### Deferred

**Plugin namespaces are absent from the discovery cache**
(`_cli/main.py:779-782`), so `func mcp serve` still classifies as
`Mode.UNKNOWN`, boots, and only then recovers inside `_dispatch_group`. The
observable behaviour is correct, so this is a startup-cost and architecture
concern rather than a defect. Caching plugin namespaces alongside job groups
would remove the detour and is the prerequisite for ever showing plugin
commands pre-boot.

**Entry-point job metadata is resolved on demand, not persisted.**
`JobNode._resolved_descriptor()` imports a `<entry_point>` job's module when
something asks it to *describe* itself, so `info schema` and the pre-flight
panel show real parameters. A bulk listing of many entry-point jobs therefore
imports each one. Persisting those descriptors, keyed on the installed
`(distribution, version)` set, would remove that — at the cost of owning
invalidation.

### Process notes

- **Two surfaces disagreeing was caught by nothing, because the parity harness
  compared the wrong thing.** `test_schema_surface_parity.py` exists because
  two renderings of a command's *fields* drifted. Nothing compared the
  *inventory* — which commands exist — so four surfaces could disagree with
  full green CI. `test_command_inventory_parity.py` closes that.
- **`git checkout -- <file>` cost finished work twice in one session**, both
  times by sabotaging a change that had not been committed yet. The rule in
  `wiring-discipline.md` §3 is not a formality; the failure mode is silent and
  the file simply reverts.
- **A test fixture that builds a plain `FunctualizeApp` loads every plugin on
  the machine.** `make_tui_app` did, so the panel-ring snapshot depended on
  which optional packages a developer had synced. It is now plugin-free by
  default.
- **Wiring a new provider into `boot_static` broke its zero-I/O promise.**
  Reading the entry-point table walks `sys.path`. Static wiring is the "I told
  you where my jobs are" path; discovery belongs to the discovering boot. The
  opposite mistake — wiring only `boot_static`, where a default app never looks
  — was made first and caught by the reachability test.
- **A source-text assertion is not a behavioural one.** A test grepping
  `inspect.getsource(_dispatch_group)` for a function name passed for the wrong
  reason and failed for the wrong reason too: editing the module mid-run made
  `linecache` return a neighbouring function's source.

## tool-call-approval — completed 2026-10-13

`ToolScope.approval_required()` was documented as a safety control and
consumed by nothing: the scope marked itself, `to_tool_defs()` never
looked, and the pydantic translator ran every tool ungated. A user who
marked a destructive tool believed it was gated.

### Decisions worth not re-litigating

- **Approval is per filter, not per scope.** `approval_required()` stamps
  every filter already in the scope; `+` concatenates filters unchanged,
  so gating one operand does not gate the other's tools. Double
  application ANDs the gates (a later call can never weaken an earlier
  one), and a tool name reached through a gated and an ungated filter is
  gated regardless of order — `to_tool_defs()` combines approval from
  every matching filter. The old scope-level merge fields were removed,
  not deprecated; `requires_approval` now means "any filter gated" and
  `approval_gate` returns the first gate, documented as not authoritative
  for mixed scopes.
- **The gate contract is strict and synchronous:**
  `gate(tool_name, args, ToolCallContext) -> bool`, called positionally;
  only `is True` admits (`False`, `None`, truthy non-bools deny — a gate
  that forgets to `return` fails closed). No gate ⇒ every call refused.
  `ToolCallContext` carries only `job_name` and `description` — what the
  wrapper holds; nothing provider-private.
- **A denial is a result, not an error.** The tool returns the fixed
  refusal text `Tool call refused: approval required for '<name>'.`, the
  loop continues, and `AI_TOOL_CALLED` reports `status="denied"` (the
  refusal predicate lives in `functualize_ai._approval`, one producer one
  matcher). `ToolCallRecord` was deliberately left unchanged.
- **A raising gate ends the run with its own exception.** The wrapper
  marks it, and the three generic relabelers (`AI.run`,
  `run_agent_loop`, `run_with_history`) unwrap and re-raise it instead of
  manufacturing `AINotAvailableError`. Verified on the locked
  pydantic-ai 1.107.0: a tool exception escapes `agent.run_sync`
  unwrapped.
- **Enforcement sits in the translator wrapper** (`_tool_translator.py`),
  the one choke point every in-tree entry path crosses; the approval
  state travels on `ToolDef` (`requires_approval`, `approval_gate` —
  additive members, a called-out plugin-API change), so the translator
  never reaches back into `ToolScope`. Third-party `AIProvider`s see the
  members but are not forced to check — recorded as an open risk with
  wrap-`ToolDef.function` as the alternative.
- **Deferred/pydantic-ai native approval and core's `awaits_input` gate
  machinery are follow-ups**, not part of this change; the interactive
  "pause for a human" shape is a different, larger design.

### Leftovers, disclosed

- `run_agent_loop`/`run_with_history` read `result.data`, which the
  locked pydantic-ai renamed to `output` — those two entry points had
  never run against 1.107.0; fixed here because the approval tests drive
  them. `_extract_usage` still triggers two upstream deprecation
  warnings per run (handled both-forms); harmless, left alone.
- The step-tier mapper selecting both AI plugin test dirs in one pytest
  invocation dies on an `ImportPathMismatchError`: both plugin `tests`
  packages are named `tests`. Pre-existing for any change touching both
  plugins; run them per-directory.
## self-update-checksum-prefix — completed 2026-10-14

Every standalone `self update` since 0.2.2 was refused with "<asset> is not
listed in SHA256SUMS": the release workflow wrote the file with
`sha256sum ./*`, so every line named its asset `./<asset>`, and the updater
compared against the bare name it took from the release's asset list. The
fail-closed half did its job — nothing was ever installed unverified — but the
verifying half could never succeed.

**Which side is normalised: both, for different reasons, and neither alone
fixes the field.** The *reader* tolerates the names `sha256sum` writes for an
asset — `<asset>`, `./<asset>`, `*<asset>`, `*./<asset>` — exactly as
`sha256sum -c` and both install scripts already did; the Python updater was
the format's one strict consumer and is brought in line rather than made the
exception the writer caters to. The *writer* emits bare names
(`sha256sum *`), because a reader fix only helps binaries built after it:
the 0.2.2–0.4.0 binaries already installed carry the old reader and verify
the *next* release's file, so a `SHA256SUMS` that still said `./<asset>`
would leave them unable to update for ever. The two halves agree — the writer
emits the form every reader accepts, the reader accepts every form the writer
has ever emitted — and a test that runs the workflow's checksum command and
verifies its output through `verify` keeps that agreement checked.

Tolerance is bounded to those spellings. A name that merely *ends* with the
asset name (`dir/<asset>`, `other-<asset>`) does not match, and no
`basename`-style path normalisation is applied — either would widen what
passes. A differing digest still fails naming both digests, and an unlisted
asset still fails as "not listed".

The rejected one-sided and generalised alternatives, with their reasons, are
ADR-015's **Addendum (2026-10-14)** and its Alternatives Considered rows.

## job-name-command-path — completed 2026-10-20

Human shell surfaces render a discovered job as a space-separated command
path. The shared path derivation also builds the group trie, so CLI suggestions,
usage, root help, bare listings, resume hints, and TUI navigation agree. A
suggested or selected command is executable as printed on both CLI doors.
Programmatic names and persisted identities remain dotted. A dotted token
that walks group edges is refused with a spaced-path hint; a literal dot in
one leaf remains valid. Group options keep their position in the path.

The TUI builds job navigation even without GroupOptions and scopes children
to the selected depth. Collision diagnostics name the deterministic winner
and both claimant source paths across invocation, help, info, TUI, and
pre-flight surfaces. The legacy discovery-failure JSON keeps its original
keys, while typed collision details remain available for human projections.
The source ratchet rejects hand-written job-name dot-to-space conversions
outside the shared naming rule.

Two existing code-shape compromises remain: collision projection draws data
from discovery in `_cli/info.py::discovery_failures`, and group dispatch in
`_cli/main.py::_dispatch_group` remains long. New behavior stays in helpers;
neither requires a new layer dependency.

### Child namespaces with declared groups

When a child prefixes a dotted job identity but retains its own declared
`JOB_GROUP`, the rightmost complete group occurrence separates the child
namespace from the leaf. `kid.ops.tool` with group `ops` is invoked as
`kid ops tool`. The suffix after the group remains one leaf token, so a
literal dot there is preserved. An ungrouped dotted identity stays one token
because its dots alone cannot distinguish a namespace from a literal leaf.
Identity, JSON, and programmatic lookup retain the dotted form. The app-door
fallback prints the actual invoked program before the command path.

### App-door child group path gate

A child project's job keeps its declared group and gains the child prefix, so
`kid.ops.tool` is reachable as `parent kid ops tool` at the app door. At the
reviewed head before the fix, the new test failed with the hint
`ops kid.ops.tool`; it now passes for eager and lazy children, and a job
discovered after the Click tree was built takes the fallback wire, which names
the actual invoked program (`launcher`) rather than the app name. Both wires are
load-bearing: breaking the namespace-path wire or the program-name wire each
turned both parameterizations red. The gate is
`tests/cli/test_command_path_surface.py::test_app_door_child_group_hint_runs_as_printed`;
the focused set around it passed (133 passed, 20 skipped) with Ruff, format,
mypy and all seven import contracts green.

### Measured at the base

`91947bb4` is the fail-first record, measured in a fresh project with a fresh
home and all three XDG roots. `func suite.inventori` exited 1 and suggested
`func suite.inventory` — the dotted identity, not a line anyone can paste —
while `func suite.inventory` exited 0, so one dotted token still walked the
group edge that a spaced path should own. `func suite inventory --help` printed
`Usage: inventory [OPTIONS]` with neither the program nor the group segment. A
`status` / `status_` pair in one group ran the underscore claimant with no
collision on invocation, group help or `builtin info jobs`, and `--json`
carried no collision field. The TUI offered flat `audit.explain` and
`audit.notes` without `GroupOptions`, and root `func --help` listed only
`builtin`.

That last measurement is the delivered reversal: the approved shape intent's
command inventory supersedes the deliberate `func --help` decision recorded
under `plugin-visibility-and-catalog`, so `tests/cli/test_help_surface_pinned.py`
pins the inventory — rows are the top-level nodes of the one command tree —
instead of that decision. The winning claimant is ordered by source path and
Python name, never by discovery order, which is why cold and warm discovery
agree on it.

The whole-feature gate covering those cases passed (2283 passed, 389 skipped),
as did the standalone group-options example (18 tests), Ruff check and format,
mypy, and all seven import contracts; the dead-code delta reported no new
findings.

Checked invocation and captured child output are recorded in [ADR-036](../contributor/adr/036-checked-invocation-and-capture.md).

## tasks-local-substrate-example — completed on the PR branch 2026-11-28

The `functualize-tasks-local` to-do example and README Quick Start now build
`LocalTaskProvider(lambda: app.substrate)`. The example runs one command per
process and keeps the list in one `tasks` document; on the default filesystem
substrate, that is `.functualize/tasks.json`. Its tests exercise persistence
across processes, read the document back through a fresh `FunctualizeApp`, and
pin the README's Python block to the runnable example.

This demonstrates [ADR-022](../contributor/adr/022-storage-is-a-substrate-not-a-key-value-domain.md):
storage is selected once for the app, and the task provider uses that selected
substrate rather than installing a separate state backend. The retired
`functualize_state` package no longer exists. No import of it remains in this
plugin; repository-wide mentions include historical prose, the distinct
`functualize_state_memory` example, and scaffold fixtures.

The feature's contract clauses, kept here in full because the feature tree is
cleared:

**No public API added, removed or changed.** The example consumes existing
public surface only:

| Symbol | From | Used as |
|---|---|---|
| `FunctualizeApp(name)` | `functualize.app` | boots the app in the current directory |
| `FunctualizeApp.substrate` | `functualize.app` | the storage boot selected |
| `LocalTaskProvider(substrate_source, key="tasks")` | `functualize_tasks_local` | the provider `LocalTasksPlugin` registers |
| `TaskStatus` | `functualize_tasks` | status filter and update |

**Example command line.** `python todo_local.py add TITLE` adds a pending
task and prints the list; `python todo_local.py done TITLE-PART` marks pending
tasks whose title contains it done, and prints the list; `python todo_local.py
list` prints the list (also the default). Each printed line is
`[<status>] <title>`, in insertion order. Any other command prints a usage
line to stderr and exits 2.

**Storage shape.** One substrate key, `tasks`, holding
`{"tasks": {<id>: {<fields>}}}`. In a project with `.functualize/`, the
default substrate writes `.functualize/tasks.json` (and its
`.functualize/tasks.json.lock`).

Full feature record (spec, contracts, plan, tasks) recoverable from PR #147.

## flow-viz-enabled-switch — implementation branch 2026-12-02

The installed flow visualization entry point registers its ambient construct at
`APP_READY`, after the app's resolution chain is built. Its plugin-local
`FlowVizConfig` reads `[flow-viz] enabled: bool` from the project
`config.base.toml`, a `config.<env>.toml` environment overlay, or the
unprefixed `FLOW_VIZ_ENABLED` variable in the process environment. The default
is `true`; the unprefixed environment spelling is `FLOW_VIZ_ENABLED`. A
resolution error logs a warning and keeps the default-on behavior. Registration
uses the public hook, configuration, and extensions facades; no new public API
and no framework setting is added.

The real-boot plugin tests isolate the project and user roots, discover the
installed entry point, disable the other installed plugins, and inspect
`app.extensions.resolve_ambient_constructs(descriptor)` for a workflow with
child steps. They cover default, explicit file false and true, environment
false, environment overriding file true, and invalid-value fallback. The
plugin suite passed with 22 tests before commit.

An adjacent plugin predicate defect became visible through the real descriptor:
`JobDescriptor` has neither `uses_invoke` nor `workflow_steps`. The predicate
now uses its recorded `workflow.nodes` for branched workflows, which works on
cold and cached discovery. A plain `rc.invoke()` call is not recorded on the
descriptor, so the existing ambient eligibility limitation for ordinary jobs
remains; addressing that needs a separate metadata decision.

Four post-commit sabotages went red: forcing `_enabled` true broke file false
(`True is False`); changing the resolved section so its env name would be
`FUNCTUALIZE_FLOW_VIZ_ENABLED` broke the `FLOW_VIZ_ENABLED=false` case (one
unexpected construct); reading `app.settings` broke file false (`True is
False`); and removing the ready-hook registration broke default-on (`False is
True`). The plugin file was restored to the committed version after each.

## vault-fills-only-secret-fields — 2026-12-24

The vault is consulted only for a field declared secret, decided at each read by
that field's own declaration; ADR-023's 2026-12-24 amendment records why and
what was rejected. `is_secret_field` is the one answer for a running job, and
reads the JSON schema pydantic generates when code writes the marker, as the
discovery cache does.

Known remainder, all three without a stored value being printed:

- A marker added by a model-level schema hook is seen by the discovery cache and
  not by a running job, which has only the field. The field is then left unfilled.
- A field with a `validation_alias` is cached under the alias and looked up under
  its own name, so its stored entry is not found. This is older than the feature.
- `vault put` accepts a class job's method address, though a class job reads its
  fields at its group address. `vault inspect` says so.

## vault-undeclared-address — implementation branch 2026-12-23

A job that decides an address while it runs can have a secret stored at that
exact address. `vault put --undeclared`, `undeclared = true` in a
`[[vault_secret]]` block and `undeclared=True` on `resolve_vault_identity` and
`vault_put` opt in; without it an unknown group is refused as before. A declared
non-secret field, at the address or in a group below it that has a job, is
refused either way (`field_not_secret`); a job target is `undeclared_job`; an
empty address segment is `malformed_group`. The check below the address is help
against a mistake: what keeps a plain field from printing the value is the read
rule of `vault-fills-only-secret-fields`.

`GroupOptions` groups are canonical from class creation, which also restores the
flags of a group written with an underscore. `CACHE_VERSION` 30 -> 31 drops
cached specs that hold the written spelling. `VaultIdentity.for_group` is the one
place a typed address becomes the stored one; `Vault.read`, declarations,
`inspect` and `remove` use it. Decision: ADR-044, amendment 2026-12-23.

Not done: `vault share` and `redeem` refuse undeclared entries.

## tags-define-and-query — 2026-12-27

Jobs and runs have one kind of tag, a name with an optional value, and one query
over them: `--where` on `builtin info jobs` and `builtin run list`, `where=` in
Python and in the MCP tools `discover_jobs` and `list_runs`. `JOB_TAGS` tags every
job of a file, and tags from a job transform are part of the job everywhere. A run
saves its job's tags with their origin, and its job's group. `CACHE_VERSION`
31 -> 32. The database schema is unchanged. Decision: ADR-040, amendment
2026-12-27. User guide: `docs/guides/tags.md`.

Known remainder:

- A transform that hides or renames a job does not affect the listing of jobs in a
  folder, as before.
- Over 10,000 runs in memory a query takes 30 to 90 ms and `--tag` 4 ms. The goal
  was a factor of two. On a real log of 500 runs both take the same time.
- `list_runs` reads the whole log again for every run: about 1.7 s for 500 runs.
- Tags that a running job adds, and plugins that act on tags, are not part of this.

## async-function-refusal — 2026-12-27

Async jobs, workflow bodies and steps are refused at run time, and async hooks,
subscribers and middleware at registration; the kernel stays synchronous. The
refusal of a job is not made at discovery, because an async helper beside the
job that calls it must not cost the file its other jobs. MCP tools that execute
a job use a worker thread.

Known remainder: a step named by string whose module is not imported yet is
refused when the walk reaches it, not before the first step. Agent step
executors, gate resolvers, notifiers and effect receivers are not checked.

## tags-during-a-run — 2026-12-28

A running job adds tags to its own run with `rc.tag(...)`, saved before the call
returns, and passes them to jobs it invokes later with `children=True`. `live/` in a
query looks only at these tags. A value never changes, also not in a retry, and a run
holds at most 32 of them. `RunTagError` is exported from `functualize.types`, and
`TestRunContext.tags(rc)` returns the tags in a test. The file format, the database
schema and 0.5.1's reading of the log are unchanged. Decision: ADR-040, amendment
2026-12-28. User guide: `docs/guides/tags.md`.

Known remainder:

- One call takes about 74 ms on files and 43 ms on SQLite when the run log is full. The
  end of a run that added tags saves them once more, which costs the same: a writer that
  gave up on the lock of the log can have erased them.
- A `PRE_EXECUTE` hook, and the teardown of a run that it blocked, still get the
  `ExecutionContext` and not a `RunContext`. It has `tag` now. Giving them a `RunContext`
  would make a hook that reads `job_name` fail, and a failing `PRE_EXECUTE` hook lets the
  job run.
- `JobExecutionEngine` is still far over the 500-line rule. This feature adds about 20
  lines to it.
- Plugins that watch or stop runs by a tag are not part of this.

## release-0-6-0 — 2026-12-30

Durable record migrated from the cleared `.spec/features/release-0-6-0/tasks.md`;
the full task list is recoverable from commit `92853046`
(`git show 92853046:.spec/features/release-0-6-0/tasks.md`).

0.6.0 is a minor release because `changelog.d/` carries a breaking change since
v0.5.1: tag names starting with `func.` and quoted typed values are refused. It is
the first release collated by towncrier (`towncrier build --version 0.6.0 --keep`;
the fragments stay until a pull request after the final deletes them), and it
publishes the last `functualize-inline` tombstone. The tree says the final `0.6.0`;
`v0.6.0rc1` is tagged first on the merged commit, and the final on the same commit.

- Every version declaration is `0.6.0`: root `pyproject.toml`, every
  `plugins/*/*/pyproject.toml`, `__version__`, and the SQLite substrate's
  `_plugin.py` `version`.
- Plugin floors on core are `functualize>=0.6.0rc1,<0.7.0`; the tombstone requires
  `functualize[cli]>=0.6.0rc1`; the example child projects require
  `functualize>=0.6.0`.
- `functualize-secrets-bitwarden`'s packaging test now expects the floor
  `X.Y.0rc1`, the rule the release procedure sets at every minor bump, instead of
  `X.Y.0`, which refuses the candidate.
- `uv.lock` and the two evaluation corpus locks carry the 0.6.0 identity.
