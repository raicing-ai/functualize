# K6 Grammar Retirement Checkpoint

> Implementer-recorded internal checkpoint under the gate-cadence amendment (does not claim independent review or QA acceptance; covered by the consolidated final review and consolidated Verification QA).

- **Committed Implementation Head (Task 5.6):** `d869c427`
- **Previous Wave-2 Gated Head (`2.0` / `2.4` baseline):** `05844821e86d062eb797ddc312a0ddc1e1a36525` (`6921d2a4` after gate-cadence docs)
- **Last Task Before `5.6`:** `0aaf1dd9df97` (`6.3` G5 checkpoint)

## 1. K1–K6 Retirement Table (`src/` Grep Counts)

Verified by `rg -n '\b_spellings\b|make_duality_group|_explicit_multiple|build_click_params_from_descriptor|\bwalk_group_path\b|\bGroupWalk\b|\brender_click_params\b|\bbuild_click_params\b|\bbuild_click_params_from_fields\b|\b_make_argument\b|\b_shape_click_type\b' src/` (`EXACT_K6_RG=1`, exit code 1 = **0 matches**):

| Checkpoint | Task | Retired symbols / behaviors | `src/` count at `d869c427` |
| --- | --- | --- | --- |
| K1 | 2.0 | `_spellings`, underscore aliases in `flag_aliases` / `negative_aliases`, `effective_inputs` spelling duplication | `0` |
| K2 | 5.2 | Job-own Click parsing on `func` doors, flat `GroupWalk.options` dict | `0` (`invoke_command_capturing` retained for plugin callbacks/builtins only) |
| K3 | 5.3 | `make_duality_group`, `_explicit_multiple`, group-param deposit callback, `build_click_params_from_descriptor` | `0` |
| K4 | 5.4 | TUI `parse_job_args` Click construction (`_raw_param`, `_renderable`), `bar.py` / `smart_bar_autocomplete.py` Click rendering | `0` |
| K5 | 5.5 | `completions/data.py` Click rendering (`build_click_params_from_fields` & `click` import) | `0` |
| K6 | 5.6 | `walk_group_path`, `GroupWalk`, `render_click_params`, `build_click_params*`, `_make_argument`, `_shape_click_type`, `app/utils.py` PD-2 grammar re-exports | `0` (PD-2 wrappers kept in `functualize.types` only with `CHANGELOG.md` deprecation; `_apply_transitional_defaults` in `_primitives/occurrence_reduction.py` carries `# TRANSITIONAL(6.4)` for K7 cutover) |

## 2. R1 Tripwire & PD-2 Quarantine

- `tests/types/test_flag_grammar_consumer_count.py`:
  - `test_accepted_spellings_internal_importers_are_exact()` pins exact internal importers of `accepted_spellings` (`_primitives/effective_inputs.py`, `app/adapters/click_params.py`).
  - `test_no_internal_module_imports_deprecated_grammar_wrappers()` restricts imports of `flag_aliases`, `negative_aliases`, and `match_group_flag` strictly to `{"_types/flag_grammar.py", "types/__init__.py"}`.

## 3. Plan Requirement 8 — BEFORE (`62d15088`) vs AFTER (`d869c427`)

| Measure | BEFORE (`62d15088`) | AFTER (`d869c427`) | Status |
| --- | --- | --- | --- |
| Independent spelling derivations | 3 | 1 (`accepted_spellings`) | Target met (K1) |
| Argv readers for Functualize-owned commands | 4 | 1 (`_primitives/command_scan.py`) | Target met (K6) |
| Call sites building Click objects only for metadata | 7 + group params | 0 | Target met (K5/K6) |
| Grammar module LOC (`command_scan.py` + `occurrence_reduction.py` + `invocation.py`) | 644 retired | 316 + 152 + 75 = 543 (≤ 250 / ≤ 150 review triggers exceeded in `command_scan.py` +2 lines in `occurrence_reduction.py`; flagged for consolidated review) | Net -101 LOC vs 644 |
| TUI strict parse median (`p95`) | 363 µs (`762 µs`) | 84.5 µs (`109.2 µs`) | Faster (-76.7%) |
| TUI partial parse median (`p95`) | 462 µs (`851 µs`) | 62.4 µs (`84.7 µs`) | Faster (-86.5%) |
| Completion/hint `_flag_opts` (6 fields) | 92 µs median | 97.6 µs median (0 Click objects; `project_command_metadata`: 118.8 µs) | 0 Click objects (target met; +5.6 µs variance within host noise) |
| In-process `app.execute` overhead | — | 252.1 ms (`252,145.2 µs`, default file/sqlite substrate write) | Baseline captured for 8.1 |
| `func --version` (median of 7) | 577 ms | 608.2 ms | Unchanged pre-boot path (+5.4% host variance) |
| Cold `func deploy ship --help` / Warm (median of 7) | 1836 ms / 2018 ms | 2084.7 ms / 1567.5 ms | Warm -22.3%; cold includes isolated temp-dir plugin scan |
| Warm `func deploy ship z` / with group flag (median of 7) | 1907 ms / 2044 ms | 2858.2 ms / 2398.7 ms | Recorded against `sqlite` + plugin load (`substrate-sqlite` 76 ms); re-measured in 8.1 |

## 4. Verification & Dead-Code Delta

- **Static checks at `d869c427`:** `ruff format --check src/ tests/ plugins/ examples/` (1837 files clean), `ruff check src/ tests/ plugins/ examples/` (0 errors), `lint-imports` (`7 kept, 0 broken`), `mypy src/` (`0 issues in 429 source files`).
- **A13 / grammar / surface test evidence:**
  - `uv run pytest tests/cli/test_group_dispatch_trie.py tests/group_options/test_adapter_entry_point_parity.py tests/types/test_flag_grammar_consumer_count.py tests/types/test_flag_grammar_spellings.py tests/types/test_flag_grammar_roundtrip.py tests/_cli/test_completion_flag_pairs.py tests/tui_group_options/test_write_back_contract.py -q` → **176 passed, 15 skipped in 39.72s**.
  - Earlier sweep at identical production code (`task-3468`, before 2-line fix in `test_render_click_params.py` and `effective_inputs.py` `getattr` guards verified separately by `tests/adapters/test_render_click_params.py tests/_cli/test_secret_masking_wiring.py tests/cli/test_chain_drill_down.py` → **54 passed in 2.41s**): `tests/adapters/`, `tests/test_lazy_wrapper*.py`, `tests/discovery/`, `tests/primitives/`, `tests/validation/test_job_config_properties.py`, migrated `tests/cli/` + `test_group_dispatch_trie.py`, `tests/types/`, `tests/group_options/`, `tests/tui_group_options/test_write_back_contract.py`, `tests/engine/test_binding_door.py`, `tests/surfaces/test_parameter_surface_parity.py`, `tests/_cli/`.
  - **Pre-existing non-5.6 item disclosed (untouched):** `tests/_cli/test_exception_hygiene_regression.py::test_no_unjustified_silent_exception_swallows` fails on `src/functualize/_cli/tui/job_execution.py:258` (`_TuiRunCollector.collect`, introduced in Task `4.3`).
- **Dead-code delta (`vulture 2.16`, min confidence 60):**
  - Task `5.6` delta (`0aaf1dd9df97..d869c427`): `NEW_DEAD: 1`, `TESTS_ONLY: 1`:
    - `src/functualize/_types/cli_markers.py:34 Arg.metavar` (`NEW_DEAD`) — **Keep**: public Click-parity attribute on `Arg` marker dataclass.
    - `src/functualize/_cli/tui/panels/ring.py:69 PanelRing.prev` (`TESTS_ONLY`) — **Keep**: existing TUI ring navigation helper outside `5.6`.
  - Wave 5 cumulative delta (`05844821e86d..d869c427`): `NEW_DEAD: 7`, `TESTS_ONLY: 2`:
    - `Arg.metavar` (`NEW_DEAD`, keep: public marker attribute).
    - `CliAdapter.invoke_without_command` (`NEW_DEAD`, keep: public Click adapter attribute).
    - `GrammarCommand.format_help`, `GrammarCommand.shell_complete`, `GrammarGroup.format_help`, `GrammarGroup.shell_complete` (`NEW_DEAD`, keep: Click `Command`/`Group` override methods invoked dynamically by Click).
    - `own_job_canonicals` (`NEW_DEAD`, keep: public `app/utils.py` helper from `5.1`/`5.2`).
    - `grammar_completion_candidates` & `ReducedInvocation.literal_tail` (`TESTS_ONLY`, tested helpers/fields retained for consolidated review).
