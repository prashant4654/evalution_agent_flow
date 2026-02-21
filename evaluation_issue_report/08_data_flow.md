# Data Flow Diagrams

Visualisation of the evaluation pipeline, data transformations, and control flow.

---

## 1. End-to-End Evaluation Pipeline

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          AgentEvaluator.evaluate()                          │
└──────┬──────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌──────────────┐     ┌──────────────────┐     ┌─────────────────────┐
│  EvalConfig  │────▶│  EvalDataset     │────▶│  list[EvalCase]     │
│  (criteria,  │     │  (cases, config) │     │  (conversation,     │
│   reporter)  │     │                  │     │   expected_response, │
└──────────────┘     └──────────────────┘     │   expected_tools)   │
                                               └──────────┬──────────┘
                                                          │
                      ┌───────────────────────────────────┘
                      │ for each case (parallel or sequential)
                      ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    Per-Case Evaluation Loop                         │
│                                                                     │
│  1. collector = TrajectoryCollector()        ← fresh per case       │
│  2. callback  = make_trajectory_callback(collector)                 │
│  3. for turn in case.conversation:          ← multi-turn loop      │
│       result = await graph.ainvoke(messages, callbacks=[callback])  │
│       cumulative_messages += assistant_response                     │
│  4. execution = _execution_from_collector(collector)                │
│  5. for criterion in criteria:                                      │
│       result = await criterion.evaluate(execution, case)            │
│  6. case_result = EvalCaseResult.success(...)                       │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                          EvalReport                                 │
│                                                                     │
│  results:  list[EvalCaseResult]                                     │
│  summary:  EvalSummary (from_results)                               │
│  config:   EvalConfig snapshot                                      │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                       ReporterManager                               │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌────────────┐  ┌───────────┐ │
│  │ Console      │  │ JSON         │  │ HTML       │  │ JUnit XML │ │
│  │ Reporter     │  │ Reporter     │  │ Reporter   │  │ Reporter  │ │
│  │ (BaseReport) │  │ (BaseReport) │  │ (BaseRep.) │  │ (BaseRep.)│ │
│  └──────────────┘  └──────────────┘  └────────────┘  └───────────┘ │
│         │                  │               │               │        │
│         ▼                  ▼               ▼               ▼        │
│      stdout           .json file      .html file      .xml file    │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 2. Data Transformation Chain

```
Graph Runtime
     │
     │  emits EventModel (node_start, node_end, tool_start, tool_end)
     ▼
PublisherCallback._build_event()
     │  converts InvocationType → EventModel
     │  handles Pydantic models via hasattr(t, 'model_dump')
     ▼
TrajectoryCollector.handle()
     │
     ├── _process_node_event()
     │     → appends TrajectoryStep(step_type=NODE)
     │     → appends to node_visits
     │     → creates NodeResponse dataclass
     │     → extracts final_response
     │
     └── _process_tool_event()
           ├── START: parks in _pending_tool_calls[call_id]
           └── END:   merges with pending → creates ToolCall
                      appends TrajectoryStep(step_type=TOOL)
     │
     ▼
_execution_from_collector(collector)
     │
     │  Transforms:
     │    collector.trajectory       → ExecutionResult.trajectory
     │    collector.tool_calls       → ExecutionResult.tool_calls
     │    collector.node_responses   → [NodeResponseData(...)]     (dataclass → Pydantic)
     │    collector.node_visits      → ExecutionResult.node_visits
     │    collector.final_response   → ExecutionResult.actual_response
     │    de-duped messages          → ExecutionResult.messages
     │    end_time - start_time      → ExecutionResult.duration_seconds
     ▼
ExecutionResult (Pydantic BaseModel)
     │
     │  Passed to each criterion's evaluate() method
     ▼
list[CriterionResult]
     │
     │  Combined with execution data
     ▼
EvalCaseResult (Pydantic BaseModel)
     │  fields: criterion_results, actual_trajectory, actual_tool_calls,
     │          actual_response, messages, node_responses, node_visits
     ▼
EvalReport → Reporters
```

---

## 3. Tool Event START/END Merging Flow

```
Graph executes tool "get_weather":

  ┌─────────────────────────────────┐
  │ START event arrives             │
  │   tool_name: "get_weather"      │
  │   args: {location: "NYC"}       │
  │   call_id: "call_abc123"        │
  │   result: (none)                │
  └──────────────┬──────────────────┘
                 │
                 ▼
  _pending_tool_calls["call_abc123"] = {
      name: "get_weather",
      args: {location: "NYC"},
      call_id: "call_abc123"
  }
  (NO ToolCall created yet)
                 │
                 │  ... tool executes ...
                 │
  ┌─────────────────────────────────┐
  │ END event arrives               │
  │   tool_name: "get_weather"      │
  │   args: {location: "NYC"}       │
  │   call_id: "call_abc123"        │
  │   result: "Weather is sunny"    │
  └──────────────┬──────────────────┘
                 │
                 ▼
  pending = _pending_tool_calls.pop("call_abc123")
  merged_args = pending["args"]  (prefer START args)
                 │
                 ▼
  ToolCall(
      name="get_weather",
      args={location: "NYC"},    ← from START
      call_id="call_abc123",
      result="Weather is sunny"  ← from END
  )
  → appended to self.tool_calls  (exactly 1 entry)
  → TrajectoryStep(TOOL) appended to self.trajectory
```

**Edge case:** If an END event arrives with no matching START (e.g., framework skipped START), the END event creates the ToolCall directly using its own args and result.

---

## 4. Multi-Turn Conversation Loop

```
case.conversation = [Turn(input="Weather in NYC"), Turn(input="And London?")]

Turn 0:
  cumulative_messages = [
    {role: "user", content: "Weather in NYC"}
  ]
  → graph.ainvoke(messages=cumulative_messages)
  → response: "The weather in NYC is sunny"
  cumulative_messages += [
    {role: "assistant", content: "The weather in NYC is sunny"}
  ]

Turn 1:
  cumulative_messages += [
    {role: "user", content: "And London?"}
  ]
  = [
    {role: "user",      content: "Weather in NYC"},
    {role: "assistant", content: "The weather in NYC is sunny"},
    {role: "user",      content: "And London?"}
  ]
  → graph.ainvoke(messages=cumulative_messages)
  → response: "The weather in London is rainy"
  cumulative_messages += [
    {role: "assistant", content: "The weather in London is rainy"}
  ]

Final ExecutionResult.actual_response = "The weather in London is rainy"
                                        (last turn's response)
Final ExecutionResult.messages = cumulative_messages (all 4 messages)
```

---

## 5. Reporter Config Flag Propagation

```
User Config (YAML/Python):
  reporter:
    include_node_responses: false
    include_actual_response: true
    include_tool_call_details: true

       │
       ▼
EvalConfig.reporter = ReporterConfig(
    include_node_responses=False,
    include_actual_response=True,
    include_tool_call_details=True,
)
       │
       ▼
ReporterManager.__init__(config=ReporterConfig)
       │
       ├── _run_console():
       │     ConsoleReporter(include_actual_response=True)
       │
       ├── _run_json():
       │     JSONReporter(
       │       include_node_responses=False,    ← strips from JSON
       │       include_actual_response=True,
       │       include_tool_call_details=True,
       │     )
       │
       ├── _run_html():
       │     HTMLReporter(
       │       include_node_responses=False,    ← section hidden
       │       include_actual_response=True,
       │       include_tool_call_details=True,
       │     )
       │
       └── _run_junit():
             JUnitXMLReporter()  (no content flags — schema is fixed)
```
