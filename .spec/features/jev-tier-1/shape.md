| Field | Value |
| --- | --- |
| Document type | Shape Intent |
| Status | Exploring |
| Authority | Proposed |
| Owner | m.hakim.adiprasetya |
| Product | Functualize |
| Last reviewed | Awaiting review |
| Carried by | MCH-294 (MCH-298 Phase A6) |
| Depends on | None |
| Related | `plugins/PUBLISHING.md`; `contributor/guides/plugin-development.md`; `contributor/adr/030-decisions-are-candidates-not-authority.md`; SD/3080295 v3 |

## 1. The shape at a glance (shape)

The Jev distribution becomes a Tier 1 — Published provider whose target is configuration, not a vendor name. Its package README shows an installable, runnable decision gate against whatever endpoint and key name the app configures:

```text
$ pip install functualize-decision-jev
Successfully installed functualize-decision-jev ...
$ uv run pytest plugins/domains/functualize-decision-jev/tests/ -q
... passed, ... skipped
```

```toml
# .functualize.toml — both defaults name System One, not a product's service
[jev]
endpoint = "https://api.typesafe.ai/v1/systemone"   # System One's own service; your host here
credential_env = "JEV_API_KEY"                      # the NAME of the variable holding the bearer key
```

The example under `plugins/domains/functualize-decision-jev/examples/` demonstrates a gate whose Jev proposal selects a declared choice only when the gate's own thresholds pass. Its README shows a live run whose endpoint and key variable both come from `[jev]`, documents a secret-free, hermetic verification path, and carries one worked example of using opencode's System One service, where both settings differ from the defaults: `endpoint` is opencode's address and `credential_env` is the variable name opencode already issues. The package remains in the core `[all]` extra and standalone binary.

## 2. Problem

Today a reader sees:

```text
> Status: Tier 3 — experimental.
> The package is an empty scaffold today ...
```

The checked-in provider and plugin already implement the decision strategy. A reader cannot learn how to install and use it from this README; a generated package test leg cannot collect tests that live only under root `tests/plugins/`.

The second problem is the one the package's own code states:

```text
$ grep -rn "OPENCODE_API_KEY\|opencode\.ai" src/
src/functualize_decision_jev/_provider.py:14:defaults to the ``OPENCODE_API_KEY`` environment variable — never at
src/functualize_decision_jev/_provider.py:51:_CREDENTIAL_VARIABLE = "OPENCODE_API_KEY"
src/functualize_decision_jev/_provider.py:112:    endpoint: str = "https://opencode.ai/zen/v1/systemone"
src/functualize_decision_jev/__init__.py:5:``JevDecisionProvider``; the provider needs ``OPENCODE_API_KEY`` at call time.
```

Every other Jev setting resolves through the app's configuration chain, but the credential does not: the provider reads one fixed environment variable straight from `os.environ` (`_provider.py:222-223`). A team that runs any other host speaking the same wire — its own gateway, a proxy, a different vendor's deployment — must edit the package or the process environment, and cannot name its key the way the rest of its configuration is named.

The name is also the odd one out. The chain spells a section's keys `SECTION_KEY` (`src/functualize/_config/sources.py:307`, mirrored at `job_config.py:35`), so `[jev]` already answers to `JEV_ENDPOINT`, `JEV_MODEL` and `JEV_TIMEOUT_SECONDS`; only the credential appears under a product's prefix. A default of `JEV_API_KEY` makes the four settings one family, and leaves the vendor's own variable name to the provider's documentation — as one example among the hosts the wire reaches, not as the package's identity.

## 3. Current reality

At `736375b03cc89009069b56bbe0ffff4b005d5ddc`, `plugins/domains/functualize-decision-jev/README.md:3-9` has the status above; `plugins/PUBLISHING.md:217` lists Tier 3, and `:227-228` records missing examples and package-local tests. `plugins/domains/functualize-decision-jev/pyproject.toml:1-33` declares the package, typed classifier, Apache-2.0 SPDX license, and plugin entry point. `src/functualize_decision_jev/_plugin.py:1-15` describes the registered decision strategy. Root tests are `tests/plugins/test_jev_decision_provider.py`, `test_jev_wire.py`, and `test_jev_live.py`. The package directory has no `LICENSE`, `NOTICE`, `examples/`, or `tests/` at this base. It is not hypothetical: `https://pypi.org/pypi/functualize-decision-jev/json` reports one release, `0.1.0`, uploaded 2026-10-09 — so a changed default is an upgrade, not a free choice, and §10 carries that migration.

The endpoint this revision defaults to was checked unauthenticated on 2026-11-30: `POST https://api.typesafe.ai/v1/systemone` answers `403 {"detail":{"error_type":"authentication_error","message":"Must supply an API key! Check your request and try again."}}`, a bad bearer answers `401` with the same envelope, `GET /v1/systemone` answers `405` with `allow: POST`, `/health` answers `200`, and `/v1/models` answers the same `403` — all under a Cloudflare edge and an `x-typesafe-request-id` header. That is a live System One endpoint that requires a key, not a parked domain or a redirect. The host whose *response* shape the capability matrix measured is opencode's (`tests/jev_probe/client.py:28`); §10 states what only a keyed run can confirm here.

The configuration surface is split. `JevConfig` (`_provider.py:107-113`) carries `model`, `endpoint` and `timeout_seconds`, all resolved from `[jev]` through `app.configuration.resolve_model` (`_plugin.py:76`) — which asks every source in the chain (`_config/chain.py:186-216`), so `.functualize.toml` and `JEV_ENDPOINT` / `JEV_MODEL` / `JEV_TIMEOUT_SECONDS` both reach it, and any other configured source participates. The credential is the exception: `_CREDENTIAL_VARIABLE` is a module constant (`_provider.py:51`) and `_from_environment` (`_provider.py:222-223`) reads `os.environ.get` directly, bypassing the chain. `_plugin._resolve_config` (`_plugin.py:79-83`) rebuilds `JevConfig` field by field, so a new field reaches the provider only if that call site passes it.

| Surface | Before | After |
| --- | --- | --- |
| Package README | Tier 3 scaffold claim | Tier 1 Published, installation, Quick Start, features, public API, development |
| Package contents | No licence copies or examples | `LICENSE`, `NOTICE`, runnable `examples/` with its own README |
| Test discovery | Jev tests at repository root only | Functional and live tests collect from package-local `tests/`; a generated plugin leg can run them |
| Publishing table | Jev row says `3 — Experimental` | Jev row says Tier 1 and describes actual published state |
| Provider target | `OPENCODE_API_KEY` and `opencode.ai` fixed in the package | `[jev] endpoint` and `[jev] credential_env` resolved through the config chain; the endpoint defaults to System One's own service and the key variable to `JEV_API_KEY` |

## 4. Use cases (shape)

### UC-1 — A workflow author installs Jev and runs a decision example

The author reads the package README, installs the distribution, names the key variable and endpoint in `[jev]`, exports the key under that name, and runs the example's documented command. The example declares a `ChoiceDecision` on a `Gate` with named options and a fallback, using the existing workflow API. The result shows the selected declared option and whether the gate used a proposal or fallback; the Jev provider never overrides the gate's thresholds. The live output depends on the service response, so the README does not promise one fixed choice.

```text
$ cat .functualize.toml
[jev]
endpoint = "https://api.typesafe.ai/v1/systemone"
credential_env = "JEV_API_KEY"

$ JEV_API_KEY=<configured-in-shell> <example command from examples/README.md>
route=<declared option>  decided_by=<decision or fallback>
exit 0
```

The README's opencode walkthrough is the one place a product name appears, and it appears as configuration the reader types:

```text
$ cat .functualize.toml
[jev]
endpoint = "https://opencode.ai/zen/v1/systemone"   # opencode's System One service
credential_env = "OPENCODE_API_KEY"                 # the name opencode issues the key under

$ OPENCODE_API_KEY=<the account's key> <example command from examples/README.md>
route=<declared option>  decided_by=<decision or fallback>
exit 0
```

### UC-2 — No key is available

The author follows the documented hermetic verification path without a credential. The package-local test suite uses recorded or fake responses and passes; the live test is skipped with a reason. A live gate without a key records `not_configured` and takes the workflow's declared fallback, as the existing plugin behavior specifies.

```text
$ env -u JEV_API_KEY uv run pytest plugins/domains/functualize-decision-jev/tests/ -q
... passed, 1 skipped ...
exit 0
```

### UC-3 — CI collects the Jev package

The generated plugin suite discovers the package-local tests and invokes the package path. Hermetic tests run without a secret. A separately scheduled live smoke can use a repository credential when its owner supplies one. A live credential and the shared matrix are separate work; the Jev package must be collectable by that leg.

### UC-4 — A team points Jev at its own gateway

An operator runs a service that speaks the Jev System One wire at its own address, and names its key the way the rest of the app is configured. Nothing in the package changes; only `[jev]` does. The key variable is the operator's choice, and its absence produces a refusal naming that variable rather than the vendor's.

```text
$ cat .functualize.toml
[jev]
endpoint = "https://decisions.internal.example/v1/systemone"
credential_env = "ACME_DECISION_KEY"

$ ACME_DECISION_KEY=<configured-in-shell> uv run python examples/parcel_route.py
route=shipping  decided_by=decision
exit 0

$ env -u ACME_DECISION_KEY uv run python examples/parcel_route.py
route=human_review  decided_by=fallback
detail=jev not_configured: ACME_DECISION_KEY is not set
exit 0
```

## 5. The shape, surface by surface (shape)

| Surface | Proposed example |
| --- | --- |
| Authoring / library API | `from functualize.workflow import ChoiceDecision, Gate`; a workflow uses `Gate(name="route", awaits=RouteChoice, decide=ChoiceDecision(field="route", options={"shipping": "parcel journey", "human_review": "manual review"}, state=FromStep("intake"), instructions="Route this request", accept_at=0.70, min_margin=0.10, fallback="human_review"))`. The installed entry point registers Jev; no manual provider registration is required. |
| Command line | README shows `pip install functualize-decision-jev`, one executable example command, `uv run pytest plugins/domains/functualize-decision-jev/tests/ -v`, and the example test command. |
| Configuration | See the block below. `[jev]` carries `endpoint` (where the request goes), `credential_env` (the *name* of the variable holding the bearer key), `model`, and `timeout_seconds`. Every key resolves through the app's configuration chain, so each also has an environment spelling: `JEV_ENDPOINT`, `JEV_CREDENTIAL_ENV`, `JEV_MODEL`, `JEV_TIMEOUT_SECONDS`. The defaults name System One rather than a product (`endpoint = "https://api.typesafe.ai/v1/systemone"`, `credential_env = "JEV_API_KEY"`), so an unconfigured install reads a `JEV_*` variable like every other Jev setting; a host whose key lives under another name says so in one line. The provider reads the key at call time and never holds its value. No secret value appears in documentation or test output. |
| Wire / HTTP / file formats | Not touched by this promotion. The request body (`model`, `state`, `questions` with `type: choice` and `criteria`) and the `choice` / `noul` / `score` response union remain the Jev System One wire, internal to the provider. An endpoint that speaks a different wire needs a different provider package, not a setting here. |
| UI | Not touched. The gate's recorded decision is the observable surface. |
| Errors and refusals | Without a key, the provider failure is `jev not_configured: <credential_env> is not set` — `jev not_configured: JEV_API_KEY is not set` under the default, `jev not_configured: ACME_DECISION_KEY is not set` under UC-4's configuration. The gate's declared fallback handles it; the example explains this rather than claiming a model choice. An unreachable or refusing endpoint keeps its existing detail and redaction. |
| Generated / observable artifacts | The package has a Tier 1 README, `LICENSE`, `NOTICE`, `examples/README.md`, a runnable scenario, and package-local `tests/`; the README carries a `Using opencode's System One service` section whose transcription is UC-1's second block; `plugins/PUBLISHING.md` records Tier 1. |

```toml
# .functualize.toml
[jev]
# Where the choice request goes. Any host that speaks the Jev System One wire.
# Default: System One's own service. Point it at opencode's address (documented in
# the README), your own gateway, or a proxy, and nothing else changes.
endpoint = "https://api.typesafe.ai/v1/systemone"

# The NAME of the environment variable that holds the bearer key — never the key
# itself. Default: JEV_API_KEY, the same JEV_* spelling the chain gives the other
# three keys. A host that already issues a differently named key sets it here:
#   credential_env = "OPENCODE_API_KEY"
credential_env = "JEV_API_KEY"

# Sent as the request's model. The wire's own identifier, not a vendor SKU.
model = "jev-1.13-free"
timeout_seconds = 30.0
```

The README follows `plugins/PUBLISHING.md:141-192`: at least 30 lines, distinct Installation, Quick Start, Features, API Reference, and Development headings, valid Python examples using public imports, and a development test command. The package satisfies the rest of the Tier 1 checklist too: functional assertions, typed marker, build, entry point, classifiers, dependency bar, and installability. The current `0.1.0` version and `Development Status :: 3 - Alpha` classifier need review against the Tier 1 presentation during Specify; this shape does not choose a version number.

## 6. Diagrams (shape)

```text
Structure (proposed)
workflow author -> functualize.workflow Gate/ChoiceDecision
                -> installed Jev entry point -> [jev] via the config chain
                   (endpoint, credential_env, model, timeout_seconds)
                -> Jev provider -> endpoint named by [jev] -> model service
                -> gate threshold/fallback -> recorded choice
package README/examples -> public workflow API; package tests -> public behavior + provider wire
generated plugin leg -> package-local tests
```

```text
Behavior
author runs example -> workflow reaches decision gate -> Jev proposes option
  -> gate checks declared thresholds -> accepted option OR declared fallback
  -> run records decision and chosen route -> author sees route and decision source
```

```text
Credential (call time, every request)
[jev] credential_env = "ACME_DECISION_KEY"
  -> provider asks os.environ for that name -> key or None
  -> None: raise not_configured naming ACME_DECISION_KEY -> gate fallback
  -> key:   Authorization: Bearer <key> to [jev] endpoint, key redacted from errors
```

## 7. Binding, provisional and illustrative (shape)

- **Binding:** Distribution `functualize-decision-jev`; Tier 1 — Published; package README headings Installation, Quick Start, Features, API Reference, Development; package-local `LICENSE`, `NOTICE`, `examples/`, `examples/README.md`, and `tests/`; `plugins/PUBLISHING.md` Tier 1 row; the `[jev]` configuration surface with keys `endpoint`, `credential_env`, `model`, `timeout_seconds`; the defaults `endpoint = "https://api.typesafe.ai/v1/systemone"` and `credential_env = "JEV_API_KEY"`; the README section `Using opencode's System One service` showing opencode's endpoint with `credential_env = "OPENCODE_API_KEY"`; the credential is a variable *name* resolved at call time and never held by the provider; the error message shape `jev not_configured: <credential_env> is not set`; existing `decision` gate strategy; `[all]` and standalone binary inclusion; gate-owned threshold and fallback behavior; no secret required for hermetic tests.
- **Provisional:** The runnable scenario's name, exact command and output wording; the test file names and how root tests are migrated or mirrored; the package version and development classifier wording; the scheduled live smoke's exact command; whether `credential_env` accepts a full variable name only or also a chain-resolved secret reference (the shape selects the name; a secret reference is §9's rejected candidate).
- **Illustrative:** Parcel-routing labels `shipping` and `human_review`, the threshold values, ellipses in transcripts, `ACME_DECISION_KEY` and `decisions.internal.example` as a plausible operator's values, the placement of the opencode section inside the README, and model response data.

## 8. Boundaries and non-goals

| Surface | Owner and boundary |
| --- | --- |
| Jev package docs, example, tests and metadata | MCH-294; this shape fixes the destination, not the file-move mechanism |
| `[jev]` configuration surface | MCH-294; the four keys and their defaults, resolved through the existing chain |
| Upgrading a 0.1.0 install | MCH-294; the README's upgrade note and one root `CHANGELOG.md` entry record that `OPENCODE_API_KEY` stopped being the default name — a `[jev] credential_env` line or a renamed variable restores it |
| Generated plugin-suite matrix | Shared CI work under MCH-298; MCH-294 supplies a collectable package suite |
| Live Jev credential value | Member's separate MCH-298 decision; this shape does not choose, reveal, or install a key — only the name it is read from |
| Core workflow gate semantics and the Jev wire protocol | Existing implementation; this promotion does not redesign either |
| A different wire (OpenAI chat-completions and similar) | A separate decision provider package, not this one: ADR-030 makes a provider package a wire adapter and a registration, and the wire is what differs |
| Reading the key from the vault instead of the environment | A core port: `ConfigurationView` (`_types/host.py:172-181`) exposes `resolve_model` only, so a plugin cannot resolve a secret through the chain today. Separate ticket |
| The same gap in `functualize-ai` / `functualize-ai-pydantic` | Not this package; `AIConfig` (`plugins/domains/functualize-ai/src/functualize_ai/_config.py:8-15`) has no credential or endpoint field and lets the vendor be inferred from the model name. Separate ticket |

The broader post-release plugin test standard remains MCH-294 work after the A6 promotion, not part of this shape approval.

## 9. Candidate models

**Selected — Tier 1 package-local surface, with the provider's target in `[jev]`.** `uv run pytest plugins/domains/functualize-decision-jev/tests/ -v` collects Jev's functional tests; the package README documents the runnable example. The endpoint and the key's variable name become configuration, so the same package serves System One's own service, opencode's service, an operator's gateway, or a proxy.

```text
$ JEV_CREDENTIAL_ENV=ACME_DECISION_KEY JEV_ENDPOINT=https://decisions.internal.example/v1/systemone \
    uv run python examples/parcel_route.py
route=shipping  decided_by=decision
```

**Rejected — keep root-only tests and relabel the table.** `uv run pytest tests/plugins/test_jev_*.py` still runs locally, but `uv run pytest plugins/domains/functualize-decision-jev/tests/ -v` cannot collect them. A Tier 1 label would misrepresent the package.

**Rejected — a vendor-neutral OpenAI chat-completions transport inside this package.** The wire is not OpenAI-compatible, so the adapter would have to translate in both directions and would no longer be Jev:

```text
# what the Jev wire sends — there is no messages/tools form to map it onto
{"model": "jev-1.13-free",
 "state": {"ticket": "..."},
 "questions": {"decision": {"type": "choice", "instructions": "...", "criteria": {...}}}}

# what comes back — a discriminated union, not choices[0].message.content
{"type": "choice", "value": "shipping", "probabilities": {...}, "confidence": 0.54}
```

An OpenAI-compatible backend is a *second* decision provider (ADR-030 §1: a provider package translates a wire and registers the strategy). Putting it inside `functualize-decision-jev` would make one package two providers and rename nothing. It is a separate package and a separate ticket.

**Rejected — a chain-resolved secret (vault) as the credential source.** This is the stronger form of the member's ask, and it is out of reach from a plugin:

```text
$ cat .functualize.toml
[jev]
credential = { vault = "jev.api_key" }   # would need ConfigurationView to expose a secret resolver
```

`ConfigurationView` (`_types/host.py:172-181`) gives a plugin `resolve_model` and nothing else, so the provider cannot ask the chain for a secret. Adding that port is a core public-API change; the `credential_env` name is what this package can do without it.

## 10. Hypotheses and risks

- Package-local collection may expose imports or fixture dependencies previously supplied by root tests. Specify must measure the collected suite in isolation.
- A genuinely live scenario needs a key and network service. The example must give a reproducible hermetic route and clear live prerequisites.
- The current version/classifier may contradict a Published status; package metadata must be checked during Specify before Tier 1 is claimed.
- A new `JevConfig` field reaches the provider only through `_plugin._resolve_config` (`_plugin.py:79-83`), which rebuilds the dataclass field by field; a section carrying `credential_env` while that call site omits it would warn and fall back to the defaults, silently ignoring the setting.
- `credential_env` names a variable; it does not validate that the name exists. A typo is reported as `not_configured` at the gate, which is the same observable as an unset key.
- **The default name changes and `0.1.0` is already on PyPI** (uploaded 2026-10-09). An install that exported only `OPENCODE_API_KEY` reaches the gate after the upgrade with no key and takes its fallback, saying `jev not_configured: JEV_API_KEY is not set`. Accepted, not papered over: the refusal names the exact variable to set, the README carries an `Upgrading from 0.1.0` note with the one-line `credential_env = "OPENCODE_API_KEY"` fix, and the root `CHANGELOG.md` records the change. The alternative — silently falling back from `JEV_API_KEY` to `OPENCODE_API_KEY` — is rejected because the error can then name neither variable honestly, and a hidden second name is the same vendor coupling the shape removes.
- **The new default host has not been exercised with a key by this repository.** The probe above establishes reachability and the auth requirement, not the response union or the model catalog: `jev-1.13-free` is the identifier measured at opencode's host, and a different host may name its models differently. Specify must run the live probe against `api.typesafe.ai` once the member supplies the key (§11), and `[jev] model` exists precisely so a host's own identifier can be configured. If the keyed run shows a different response union, that is a wire difference and belongs to the second-provider ticket, not to a default.

## 11. Next falsifiable experiment

At the implementation head, from a clean checkout:

```bash
uv run python -c "from functualize_decision_jev import JevConfig; c = JevConfig(); print(c.credential_env, c.endpoint)"
uv run pytest plugins/domains/functualize-decision-jev/tests/ -q
uv run pytest plugins/domains/functualize-decision-jev/examples/ -q
uv build --package functualize-decision-jev
```

Expected: `JEV_API_KEY https://api.typesafe.ai/v1/systemone`; package-local hermetic tests and example tests pass without a key, including one that sets `credential_env` to another name and asserts both the header the provider sends and the `not_configured` detail naming that name, and one that leaves `[jev]` absent and asserts the header is read from `JEV_API_KEY`; the live test reports a skip; the build succeeds. Failure to collect functional tests from the package path, inability to run the documented example, or a provider that ignores a configured `credential_env`/`endpoint` falsifies this shape's readiness claim.

## 12. Open questions

**How far does "provider agnostic" go?** Three concrete answers, and this shape selects the first.

*Selected — the target is configuration.* The package keeps the Jev wire and makes the two service facts settings:

```toml
[jev]
endpoint = "https://decisions.internal.example/v1/systemone"
credential_env = "ACME_DECISION_KEY"
```

*Not in this package — a different wire behind the same gate.* An OpenAI-compatible backend is a second provider package registering the same `decision` strategy; `register_strategy` (`src/functualize/_gate/_registry.py:42-54`) accepts it without touching Jev.

*Not reachable yet — a secret resolved by the chain.* `credential = { vault = "jev.api_key" }` needs `ConfigurationView` to expose a secret resolver; it does not today.

Recommendation: the selected one, because it removes the vendor from the package without redesigning the wire, and because the other two are a package and a core port respectively — each a ticket of its own, neither a condition of Tier 1. What proceeds regardless: the separate MCH-298 credential decision and the shared generated CI matrix.

## 13. Outcome

Proposed for member review on MCH-294. Revision 4 (2026-11-30) moves the default endpoint to System One's own service, `https://api.typesafe.ai/v1/systemone`, on the member's review of revision 3, and records the unauthenticated probe that shows it answering and requiring a key. Revision 3 (2026-11-30) had answered revision 2 (`c1f21b7e`): both defaults now name System One rather than a product — the key's variable defaults to `JEV_API_KEY`, matching the `JEV_*` spelling the chain already gives `JEV_ENDPOINT`, `JEV_MODEL` and `JEV_TIMEOUT_SECONDS` — with opencode's service documented as one worked example where the key keeps opencode's own name. Revision 2 had answered revision 1 (`fe3cd5f8`) by making the target configuration at all. The 0.1.0 upgrade path is recorded in §10. No approval has been given at this SHA; Specify, Plan, and implementation remain gated until the issue's fixed-SHA approval protocol is complete.
