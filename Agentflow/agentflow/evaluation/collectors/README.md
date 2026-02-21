# Trajectory Collector

`trajectory_collector.py` is the event-capture layer for the evaluation framework. It hooks into the graph execution engine via callbacks and records every tool call, every AI node visit, and every LLM response — without modifying the graph itself.

---

## Table of Contents

1. [Why it exists](#1-why-it-exists)
2. [Module-level flow diagram](#2-module-level-flow-diagram)
3. [Classes at a glance](#3-classes-at-a-glance)
4. [NodeResponse](#4-noderesponse)
5. [PublisherCallback](#5-publishercallback)
6. [TrajectoryCollector](#6-trajectorycollector)
7. [EventCollector](#7-eventcollector)
8. [make_trajectory_callback()](#8-make_trajectory_callback)
9. [Data captured per event type](#9-data-captured-per-event-type)
10. [Timing and duration](#10-timing-and-duration)
11. [Complete usage example](#11-complete-usage-example)
12. [After a run — what to read](#12-after-a-run--what-to-read)
13. [Resetting between test cases](#13-resetting-between-test-cases)
14. [Common gotchas](#14-common-gotchas)

---

## 1. Why it exists

The graph executor fires `AfterInvokeCallback` hooks after every node and tool invocation. `TrajectoryCollector` plugs into those hooks to record what happened — tool names, arguments, results, LLM inputs and outputs — so evaluators can compare actual behaviour to expected behaviour without rerunning the graph.

Previous approach: parse messages from the final state after `ainvoke()` returned.  
**Current approach**: capture events in real time as each node/tool completes.

Advantages of the callback approach:
- Captures intermediate reasoning, not just the final state snapshot.
- Gets tool arguments and results at call time (not reconstructed after the fact).
- Provides per-node timing via `EventModel.timestamp`.
- Requires zero changes to the graph definition itself.

---

## 2. Module-level flow diagram

```
graph.compile(callback_manager=mgr)
         │
         │  (once per node/tool invocation during ainvoke)
         ▼
  CallbackManager.fire_after_invoke(InvocationType.AI | TOOL | MCP)
         │
         ▼
  PublisherCallback.__call__(context, input_data, output_data)
         │
         ├──[AI node]──► _extract_node_message(output_data)
         │                   └── ModelResponseConverter.invoke()  ← re-entrant, no extra LLM call
         │
         ├── _build_event(context, input_data, output_data, node_message)
         │       ├──[TOOL/MCP]──► EventModel(event=TOOL_EXECUTION, data={name, args, result, ...})
         │       └──[AI]────────► EventModel(event=NODE_EXECUTION, data={input_messages, response_text, ...})
         │
         └──► publisher.publish(event)   ← publisher IS the TrajectoryCollector
                   │
                   ▼
         TrajectoryCollector.on_event(event)
                   │
                   ├──[NODE_EXECUTION]──► _process_node_event()
                   │       ├── node_visits.append(node_name)
                   │       ├── trajectory.append(TrajectoryStep.node(...))
                   │       └── node_responses.append(NodeResponse(...))
                   │               └── if is_final → final_response = response_text
                   │
                   └──[TOOL_EXECUTION]──► _process_tool_event()
                           ├── tool_calls.append(ToolCall(...))
                           └── trajectory.append(TrajectoryStep.tool(...))
```

---

## 3. Classes at a glance

| Class | Role |
|---|---|
| `NodeResponse` | Dataclass snapshot of one AI node invocation (input messages + LLM output) |
| `PublisherCallback` | `AfterInvokeCallback` that converts raw callback args into `EventModel` and pushes to publisher |
| `TrajectoryCollector` | Extends `BasePublisher`; receives `EventModel` objects and populates structured lists |
| `EventCollector` | Lightweight debug collector; stores every raw `EventModel` with filter helpers |
| `make_trajectory_callback()` | Factory function that wires everything and returns `(collector, CallbackManager)` |

---

## 4. NodeResponse

```python
@dataclass
class NodeResponse:
    node_name: str
    input_messages: list[dict]   # [{"role": "user", "content": "..."}, ...]
    response_text: str           # LLM text output (empty on a tool-call turn)
    has_tool_calls: bool         # True when LLM decided to call a tool
    tool_call_names: list[str]   # names of tools requested this turn
    is_final: bool               # True = last text turn (no further tool calls)
    timestamp: float             # wall-clock time this node completed
```

One `NodeResponse` is created per AI node invocation. In a ReAct loop the sequence looks like:

```
NodeResponse(node_name="MAIN", has_tool_calls=True,  is_final=False, response_text="")
NodeResponse(node_name="MAIN", has_tool_calls=False, is_final=True,  response_text="The weather is sunny")
```

`TrajectoryCollector.final_response` is updated to `response_text` on each `is_final=True` node, so after the run it holds the agent's last text output.

**Why input_messages is captured before node runs:**

The callback fires at `invoke_node_handler.py:342`, _after_ the node function returns but _before_ `process_node_result()` writes the new message back to state at line 345. So `input_data["state"].context` reflects the conversation going _into_ the node, not the result of it.

---

## 5. PublisherCallback

`PublisherCallback(publisher, config)` registers as an `AfterInvokeCallback` for `InvocationType.AI`, `InvocationType.TOOL`, and `InvocationType.MCP`.

### What happens on each call

```
__call__(context, input_data, output_data)
    │
    ├──[AI]── _extract_node_message(output_data)
    │             Calls ModelResponseConverter.invoke() if output_data is one.
    │             ModelResponseConverter is idempotent — calling .invoke() again
    │             does NOT make another LLM call, it just returns the cached result.
    │
    └── _build_event(context, input_data, output_data, node_message)
            │
            ├──[TOOL / MCP]──
            │   EventModel(
            │     event       = Event.TOOL_EXECUTION,
            │     event_type  = EventType.END,
            │     node_name   = function_name,
            │     data = {
            │       "function_name": "get_weather",
            │       "args":          {"city": "NYC"},   ← framework args stripped
            │       "result":        "sunny, 72°F",
            │       "tool_call_id":  "call_abc123",
            │     }
            │   )
            │
            └──[AI]──
                EventModel(
                  event       = Event.NODE_EXECUTION,
                  event_type  = EventType.END,
                  node_name   = "MAIN",
                  data = {
                    "input_messages":  [{"role": "user", "content": "Weather?"}],
                    "response_text":   "The weather is sunny",
                    "has_tool_calls":  False,
                    "tool_call_names": [],
                    "is_final":        True,
                  }
                )
```

### Args stripped from tool calls

Framework-injected keyword arguments (`tool_call_id`, `state`) are removed from `args` before storing in `ToolCall.args` so that criteria comparisons work against functional arguments only.

---

## 6. TrajectoryCollector

Extends `BasePublisher`. Maintains five data containers that are populated as events arrive.

### Attributes after a run

| Attribute | Type | Contents |
|---|---|---|
| `trajectory` | `list[TrajectoryStep]` | Every node visit and tool call, in arrival order |
| `tool_calls` | `list[ToolCall]` | Tool calls only (name, args, result, call_id) |
| `node_visits` | `list[str]` | Node names in visit order (e.g. `["MAIN", "MAIN"]`) |
| `node_responses` | `list[NodeResponse]` | Per-node input/output snapshots |
| `final_response` | `str` | LLM text from the last `is_final=True` node |
| `events` | `list[EventModel]` | All raw events (only when `capture_all_events=True`) |
| `start_time` | `float \| None` | Timestamp of first event received |
| `end_time` | `float \| None` | Timestamp of last event received |
| `duration` | `float` | `end_time - start_time` in seconds |

### Key methods

```python
# Wire into compile()
collector, mgr = make_trajectory_callback(collector)

# After ainvoke() completes
collector.tool_calls          # all ToolCall objects
collector.node_visits         # ["MAIN", "MAIN"]
collector.node_responses      # [NodeResponse, NodeResponse]
collector.final_response      # "The weather in NYC is sunny"
collector.duration            # 1.342

# Filtered trajectory
tool_steps = collector.get_trajectory_steps(StepType.TOOL)
node_steps = collector.get_trajectory_steps(StepType.NODE)

# Just tool names
names = collector.get_tool_names()   # ["get_weather"]

# Serialize to dict
data = collector.to_dict()

# Reset before next test case
collector.reset()
```

### `publish()` vs `on_event()`

`TrajectoryCollector` extends `BasePublisher`, which means it can be passed anywhere a `BasePublisher` is expected. The entry point is:

```
PublisherCallback.publish(event)
    └── TrajectoryCollector.publish(event)
            └── TrajectoryCollector.on_event(event)   ← actual processing
```

`on_event()` is also part of the compatibility surface — it can be called directly if you emit events yourself, without going through `PublisherCallback`.

---

## 7. EventCollector

A lighter alternative when you want every raw `EventModel` for debugging without the structured data extraction.

```python
from agentflow.evaluation.collectors.trajectory_collector import EventCollector
from agentflow.publisher.events import Event, EventType

ec = EventCollector()

# manually push events to it
await ec.on_event(some_event)

# filter helpers
node_events = ec.filter_by_event(Event.NODE_EXECUTION)
end_events  = ec.filter_by_event_type(EventType.END)
main_events = ec.filter_by_node("MAIN")

len(ec)           # total event count
ec.reset()        # clear
```

You can also set `capture_all_events=True` on `TrajectoryCollector` to get the same raw events stored in `collector.events` alongside the structured data.

---

## 8. make_trajectory_callback()

```python
def make_trajectory_callback(
    collector: TrajectoryCollector,
    config: dict | None = None,
) -> tuple[TrajectoryCollector, CallbackManager]
```

Creates a `PublisherCallback`, registers it on a new `CallbackManager` for all three invocation types, and returns both the (unchanged) collector and the manager.

```python
collector = TrajectoryCollector(capture_all_events=True)
_, mgr = make_trajectory_callback(collector, config={"thread_id": "run-1"})
compiled = graph.compile(callback_manager=mgr)
```

The `config` dict is stamped onto every `EventModel` as `thread_id` and `run_id`. Pass it if you need to correlate events from multiple concurrent runs.

---

## 9. Data captured per event type

### TOOL_EXECUTION event (tool or MCP invocation)

```python
EventModel(
    event      = Event.TOOL_EXECUTION,
    event_type = EventType.END,
    node_name  = "get_weather",          # the function name
    data = {
        "function_name": "get_weather",
        "args":          {"city": "New York"},
        "result":        "sunny, 72°F",
        "tool_call_id":  "call_abc123",
    },
    content_type = [ContentType.TOOL_RESULT],
    thread_id    = "run-1",
    timestamp    = 1740000001.234,
)
```

Produces in collector:
```python
ToolCall(name="get_weather", args={"city": "New York"}, result="sunny, 72°F", call_id="call_abc123")
TrajectoryStep(step_type=StepType.TOOL, name="get_weather", args={"city": "New York"}, ...)
```

### NODE_EXECUTION event (AI node invocation)

```python
EventModel(
    event      = Event.NODE_EXECUTION,
    event_type = EventType.END,
    node_name  = "MAIN",
    data = {
        "input_messages":  [
            {"role": "user",      "content": "What is the weather in NYC?"},
            {"role": "tool",      "content": "sunny, 72°F"},
        ],
        "response_text":   "The weather in New York is sunny and 72°F.",
        "has_tool_calls":  False,
        "tool_call_names": [],
        "is_final":        True,
    },
    content_type = [ContentType.MESSAGE],
    thread_id    = "run-1",
    timestamp    = 1740000001.890,
)
```

Produces in collector:
```python
NodeResponse(node_name="MAIN", input_messages=[...], response_text="The weather...", is_final=True)
# collector.final_response is updated to "The weather in New York is sunny and 72°F."
TrajectoryStep(step_type=StepType.NODE, name="MAIN", ...)
```

---

## 10. Timing and duration

```
ainvoke() starts
    │
    ├─ MAIN node runs (AI, tool-call turn)
    │       └─ PublisherCallback fires → on_event() receives event → start_time = now
    │
    ├─ get_weather tool runs
    │       └─ PublisherCallback fires → on_event() → end_time = now
    │
    └─ MAIN node runs again (AI, final turn)
            └─ PublisherCallback fires → on_event() → end_time = now

collector.duration = end_time - start_time   # wall-clock seconds for the whole run
```

`start_time` is set only on the **first** event; `end_time` is updated on **every** event. `duration` therefore measures from first callback to last callback, which closely approximates the actual graph execution time.

---

## 11. Complete usage example

```python
import asyncio
from agentflow.evaluation.collectors.trajectory_collector import (
    TrajectoryCollector,
    make_trajectory_callback,
)
from agentflow.evaluation.dataset.eval_set import StepType
from agentflow.checkpointer import InMemoryCheckpointer
from agentflow.state.message import Message

# ── 1. Create collector ──────────────────────────────────────────
collector = TrajectoryCollector(capture_all_events=True)

# ── 2. Wire into graph compilation ──────────────────────────────
_, mgr = make_trajectory_callback(collector, config={"thread_id": "test-1"})
compiled = my_state_graph.compile(
    checkpointer=InMemoryCheckpointer(),
    callback_manager=mgr,
)

# ── 3. Run the graph ─────────────────────────────────────────────
state = {"messages": [Message.text_message("What is the weather in NYC?")]}
await compiled.ainvoke(state, config={"thread_id": "test-1", "recursion_limit": 10})

# ── 4. Inspect results ───────────────────────────────────────────
print("Nodes visited:  ", collector.node_visits)
# → ["MAIN", "MAIN"]

print("Tool calls:     ", collector.tool_calls)
# → [ToolCall(name="get_weather", args={"city": "NYC"}, result="sunny")]

print("Final response: ", collector.final_response)
# → "The weather in New York is sunny."

print("Duration:       ", f"{collector.duration:.3f}s")
# → "1.342s"

# Per-node reasoning
for nr in collector.node_responses:
    print(f"  [{nr.node_name}] final={nr.is_final}  text={nr.response_text!r}")

# Tool-only trajectory steps
for step in collector.get_trajectory_steps(StepType.TOOL):
    print(f"  TOOL: {step.name}({step.args})")

# ── 5. Reset before next test case ───────────────────────────────
collector.reset()
```

---

## 12. After a run — what to read

| You want | Read from |
|---|---|
| What tools were called and with what args | `collector.tool_calls` → `ToolCall.name`, `.args` |
| What tools were called (names only) | `collector.get_tool_names()` |
| What was the final agent answer | `collector.final_response` |
| Intermediate reasoning at each node | `collector.node_responses` → `NodeResponse.input_messages`, `.response_text` |
| Every step in order (nodes + tools) | `collector.trajectory` → `list[TrajectoryStep]` |
| Only tool steps in order | `collector.get_trajectory_steps(StepType.TOOL)` |
| Which nodes were visited | `collector.node_visits` → `list[str]` |
| How long did the run take | `collector.duration` |
| Raw events for debugging | `collector.events` (requires `capture_all_events=True`) |
| Serialized data for storage | `collector.to_dict()` |

---

## 13. Resetting between test cases

`collector.reset()` clears all five data containers plus the timing fields:

```python
collector.reset()
# After reset:
# collector.trajectory      → []
# collector.tool_calls      → []
# collector.node_visits     → []
# collector.node_responses  → []
# collector.final_response  → ""
# collector.events          → []
# collector.start_time      → None
# collector.end_time        → None
```

**`AgentEvaluator` calls `reset()` automatically** before running each `EvalCase`.

If you call `compiled.ainvoke()` directly from a pytest test (using the `trajectory_run` fixture), you must call `collector.reset()` yourself first — otherwise data from the previous test will still be present.

---

## 14. Common gotchas

| Situation | What happens | Fix |
|---|---|---|
| `compile()` called twice on the same graph | InjectQ caches the `CallbackManager` on first resolution; second call is ignored | Compile once per session; share the compiled graph |
| Forgot to pass `callback_manager` to `compile()` | No callbacks fire; all collector lists stay empty | Always: `graph.compile(callback_manager=mgr)` |
| Ran two tests without calling `reset()` | Second test adds data on top of first test's data | Call `collector.reset()` before each `ainvoke()` |
| `collector.final_response` is empty | Graph ended on a tool-call node with no subsequent text turn | Check routing: agent must reach a non-tool text turn for `is_final=True` to fire |
| `collector.tool_calls` is empty but tools ran | `capture_all_events=False` does not affect tool capture — check if `InvocationType.TOOL` was registered | `make_trajectory_callback` registers TOOL, MCP, and AI by default |
| `NodeResponse.input_messages` is empty | `state.context` was empty when the node ran | Ensure your `AgentState.context` is populated before the first `ainvoke()` |
| Tool args contain `tool_call_id` or `state` | Framework injects these; they are stripped by `_process_tool_event` before storing in `ToolCall.args` | Expected behaviour; `ToolCall.call_id` holds `tool_call_id` separately |
