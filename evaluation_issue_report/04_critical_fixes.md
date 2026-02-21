# Critical Fixes — Steps 1–7

Deep technical analysis of each critical fix, including the **root cause**, **what was broken**, **the fix**, and **verification**.

---

## Step 1: Parallel Evaluation Race Condition

**File:** `agentflow/evaluation/evaluator.py`
**Severity:** Critical

### Root Cause

The `AgentEvaluator._run_parallel()` method shared a **single `TrajectoryCollector` instance** across all concurrent evaluation cases. When multiple asyncio tasks ran graph executions simultaneously, they all wrote their trajectory data (tool calls, node visits, responses) into the same collector.

### What Was Broken

- Tool calls from Case A could appear in Case B's results
- `node_responses` from different cases were interleaved
- `final_response` was overwritten by whichever case finished last
- Non-deterministic failures — tests could pass on single-core machines but fail under concurrency

### The Fix

Each evaluation case now creates its own `TrajectoryCollector` instance inside the per-case async task:

```
async def _eval_single_case(case):
    collector = TrajectoryCollector()          # <-- fresh per case
    callback = make_trajectory_callback(collector)
    result = await graph.ainvoke(input, callbacks=[callback])
    execution = _execution_from_collector(collector)
    ...
```

Concurrency is controlled via `asyncio.Semaphore(max_concurrency)` and exceptions are caught via `asyncio.gather(..., return_exceptions=True)`.

### Verification

130 core evaluation tests pass, including `test_parallel_evaluation` and `test_concurrent_cases`.

---

## Step 2: Multi-Turn Evaluation

**File:** `agentflow/evaluation/evaluator.py`
**Severity:** Critical

### Root Cause

The evaluation loop only processed `case.conversation[0]` — the first user message in a conversation. Multi-turn datasets (where the agent is tested over several exchanges) had all turns after the first silently ignored.

### What Was Broken

- Multi-turn eval cases reported `passed: true` based only on the first turn
- Criteria like `conversation_goals` were meaningless (they could only see one turn)
- Trajectory only captured the first invocation

### The Fix

The evaluator now iterates **all** conversation turns:

```
cumulative_messages = []
for turn in case.conversation:
    cumulative_messages.append({"role": "user", "content": turn.input})
    result = await graph.ainvoke(
        {"messages": cumulative_messages}, callbacks=[callback]
    )
    # Extract assistant response
    cumulative_messages.append({"role": "assistant", "content": response})
```

The collector accumulates trajectory/tool data across all turns, and the final `ExecutionResult` reflects the complete conversation.

### Verification

Multi-turn test cases in `test1/` (33 tests) pass with full conversation data captured.

---

## Step 3: Node Responses Propagation

**Files:** `evaluator.py`, `eval_result.py`, `execution/result.py`
**Severity:** High

### Root Cause

`TrajectoryCollector` captured `NodeResponse` dataclasses internally, but this data was never serialised or passed downstream. The `ExecutionResult` class had no field for node responses, and `EvalCaseResult` had no way to carry them to reporters.

### What Was Broken

- Reporters could not display per-node input/output details
- No visibility into which nodes made tool calls vs. which provided final answers
- Debugging agent behaviour required re-running with manual logging

### The Fix

Three-layer propagation chain:

1. **`ExecutionResult`** gained `node_responses: list[NodeResponseData]` and `node_visits: list[str]`
2. **`_execution_from_collector()`** converts `NodeResponse` dataclasses → `NodeResponseData` Pydantic models
3. **`EvalCaseResult`** gained `messages`, `node_responses`, `node_visits` fields
4. **`EvalCaseResult.success()`** passes these through from the evaluator

### Verification

HTML reports now show expandable "Node Responses" sections with per-node `input_messages`, `response_text`, `has_tool_calls`, and `is_final` flags.

---

## Step 4: Full Trajectory Retention

**File:** `agentflow/evaluation/evaluator.py`
**Severity:** High

### Root Cause

The `_execution_from_collector()` method filtered the trajectory to **TOOL-only steps** using `collector.tool_trajectory`. NODE steps (graph node entry/exit events) were discarded.

### What Was Broken

- Trajectory criteria (`TrajectoryMatchCriterion`) could only match against tool steps
- No visibility into graph execution flow (node ordering, re-visits)
- `node_visits` field was always empty

### The Fix

Changed from `collector.tool_trajectory` to `collector.trajectory` (full trajectory including both NODE and TOOL step types). The `ExecutionResult.tool_trajectory` property still provides TOOL-only filtering when needed by specific criteria.

### Verification

HTML trajectory timelines show both `[NODE]` and `[TOOL]` markers. JSON reports contain full trajectory arrays with `step_type: "node"` and `step_type: "tool"` entries.

---

## Step 5: Criterion Registry Gaps

**File:** `agentflow/evaluation/evaluator.py`
**Severity:** High

### Root Cause

The `_create_criterion()` method's name→class mapping only contained 15 entries. Seven criteria that were fully implemented in `agentflow/evaluation/criteria/` were never registered, making them unreachable from `EvalConfig`.

### Missing Entries (Before Fix)

| Criterion Type | Class | Status |
|---------------|-------|--------|
| `rouge_match` | `RougeMatchCriterion` | Not registered |
| `exact_match` | `ExactMatchCriterion` | Not registered |
| `conversation_goals` | `ConversationGoalsCriterion` | Not registered |
| `hallucination` | `HallucinationCriterion` | Not registered |
| `hallucinations_v1` | `HallucinationCriterion` | Not registered |
| `safety` / `safety_v1` | `SafetyCriterion` | Not registered |
| `factual_accuracy` / `factual_accuracy_v1` | `FactualAccuracyCriterion` | Not registered |

### The Fix

Added all 7 entries (plus aliases for versioned names) to the criterion registry dict, bringing the total to **22 entries** covering **12 unique criterion types**.

### Verification

Test configs using `hallucinations_v1`, `safety_v1`, `factual_accuracy_v1`, and `rubric_based` criteria now resolve correctly. 130 pytest tests pass including criterion instantiation tests.

---

## Step 6: Data-Integrity in Collector (START/END Tool Event Merging)

**File:** `agentflow/evaluation/collectors/trajectory_collector.py`
**Severity:** High

### Root Cause

The AgentFlow graph runtime emits **two events** per tool invocation:

1. **START event** — contains `tool_name` and `args` (but no `result`)
2. **END event** — contains `tool_name`, `args`, and `result`

The original collector treated each event independently, creating **two `ToolCall` records** per tool invocation — one without a result (from START) and one complete (from END).

### What Was Broken

- `tool_calls` list had duplicates (N tools → 2N entries)
- `ToolNameMatchCriterion` saw double the expected tool count
- `TrajectoryMatchCriterion` mismatched trajectory lengths
- Some START events had empty args (populated later by END)

### The Fix

Introduced `_pending_tool_calls: dict[str, dict]` keyed by `tool_call_id`:

```
def _process_tool_event(self, event):
    if event.event_type == EventType.START:
        # Park the START data
        self._pending_tool_calls[call_id] = {
            "name": tool_name, "args": args, "call_id": call_id
        }
        return

    # END event — merge with pending START
    pending = self._pending_tool_calls.pop(call_id, None)
    if pending:
        merged_args = pending.get("args") or args  # prefer START args
    else:
        merged_args = args

    tool_call = ToolCall(name=tool_name, args=merged_args, ...)
    tool_call.result = result
    self.tool_calls.append(tool_call)
```

Additionally:
- `reset()` now clears `_pending_tool_calls`
- Debug logging added for event processing
- `_process_node_event()` refactored with early-return pattern

### Verification

`test_collect_tool_execution_event` verifies single END event → 1 tool call. `test_collect_tool_result_event` verifies START→END merging → 1 merged tool call.

---

## Step 7: ExecutionResult Pydantic Conversion

**Files:** `execution/result.py`, `execution/__init__.py`
**Severity:** Medium

### Root Cause

`ExecutionResult` was a plain Python class with manual `__init__`, no type validation, and a hand-written `to_dict()` method that could drift out of sync with the actual fields.

### What Was Broken

- No Pydantic validation on construction
- `to_dict()` could omit newly added fields
- JSON serialisation required manual handling
- Type hints were documentation-only, not enforced

### The Fix

Complete rewrite as `ExecutionResult(BaseModel)`:

```python
class ExecutionResult(BaseModel):
    tool_calls: list[ToolCall] = Field(default_factory=list)
    trajectory: list[TrajectoryStep] = Field(default_factory=list)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    actual_response: str = ""
    node_responses: list[NodeResponseData] = Field(default_factory=list)
    node_visits: list[str] = Field(default_factory=list)
    duration_seconds: float = 0.0
```

- `to_dict()` now delegates to `model_dump()` (deprecated wrapper)
- `model_dump()` / `model_validate()` available for free from Pydantic
- New `NodeResponseData(BaseModel)` companion class for serialisable node snapshots

### Verification

All criteria that receive `ExecutionResult` work correctly. 437-line `test_phase2_criteria.py` exercises `ExecutionResult` construction and field access.
