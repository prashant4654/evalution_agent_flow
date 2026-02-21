# 03 — Architecture: How the Evaluation Module Is Organized

This document explains the system architecture, design patterns, and how all the components connect together.

---

## The Six-Layer Architecture

The evaluation module is organized into six distinct layers, each with a specific responsibility:

```
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 1: ENTRY POINTS (User-facing APIs)                       │
│                                                                 │
│    QuickEval          EvalPresets        EvalSetBuilder          │
│    (one-liners)       (canned configs)   (fluent builder)       │
│                                                                 │
│    testing.py                                                   │
│    (pytest decorators & fixtures)                               │
├─────────────────────────────────────────────────────────────────┤
│  LAYER 2: CONFIGURATION                                        │
│                                                                 │
│    EvalConfig         CriterionConfig    Rubric                 │
│    (master config)    (per-criterion)    (custom rubrics)       │
│                                                                 │
│    UserSimulatorConfig  MatchType                               │
├─────────────────────────────────────────────────────────────────┤
│  LAYER 3: DATA MODELS                                          │
│                                                                 │
│    EvalSet ──► EvalCase ──► Invocation ──► MessageContent       │
│                                ├───► ToolCall                   │
│                                └───► TrajectoryStep             │
│    SessionInput    StepType                                     │
├─────────────────────────────────────────────────────────────────┤
│  LAYER 4: ORCHESTRATION                                        │
│                                                                 │
│    AgentEvaluator                                               │
│    ├── _build_criteria()     Maps config → criterion instances  │
│    ├── evaluate()            Master evaluation loop             │
│    ├── _evaluate_case()      Per-case execution + scoring       │
│    └── _extract_response()   Response text extraction           │
│                                                                 │
│    EvaluationRunner          Batch runner for multiple graphs   │
├─────────────────────────────────────────────────────────────────┤
│  LAYER 5: EVALUATION ENGINE                                    │
│                                                                 │
│    ┌── Criteria ──────────────────────────────────────────┐     │
│    │   BaseCriterion (ABC)                                │     │
│    │     ├── SyncCriterion  ──► ResponseMatchCriterion     │     │
│    │     │                  ──► ExactMatchCriterion        │     │
│    │     │                  ──► ContainsKeywordsCriterion  │     │
│    │     │                  ──► TrajectoryMatchCriterion   │     │
│    │     │                  ──► ToolNameMatchCriterion     │     │
│    │     ├── (async)        ──► LLMJudgeCriterion          │     │
│    │     │                  ──► RubricBasedCriterion       │     │
│    │     │                  ──► HallucinationCriterion     │     │
│    │     │                  ──► SafetyCriterion            │     │
│    │     │                  ──► FactualAccuracyCriterion   │     │
│    │     ├── CompositeCriterion (AND/OR combiner)          │     │
│    │     └── WeightedCriterion  (weighted average)         │     │
│    └──────────────────────────────────────────────────────┘     │
│                                                                 │
│    ┌── Collectors ────────────────────────────────────────┐     │
│    │   TrajectoryCollector  (captures node/tool events)   │     │
│    │   EventCollector       (raw event storage)           │     │
│    └──────────────────────────────────────────────────────┘     │
│                                                                 │
│    ┌── Simulators ────────────────────────────────────────┐     │
│    │   UserSimulator   (LLM-driven conversations)         │     │
│    │   BatchSimulator  (multi-scenario runner)            │     │
│    └──────────────────────────────────────────────────────┘     │
├─────────────────────────────────────────────────────────────────┤
│  LAYER 6: OUTPUT                                               │
│                                                                 │
│    CriterionResult ──► EvalCaseResult ──► EvalReport            │
│                                           ├── EvalSummary       │
│                                           └── format_summary()  │
│                                                                 │
│    ConsoleReporter    JSONReporter    HTMLReporter               │
│    (terminal)         (JSON + JUnit)  (interactive HTML)        │
└─────────────────────────────────────────────────────────────────┘


        ┌── External Dependencies ──────────────────────────┐
        │                                                   │
        │   agentflow.graph.CompiledGraph  → graph.ainvoke()│
        │   agentflow.state.Message        → user messages  │
        │   agentflow.publisher.events     → Event, EventType│
        │   agentflow.testing.TestAgent    → mock agents    │
        │   pydantic.BaseModel             → all data models│
        │   litellm / openai               → LLM judge calls│
        │   pytest                         → test framework │
        └───────────────────────────────────────────────────┘
```

---

## Design Patterns Used

### 1. Strategy Pattern — Criteria

The **Strategy Pattern** is the most important pattern in this module. All criteria implement the same interface (`BaseCriterion.evaluate()`), but each uses a different algorithm.

```
BaseCriterion (interface)
    ├── evaluate(actual, expected) → CriterionResult
    │
    ├── ResponseMatchCriterion     → uses ROUGE-1
    ├── TrajectoryMatchCriterion   → uses sequence matching
    ├── LLMJudgeCriterion          → uses LLM API calls
    ├── HallucinationCriterion     → uses context grounding
    └── ...
```

**Why this matters:** You can add a new criterion by creating a new class that extends `BaseCriterion` — no changes to the evaluator needed.

### 2. Builder Pattern — EvalSetBuilder

The **Builder Pattern** allows fluent construction of complex objects:

```python
eval_set = (
    EvalSetBuilder("my_tests")
    .add_case(query="Hello", expected="Hi")
    .add_case(query="Bye", expected="Goodbye")
    .add_tool_test(query="Weather?", tool_name="get_weather")
    .build()
)
```

Each method returns `self`, enabling method chaining. The `build()` method produces the final `EvalSet`.

### 3. Facade Pattern — QuickEval

The **Facade Pattern** hides the complexity of the evaluation system behind a simple interface:

```python
# Without QuickEval (verbose):
config = EvalConfig(criteria={"response_match": CriterionConfig(threshold=0.7)})
case = EvalCase.single_turn(eval_id="test", user_query="Hi", expected_response="Hello")
eval_set = EvalSet(eval_cases=[case])
evaluator = AgentEvaluator(graph, config)
report = await evaluator.evaluate(eval_set)

# With QuickEval (facade):
report = await QuickEval.check(graph, query="Hi", expected_response_contains="Hello")
```

### 4. Factory Method Pattern — Model Creation

Data models extensively use **factory classmethods** for convenient construction:

```python
# Factory methods instead of complex constructors:
CriterionResult.success(criterion="test", score=0.9, threshold=0.8)
CriterionResult.failure(criterion="test", error="Something went wrong")

EvalCase.single_turn(eval_id="t1", user_query="Hi", expected_response="Hello")
Invocation.simple(user_query="Hi", expected_response="Hello")

EvalConfig.default()
EvalConfig.strict()
EvalConfig.relaxed()
```

### 5. Composite Pattern — CompositeCriterion & WeightedCriterion

The **Composite Pattern** allows combining criteria into trees:

```python
# AND (all must pass — uses min score):
composite = CompositeCriterion(
    criteria=[response_criterion, trajectory_criterion],
    require_all=True,   # min score
)

# OR (any can pass — uses max score):
composite = CompositeCriterion(
    criteria=[response_criterion, trajectory_criterion],
    require_all=False,  # max score
)

# Weighted average:
weighted = WeightedCriterion(
    criteria_weights=[
        (response_criterion, 0.7),    # 70% weight
        (trajectory_criterion, 0.3),  # 30% weight
    ]
)
```

### 6. Observer Pattern — TrajectoryCollector

The **Observer Pattern** allows the collector to passively observe graph execution:

```python
collector = TrajectoryCollector()

# Pass as callback — collector observes without modifying execution
result = await graph.ainvoke(state, config={"callbacks": [collector.on_event]})

# After execution, collector has the full trajectory
print(collector.node_visits)   # ["MAIN", "TOOL", "MAIN"]
print(collector.tool_calls)    # [ToolCall(name="get_weather", ...)]
```

### 7. Template Method — Sync/Async Bridge

`SyncCriterion` uses the **Template Method Pattern** to bridge sync and async:

```python
class SyncCriterion(BaseCriterion):
    # Subclass implements this (sync):
    @abstractmethod
    def evaluate_sync(self, actual, expected) -> CriterionResult: ...

    # Base class wraps it as async (template):
    async def evaluate(self, actual, expected) -> CriterionResult:
        return self.evaluate_sync(actual, expected)
```

### 8. Registry Pattern — Criterion Name Mapping

The evaluator uses a **name-to-class mapping** to instantiate criteria from config:

```python
criterion_map = {
    "tool_trajectory_avg_score": TrajectoryMatchCriterion,
    "trajectory_match": TrajectoryMatchCriterion,
    "response_match_score": ResponseMatchCriterion,
    "response_match": ResponseMatchCriterion,
    "final_response_match_v2": LLMJudgeCriterion,
    "llm_judge": LLMJudgeCriterion,
    "rubric_based_final_response_quality_v1": RubricBasedCriterion,
    "rubric_based": RubricBasedCriterion,
}
```

Each criterion has two names — a legacy name and a short alias.

---

## How the Module Connects to AgentFlow Core

```
┌──────────────────────────────────────────────────────────────┐
│                       AgentFlow Core                         │
│                                                              │
│   StateGraph → compile() → CompiledGraph                     │
│                              │                               │
│                              │ .ainvoke(state, config)       │
│                              │                               │
│   During execution:          ▼                               │
│     Publishes EventModel ────┬── Event.NODE_EXECUTION        │
│     events via callbacks     ├── Event.TOOL_EXECUTION        │
│                              └── Event.GRAPH_EXECUTION       │
│                                                              │
│   State contains:                                            │
│     state["messages"] = [Message, Message, ...]              │
│                                                              │
└──────────────────────────────────────────────────────────────┘
                    │                    ▲
                    │  callback events   │  ainvoke(state, config)
                    ▼                    │
┌──────────────────────────────────────────────────────────────┐
│                    Evaluation Module                         │
│                                                              │
│   AgentEvaluator:                                            │
│     1. Creates TrajectoryCollector                           │
│     2. Builds messages from EvalCase                         │
│     3. Calls graph.ainvoke() with collector as callback      │
│     4. Collector captures events → trajectory, tool_calls    │
│     5. Evaluator extracts response from result messages      │
│     6. Each criterion scores (collector, eval_case)          │
│     7. Results assembled into EvalReport                     │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

### Key Integration Points

1. **`CompiledGraph.ainvoke()`** — The evaluator invokes the agent graph with test inputs
2. **Callback mechanism** — `config={"callbacks": [collector.on_event]}` allows the collector to receive events during execution
3. **`Message.text_message()`** — Creates user messages to feed into the graph
4. **`Event` / `EventType` enums** — The collector processes `NODE_EXECUTION` and `TOOL_EXECUTION` events
5. **`EventModel`** — The structured event object containing node names, tool call data, timestamps

### What the Evaluation Module Does NOT Do

- It does **not** modify the agent state
- It does **not** change graph execution behavior
- It does **not** intercept or alter tool calls
- It **only observes** (via callbacks) and **measures** (via criteria)

---

## Relationship to `agentflow/testing/`

The `testing` module and `evaluation` module are **complementary but separate**:

| Module | Purpose | Key Classes |
|--------|---------|-------------|
| `agentflow/testing/` | Unit testing utilities for agent graphs | `TestAgent`, `TestContext`, `MockToolRegistry`, `QuickTest` |
| `agentflow/evaluation/` | Comprehensive evaluation framework | `AgentEvaluator`, `EvalSet`, `QuickEval`, criteria, reporters |

They are used together in practice:

```python
# testing module provides the mock agent
from agentflow.testing import TestAgent

# evaluation module provides the evaluation framework
from agentflow.evaluation import QuickEval

agent = TestAgent(responses=["Hi there!"])
graph = StateGraph()
graph.add_node("MAIN", agent)
# ... setup graph ...
compiled = graph.compile()

# Evaluate the test graph
report = await QuickEval.check(compiled, query="Hello", expected_response_contains="Hi")
```

---

## File Dependency Graph

```
__init__.py ──────── (re-exports everything)
     │
     ├── evaluator.py ──── eval_config.py
     │       │               │
     │       ├── eval_set.py  │
     │       │       │        │
     │       │       └── (ToolCall, TrajectoryStep, etc.)
     │       │
     │       ├── eval_result.py ──── eval_set.py (ToolCall, TrajectoryStep)
     │       │
     │       ├── criteria/base.py ──── eval_result.py
     │       │       │
     │       │       ├── criteria/response.py
     │       │       ├── criteria/trajectory.py ──── eval_config.py (MatchType)
     │       │       ├── criteria/llm_judge.py
     │       │       └── criteria/advanced.py
     │       │
     │       └── collectors/trajectory_collector.py ──── eval_set.py
     │                                                    publisher/events.py
     │
     ├── quick_eval.py ──── evaluator.py, builder.py, presets.py
     ├── presets.py ──── eval_config.py
     ├── builder.py ──── eval_set.py
     ├── testing.py ──── evaluator.py, eval_set.py, eval_result.py
     │
     ├── reporters/console.py ──── eval_result.py
     ├── reporters/html.py ──── eval_result.py
     ├── reporters/json.py ──── eval_result.py
     │
     └── simulators/user_simulator.py ──── (agentflow.state.Message,
                                             graph.CompiledGraph)
```

---

## TYPE_CHECKING Guards

Several imports use `TYPE_CHECKING` guards to avoid circular imports and heavy runtime imports:

```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agentflow.graph.compiled_graph import CompiledGraph
```

This means `CompiledGraph` is only imported during type checking (mypy, IDE support), not at runtime. The actual graph object is passed as a parameter — it doesn't need to be imported for the code to work.

Files using TYPE_CHECKING guards:
- `evaluator.py` — `CompiledGraph`
- `quick_eval.py` — `CompiledGraph`
- `criteria/base.py` — `TrajectoryCollector`, `CriterionConfig`, `EvalCase`, `Invocation`
- `criteria/response.py` — `TrajectoryCollector`, `EvalCase`
- `criteria/trajectory.py` — `TrajectoryCollector`, `EvalCase`
- `criteria/llm_judge.py` — `TrajectoryCollector`, `EvalCase`
- `criteria/advanced.py` — `TrajectoryCollector`, `EvalCase`
- `collectors/trajectory_collector.py` — `EventModel`
- `testing.py` — `EvalConfig`, `EvalReport`, `AgentEvaluator`, `CompiledGraph`
- `simulators/user_simulator.py` — `UserSimulatorConfig`, `CompiledGraph`

---

## Pydantic as the Data Foundation

Every data model in the evaluation module is a **Pydantic `BaseModel`** subclass:

```
BaseModel
   ├── ToolCall
   ├── TrajectoryStep
   ├── MessageContent
   ├── Invocation
   ├── SessionInput
   ├── EvalCase
   ├── EvalSet
   ├── CriterionConfig
   ├── Rubric
   ├── UserSimulatorConfig
   ├── EvalConfig
   ├── CriterionResult
   ├── EvalCaseResult
   ├── EvalSummary
   ├── EvalReport
   ├── ConversationScenario
   └── SimulationResult
```

This gives every model:
- **Automatic validation** (type checking on construction)
- **JSON serialization** via `model_dump()` and `model_validate()`
- **File I/O** via `to_file()` / `from_file()` methods
- **Immutable-like interface** with clear attribute definitions

---

## Next

Now that you understand the architecture, proceed to [04_data_models.md](04_data_models.md) to study the data structures in detail.
