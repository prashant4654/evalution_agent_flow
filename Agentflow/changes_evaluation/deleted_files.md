# Deleted Files — Analysis & Reasoning

This document covers every file **removed** from `agentflow/evaluation/` in this refactor, explaining what it did, why it was deleted, and what replaced it.

---

## 1. `agentflow/evaluation/builder.py`

### What it did
`builder.py` contained `EvalSetBuilder`, a fluent-builder class for constructing `EvalSet` instances programmatically:

```python
builder = EvalSetBuilder("my_tests")
builder.add_case(user_query="Hello", expected_response="Hi")
eval_set = builder.build()
```

### Why it was deleted
The file lived at the top level of `evaluation/`, making the module flat and unstructured. As the evaluation system grew it became unclear which files were "data models", which were "pipeline components", and which were "utilities".

### What replaced it
`agentflow/evaluation/dataset/builder.py` — functionally identical, but now correctly co-located with other data-model files (`eval_set.py`, `test_sample.py`) inside the dedicated `dataset/` sub-package. The import path changed from:
```python
from agentflow.evaluation.builder import EvalSetBuilder
```
to:
```python
from agentflow.evaluation.dataset.builder import EvalSetBuilder
```

---

## 2. `agentflow/evaluation/eval_config.py`

### What it did
Defined `EvalConfig`, `CriterionConfig`, `MatchType`, `Rubric`, and `UserSimulatorConfig` — the entire configuration surface of the evaluator. Additionally, `EvalPresets` lived in a separate `presets.py` that imported from this file.

### Why it was deleted
Configuration models were floating at the top level of the package alongside execution files, criteria, and reporters. Every file in the system imported from `eval_config`, which is fine, but there was no sub-package boundary communicating "these are configs, those are execution models".

### What replaced it
`agentflow/evaluation/config/eval_config.py` — same content, re-homed into the new `config/` sub-package. The config sub-package now groups:
- `eval_config.py` — `EvalConfig`, `CriterionConfig`, `MatchType`, `Rubric`, `UserSimulatorConfig`
- `presets.py` — `EvalPresets`
- `__init__.py` — public re-exports

---

## 3. `agentflow/evaluation/eval_set.py`

### What it did
Defined `EvalSet`, `EvalCase`, `ToolCall`, `TrajectoryStep`, `Invocation`, `MessageContent`, `SessionInput`, and `StepType` — the core data models for test-case definitions.

### Why it was deleted
Same boundary reason as `eval_config.py`: data-model files should live together in a dedicated sub-package where it is instantly obvious that "everything here is a Pydantic model representing test data".

### What replaced it
`agentflow/evaluation/dataset/eval_set.py` — identical content, moved into `dataset/`. The `dataset/` sub-package now cleanly owns all test-data concerns:
- `eval_set.py` — core models
- `builder.py` — fluent builder
- `test_sample.py` — helpers for constructing sample eval cases quickly

---

## 4. `agentflow/evaluation/presets.py`

### What it did
Contained `EvalPresets` — a class with static factory methods for building common `EvalConfig` instances (e.g., `EvalPresets.response_quality()`, `EvalPresets.tool_usage()`).

### Why it was deleted
`presets.py` depended entirely on `eval_config.py`. Keeping both at the top level created a horizontal dependency where config-related files were scattered. Moving them together into `config/` makes the dependency graph obvious.

### What replaced it
`agentflow/evaluation/config/presets.py` — same content. Its import changed from:
```python
from agentflow.evaluation.presets import EvalPresets
```
to:
```python
from agentflow.evaluation.config.presets import EvalPresets
```

---

## 5. `agentflow/evaluation/collectors/__init__.py` and `collectors/trajectory_collector.py`

### What it did
`TrajectoryCollector` was an event-hook-based mechanism for capturing what a graph did during execution. It subscribed to the graph publisher/event bus, listened for node execution events, and accumulated tool calls and trajectory steps as side-effects of graph execution.

```python
collector = TrajectoryCollector()
result = await graph.ainvoke(state, config={"callbacks": [collector]})
trajectory = collector.get_trajectory()
```

### Why it was deleted
**This is the most significant deletion in the refactor.**

The event-hook approach had several key problems:

1. **Coupling to the publisher system**: `TrajectoryCollector` had to be manually passed into every `ainvoke` call as a callback, making test code verbose and error-prone.
2. **Timing sensitivity**: Events could arrive out-of-order or be missed if the graph used async concurrency, leading to incomplete trajectories.
3. **Fragility**: Any change to how the graph emits events could silently break the collector without a test failing at the criterion level — only the data going into the criteria would be wrong.
4. **Unnecessary indirection**: The graph already stores everything in its message list (`result["messages"]`). The collector was re-deriving information that was already fully available.

### What replaced it
`agentflow/evaluation/execution/` sub-package containing:
- `MessageExtractor` — a **pure static utility** that reads `result["messages"]` after `ainvoke` completes and extracts tool calls, trajectory, and final response deterministically.
- `ExecutionResult` — a plain data container holding the extracted data.

Because `MessageExtractor.from_messages()` operates on the final message list, there are no timing issues, no callbacks required, and no coupling to the publisher system.

---

## 6. `agentflow/evaluation/testing.py`

### What it did
A monolithic 327-line file containing:
- `EvalTestCase` class
- `eval_test` decorator
- `assert_eval_passed` and `assert_criterion_passed` helper functions
- `parametrize_eval_cases` decorator
- `EvalFixtures` class
- `run_eval` convenience function
- `create_simple_eval_set` factory

All testing utilities were mixed into one file — pytest decorators, assertion helpers, fixture management, and dataset factories.

### Why it was deleted
The single file violated the Single Responsibility Principle. A developer looking for "how to run evaluation in a test" had to scan through pytest decorators, fixture classes, and assertion utilities. It was also impossible to import just the helpers without the pytest import.

### What replaced it
The `testing/` sub-package with clear internal responsibility split:
- `testing/pytest_plugin.py` — pytest integration: `eval_test`, `EvalTestCase`, `parametrize_eval_cases`, `EvalFixtures`
- `testing/helpers.py` — framework-agnostic helpers: `run_eval`, `create_simple_eval_set`, `assert_eval_passed`, `assert_criterion_passed`

This allows non-pytest consumers to import `testing.helpers` without pulling in pytest.

---

## Summary Table

| Deleted File | Reason | Replacement |
|---|---|---|
| `builder.py` | Wrong location (should be in `dataset/`) | `dataset/builder.py` |
| `eval_config.py` | Config mixed with execution files | `config/eval_config.py` |
| `eval_set.py` | Data models at wrong level | `dataset/eval_set.py` |
| `presets.py` | Config file at wrong level | `config/presets.py` |
| `collectors/trajectory_collector.py` | Event-hook approach — fragile, coupled | `execution/extractor.py` + `execution/result.py` |
| `testing.py` | Monolithic testing utilities | `testing/pytest_plugin.py` + `testing/helpers.py` |

---

## [NEW CHANGE] 7. `agentflow/evaluation/execution/extractor.py` — `MessageExtractor` DELETED

### What it did

`extractor.py` contained `MessageExtractor`, a static utility class added in the previous refactor to replace `TrajectoryCollector`. It parsed `result["messages"]` after `graph.ainvoke()` to extract tool calls, trajectory, and final response without any event hooks.

```python
# How it was used
result = await graph.ainvoke(state_dict, config=config)
messages = result.get("messages", [])
execution = MessageExtractor.from_messages(_dedup_messages(messages))
```

The full class was 220 lines and handled:
- Extracting tool calls from `msg.tools_calls` (primary) or `ToolCallBlock` in content (fallback)
- Matching `ToolResultBlock` results back to their source `ToolCall` by `call_id`
- Normalizing two different tool-call dict formats (agentflow vs raw OpenAI)
- Extracting `actual_response` from the last non-tool-call assistant message

### Why it was deleted

The `MessageExtractor` approach had limitations that surfaced during testing:

1. **Can't capture intermediate reasoning**: `result["messages"]` only shows the final state. It cannot expose per-node inputs, intermediate `has_tool_calls` flags, or the node visit sequence — all of which are needed for `TestIntermediateNodeResponses` and `TestTrajectoryExecution` test classes.
2. **`_dedup_messages` workaround needed**: Some frameworks repeat the full message history on every streaming chunk, requiring deduplication by `id` before passing to `from_messages()`. This was fragile.
3. **No timing/duration data**: The message list carries no wall-clock timestamps, making it impossible to assert `duration > 0` or verify execution ordering.
4. **`NodeResponse` model unusable**: `NodeResponse` snapshots (pre-node input messages + per-turn tool call flags) can only be built by observing the graph mid-execution via callbacks, not by post-hoc message parsing.

### What replaced it

`AgentEvaluator._execution_from_collector()` — a static method on the evaluator that reads from a `TrajectoryCollector` after `ainvoke` completes:

```python
@staticmethod
def _execution_from_collector(collector: TrajectoryCollector) -> ExecutionResult:
    execution = ExecutionResult()
    execution.actual_response = collector.final_response
    execution.tool_calls = list(collector.tool_calls)
    execution.trajectory = [
        s for s in collector.trajectory if s.step_type == StepType.TOOL
    ]
    # deduplicated flat history from node inputs
    seen: set[str] = set()
    for nr in collector.node_responses:
        for msg in nr.input_messages:
            key = f"{msg.get('role','')}:{msg.get('content','')}"
            if key not in seen:
                seen.add(key)
                execution.messages.append(msg)
    return execution
```

The `collectors/` sub-package — previously deleted — has been **restored** with a new event-callback-based `TrajectoryCollector` that is wired into the graph at `compile()` time via `make_trajectory_callback()`.
