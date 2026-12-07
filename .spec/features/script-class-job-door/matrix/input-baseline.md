## Wave 0 input, host and workflow baseline

Source tree `4d6ca7b64805f4225256324e9588ed23e82c7dc2`; production merge base and parent target `c75009a5e644d44666f257e6e0cffce2ad7124bd`. No production code was changed. The new tests in `tests/engine/test_effective_input_preparation.py` and `tests/workflow/test_input_preparation_walk.py` are explicit baseline and future-behavior witnesses. An xfail states a known unfixed behavior, never a passing feature claim. The temporary `.venv` is checkout-local: `uv sync --frozen --all-packages --all-extras` installed the optional `functualize-substrate-sqlite` workspace package without changing `pyproject.toml` or `uv.lock`.

| Approved risk | Smallest source-backed witness | Current verdict / later gate |
| --- | --- | --- |
| F1: explicit run-scoped collector capability | `test_run_request_declares_explicit_collector_capability` checks dataclass fields | strict xfail; Wave 1 adds the field before preparation |
| F2: no ambient collector/host leakage | `test_ambient_collector_does_not_authorize_unmarked_missing_config`; existing `test_missing_config_prompt.py` and `test_run_request_stdin.py` | strict xfail for ambient T45 collection; 38 legacy host/pipe/no-read/JSON tests pass |
| F3: one preparation contract and aggregate findings | `test_current_binder_stops_at_first_missing_input` and `test_submission_reports_both_independent_missing_inputs` | current binder first-refusal green; aggregate submission strict xfail, owned by Wave 3 |
| F4: metadata-only preview, no default factory | `test_discovery_metadata_does_not_run_model_default_factory` with valid local config annotation rebound before registration | strict xfail; observed one factory call during admission; Wave 2/3 must remove it from metadata paths |
| F5: unmarked bare boolean false remains a value | `test_null_false_and_empty_are_supplied_values`; existing binder/default tests | green; Wave 1/3 keep false, do not treat it as missing |
| F6: absence distinct from None/false/empty/cancel | same value test plus `test_cancelled_collection_never_starts_effecting_attempt` | explicit None/False/empty green; cancellation does not execute body but records one premature attempt (strict xfail); marker-specific presence matrix remains Wave 3 |
| F7: reached workflow preparation, replay and effect boundary | `test_missing_effecting_step_does_not_execute_body`, cancellation test, and all `test_effecting_recovery.py` cases | missing/cancel do not execute body but `EffectRecovery.begin` is called and persists attempt 1 (strict xfails); document and SQLite replay/recovery green; marked-input integration remains Wave 6 |
| F8: invalid FromStep declaration before skip | `test_unknown_from_step_precursor_is_refused_before_any_attempt` | **partial precursor only**: unknown `FromStep` on a reached step is a strict xfail. Actual invalid `FromStep` + `PromptIfMissing` pair and skipped-branch refusal are untested here because the latter marker does not exist; tasks 1.1 and 6.1 own the integrated witness. |

The legacy T45 collector remains valid behavior on its own supported surface until the single live cutover in task 6.4; its current ambient behavior is intentionally xfailed by the new authorization witness. A failed or invalid submitted answer must terminate that submission; there is no silent retry. A later *new invocation* may prepare against a new generation. Wave 3 owns the one-use token and the generation-change-before-consumption refusal; this baseline does not claim that mechanism exists. In-process Wave 0 tests now override the shared test HOME with a per-test HOME, all four XDG roots and `Path.home`; the subprocess grouping fixture already sets private HOME and all four XDG roots per door.

The both-store selection in `test_effecting_recovery.py` ran with SQLite installed. Its `test_loop_doubt_is_specific_to_its_pass` and `test_a_consumed_verdict_never_answers_a_second_attempt` each parametrize `document` and `sqlite`; neither backend is an environment xfail. Current host stdout remains JSON-clean in the selected `test_log_does_not_contaminate_stdout_with_json_output`; this is legacy compatibility evidence, not proof of the later shared host seam.

### Input and both-store command

`timeout 570 uv run pytest -q -rx --no-header tests/engine/test_effective_input_preparation.py tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py`

```text
.x.xxx..x..................                                              [100%]
=========================== short test summary info ============================
XFAIL tests/engine/test_effective_input_preparation.py::test_submission_reports_both_independent_missing_inputs - unfixed engine reports only the first missing input
XFAIL tests/engine/test_effective_input_preparation.py::test_discovery_metadata_does_not_run_model_default_factory - unfixed admission calls the model default factory
XFAIL tests/engine/test_effective_input_preparation.py::test_run_request_declares_explicit_collector_capability - unfixed request has no explicit run-scoped collector
XFAIL tests/engine/test_effective_input_preparation.py::test_ambient_collector_does_not_authorize_unmarked_missing_config - T45 still accepts an ambient app surface
XFAIL tests/workflow/test_input_preparation_walk.py::test_unknown_from_step_precursor_is_refused_before_any_attempt - unfixed graph does not reject unknown FromStep marker early
22 passed, 5 xfailed in 28.38s
```

### Legacy host and pipe command

`timeout 570 uv run pytest -q --no-header tests/config/test_missing_config_prompt.py tests/engine/test_run_request_stdin.py tests/cli/test_stdout_emission_unit.py::TestLogRoutingToStderr::test_log_does_not_contaminate_stdout_with_json_output`

```text
......................................                                   [100%]
38 passed in 2.68s
```

The first attempt at the host selection named a non-existent class (`TestLoggingWithStdoutEmission`) and collected zero tests (pytest exit 4). The corrected node above collected and passed. The first factory probe used a local annotation that discovery could not evaluate; after binding the valid model annotation before registration, the probe still failed because the factory ran once. It is the latter, valid witness recorded as a strict baseline xfail; the initial invalid fixture is not treated as product evidence.

### Review repair of attempt and isolation evidence

The preceding command log is the original Wave 0 historical run, before the attempt spy was added. The new `EffectRecovery.begin` spy independently records calls and compares them with the persisted step `attempt` counter before raising the expected `PrematureAttemptError`; the strict xfail names only that exception, so a different failure remains red. Both missing and cancelled cases observed one begin call and persisted attempt 1. Neither executes the body. `test_unknown_from_step_precursor_is_refused_before_any_attempt` is only a reached-step unknown-reference precursor, not the invalid marker pair or skipped branch.

`timeout 570 uv run pytest -q -rx --no-header tests/engine/test_effective_input_preparation.py tests/workflow/test_input_preparation_walk.py tests/workflow/test_effecting_recovery.py`

```text
.x.xxxxxx..................                                              [100%]
XFAIL test_submission_reports_both_independent_missing_inputs - first missing input only
XFAIL test_discovery_metadata_does_not_run_model_default_factory - factory during admission
XFAIL test_run_request_declares_explicit_collector_capability - no run-scoped collector
XFAIL test_ambient_collector_does_not_authorize_unmarked_missing_config - ambient T45 surface
XFAIL test_missing_effecting_step_does_not_execute_body - premature begin, persisted attempt 1
XFAIL test_cancelled_collection_never_starts_effecting_attempt - premature begin, persisted attempt 1
XFAIL test_unknown_from_step_precursor_is_refused_before_any_attempt - unknown reference precursor
20 passed, 7 xfailed in 10.04s
```

Smallest falsifier with xfail handling disabled: `timeout 90 uv run pytest -q --runxfail --no-header tests/workflow/test_input_preparation_walk.py::test_missing_effecting_step_does_not_execute_body` exits 1 as intended. It reports `attempt_calls=['charge']`, persisted `{'status': 'failed', 'effecting': True, 'attempt': 1, ...}`, and `PrematureAttemptError: begin called 1 time(s)`. Final status alone had hidden the recorded attempt.
