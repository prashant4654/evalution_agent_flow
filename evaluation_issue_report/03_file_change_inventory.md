# File Change Inventory

Detailed changelog for every file touched during the evaluation module overhaul. All paths are relative to `Agentflow/`.

---

## Modified Files (14)

### 1. `agentflow/evaluation/execution/result.py`

- **Change type:** Major rewrite
- **Lines:** 108
- **Classes affected:** `ExecutionResult`, `NodeResponseData` (new)
- **What changed:**
  - `ExecutionResult` converted from a plain Python class to a Pydantic `BaseModel`
  - New `NodeResponseData(BaseModel)` class added — serialisable snapshot of a single AI-node invocation with 7 fields: `node_name`, `input_messages`, `response_text`, `has_tool_calls`, `tool_call_names`, `is_final`, `timestamp`
  - `ExecutionResult` fields now use `Field(default_factory=list)` for proper default handling
  - New fields: `messages`, `node_responses` (list of `NodeResponseData`), `node_visits`, `duration_seconds`
  - `@property tool_trajectory` added — filters trajectory to TOOL-only steps
  - `to_dict()` deprecated as a thin wrapper over `model_dump()`
  - `__repr__` shows counts for tools, steps, nodes, response length
- **Why:** Enables validation, JSON serialisation, and consistent data flow through the pipeline

---

### 2. `agentflow/evaluation/execution/__init__.py`

- **Change type:** Minor update
- **Lines:** 14
- **What changed:** Added `NodeResponseData` to `__all__` exports alongside `ExecutionResult`
- **Why:** Makes the new model importable from the package level

---

### 3. `agentflow/evaluation/eval_result.py`

- **Change type:** Moderate update
- **Lines:** 403
- **Classes affected:** `EvalCaseResult`
- **What changed:**
  - 3 new fields added to `EvalCaseResult`: `messages: list[dict[str, Any]]`, `node_responses: list[dict[str, Any]]`, `node_visits: list[str]` — all with `Field(default_factory=list)`
  - `EvalCaseResult.success()` classmethod updated to accept `messages`, `node_responses`, `node_visits` as optional keyword arguments
- **Why:** Carries enriched execution data through to reporters for display

---

### 4. `agentflow/evaluation/evaluator.py`

- **Change type:** Major rewrite
- **Lines:** 786
- **Class affected:** `AgentEvaluator`
- **What changed:**
  - **Imports expanded:** `RougeMatchCriterion`, `ConversationGoalsCriterion`, `ExactMatchCriterion`, `HallucinationCriterion`, `SafetyCriterion`, `FactualAccuracyCriterion`, `NodeResponseData`
  - **`_create_criterion()` registry** (lines 147–183): Dict-based mapping expanded to 22 entries covering all 12 criterion types, including aliases (`"hallucination"` / `"hallucinations_v1"`, `"safety"` / `"safety_v1"`, `"factual_accuracy"` / `"factual_accuracy_v1"`)
  - **Parallel eval race condition fixed** (lines 339–378): Fresh `TrajectoryCollector` created per evaluation case instead of sharing one across all cases. Uses `asyncio.Semaphore(max_concurrency)` with `return_exceptions=True`
  - **Multi-turn evaluation implemented** (lines 460–500): Loop iterates all `case.conversation` turns, accumulates `cumulative_messages`, appends assistant response after each turn
  - **`_execution_from_collector()` rewritten** (lines 391–430): De-duplicates messages via `seen_contents` set, serialises `NodeResponse` dataclasses to `NodeResponseData` Pydantic models, captures full trajectory (NODE + TOOL), calculates duration
  - **`EvalCaseResult.success()` call** now passes `messages`, `node_responses`, `node_visits`
- **Why:** Fixes the 5 most critical data-correctness bugs in the evaluation pipeline

---

### 5. `agentflow/evaluation/collectors/trajectory_collector.py`

- **Change type:** Significant update
- **Lines:** 651
- **Classes affected:** `TrajectoryCollector`, `PublisherCallback`
- **What changed:**
  - **Logging added:** `import logging` with debug-level instrumentation
  - **`_pending_tool_calls` dict** (line 321): `dict[str, dict]` for START/END event merging, keyed by `tool_call_id`
  - **`_process_tool_event()` rewritten** (lines 443–476): START events are parked in `_pending_tool_calls`; END events merge with pending START data (preferring START args); if no pending match on END, creates ToolCall directly
  - **`_process_node_event()`** refactored with early-return pattern and debug logging
  - **`PublisherCallback._build_event()`** handles Pydantic models via `hasattr(t, 'name')` and `hasattr(t, 'model_dump')`
  - **`reset()`** now also clears `_pending_tool_calls`
- **Why:** Prevents duplicate tool calls from START+END events and ensures data integrity

---

### 6. `agentflow/evaluation/config/eval_config.py`

- **Change type:** Moderate update
- **Lines:** 403
- **Class affected:** `ReporterConfig`
- **What changed:**
  - 3 new boolean fields (lines 231–262): `include_node_responses: bool = True`, `include_actual_response: bool = True`, `include_tool_call_details: bool = True`
  - Existing `timestamp_files: bool = True` field also present
- **Why:** Gives users granular control over what data appears in evaluation reports

---

### 7. `agentflow/evaluation/reporters/console.py`

- **Change type:** Significant update
- **Lines:** 342
- **Class affected:** `ConsoleReporter`
- **What changed:**
  - Inherits from `BaseReporter` (was standalone class)
  - `generate()` method added to satisfy ABC interface
  - Constructor gained `include_trajectory`, `include_actual_response` params
  - Rich display in `_print_case()`: actual response, tool calls (via `format_tool_calls`), trajectory timeline, node responses with `[FINAL]` markers, criterion details with `reason`
  - `_print_footer` uses shared `format_timestamp()` utility
  - Per-instance `_C` color holder avoids mutating shared class state
- **Why:** Console output now shows the same rich execution data as HTML/JSON

---

### 8. `agentflow/evaluation/reporters/html.py`

- **Change type:** Significant update
- **Lines:** 687
- **Class affected:** `HTMLReporter`
- **What changed:**
  - Inherits from `BaseReporter`
  - Constructor gained `include_actual_response`, `include_tool_call_details`, `include_node_responses`, `include_trajectory` params
  - New CSS styles: `.detail-section`, `.response-box`, `.tool-table`, `.trajectory-timeline`, `.traj-step`, `.node-box`, `.criterion-reason`
  - `CASE_ITEM_TEMPLATE` expanded with `response_section`, `tool_section`, `trajectory_section`, `node_section` placeholders
  - `_render_case()` builds 5 expandable `<details>` sections: Agent Response, Tool Calls table, Execution Trajectory timeline, Node Responses, Criteria with reasons
  - Interactive JS for expand/collapse and status filter buttons
- **Why:** HTML reports transformed from criteria-only scores to full execution transparency

---

### 9. `agentflow/evaluation/reporters/json.py`

- **Change type:** Moderate update
- **Lines:** 258
- **Classes affected:** `JSONReporter`, `JUnitXMLReporter`
- **What changed:**
  - Both classes inherit from `BaseReporter`
  - Both implement `generate()` method from ABC
  - `JSONReporter` constructor gained `include_node_responses`, `include_actual_response`, `include_tool_call_details` params
  - `to_dict()` consistently strips `actual_tool_calls`, `node_responses`, `actual_response` when corresponding flags are `False` (previously only `actual_trajectory` was filtered)
  - `JUnitXMLReporter` uses `format_timestamp()` from shared utils
- **Why:** JSON output now respects all granular filtering flags consistently

---

### 10. `agentflow/evaluation/reporters/manager.py`

- **Change type:** Moderate update
- **Lines:** 267
- **Class affected:** `ReporterManager`
- **What changed:**
  - Imports `format_timestamp` from `_utils`
  - `_run_console()`: passes `include_trajectory`, `include_actual_response` via `getattr(self.config, ...)` with `True` defaults
  - `_run_json()`: passes `include_details`, `include_trajectory`, `include_node_responses`, `include_actual_response`, `include_tool_call_details`
  - `_run_html()`: passes `include_details`, `include_actual_response`, `include_tool_call_details`, `include_node_responses`, `include_trajectory`
  - `_build_stem()` uses `timestamp_files` flag from `ReporterConfig`
- **Why:** Bridges new `ReporterConfig` fields to all reporter constructors

---

### 11. `tests/evaluation/test_phase2_criteria.py`

- **Change type:** Test fixes
- **Lines:** 437
- **What changed:**
  - 3 `ResponseMatchCriterion` tests changed to use `RougeMatchCriterion` (the criterion class that actually exists in the registry)
  - 4 `ExactMatch`/`ContainsKeywords` tests updated to pass `ExecutionResult` instead of `TrajectoryCollector` as the `actual` argument to `evaluate_sync()`
  - Added imports: `from agentflow.evaluation.execution.result import ExecutionResult`, `RougeMatchCriterion`
- **Why:** Tests were using non-existent criterion classes and wrong argument types

---

### 12. `tests/evaluation/test_trajectory_collector.py`

- **Change type:** Test fix
- **Lines:** 257
- **What changed:**
  - `test_collect_tool_execution_event` updated to send an `EventType.END` event (not START) with both `args` and `result` fields, verifying the production END-event path
  - Separate test `test_collect_tool_result_event` tests START→END merging with matching `tool_call_id`
- **Why:** Tests now exercise the actual START/END merging flow

---

## New Files (1)

### 13. `agentflow/evaluation/reporters/_utils.py`

- **Lines:** 88
- **Functions:**
  - `ensure_parent_dir(path)` — creates parent directories if needed
  - `format_timestamp(ts, fmt)` — UNIX timestamp to formatted date string
  - `case_display_name(result)` — returns `name or eval_id` for display
  - `case_status_info(result)` — returns `(status_key, icon_char)` tuple
  - `truncate(text, max_len=200)` — truncates with ellipsis
  - `format_tool_calls(tool_calls)` — normalises tool-call dicts/models into display dicts
  - `_compact_json(obj)` — one-line JSON, truncated
- **Imported by:** `console.py`, `html.py`, `json.py`, `manager.py`
- **Why:** Eliminates duplicated formatting logic across 4 reporter files

---

## Deleted Files (1)

### 14. `trajectory_collector.py` (top-level, outside `agentflow/`)

- **Was:** A stale copy of `agentflow/evaluation/collectors/trajectory_collector.py`
- **Why deleted:** Caused confusion — imports could resolve to the wrong file. The canonical location inside the evaluation package is the only version that should exist.
