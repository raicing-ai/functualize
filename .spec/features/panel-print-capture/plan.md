# Panel Print Capture — Plan

## Alignment

- **Approved shape:** `.spec/features/panel-print-capture/shape.md` at commit `03700ff08ef7ecd486b8cbe5058f64882b423570` (`Shape intent` permalink set on the issue, `Shape state = approved`, and reporter approval comment naming `03700ff08ef7ecd486b8cbe5058f64882b423570`).
- **Base revision note:** `sdd/panel-print-capture` is cut from `c66b0e3814a294053c8748d5f8953e1a2ca7d914`. While this branch was open, `origin/master` advanced by one commit (`a01b4a33295ae625bbb92cf54c4321f7c8ba38f1`), which touches zero files under `src/functualize/_cli/tui/` or `CHANGELOG.md`. Keeping the approved shape commit untouched preserves the exact `03700ff0` permalink.
- **In scope (from approved shape):**
  - `src/functualize/_cli/tui/app.py` (single lifetime `begin_capture_print` registration in `__init__`).
  - `src/functualize/_cli/tui/job_execution.py` (capture session `open()`/`close()` bracket around `app._func_app.execute(request)` inside `_panel_live_zone`, before status footers).
  - `src/functualize/_cli/tui/panel_print_capture.py` (new print target implementing single ordered outbox delivery with bounded wait and non-latching error/pre-start handling).
  - `tests/tui_audit/test_panel_print_capture.py` (protected behavioural suite, unchanged).
  - `tests/_cli/test_panel_print_capture_regression.py` (public regression suite covering pre-start, panel write errors, modal rendering, shutdown, slow UI, stalled loop, takeover ordering, and ownership concurrency).
  - `CHANGELOG.md` (`## [Unreleased]` entry).
- **Out of scope (from approved shape):**
  - Per-run or per-thread attribution of printed text, and a session-owned output buffer.
  - HTTP and MCP result delivery changes.
  - Prompt routing changes.
- **Adjacent surface overlap:** Open PR `#159` (host-owned terminal prompt routing) also edits `execute_job_sync` in `src/functualize/_cli/tui/job_execution.py` around `with _panel_live_zone(...)` and does not touch `src/functualize/_cli/tui/app.py`. The `job_execution.py` edit here stays tightly wrapped around `app._func_app.execute(request)` so rebasing in either order stays trivial.

## Design Skills Consulted

- `.claude/skills/python-design-patterns` (KISS, single responsibility, composition over inheritance).
- `design-patterns-refactoring` (Refactoring.Guru code-smell catalogue: dead code, speculative generality, long method, middle man, divergent change).

## Architecture (BEFORE / AFTER)

All changed modules live inside `src/functualize/_cli/tui/` (delivery layer). There are zero new inter-layer edges; all seven `import-linter` contracts in `pyproject.toml` remain intact.

```text
BEFORE (c66b0e38) — _cli/tui/ delivery layer

  src/functualize/_cli/tui/app.py
    └─ FunctualizeInlineTUI.__init__()    (no print subscriber registered)

  src/functualize/_cli/tui/job_execution.py
    └─ execute_job_sync()
         └─ _panel_live_zone
              └─ app._func_app.execute(request)
                   ├─ rc.log() ─────────► _TuiLogHandler ──────────► #output-log
                   └─ print()  ─────────► Textual _PrintCapture ───► (no subscriber; lost)


AFTER — _cli/tui/ delivery layer

  src/functualize/_cli/tui/app.py
    └─ FunctualizeInlineTUI.__init__()
         ├─ PanelPrintCapture(self)  ──────────────────────────────┐
         └─ begin_capture_print(..., stdout=True, stderr=True)     │ (once per app life)
                                                                   ▼
  src/functualize/_cli/tui/panel_print_capture.py  (stdlib + rich.text.Text)
    ├─ _lock + _written (threading.Condition)
    ├─ _token / _active (integer session ownership)
    ├─ _buffers {False: "", True: ""} (per-stream partial lines)
    ├─ _pending deque[(stderr, line)] ──► _hand_over_locked() ──► _outbox deque[(stderr, line)]
    ├─ _handed / _done monotonic counters (single FIFO order)
    └─ _flush_on_ui() ──► app.query_one("#output-log").write(Text(line, style="red" | ""))

  src/functualize/_cli/tui/job_execution.py
    └─ execute_job_sync()
         └─ _panel_live_zone
              ├─ capture_token = capture.open()       (ends prior session + flushes outbox)
              ├─ app._func_app.execute(request)
              │    ├─ rc.log() ─────────► _TuiLogHandler ──────────► #output-log
              │    └─ print()  ─────────► Textual _PrintCapture ───► PanelPrintCapture.post_message()
              └─ finally: capture.close(capture_token)
                   └─ hand pending → outbox, schedule _flush_on_ui, wait ≤ WAIT_SECONDS
  (after close)
  _write("✓ Done" / "✗ Failed" / "✗ Error") ───────────────────────► #output-log
```

### Diagnosis of prototype defects replaced by this design

1. **Permanent `_closed` latch (pre-start and panel write errors):** The earlier candidate set `_closed = True` when the event loop was unavailable (e.g., before the app started) or when a single `#output-log.write` raised. That conflated transient unavailability with permanent shutdown and disabled capture for the rest of the app's life. Removing `_closed` entirely ensures every later session starts usable.
2. **Multiple delivery paths:** Passing detached `pending` lists directly inside `call_soon_threadsafe(deliver)` closures allowed a later takeover or app-thread write to overtake an earlier timed-out batch. Moving every line through one `_outbox` with monotonic `_handed`/`_done` counters guarantees FIFO delivery order across timeouts, takeovers, and app-thread flushes.
3. **Unused tuple slot & dead state:** Tidying removes the unused `token` element from queue entries (`tuple[bool, str]` instead of `tuple[int, bool, str]`) and eliminates the dead `_closed` attribute.

## Surviving smells

1. **Broad `except Exception` without logging in `PanelPrintCapture._flush_on_ui` and `_deliver_until` / `post_message`** (`src/functualize/_cli/tui/panel_print_capture.py`) — *accepted compromise* (not on the Constitution's forbidden-patterns list): writing to `self._app.log` requires UI availability, and writing to stdlib `logging` can emit to captured `sys.stderr` and re-enter `PanelPrintCapture.post_message`. Dropping only the failing batch while advancing `_done` and notifying waiters is the smallest safe behaviour required by the shutdown and app-state rules. Maintainer review: not needed (mandated by the approved shape).
2. **Reads of private Textual attributes `_thread_id` and `_loop`** (`src/functualize/_cli/tui/panel_print_capture.py`) — *accepted compromise*: mirrors existing `src/functualize/_cli/tui/thread_marshal.py:39-42`. Textual does not expose a public bounded cross-thread flush without `call_from_thread`'s unbounded wait. Maintainer review: not needed.
3. **Defensive `getattr(app, "_panel_print_capture", None)`** (`src/functualize/_cli/tui/job_execution.py`) — *accepted compromise*: allows minimal test doubles calling `execute_job_sync` directly without constructing a full `FunctualizeInlineTUI`. Maintainer review: not needed.

## Files to change

- **Add:** `src/functualize/_cli/tui/panel_print_capture.py`
- **Modify:** `src/functualize/_cli/tui/app.py` (import + 2 lines in `__init__`)
- **Modify:** `src/functualize/_cli/tui/job_execution.py` (capture open/try/finally close around `execute`)
- **Add:** `tests/tui_audit/test_panel_print_capture.py` (protected suite, byte-for-byte unchanged)
- **Add:** `tests/_cli/test_panel_print_capture_regression.py` (clean public regression suite)
- **Modify:** `CHANGELOG.md` (`## [Unreleased]` entry)

## Risks

- **Timing-sensitive Textual tests under load:** `WAIT_SECONDS = 2.0` bounds stalled-loop waits without tripping the 5–10 s test bounds; tests synchronize on explicit `threading.Event`s and bounded UI polls.
- **Known unrelated flake:** Child-process tests in `tests/test_testing_fake_keyring.py` occasionally flake on unchanged `master` under load. Run separately so they are observed honestly without masking real results.
- **Unchanged protected test file:** `tests/tui_audit/test_panel_print_capture.py` must remain byte-for-byte identical to the supplied copy; do not auto-format or edit it.

## Verification and sabotage plan

1. **Bug confirmation (red on prototype):** Apply the earlier prototype temporarily and run the pre-start and panel-write-error regression tests against a real running app; confirm both fail.
2. **Quality gates (green on tidied implementation):**
   - `uv run ruff check src/ tests/ plugins/ examples/`
   - `uv run ruff format --check src/ tests/ plugins/ examples/`
   - `uv run mypy src/`
   - `uv run lint-imports`
   - `uv run pytest tests/tui_audit/test_panel_print_capture.py tests/_cli/test_panel_print_capture_regression.py -v`
   - Wave run: `tests/tui_audit/`, `tests/tui/`, `tests/_cli/`
   - Fast suite (with `tests/test_testing_fake_keyring.py` run separately)
3. **Sabotage suite (on committed code, one fault at a time, restored with `git checkout --`):**
   - Subscription wire removed (`app.py`)
   - Execution bracket removed (`job_execution.py`)
   - Pre-start disables capture permanently (`panel_print_capture.py`)
   - Single panel write error disables capture permanently (`panel_print_capture.py`)
   - `stderr` not styled red (`panel_print_capture.py`)
   - Output delivered after the status footer (`job_execution.py` / `panel_print_capture.py`)
   - Rich markup interpreted instead of literal `Text` (`panel_print_capture.py`)
   - Trailing spaces lost (`panel_print_capture.py`)
   - Takeover flush barrier removed (`panel_print_capture.py`)
4. **Repository checks:** `dead_code_delta.py`, `verify_spec_task_graph.py`, `verify_message_hygiene.py`, `sha256sum` on protected test file.
