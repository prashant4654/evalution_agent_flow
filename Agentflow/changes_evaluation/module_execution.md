# New Module: `execution/` — MessageExtractor & ExecutionResult

## Purpose

The `execution/` sub-package replaces the old `collectors/TrajectoryCollector`. It provides a **deterministic, event-free mechanism** for extracting what an agent did during a run — tool calls, trajectory, and final response — by reading directly from the message list produced by `graph.ainvoke()`.

---

## Files

| File | Responsibility |
|---|---|
| `extractor.py` | `MessageExtractor` — static parser of `result["messages"]` |
| `result.py` | `ExecutionResult` — plain data container for extracted data |
| `__init__.py` | Re-exports for `from agentflow.evaluation.execution import ...` |

---

## Workflow: Input → Processing → Output

```
graph.ainvoke(state, config=config)
        │
        ▼
result["messages"]  ← list of Message objects
        │
        ▼
MessageExtractor.from_messages(messages)
        │
        ├─ For each assistant message:
        │       ├─ Check msg.tools_calls (primary source — set by ModelResponseConverter)
        │       │       └─ Parse each dict → ToolCall → append to execution.tool_calls
        │       │                                     → append TrajectoryStep to execution.trajectory
        │       │
        │       ├─ Else check ToolCallBlock in msg.content (fallback)
        │       │
        │       └─ Else extract text as final response → execution.actual_response
        │
        ├─ For each tool message:
        │       └─ Extract ToolResultBlock.output → attach as result on matching ToolCall
        │
        └─ Append raw dict to execution.messages (for criteria needing full history)
        │
        ▼
ExecutionResult
    .tool_calls      → [ToolCall(name="get_weather", args={"city": "London"}, ...)]
    .trajectory      → [TrajectoryStep(step_type=TOOL, name="get_weather", ...)]
    .actual_response → "The weather in London is sunny."
    .messages        → [{"role": "user", ...}, {"role": "assistant", ...}, ...]
```

---

## `extractor.py` — Line-Level Explanation

### Key Design: Two Sources for Tool Calls

```python
# Source 1: msg.tools_calls (primary)
raw_tool_calls: list[dict] = getattr(msg, "tools_calls", None) or []
```
`tools_calls` (note: plural, with an 's') is the field set by `ModelResponseConverter` when it converts an LLM response. This is the primary, authoritative source of tool call data.

```python
# Source 2: ToolCallBlock in msg.content (fallback)
for block in getattr(msg, "content", []) or []:
    if isinstance(block, ToolCallBlock):
        ...
```
Some agent implementations store tool calls as `ToolCallBlock` objects inside `content` rather than in `tools_calls`. The extractor falls back to this when `tools_calls` is empty, ensuring compatibility with all agent styles.

### Final Response Extraction

```python
# If neither tools_calls nor ToolCallBlock found → it's the final response
text = msg.text() if hasattr(msg, "text") else ""
if text:
    execution.actual_response = text
```

The last non-tool-call assistant message is treated as the final response. The `.text()` method on `Message` extracts plaintext from `TextBlock` objects in content.

### `_parse_tool_call_dict` Normalization

```python
name = tc.get("name") or (tc.get("function") or {}).get("name", "")
args = tc.get("args") or tc.get("arguments") or {}
if isinstance(args, str):
    args = json.loads(args)
```

Different LLM providers format tool call dicts differently. LiteLLM uses `{"name": ..., "args": ...}` while raw OpenAI uses `{"function": {"name": ..., "arguments": "..."}}`. The parser normalizes both, including JSON-string arguments.

---

## `result.py` — ExecutionResult

```python
class ExecutionResult:
    tool_calls:      list[ToolCall]          # ordered tool calls
    trajectory:      list[TrajectoryStep]    # same but as TrajectoryStep
    messages:        list[dict]              # raw message history
    actual_response: str                     # final agent response
```

This is a plain Python class (not Pydantic) for minimal overhead. It is initialized empty and populated by `MessageExtractor.from_messages()`.

Helper method:
```python
def get_tool_names(self) -> list[str]:
    return [tc.name for tc in self.tool_calls]
```
Used directly by `ToolNameMatchCriterion` for simple name-only matching.

---

## Why This is Better than TrajectoryCollector

| Concern | Old: `TrajectoryCollector` | New: `MessageExtractor` |
|---|---|---|
| Coupling | Must be passed as callback to every `ainvoke` | No coupling — just reads messages after call |
| Reliability | Depends on publisher/event timing | Deterministic — reads final state |
| Completeness | Could miss events under concurrency | Always complete — reads full output |
| Testability | Requires graph with publisher enabled | Testable with a plain `list[Message]` |
| Code verbosity | `collector = ...; ainvoke(..., callbacks=[collector])` | `MessageExtractor.from_messages(result["messages"])` |

## [NEW CHANGE] `MessageExtractor` Removed — `execution/extractor.py` Deleted

### What changed

`extractor.py` and its `MessageExtractor` class have been **deleted** from the `execution/` sub-package.

The `execution/` sub-package now contains only:

| File | Responsibility |
|---|---|
| `result.py` | `ExecutionResult` data container — unchanged |
| `__init__.py` | Re-exports `ExecutionResult` only |

`extractor.py` (220 lines) is gone.

### Updated `execution/__init__.py`

```python
# Before
from .extractor import MessageExtractor
from .result import ExecutionResult

__all__ = ["ExecutionResult", "MessageExtractor"]

# After
from .result import ExecutionResult

__all__ = ["ExecutionResult"]
```

### Updated `execution/result.py` docstring

```python
# Before
"""Holds extracted execution data from graph result messages.

Built by MessageExtractor.from_messages() after ainvoke completes.
Passed directly to criteria for evaluation instead of TrajectoryCollector.
..."""

# After
"""Holds extracted execution data built from a TrajectoryCollector.

Populated by AgentEvaluator._execution_from_collector() and passed
directly to criteria for evaluation.
..."""
```

### What replaced `MessageExtractor.from_messages()`

`AgentEvaluator._execution_from_collector(collector: TrajectoryCollector) -> ExecutionResult` — a static method on the evaluator. Data sources:

| `ExecutionResult` field | Old source (MessageExtractor) | New source (collector) |
|---|---|---|
| `actual_response` | Last assistant message `.text()` | `collector.final_response` (set on `is_final=True` node event) |
| `tool_calls` | Parsed from `msg.tools_calls` dict | `collector.tool_calls` (set on `TOOL_EXECUTION` END events) |
| `trajectory` | Built alongside tool_calls | `[s for s in collector.trajectory if s.step_type == StepType.TOOL]` |
| `messages` | Raw `{role, content}` dicts from all messages | Deduplicated `input_messages` from `collector.node_responses` |

### Why `ExecutionResult` still exists

`ExecutionResult` itself is **not deleted** — it remains the interface that all criteria (`TrajectoryMatchCriterion`, `ResponseMatchCriterion`, etc.) accept. Only the mechanism for *populating* it changed: from `MessageExtractor.from_messages()` to `AgentEvaluator._execution_from_collector()`.

---

## Updated Architecture Diagram

```
graph.compile(callback_manager=callback_mgr)   ← collector wired in at compile time
        │
        ▼
self.collector.reset()                         ← cleared before each case
await graph.ainvoke(state_dict, config=config) ← fires callbacks during execution
        │
        └─ PublisherCallback fires on every:
                ├─ AI node end → NodeResponse (input_messages, response_text, has_tool_calls)
                └─ TOOL/MCP end → ToolCall (name, args, result)
        │
        ▼
_execution_from_collector(self.collector)
        │
        ├─ actual_response  ← collector.final_response
        ├─ tool_calls       ← collector.tool_calls
        ├─ trajectory       ← TOOL steps only from collector.trajectory
        └─ messages         ← deduplicated flat history from node inputs
        │
        ▼
ExecutionResult   ← passed to each criterion.evaluate(execution, case)
```
