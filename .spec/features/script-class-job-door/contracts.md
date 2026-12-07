## External contracts — file-scoped registered paths

**Status:** Specify proposal for member confirmation. Binding source: approved `shape.md` at `21e570c4f37d91585ac871334f38a5683bc6c47e`, reporter approval `01a24e54-7dbf-77c2-9ffe-99ec0581ec3f`. This file describes caller-visible syntax, imports and responses; `plan.md` will own internal types and files.

### C1. CLI grammar and route resolution

```text
func [global flags] <registered-token> ... <job-token> [job inputs]
func [global flags] <file.py> <registered-token> ... <job-token> [job inputs]
func [global flags] <file.py> [--help]
func [global flags] <file.py> <group> ... [--help]
```

The optional file path constrains candidates to that file and changes no token grammar. A registered command token is the normalized segment of `JobDescriptor.command_path`; the full registry identity remains the descriptor name. `func jobs/db.py pg start-up` and `func pg start-up` select the same class method and identity. `func jobs/database.py infra db backup-now` and its project form select the same nested function. Single-token canonical root jobs retain their command. A dot embedded in a descriptor's one ungrouped leaf remains in that leaf.

Group tokens are navigational. The longest valid explicit child path is selected by tokens, not by guessing a legacy selector. An option's value is consumed according to that option's arity and cannot become a child token. At a dual node, a child token navigates; an exact node with ready inputs runs its job; a group-only node lists. `--` is a literal parsing boundary, after which tokens are positional input to the current job. Explicit help and completion never execute. PEP 723 `[tool.functualize] job` remains a fixed entry point and forwards its existing argv boundary.

File-only aliases retired for 0.5.0 include raw Python names for grouped jobs (`provision_db`, `start_up`), dot-joined group names supplied as one token (`infra.provision-db`), and camel/underscore spellings that differ from canonical tokens (`provisionDb`, `provision_db`). They refuse with the canonical route, rather than selecting another job. This does not alter project CLI normalization for supported project forms or the public import helper below.

### C2. Discovery and grouping declaration

```python
JOB_GROUP = "infra"                    # default module path
@job(group=None)                       # inherit module default
def status(): ...
@job(group="ops.db")                   # replace module default completely
def backup_now(): ...

@job                                   # Postgres under JOB_GROUP.postgres
class Postgres(BaseModel):
    def start_up(self): ...
@job(group="db")                        # replace default and class segment
class LocalDb(BaseModel):
    def start_up(self): ...
```

Undecorated and bare-decorated ordinary functions inherit `JOB_GROUP`. With no module group, they remain root jobs. Class methods may add operational metadata but cannot move outside the owning class group. Group segments are valid Python identifiers before normalization; empty group strings are invalid. Default filesystem discovery obeys this table; explicit providers and transforms keep their declared identity.

### C3. Public function helper remains separate

```python
from functualize.app.utils import import_job
import_job(path: str | Path, function_name: str | None = None)
    -> Callable[..., Any] | list[Callable[..., Any]]
```

The existing helper keeps its signature, list-of-module-functions result, public-function restriction, accepted spelling resolution, and `ImportError` / `LookupError` contract. It does not become the grouped/class CLI route API. CLI selection may share discovery but must not silently change this helper's return type. The current declaration is at `src/functualize/app/utils.py:556`.

### C4. Missing-input marker and request authorization

```python
from functualize.job import PromptIfMissing
from functualize.plugin import PromptCollector  # existing protocol
from functualize.types import RunRequest

class PromptIfMissing:                   # proposed public marker
    def __init__(self) -> None: ...

RunRequest(
    job_name="deploy.app.web",
    surface="app.execute",
    kwargs={"image": "nginx:1.27"},
    group_option_values={"region": "eu-west-1"},
    input_collector=my_collector,        # proposed optional request field
)
```

`PromptIfMissing()` is an `Annotated` marker on one supported direct input or on a config/class/GroupOptions **field**. It is not a marker on an injected model receiver, capability, dataflow reference, Gate or AgentStep. It is zero-argument in 0.5.0; field description/help/constraints continue through `Field`, `Option` and the existing schema. It does not join the mutually exclusive Arg/Option/Stdin marker set.

`RunRequest.input_collector: PromptCollector | None = None` is the proposed explicit authorization channel for programmatic execution. `None` never falls back to process TTY for automatic missing-input collection. A non-None collector may collect only marked, wholly eligible missing fields. Existing `functualize.plugin.PromptCollector.collect(PromptRequest) -> PromptResponse` supplies the interaction; no new plugin collector protocol is created. The request field is a live capability, excluded from equality/hash and all wire serialization. An interactive CLI/TUI attaches the collector for its actual submission; HTTP/MCP/Lambda envelopes cannot carry one. Nested requests propagate it only through the same authorized caller context; AgentStep and uncoordinated parallel execution do not inherit it. Existing `prompt_gates` remains a separate Gate control.

The member must confirm this exact request field as part of Specify before Plan. The shape binds explicit request authorization but leaves its carrier to native Specify. The new public marker and request field require a durable public-API ADR under `contributor/adr/` before merge, under `AGENTS.md`'s public-surface rule.

### C5. Input schemas and storage addresses

The existing request/wire split remains:

```json
{"arguments":{"image":"nginx:1.27"},"group_option_values":{"region":"eu-west-1"}}
```

`RunRequest.kwargs` and generic HTTP/Lambda/MCP `arguments` hold job-owned inputs. `group_option_values` holds consumed path or off-path GroupOptions values by their unique canonical wire keys. The per-job MCP tool exposes a flat argument schema and maps fields back to their owners. An off-path group does not create a CLI ancestor. `Invoke("monitoring.check", group_option_values={"target":"prod"})` and the equivalent exact-name adapters use the declaring group's storage address.

Job configuration for `deploy.app.web` uses `[deploy.app.web]` and `DEPLOY_APP_WEB_<FIELD>`; class instance fields use the class's effective group. A GroupOptions field declared at `deploy.app` uses `[deploy.app]` and `DEPLOY_APP__<FIELD>`. A secret vault key retains scope `job` or `group` with its declared identity even if a TOML section or field spelling is shared. These are storage addresses, not extra command tokens. GroupOptions injection is opt-in. The selected job alone determines which supplied fields must be consumed.

The public job-input schema lists each accepted field once with canonical key, owner path, required/default status, type/constraints, aliases, allowed CLI placement and secret marker. It does not disclose secret values or live source data. The same schema drives job help, completion, TUI input, MCP per-job tools and exact-name adapters. A changed declaration/catalog generation invalidates cached schema.

### C6. Findings, refusals and surface envelopes

Preparation produces a list of independently evaluable findings before execution or collection. Each caller-visible finding carries:

```json
{"code":"input_missing","owner":"deploy.app.web","scope":"job","field":"image",
 "source":"declaration","severity":"error","message":"Required input image is missing"}
```

Stable codes proposed for 0.5.0: `unknown_job_path`, `obsolete_selector`, `ambiguous_job_path`, `input_name_conflict`, `unused_group_option`, `input_missing`, `input_invalid`, `input_unavailable`, `collection_cancelled`. A CLI refusal starts with `Error:`, names the failing route or field/owner and suggests the canonical command when a retired spelling has one. Unknown and incomplete group paths state the nearest valid canonical route. Secret values are redacted; the finding may identify the secret field and owner. No refusal executes a different job.

An interactive prompt carries selected job, optional workflow step, field owner, type/constraints, description, secret intent and an explicit cancel outcome. Boolean and enum offer typed choices; list/tuple/dict accept validated JSON array/object forms. Cancellation and one invalid answer end the submission. Findings are carried in the existing result/error envelope for each surface: CLI exits nonzero and prints findings plus applicable help; `JobResult` exposes them in redacted result metadata; HTTP/Lambda/MCP keep their existing status/response shape and include the same codes; workflow failure remains a failed step, not a Gate. Exact transport status numbers and renderer wording may follow each adapter's existing conventions, but a missing or invalid input can never appear as success.

### C7. Composition and workflow references

`app.execute(RunRequest(job_name=<registered name>, ...))`, `Invoke(<registered name or supported callable>)`, Deps/FromJob and `Step(<registered name or supported callable>)` resolve to the registered definition, independent of file-route availability. String names remain dotted registry addresses, not CLI token arrays. Callable references retain live/wrapped/lazy and site rules. `Step.name` / `FromStep` are workflow graph keys, which must map to the registered job without being mistaken for a CLI alias. A file-launched caller may invoke a project peer that is not file-selectable. No new `JobStep` public syntax is introduced.

`PromptIfMissing` prepares workflow entry and reached step inputs under the authorized request context. It neither creates a Gate nor changes `Gate(awaits=...) ` answer/resume semantics. Completed/skipped steps and headless AgentStep do not auto-prompt; effecting steps do not record an attempt until preparation succeeds.

### C8. Migration and conformance

CLI modes, discovery/class/group guides, public API documentation, examples and the Unreleased changelog must show canonical file syntax, retired aliases, dual-node readiness, explicit collection and storage ownership. Parent G8 C-01 changes from strict xfail to passing canonical-route proof; bare method is a separate refusal row. The 18-cell grouping table, D01–D32, nested N01–N08, sparse cross-surface obligations and red/restore probes in approved shape §§11a–e remain binding. The parent MCH-332 historical baseline, G9 and the disposable Bitwarden journey are rechecked on the combined head before exact-head review; this Specify document itself claims no passing implementation result.
