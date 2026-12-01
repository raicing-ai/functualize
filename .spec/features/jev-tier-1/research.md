## Research — jev-tier-1 (Specify retrieval pass)

Findings from the Specify retrieval pass that change what `spec.md` must say beyond the
approved shape (`shape.md` at `13d13bf529240f2b91bf9fefaf464cf615103f29`). Every finding
carries the command that produced it. Findings that are simply true are in `spec.md` §2.

### R1 — The default key name collides with the `[jev]` section's environment namespace

The approved default is `credential_env = "JEV_API_KEY"`. The chain's environment
source enumerates a section's keys as *every* variable that starts with `SECTION_`
(`src/functualize/_config/sources.py:259-275`, `EnvSource.keys`), and `resolve_model`
hands every resolved key to the model's constructor (`src/functualize/_app/impl.py:932-934`).
So an exported `JEV_API_KEY` is resolved as a fifth `[jev]` key, `api_key`. `JevConfig`
has no such field. The construction raises, and `_plugin._resolve_config` falls back to the
defaults with a warning. **The whole section is discarded.**

Measured at `13d13bf5` with the plugin installed, in a clean project directory, with
`HOME` and all three `XDG_*` roots isolated (the probe script is not committed):

```text
### env: JEV_ENDPOINT=https://gw.example/v1/systemone
config: JevConfig(model='jev-1.13-free', endpoint='https://gw.example/v1/systemone', timeout_seconds=30.0)

### env: JEV_ENDPOINT=https://gw.example/v1/systemone JEV_API_KEY=sk-sentinel-xyz
WARNING functualize_decision_jev._plugin: JevPlugin: the [jev] config section could not be
used (JevConfig.__init__() got an unexpected keyword argument 'api_key'); using the defaults
config: JevConfig(model='jev-1.13-free', endpoint='https://opencode.ai/zen/v1/systemone', timeout_seconds=30.0)

### env: JEV_ENDPOINT=https://gw.example/v1/systemone OPENCODE_API_KEY=sk-sentinel-xyz
config: JevConfig(model='jev-1.13-free', endpoint='https://gw.example/v1/systemone', timeout_seconds=30.0)
```

The shape's own argument for the name — "the chain spells a section's keys `SECTION_KEY`,
so `JEV_API_KEY` makes the four settings one family" — is exactly why it collides. The
chain cannot tell a credential in that family from a setting. Unaddressed, the default
configuration of UC-1 ignores every `[jev]` setting the moment the key is exported, and
warns on every boot.

The warning carries the key's *name* (`api_key`) and not its value, so nothing leaks today.
`resolve_section` has two other callers (`src/functualize/_cli/tui/chain_resolution.py:138`,
`:523`). Both resolve a *job's* or a *group's* section, never `jev`
(`rg -n "resolve_section\(" src/ plugins/*/*/src`). So no surface displays the value.

**Resolved (member, 2026-12-01):** the approved default stands. `[jev]` is built from its four
declared fields only, and every other key is ignored silently (`spec.md` B3). The same defect
exists for any stray `JEV_*` variable or file typo, which reset the section today. The rule
aligns Jev with ADR-042 and with how jobs and the `[ai]` / `[mcp]` plugins already treat
unknown keys.

### R2 — No CI job will collect a package-local Jev suite before the shared matrix lands

`testpaths = ["tests"]` (`pyproject.toml:185`), so root `pytest` never collects
`plugins/**`. Two hand-written jobs run plugin suites: `plugin-mcp`
(`.github/workflows/ci.yml:277-299`) and `plugin-substrate-sqlite` (`:312-334`). The
`examples` job runs `uv run pytest examples/ -v`, root examples only (`:267`).
The generated `plugin-suites` matrix does not exist yet. On `origin/master` at
`736375b0`, `git grep -n "test_every_plugin_has_a_ci_leg\|plugin-suites"` returns nothing.

So **moving** `tests/plugins/test_jev_*.py` into the package removes 63 tests from
`test-fast` and `test-full`, and nothing in CI runs them, or the new example, until the matrix
lands. The dispatch for this ticket forbids a hand-written job. **Mirroring** keeps CI
coverage but creates two copies that drift. **Resolved (member, 2026-12-01):** move the tests, delete the root
copies, and add one hand-written job marked `TRANSITIONAL` until the matrix replaces it
(`spec.md` B12, AC-7).

### R3 — superseded (revision 3): `credential_env` contradicted recorded prior art

**Superseded on 2026-12-01.** The member's credential amendment drops `credential_env`, and the
key becomes the secret `[jev]` setting `api_key`, which is what ADR-008 and the configuration
guide prescribe. The contradiction below no longer exists. It is kept as the record of why the
design moved.

`docs/guides/configuration.md:529-543` ("Where credentials come from") and ADR-008
(`contributor/adr/008-secret-discoverability.md:9-20`) record that a config file has no
vocabulary for naming a secret's location. A `${env:VAR}` indirection was considered and
**rejected**, because it "resolves to the same environment variable the field would have read
anyway". `credential_env` is a config value that names a secret's location.

Why the contradiction is accepted (the reasoning that `spec.md` §3 carries):

- The rejected `${env:VAR}` pointed a *chain-resolved field* back at the variable the
  ladder would already read, so it bought nothing. Jev's credential is **not** a chain field at
  all. `ConfigurationView` exposes `resolve_model` only
  (`src/functualize/_types/host.py:172-181`), so a plugin cannot reach the ladder's
  secret handling. Today's code reads one hard-coded variable from `os.environ`
  (`_provider.py:222-223`). `credential_env` changes *which* variable that is: the
  difference the rejected syntax lacked.
- The rejection's stated danger is a real value pasted where a reference belongs. `spec.md`
  B4 answers it directly: a `credential_env` that is not a legal variable name is refused,
  and its value is never echoed.
- The stronger form, a chain-resolved secret (`[[vault_secret]]`, ADR-016 §8), is the
  shape's rejected candidate (§9), because it needs a core port.

ADR-030 (`contributor/adr/030-decisions-are-candidates-not-authority.md:28-46`, `:69-81`)
is consistent with the spec. The provider still proposes, and the gate's declared rule still
decides. Nothing in this feature touches the seam.

### R4 — Revision 3 probes: a secret plugin field

Each probe is a short `uv run python -c` script at this branch; none is committed.

- `functualize.app.utils.is_secret_field` reads `False` for a Pydantic field
  `api_key: Secret[str] | None = None`, because `is_secret_annotation` does not unwrap a union
  (`src/functualize/_types/redaction.py:277-287`). With `json_schema_extra={"secret": True}` it
  reads `True`. An optional secret field must carry the flag.
- `repr` of a model holding `Secret[str]` shows `api_key=Secret('•••')`. Extra keyword
  arguments are ignored by Pydantic's default.
- A `ValidationError` for `timeout_seconds="soon"` lists `input_value='soon'` in its `str()`,
  but `[".".join(map(str, e["loc"])) for e in err.errors()]` is `["timeout_seconds"]`.
- `uv run python -X importtime -c "import functualize_decision_jev"` already imports `pydantic`
  (41 ms cumulative, through `functualize.plugin`), and neither `urllib.request` nor
  `http.client`. A Pydantic `JevConfig` at the package root adds no new heavy import.
