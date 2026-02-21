# 08 — Collectors: Capturing Execution Data

**Source file:** `agentflow/evaluation/collectors/trajectory_collector.py` (~273 lines)

Collectors sit between the agent graph and the evaluation criteria. They **listen to execution events** and convert them into structured data that criteria can score.

---

## Why Collectors Exist

When a graph runs, it emits events via the publisher system (see `agentflow/publisher/events.py`). These events include low-level details:
- Which node started/finished
- Which tools were called with what arguments
- What messages were produced

The collector's job is to:
1. **Subscribe** to these events
2. **Parse** them into structured objects (`TrajectoryStep`, `ToolCall`)
3. **Deduplicate** and **organize** the data
4. **Expose** clean properties for criteria to consume

---

## TrajectoryCollector

```python
class TrajectoryCollector:
    def __init__(self):
        self.trajectory: list[TrajectoryStep] = []
        self.tool_calls: list[ToolCall] = []
        self.messages: list[Any] = []
        self.events: list[Any] = []
        self.node_visits: list[str] = []
        self._seen_tool_starts: set[str] = set()  # Dedup key
```

### The Event Callback

```python
async def on_event(self, event: Event) -> None:
```

This method is registered as a callback on the graph's publisher. It receives every `Event` during execution.

### Event Processing Pipeline

```
Graph emits Event
       │
       ▼
TrajectoryCollector.on_event()
       │
       ├── event.event_type == EventType.NODE_EXECUTION
       │       │
       │       ├── status == "started"
       │       │     └─ Add TrajectoryStep.node(node_name) to trajectory
       │       │        Add node_name to node_visits
       │       │
       │       └── status == "completed"
       │             └─ Add messages to self.messages
       │
       ├── event.event_type == EventType.TOOL_EXECUTION
       │       │
       │       ├── status == "started"
       │       │     └─ Check dedup via _seen_tool_starts
       │       │        If new: add TrajectoryStep.tool(name, args) to trajectory
       │       │                create ToolCall and add to tool_calls
       │       │
       │       └── status == "completed"
       │             └─ Update matching ToolCall with result
       │
       └── Other events → stored in self.events
```

### Tool Call Deduplication

The `_seen_tool_starts` set prevents duplicate tool call entries. This is important because the publisher may emit multiple "started" events for the same tool call (e.g., in retry scenarios).

```python
async def on_event(self, event):
    if event.event_type == EventType.TOOL_EXECUTION:
        data = event.data
        if data.get("status") == "started":
            # Create a dedup key from name + args
            dedup_key = f"{data['tool_name']}:{json.dumps(data.get('args', {}), sort_keys=True)}"
            if dedup_key in self._seen_tool_starts:
                return  # Skip duplicate
            self._seen_tool_starts.add(dedup_key)
            # ...create TrajectoryStep and ToolCall
```

### Accessing Collected Data

After graph execution completes:

```python
collector = TrajectoryCollector()
# ... graph runs with collector as callback ...

# What nodes were visited (in order):
collector.node_visits
# → ["__start__", "agent", "tools", "agent"]

# Full trajectory with timestamps:
collector.trajectory
# → [TrajectoryStep(NODE, "agent"), TrajectoryStep(TOOL, "get_weather", {"city": "Tokyo"}), ...]

# Tool calls with results:
collector.tool_calls
# → [ToolCall(name="get_weather", args={"city": "Tokyo"}, result="Sunny, 25°C")]

# Tool names only:
collector.get_tool_names()
# → ["get_weather"]

# Messages generated during execution:
collector.messages
# → [Message(...), Message(...)]

# Raw events (for debugging):
collector.events
# → [Event(...), Event(...)]
```

### `to_dict()` Method

```python
collector.to_dict()
# → {
#     "trajectory": [...],
#     "tool_calls": [...],
#     "messages": [...],
#     "node_visits": [...],
#     "event_count": 12,
# }
```

---

## EventCollector

A simpler collector that stores raw events without processing them.

```python
class EventCollector:
    def __init__(self):
        self.events: list[Event] = []

    async def on_event(self, event: Event) -> None:
        self.events.append(event)
```

### Filtering Methods

```python
collector = EventCollector()
# ... graph runs ...

# Get all events of a specific type:
node_events = collector.filter_by_type(EventType.NODE_EXECUTION)
tool_events = collector.filter_by_type(EventType.TOOL_EXECUTION)

# Get events for a specific node:
agent_events = collector.filter_by_node("agent")

# Get events in a time range:
recent = collector.filter_by_time(start=1234567890.0, end=1234567900.0)
```

---

## How the Evaluator Uses TrajectoryCollector

Inside `AgentEvaluator._evaluate_case()`:

```python
async def _evaluate_case(self, compiled_graph, eval_case, criteria):
    collector = TrajectoryCollector()

    # Register collector as event callback
    compiled_graph.register_callback(collector.on_event)

    try:
        # Run the graph — collector receives events
        for invocation in eval_case.conversation:
            result = await compiled_graph.ainvoke(
                state=initial_state,
                config=config,
            )

        # Extract actual response from result
        actual_response = self._extract_response(result)

        # Score each criterion using collected data
        criterion_results = []
        for criterion in criteria:
            cr = await criterion.evaluate(
                eval_case=eval_case,
                actual_response=actual_response,
                actual_trajectory=collector.trajectory,      # ← from collector
                actual_tool_calls=collector.tool_calls,      # ← from collector
            )
            criterion_results.append(cr)

    finally:
        compiled_graph.unregister_callback(collector.on_event)

    return EvalCaseResult(...)
```

The collector is the bridge between raw execution events and structured evaluation data that criteria can work with.

---

## Event Types (from `agentflow/publisher/events.py`)

| EventType | When Emitted | Data Fields |
|-----------|-------------|-------------|
| `NODE_EXECUTION` | Node starts/finishes | `node_name`, `status`, `messages` |
| `TOOL_EXECUTION` | Tool starts/finishes | `tool_name`, `args`, `result`, `status` |
| `GRAPH_START` | Graph begins | `graph_id`, `input` |
| `GRAPH_END` | Graph completes | `graph_id`, `output` |
| `ERROR` | Error occurs | `error`, `node_name`, `traceback` |

---

## Next

Proceed to [09_evaluator_engine.md](09_evaluator_engine.md) to learn about the core orchestration engine.
