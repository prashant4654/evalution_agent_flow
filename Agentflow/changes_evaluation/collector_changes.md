# New / Changed File: `collectors/trajectory_collector.py`

This document covers every change between the **old** `TrajectoryCollector` (the one that originally lived in `collectors/` before the `MessageExtractor` refactor) and the **new** implementation that was re-introduced in the latest commit.

---

## High-Level Difference

| Dimension | Old `TrajectoryCollector` | New `TrajectoryCollector` |
|---|---|---|
| Base class | Plain Python class | Extends `BasePublisher` |
| Wiring mechanism | Passed as `callbacks=[collector.on_event]` to `ainvoke` | Compiled into graph via `CallbackManager` at `compile()` time |
| Event dispatch | `on_event()` called directly by graph | `PublisherCallback` calls `collector.publish()` → `on_event()` |
| Node capture trigger | `EventType.START` | `EventType.END` (via `PublisherCallback`) |
| Tool capture trigger | `EventType.START` (deduped) | `EventType.END` only (no dedup needed) |
| Intermediate reasoning | ❌ No `node_responses` | ✅ `node_responses: list[NodeResponse]` per AI node |
| Final response | ❌ Not tracked | ✅ `final_response: str` |
| Message history | `messages: list[dict]` (flat, all messages) | `node_responses[*].input_messages` (per-node, pre-execution) |
| Deduplication | `_seen_tool_starts: set[str]` | Not needed — END events arrive exactly once |
| New classes | — | `NodeResponse`, `PublisherCallback` |
| New functions | — | `make_trajectory_callback()` |
| Import path | `agentflow.evaluation.eval_set` (old flat) | `agentflow.evaluation.dataset.eval_set` |

---

## File-Level Structure Comparison

### Old file structure

```python
# Imports
from agentflow.evaluation.eval_set import StepType, ToolCall, TrajectoryStep
from agentflow.publisher.events import Event, EventType

# Classes
class TrajectoryCollector: ...     # plain class
class EventCollector: ...          # plain class
```

### New file structure

```python
# Imports (expanded)
from agentflow.evaluation.dataset.eval_set import StepType, ToolCall, TrajectoryStep
from agentflow.publisher.base_publisher import BasePublisher
from agentflow.publisher.events import ContentType, Event, EventModel, EventType
from agentflow.utils.callbacks import (
    AfterInvokeCallback, CallbackContext, CallbackManager, InvocationType,
)

# New dataclass
@dataclass
class NodeResponse: ...

# New class: callback bridge
class PublisherCallback(AfterInvokeCallback): ...

# Changed: now extends BasePublisher
class TrajectoryCollector(BasePublisher): ...

# Unchanged (same API, same methods)
class EventCollector: ...

# New helper function
def make_trajectory_callback(...) -> tuple[TrajectoryCollector, CallbackManager]: ...
```

---

## `NodeResponse` — Entirely New

No equivalent in the old collector.

```python
@dataclass
class NodeResponse:
    node_name: str
    input_messages: list[dict]       # state.context snapshot BEFORE node ran
    response_text: str               # LLM text output from ModelResponseConverter
    has_tool_calls: bool             # True if LLM decided to call a tool
    tool_call_names: list[str]       # names of requested tools
    is_final: bool                   # True when no further tool calls
    timestamp: float
```

**Why**: The old collector captured only the coarse execution path (node names + tool names). The new one records per-node input/output snapshots so tests can assert on *intermediate* reasoning, not just the final answer. This is what enables `TestIntermediateNodeResponses` in the test suite.

---

## `PublisherCallback` — Entirely New

No equivalent in the old collector.

```python
class PublisherCallback(AfterInvokeCallback):
    def __init__(self, publisher: BasePublisher, config: dict | None = None): ...

    async def __call__(self, context, input_data, output_data) -> Any: ...
    # → fires AFTER each node/tool invocation
    # → builds an EventModel and calls self._publisher.publish(event)

    async def _extract_node_message(self, output_data) -> Any: ...
    # → safely invokes ModelResponseConverter to get the LLM Message
    # → returns None on failure so the callback never raises

    def _build_event(self, context, input_data, output_data, node_message) -> EventModel | None: ...
    # → TOOL/MCP invocation → TOOL_EXECUTION EventModel with args + result
    # → AI invocation      → NODE_EXECUTION EventModel with input_messages + response_text
    # → other              → None (ignored)
```

**Why it exists**: The old collector was passed as a raw callback to `ainvoke`. The graph's callback system changed to use `CallbackManager` with typed `AfterInvokeCallback` hooks registered per `InvocationType`. `PublisherCallback` bridges the new callback interface with the `BasePublisher` publish/subscribe pattern that `TrajectoryCollector` now uses.

---

## `TrajectoryCollector` — Line-by-Line Changes

### 1. Base class changed

```python
# Old
class TrajectoryCollector:

# New
class TrajectoryCollector(BasePublisher):
    def __init__(self, capture_all_events: bool = False):
        super().__init__(config={})   # ← required by BasePublisher
```

`BasePublisher` adds the `publish(event)` abstract method, which the new collector implements to bridge `PublisherCallback` → `on_event()`.

### 2. New attributes added

```python
# Old attributes
self.trajectory: list[TrajectoryStep] = []
self.tool_calls: list[ToolCall] = []
self.node_visits: list[str] = []
self.messages: list[dict[str, Any]] = []      # ← OLD: flat message list
self.events: list[EventModel] = []
self.capture_all_events = capture_all_events
self.start_time: float | None = None
self.end_time: float | None = None
self._seen_tool_starts: set[str] = set()       # ← OLD: dedup set

# New attributes
self.trajectory: list[TrajectoryStep] = []
self.tool_calls: list[ToolCall] = []
self.node_visits: list[str] = []
self.node_responses: list[NodeResponse] = []   # ← NEW: per-node snapshots
self.final_response: str = ""                  # ← NEW: last is_final response
self.events: list[EventModel] = []
self.capture_all_events = capture_all_events
self.start_time: float | None = None
self.end_time: float | None = None
# _seen_tool_starts REMOVED — END events arrive exactly once
```

`messages` was removed because message history is now available per-node in `node_responses[*].input_messages`, which is richer (scoped per node visit, not a single flat list).

`_seen_tool_starts` was removed because the old collector deduped on `START` events. The new collector only processes `END` events for tools (since `PublisherCallback` fires only after execution completes), so duplicates cannot occur.

### 3. New `publish()` method — bridge from `PublisherCallback`

```python
# Old: no publish() method — on_event() was called directly

# New
async def publish(self, event: EventModel) -> None:
    """Receive an event from PublisherCallback and delegate to on_event."""
    await self.on_event(event)
```

`PublisherCallback.__call__` calls `self._publisher.publish(event)`. This single-line method satisfies that contract.

### 4. `reset()` — updated to clear new attributes

```python
# Old
def reset(self) -> None:
    self.trajectory.clear()
    self.tool_calls.clear()
    self.node_visits.clear()
    self.messages.clear()           # ← OLD
    self.events.clear()
    self._seen_tool_starts.clear()  # ← OLD
    self.start_time = None
    self.end_time = None

# New
def reset(self) -> None:
    self.trajectory.clear()
    self.tool_calls.clear()
    self.node_visits.clear()
    self.node_responses.clear()     # ← NEW
    self.final_response = ""        # ← NEW
    self.events.clear()
    # _seen_tool_starts gone
    self.start_time = None
    self.end_time = None
```

### 5. `_process_node_event()` — trigger changed + `NodeResponse` built

```python
# Old: captured on START
def _process_node_event(self, event: EventModel) -> None:
    if event.event_type == EventType.START:          # ← START only
        node_name = event.node_name or event.data.get("node_name", "")
        if node_name:
            self.node_visits.append(node_name)
            self.trajectory.append(TrajectoryStep.node(name=node_name, ...))
            # NO NodeResponse, NO response_text, NO has_tool_calls

# New: captures on all events (PublisherCallback only sends END, so effectively END)
def _process_node_event(self, event: EventModel) -> None:
    node_name = event.node_name or event.data.get("node_name", "")  # no START guard
    if node_name:
        self.node_visits.append(node_name)
        self.trajectory.append(TrajectoryStep.node(name=node_name, ...))

        response_text = event.data.get("response_text", "")
        has_tool_calls = event.data.get("has_tool_calls", False)
        is_final = event.data.get("is_final", not has_tool_calls)

        nr = NodeResponse(
            node_name=node_name,
            input_messages=event.data.get("input_messages", []),  # ← pre-node state
            response_text=response_text,
            has_tool_calls=has_tool_calls,
            tool_call_names=event.data.get("tool_call_names", []),
            is_final=is_final,
            timestamp=event.timestamp or time.time(),
        )
        self.node_responses.append(nr)

        if is_final and response_text:
            self.final_response = response_text   # ← last final turn wins
```

The old event had no `response_text`, `has_tool_calls`, or `input_messages` in `event.data` because those fields are populated by `PublisherCallback._build_event()` which didn't exist before.

### 6. `_process_tool_event()` — trigger flipped from START to END, dedup removed

```python
# Old: captured on START, deduped by tool_call_id
def _process_tool_event(self, event: EventModel) -> None:
    if event.event_type == EventType.START:
        tool_call_id = event.data.get("tool_call_id", "")
        if tool_call_id and tool_call_id in self._seen_tool_starts:
            return
        if tool_call_id:
            self._seen_tool_starts.add(tool_call_id)
        # → append ToolCall WITHOUT result (result comes later on END)

    elif event.event_type == EventType.END:
        # → find matching ToolCall by call_id and attach result

# New: captured on END only, result already in event.data
def _process_tool_event(self, event: EventModel) -> None:
    function_name = event.data.get("function_name", event.node_name or "")
    args = {
        k: v for k, v in event.data.get("args", {}).items()
        if k not in ("tool_call_id", "state")    # ← strip framework-injected args
    }
    tool_call_id = event.data.get("tool_call_id", "")
    result = event.data.get("result", "")         # ← result available immediately

    if function_name:
        tc = ToolCall(name=function_name, args=args, call_id=tool_call_id or None, result=result or None)
        self.tool_calls.append(tc)
        self.trajectory.append(TrajectoryStep.tool(name=function_name, args=args, ...))
```

Key differences:
- **No START/END split**: `PublisherCallback` only fires END events, so tool data (args + result) is available in a single event. There is no two-phase "capture args on START, attach result on END".
- **Framework args stripped**: `tool_call_id` and `state` are removed from `args` because they are injected by the DI system, not part of the actual tool signature. The old collector passed them through unchanged.
- **result field is a string**: The new collector stores `result=result or None`; the old collector stored whatever the event data had (`event.data.get("result") or event.data.get("message")`).

### 7. `to_dict()` — new fields added

```python
# Old
def to_dict(self) -> dict[str, Any]:
    return {
        "trajectory": [s.model_dump() for s in self.trajectory],
        "tool_calls": [tc.model_dump() for tc in self.tool_calls],
        "node_visits": self.node_visits,
        "duration_seconds": self.duration,
    }

# New
def to_dict(self) -> dict[str, Any]:
    return {
        "trajectory": [s.model_dump() for s in self.trajectory],
        "tool_calls": [tc.model_dump() for tc in self.tool_calls],
        "node_visits": self.node_visits,
        "node_responses": [                        # ← NEW
            {
                "node_name": nr.node_name,
                "input_messages": nr.input_messages,
                "response_text": nr.response_text,
                "has_tool_calls": nr.has_tool_calls,
                "tool_call_names": nr.tool_call_names,
                "is_final": nr.is_final,
                "timestamp": nr.timestamp,
            }
            for nr in self.node_responses
        ],
        "final_response": self.final_response,    # ← NEW
        "duration_seconds": self.duration,
    }
```

### 8. `duration` property — end_time fallback changed

```python
# Old: falls back to time.time() if end_time not yet set
@property
def duration(self) -> float:
    if self.start_time is None:
        return 0.0
    end = self.end_time or time.time()   # ← infers current time
    return end - self.start_time

# New: returns 0.0 if either endpoint is missing
@property
def duration(self) -> float:
    if self.start_time is None or self.end_time is None:
        return 0.0                       # ← strict: both must be set
    return self.end_time - self.start_time
```

The new version is stricter. In the old version calling `duration` mid-run returned a partial duration. The new version returns `0.0` until `end_time` is explicitly set (on `GRAPH_EXECUTION END` or `close()`).

### 9. New `close()` / `sync_close()` methods

```python
# Old: no explicit close

# New
async def close(self) -> None:
    """Explicitly mark the end of collection."""
    self.end_time = time.time()

def sync_close(self) -> None:
    """Synchronous version of close."""
    self.end_time = time.time()
```

### 10. `__repr__` — updated

```python
# Old
f"TrajectoryCollector(nodes={len(self.node_visits)}, tools={len(self.tool_calls)}, steps={len(self.trajectory)})"

# New
f"TrajectoryCollector(nodes={len(self.node_visits)}, tools={len(self.tool_calls)}, responses={len(self.node_responses)}, steps={len(self.trajectory)})"
#                                                                                   ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^  ← responses count added
```

---

## `EventCollector` — Changes

`EventCollector` is functionally the same but its docstring was expanded. No behavior changes.

```python
# Old docstring
"""Simple collector that stores all events.

This is useful for debugging and detailed analysis of execution flow.

Attributes:
    events: List of all captured events.
"""

# New docstring (fuller — documents filter_by_* in Example block)
"""Simple collector that stores all raw events for debugging and analysis.

Useful when you need to inspect every EventModel fired during a run,
including events that TrajectoryCollector doesn't process (e.g.
GRAPH_EXECUTION start events).

Attributes:
    events: List of all captured EventModel objects in arrival order.

Example:
    ec = EventCollector()
    node_events = ec.filter_by_event(Event.NODE_EXECUTION)
    end_events  = ec.filter_by_event_type(EventType.END)
"""
```

---

## `make_trajectory_callback()` — Entirely New

```python
def make_trajectory_callback(
    collector: TrajectoryCollector,
    config: dict | None = None,
) -> tuple[TrajectoryCollector, CallbackManager]:
    """Wire a TrajectoryCollector into a CallbackManager."""
    cb = PublisherCallback(collector, config=config)
    mgr = CallbackManager()
    mgr.register_after_invoke(InvocationType.TOOL, cb)
    mgr.register_after_invoke(InvocationType.MCP, cb)
    mgr.register_after_invoke(InvocationType.AI, cb)
    return collector, mgr
```

**Why it replaces the old wiring**: The old approach required callers to manually pass `callbacks=[collector.on_event]` to every `ainvoke`. The new approach registers once at `compile()` time and is invisible to all `ainvoke` call sites.

Usage:
```python
# Old (required on every ainvoke)
result = await graph.ainvoke(state, config={"callbacks": [collector.on_event]})

# New (wired once at compile, zero changes to ainvoke calls)
collector = TrajectoryCollector(capture_all_events=True)
_, callback_mgr = make_trajectory_callback(collector)
compiled = graph.compile(callback_manager=callback_mgr)

await compiled.ainvoke(state, config)   # ← no collector reference needed here
```

---

## Import Changes

```python
# Old imports
from agentflow.evaluation.eval_set import StepType, ToolCall, TrajectoryStep  # flat path
from agentflow.publisher.events import Event, EventType                         # subset

# New imports
from agentflow.evaluation.dataset.eval_set import StepType, ToolCall, TrajectoryStep  # sub-package path
from agentflow.publisher.base_publisher import BasePublisher                            # NEW (for inheritance)
from agentflow.publisher.events import ContentType, Event, EventModel, EventType       # ContentType + EventModel added
from agentflow.utils.callbacks import (                                                  # NEW (for PublisherCallback)
    AfterInvokeCallback, CallbackContext, CallbackManager, InvocationType,
)
import time                                                                             # unchanged
from dataclasses import dataclass, field as datafield                                  # NEW (for NodeResponse)
```
