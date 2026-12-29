# ADR-043: Rise Is a Convention on the Public API, Never a Dependency of Core

**Status**: accepted — specified, not implemented; Execute is gated on a released Functualize 0.5.0
**Date**: 2026-10-30
**Deciders**: owner, through the approved Rise design, its changes confirmed on
2026-10-19 and the answers of 2026-10-30.

## Context

Rise defines typed operational subjects, contracts, observations, dependency
routing, and convergent operations. RiseKit supplies reusable authoring bases
and contract checks. A provider package owns contracts and implementations.
Functualize discovers, configures, and runs ordinary jobs. A Cloudflare Worker
plus D1 provider is the forcing case.

Before this decision, a documented subjects example listed verbs by hand, so a
changed verb meant edits in several places. Core could discover module
functions but not a job class's methods, and had no public resolved-secret
read. Both gaps belong to core prerequisites with their own owners, not to
Rise.

## Decision

**Boundary B1–B6.** Core imports no Rise package and this feature changes no
`src/functualize/` module. Core prerequisites have separate owners. A provider
using Rise without RiseKit works; RiseKit adds no semantics Rise cannot judge.
Rise invokes provider operations through `Invoke`, never by calling them
directly. RiseKit carries no provider; the Cloudflare provider has its own
distribution. Rise adds no discovery path or job loader.

```text
provider package -> RiseKit -> Rise -> public Functualize API
provider package ------------> Rise -> public Functualize API
```

- **Distributions.** `functualize-rise` defines the convention, commands, and
  routing. `functualize-risekit` depends on Rise and supplies typed substrate
  bases and conformance helpers without a provider.
  `functualize-rise-cloudflare` is a separate provider package. All three
  depend on Functualize public API only.
- **Declarations.** `Subject` is a frozen, typed, serializable pydantic model.
  Construction does no operational I/O. An abstract contract declares a
  namespace-owned `ns.name@major` identity, abstract operations, and a
  realization type; it is never a job class. A concrete implementation uses
  Functualize `@job(group=...)`. A concrete subject without a contract ancestor
  uses `local:<name>` identity.
- **Ordinary jobs.** Core class discovery exposes one ordinary Functualize job
  per method of the concrete job class. All its operations share the class
  group's config section and remain callable through
  `func <group> <operation>` without Rise. The concrete class itself owns
  ordinary jobs; Rise does not scan, rebind, or create a second loader.
- **The address stays in Rise.** Rise dispatches to the canonical job with
  explicit field values and the operation name; the subject address does not
  cross into core as an invocation input (owner decision). The
  only core-side read derived from a subject address is the vault secret read
  at that address (F6). Rise adds no invocation input.
- **Secrets.** An unset secret comes from a public core vault read for
  `(group, field)` at the subject address under the active environment, with
  nearest-ancestor lookup. Secret bytes never appear in descriptors, findings,
  diagnosis, realizations, logs, or run records.
- **Prerequisites are consumed, not emulated.** A **released** Functualize 0.5.0
  must include class-based discovery and scoped vault v3.
  The public resolved-secret read is F6, a generic core amendment whose
  spelling belongs to the vault owner. Rise must not emulate them privately.

All plugin-to-core arrows use public API. Core-to-Rise arrows are forbidden.

## Consequences

### Positive

- A provider works with plain Functualize: its jobs run through
  `func <group> <operation>` with no Rise installed.
- Rise cannot grow a second discovery path, loader, or core invocation input,
  so core's peer layers stay independent and `_app/` stays the only composition
  root.

### Negative

- Rise cannot start before the core prerequisites ship in a released 0.5.0. An
  unmet prerequisite returns the feature to Specify rather than gaining a
  workaround.
- Contract subject, realization, and observation form parallel hierarchies.
  This is accepted: the typed realization and observation are binding shape
  requirements, and collapsing them would lose contract-specific types.

### Neutral

- Realizations go through a persistence Protocol with a local backend, because
  the shape requires a port that can support a later shared backend.
- Module names, builders, JSON schema details, and the F6 function name remain
  provisional where the Rise specification says so. Released 0.5.0 owns core API
  spelling.

## Alternatives Considered

| Alternative | Pros | Cons | Why rejected |
|-------------|------|------|-------------|
| Rise scans subject classes and binds their methods itself | No wait on core class discovery | A second loader beside core discovery; jobs would differ with and without Rise | B6: Rise adds no discovery path or job loader |
| Pass the subject address into core as an invocation input | Core could resolve per-address configuration directly | A Rise concept leaks into every core invocation | Owner decision: the address stays in Rise; F6 is the only address-derived core read |
| One `functualize-rise` distribution holding the toolkit and providers | Fewer packages | Providers would force RiseKit on users and tie provider releases to Rise | B3/B5: a provider works without RiseKit, and RiseKit carries no provider |

The full revision 7 record (spec, contracts, plan) is recoverable from
PR #132 at `673d2fc9`; see `.spec/STATUS.md` → *Rise / RiseKit foundation*.

## Addendum — where Rise's source lives (2026-11-12)

**Deciders**: maintainer, 2026-11-12. The approved Rise design sets Rise's
boundary but not its source repository; this addendum records that choice.

**Decision.** Rise's source lives in its own repository, not in this one.

| Repository | Owns |
|---|---|
| `raicing-ai/functualize` (this one) | the Functualize public API that Rise depends on, and the durable record of the Rise convention: this ADR, ADR-044 and the `.spec/STATUS.md` entry |
| the Rise repository | the source, tests, release workflow and product documentation of `functualize-rise`, `functualize-risekit` and provider distributions such as `functualize-rise-cloudflare` |

- **Rise is not published until it is usable.** Publishing its packages is a
  separate maintainer decision.
- **Rise keeps its own release cadence.** It does not ride Functualize's tags.
  It depends on a *released* Functualize, so the entry gate above is
  unchanged: a released 0.5.0 must contain class-based discovery
  and scoped vault v3, and F6 must exist as a public read.

**What this repository does not depend on.** No build step, test, CI job,
package dependency or submodule in `raicing-ai/functualize` reaches into the
Rise repository. Everything here builds, tests and reads without it. The
boundary above (B1–B6) is unchanged: core imports no Rise package, and Rise
depends on the public Functualize API only.

### Consequences

- **Positive.** Rise develops on its own cadence.
- **Negative.** A change that crosses the boundary is no longer one PR. It
  needs a source PR in each affected repository, and the pair must be tested
  together.
- **Superseded.** The earlier in-tree placement of the three distributions
  under `plugins/` in this repository, and their lockstep release with
  Functualize, are superseded.

### Alternatives considered

| Alternative | Why rejected |
|---|---|
| Rise under `plugins/` in `raicing-ai/functualize` | The first commit would publish Rise before the maintainer considers it usable, and Rise would inherit Functualize's tags and release workflow. Its one advantage, atomic core-and-Rise PRs, does not outweigh that. |
