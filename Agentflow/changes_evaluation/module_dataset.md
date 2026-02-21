# New Module: `dataset/` — EvalSet, EvalCase, Builder

## Purpose

The `dataset/` sub-package owns all **test-data models and dataset construction utilities**. It defines what an evaluation test case looks like, how to build evaluation sets, and provides helper samples for rapid prototyping.

---

## Files

| File | Responsibility |
|---|---|
| `eval_set.py` | Core Pydantic models: `EvalSet`, `EvalCase`, `ToolCall`, `TrajectoryStep`, `Invocation`, `SessionInput`, `MessageContent`, `StepType` |
| `builder.py` | `EvalSetBuilder` — fluent builder for constructing `EvalSet` instances programmatically |
| `test_sample.py` | Pre-built sample eval cases for testing and development |
| `__init__.py` | Public re-exports |

---

## Workflow: How Datasets Flow

```
Developer (defining test cases)
    │
    ├─ Option A: Fluent builder
    │   EvalSetBuilder("my_eval_set")
    │       .add_case(user_query="What is X?", expected_response="X is ...")
    │       .add_tool_calls([ToolCall(name="search")])
    │       .build()
    │
    ├─ Option B: JSON file
    │   EvalSet.from_file("tests/fixtures/my_tests.evalset.json")
    │
    └─ Option C: Direct construction
        EvalSet(eval_set_id="...", eval_cases=[EvalCase(...), ...])
    │
    ▼
AgentEvaluator.evaluate(eval_set)
    │
    ├─ For each EvalCase in eval_set.eval_cases:
    │       └─ Run graph, extract ExecutionResult
    │               └─ Compare ExecutionResult vs EvalCase.expected_* with criteria
    │
    └─ Produce EvalReport
```

---

## `eval_set.py` — Key Data Models

### `ToolCall`

```python
class ToolCall(BaseModel):
    name:    str
    args:    dict[str, Any]  # tool arguments
    call_id: str | None      # optional for matching
    result:  Any | None      # actual result (filled post-execution)
```

`ToolCall` is used in **two** contexts:
1. **Expected** — defined in `EvalCase.conversation[n].expected_tools` to describe what tools the agent *should* call.
2. **Actual** — extracted by `MessageExtractor` and stored in `ExecutionResult.tool_calls`.

The `.matches()` method handles flexible comparison:
```python
def matches(self, other: ToolCall, check_args: bool = True, check_call_id: bool = False) -> bool
```

When `check_args=False`, only the tool name is compared. This is the safer default for most evaluation scenarios where argument values may legitimately vary.

### `TrajectoryStep`

```python
class TrajectoryStep(BaseModel):
    step_type:  StepType        # NODE | TOOL | MESSAGE | CONDITIONAL
    name:       str
    args:       dict[str, Any]
    timestamp:  float | None
    metadata:   dict[str, Any]
```

A `TrajectoryStep` is a richer representation than `ToolCall` — it includes `step_type`, which allows tracking not just tool calls but also node transitions. This is used by `TrajectoryMatchCriterion` when matching against expected trajectories.

Convenience constructors:
```python
TrajectoryStep.tool(name="get_weather", args={"city": "London"})
TrajectoryStep.node(name="research_agent")
```

### `EvalCase`

```python
class EvalCase(BaseModel):
    eval_id:     str
    name:        str | None
    description: str | None
    conversation: list[Invocation]   # one Invocation per turn
    session_input: SessionInput | None
```

`EvalCase` represents one complete test scenario. Multi-turn conversations are expressed as a `list[Invocation]`, not a flat list of messages, which means each turn carries its own expected outcome.

Factory for single-turn cases:
```python
EvalCase.single_turn(
    eval_id="test_1",
    user_query="What's the capital of France?",
    expected_response="Paris",
    expected_tools=[ToolCall(name="search")],
)
```

### `Invocation`

```python
class Invocation(BaseModel):
    user_message:      MessageContent
    expected_response: str | None
    expected_tools:    list[ToolCall]
    expected_trajectory: list[TrajectoryStep]
    context:           dict[str, Any]
```

One turn in a conversation. Criteria evaluate each `Invocation` independently against the actual execution result for that turn.

---

## Why These Files Were Moved (vs. Main Branch)

In the original code, `eval_set.py` was at `evaluation/eval_set.py` — same level as `evaluator.py`, `reporters/`, and `criteria/`. This created a flat, ambiguous namespace where it was unclear whether `eval_set.py` was a "core" file or a "utility" file.

Moving to `dataset/` creates an explicit **data-layer boundary**:

| Before | After |
|---|---|
| `evaluation/eval_set.py` | `evaluation/dataset/eval_set.py` |
| `evaluation/builder.py` | `evaluation/dataset/builder.py` |
| No domain grouping visible | `dataset/` clearly signals: "these are your test data types" |

---

## Impact

- **Clarity**: Developers looking for "how do I define a test case?" go to `dataset/` immediately.
- **Separation of concerns**: Data models are separate from execution, configuration, and reporting.
- **Extensibility**: New dataset formats (e.g., CSV loader, LangSmith importer) would naturally go in `dataset/`.
- **Testability**: Pure Pydantic models in `dataset/` have no dependencies on the graph or LLMs — trivially unit-testable.
