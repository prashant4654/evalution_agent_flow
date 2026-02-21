# Modified Files: `evaluator.py` and `eval_result.py`

---

## `evaluator.py` — `AgentEvaluator`

### Purpose

`AgentEvaluator` is the **central orchestrator** of the evaluation pipeline. It:
1. Accepts a compiled `CompiledGraph` and an `EvalConfig`
2. Builds the list of active criteria at init time
3. For each `EvalCase`, runs the graph and evaluates the result
4. Produces an `EvalReport` with detailed per-case and aggregate statistics

### What Changed

#### 1. Import Paths Updated (All Sub-package Moves)

```python
# Before
from agentflow.evaluation.eval_config import CriterionConfig, EvalConfig
from agentflow.evaluation.eval_set import EvalCase, EvalSet

# After
from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig
from agentflow.evaluation.dataset.eval_set import EvalCase, EvalSet
```

Same for `builders`, `presets`, `trajectory_collector` → removed.

#### 2. TrajectoryCollector → MessageExtractor

This is the most important behavioral change:

```python
# Before — TrajectoryCollector-based approach
collector = TrajectoryCollector()
result = await self.graph.ainvoke(state_dict, config={"callbacks": [collector]})
trajectory = collector.get_trajectory()
tool_calls  = collector.get_tool_calls()
response    = collector.get_response()

# After — MessageExtractor-based approach
result    = await self.graph.ainvoke(state_dict, config=run_config)
execution = MessageExtractor.from_messages(result.get("messages", []))
# execution.tool_calls, execution.trajectory, execution.actual_response
```

No callback setup, no event hooks. The evaluator simply invokes the graph, then reads the full message list deterministically.

#### 3. Criterion Name Registry Expanded

The `_create_criterion()` method maintains a string-to-class mapping. New criteria were added:

```python
criterion_map = {
    "tool_trajectory_avg_score":              TrajectoryMatchCriterion,
    "trajectory_match":                       TrajectoryMatchCriterion,
    "tool_name_match_score":                  ToolNameMatchCriterion,
    "response_match_score":                   ResponseMatchCriterion,
    "response_match":                         ResponseMatchCriterion,
    "contains_keywords":                      ContainsKeywordsCriterion,
    "final_response_match_v2":                LLMJudgeCriterion,
    "llm_judge":                              LLMJudgeCriterion,
    "rubric_based_final_response_quality_v1": RubricBasedCriterion,   # NEW
    "rubric_based":                           RubricBasedCriterion,   # NEW alias
}
```

The new `RubricBasedCriterion` can be configured by name in `EvalConfig`:
```python
EvalConfig(criteria={
    "rubric_based": CriterionConfig(rubrics=[Rubric(...)])
})
```

#### 4. Parallel Evaluation Added

```python
async def evaluate(
    self,
    eval_set: EvalSet | str,
    parallel: bool = False,
    max_concurrency: int = 4,
    verbose: bool = False,
) -> EvalReport:
```

A new `parallel=True` mode was added that runs all `EvalCase` instances concurrently up to `max_concurrency`. Uses `asyncio.Semaphore` to cap concurrency:

```python
semaphore = asyncio.Semaphore(max_concurrency)

async def _run(case: EvalCase) -> EvalCaseResult:
    async with semaphore:
        return await self._evaluate_case(case)

raw = await asyncio.gather(*[_run(c) for c in cases], return_exceptions=True)
```

`return_exceptions=True` ensures that one failing case does not short-circuit the others. Exceptions are converted to `EvalCaseResult.failure(...)` objects so the full report is always produced.

This directly improves evaluation **throughput** for large test suites that do not have ordering dependencies.

#### 5. `evaluate_case()` Public Entry Point

```python
async def evaluate_case(self, case: EvalCase) -> EvalCaseResult:
    """Run evaluation for a single EvalCase. Useful for per-case pytest assertions."""
    return await self._evaluate_case(case)
```

Previously `_evaluate_case` was private-only. Exposing it as `evaluate_case()` enables pytest integration patterns:

```python
result = await evaluator.evaluate_case(case)
assert result.passed, result.criterion_results
```

#### 6. `_evaluate_case` Internals

```python
async def _evaluate_case(self, case: EvalCase) -> EvalCaseResult:
    user_text   = case.conversation[0].user_content.get_text()
    state_dict  = {"messages": [Message.text_message(user_text, role="user")]}
    run_config  = {"configurable": {"thread_id": self._run_id}}

    result      = await self.graph.ainvoke(state_dict, config=run_config)
    execution   = MessageExtractor.from_messages(result.get("messages", []))

    criterion_results = await asyncio.gather(*[
        criterion.evaluate(execution, case)
        for criterion in self.criteria
    ], return_exceptions=True)
    ...
```

All criteria for a single case are evaluated **in parallel** with a second `asyncio.gather`. This means LLM-as-judge calls for multiple criteria within the same case run concurrently, reducing per-case latency.

---

## [NEW CHANGE] `evaluator.py` — Switched Back to `TrajectoryCollector` from `MessageExtractor`

> **Commit context:** This is a reversal of the previous `MessageExtractor` approach. `MessageExtractor` (and `execution/extractor.py`) has been deleted. `collectors/` sub-package is back and `TrajectoryCollector` is now the canonical data source again.

### What Changed — Line by Line

#### 1. `__init__` now requires `collector` as a second positional argument

```python
# Before
def __init__(
    self,
    graph: CompiledGraph,
    config: EvalConfig | None = None,
):
    self.graph = graph
    self.config = config or EvalConfig.default()
    self.criteria = self._build_criteria()
    self._run_id = uuid.uuid4().hex[:8]

# After
def __init__(
    self,
    graph: CompiledGraph,
    collector: TrajectoryCollector,      # ← NEW required arg
    config: EvalConfig | None = None,
):
    self.graph = graph
    self.config = config or EvalConfig.default()
    self.collector = collector            # ← stored on self
    self.criteria = self._build_criteria()
    self._run_id = uuid.uuid4().hex[:8]
```

The graph **must** be compiled with the collector's `callback_manager` (via `make_trajectory_callback()`) before passing it to `AgentEvaluator`. If you create a collector but don't wire it to the graph, `final_response` and `tool_calls` will always be empty.

#### 2. New static method `_execution_from_collector()` replaces `MessageExtractor`

```python
@staticmethod
def _execution_from_collector(collector: TrajectoryCollector) -> ExecutionResult:
    execution = ExecutionResult()
    execution.actual_response = collector.final_response           # line A
    execution.tool_calls = list(collector.tool_calls)              # line B
    # Only TOOL steps — TrajectoryMatchCriterion expects this
    execution.trajectory = [
        s for s in collector.trajectory if s.step_type == StepType.TOOL  # line C
    ]
    # Deduplicated flat message history from all node inputs
    seen_contents: set[str] = set()
    for nr in collector.node_responses:                            # line D
        for msg in nr.input_messages:
            key = f"{msg.get('role', '')}:{msg.get('content', '')}"
            if key not in seen_contents:
                seen_contents.add(key)
                execution.messages.append(msg)
    return execution
```

- **Line A**: `final_response` is set by `TrajectoryCollector._process_node_event()` on the last node visit where `is_final=True`.
- **Line B**: `tool_calls` are populated by `TrajectoryCollector._process_tool_event()` on every `TOOL_EXECUTION` END event.
- **Line C**: `trajectory` is filtered to TOOL steps only because `TrajectoryMatchCriterion.evaluate()` compares this list against `EvalCase.expected_trajectory` (which also contains only TOOL steps).
- **Line D**: `messages` is built from `node_responses[*].input_messages` — these are the `state.context` snapshots captured by `PublisherCallback._build_event()` *before* the node ran.

#### 3. `_evaluate_case()` — reset + ainvoke + collect

```python
# Before
result = await self.graph.ainvoke(state_dict, config=config)
messages = result.get("messages", [])
execution = MessageExtractor.from_messages(_dedup_messages(messages))

# After
self.collector.reset()                  # ← CRITICAL: clear before each case
await self.graph.ainvoke(state_dict, config=config)   # ← result ignored
execution = self._execution_from_collector(self.collector)
```

Key differences:
- `self.collector.reset()` is called **before** every `ainvoke`. Without this, tool calls and trajectory from case N bleed into case N+1 because the collector accumulates appended data.
- The return value of `ainvoke` is discarded. All data comes from the collector, not from `result["messages"]`.
- `_dedup_messages()` helper was removed along with `MessageExtractor`.

#### 4. `evaluate_sync()` — `collector` added as second positional arg

```python
# Before
@classmethod
def evaluate_sync(cls, graph, eval_set, config=None, verbose=False):
    evaluator = cls(graph, config)
    ...

# After
@classmethod
def evaluate_sync(cls, graph, collector, eval_set, config=None, verbose=False):
    evaluator = cls(graph, collector, config)
    ...
```

#### 5. `evaluate_file()` — now creates and wires its own collector

```python
# Before
evaluator = cls(graph, config)

# After
from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback
collector = TrajectoryCollector(capture_all_events=True)
_, callback_mgr = make_trajectory_callback(collector)
if hasattr(graph, "compile"):
    graph = graph.compile(callback_manager=callback_mgr)
evaluator = cls(graph, collector, config)
```

#### 6. `_dedup_messages()` helper removed

The `_dedup_messages()` function (which deduplicated messages by `id` to handle frameworks that repeat the full history on each streaming chunk) was **deleted entirely** because it is no longer needed — the collector receives events via callbacks, not from the final message list.

#### 7. `EvaluationRunner.run()` — tuple signature changed

```python
# Before
evaluations: list[tuple[CompiledGraph, EvalSet | str]]
for graph, eval_set in evaluations:
    evaluator = AgentEvaluator(graph, cfg)

# After
evaluations: list[tuple[CompiledGraph, TrajectoryCollector, EvalSet | str]]
for graph, collector, eval_set in evaluations:
    evaluator = AgentEvaluator(graph, collector, cfg)
```

#### 8. Imports changed

```python
# Before
from agentflow.evaluation.dataset.eval_set import EvalCase, EvalSet
from agentflow.evaluation.execution.extractor import MessageExtractor
from agentflow.evaluation.execution.result import ExecutionResult

# After
from agentflow.evaluation.dataset.eval_set import EvalCase, EvalSet, StepType   # ← StepType added
from agentflow.evaluation.execution.result import ExecutionResult                 # ← extractor removed
from agentflow.evaluation.collectors.trajectory_collector import TrajectoryCollector  # ← NEW
```

---

## `eval_result.py` — Changes

### Purpose

`eval_result.py` defines the result and reporting data models:
- `CriterionResult` — result of one criterion
- `EvalCaseResult` — result of one test case (all criteria)
- `EvalSummary` — aggregate stats across all cases
- `EvalReport` — complete report with all cases + summary

### What Changed

#### 1. Import Path Updated

```python
# Before
from agentflow.evaluation.eval_set import ToolCall, TrajectoryStep

# After
from agentflow.evaluation.dataset.eval_set import ToolCall, TrajectoryStep
```

#### 2. `CriterionResult.reason` Property Added

```python
@property
def reason(self) -> str | None:
    if self.details and isinstance(self.details, dict):
        return self.details.get("reason")
    return None
```

Criteria that include reasoning (LLM judge, rubric evaluator) store the reasoning text in `details["reason"]`. This property surfaces it conveniently for reporters and assertion helpers.

The `ConsoleReporter` now uses `cr.reason` to print LLM reasoning in verbose output, making failures self-documenting.

#### 3. `EvalSummary` Counting Convention Documented

```python
"""
Counting convention (mirrors DeepEval):
    - passed_cases:  cases where passed=True
    - error_cases:   cases where is_error=True (these also have passed=False)
    - failed_cases:  cases where passed=False AND is_error=False
    - total_cases == passed_cases + failed_cases + error_cases  ✓
"""
```

This clarifies a previously ambiguous counting model. Error cases (exceptions during graph execution) are now counted separately from evaluation failures, so the summary correctly distinguishes "agent threw an error" from "agent ran but gave a wrong answer".

#### 4. `EvalCaseResult` Helper Properties

```python
@property
def failed_criteria(self) -> list[CriterionResult]:
    return [r for r in self.criterion_results if not r.passed]

@property
def passed_criteria(self) -> list[CriterionResult]:
    return [r for r in self.criterion_results if r.passed]

def get_criterion_result(self, name: str) -> CriterionResult | None:
    ...
```

These make writing assertions and debugging much cleaner:
```python
# Before — manual filtering
failed = [r for r in result.criterion_results if not r.passed]

# After — property
failed = result.failed_criteria
```

---

## Summary

| Change | File | Type | Impact |
|---|---|---|---|
| Import path updates | `evaluator.py` | Maintenance | Required by sub-package reorganization |
| MessageExtractor replaces TrajectoryCollector | `evaluator.py` | Core change | Eliminates event-hook fragility |
| Parallel evaluation mode | `evaluator.py` | Feature | Reduces wall-clock time for large suites |
| Criteria run concurrently per case | `evaluator.py` | Performance | Reduces per-case latency for LLM criteria |
| `evaluate_case()` public API | `evaluator.py` | Feature | Enables pytest per-case assertions |
| `RubricBasedCriterion` in registry | `evaluator.py` | Feature | Enables custom rubric configs |
| Import path update | `eval_result.py` | Maintenance | Required by sub-package reorganization |
| `CriterionResult.reason` property | `eval_result.py` | Feature | Surfaces LLM reasoning in reporters |
| Error/failure counting documented | `eval_result.py` | Clarification | Prevents misinterpretation of summary stats |
| `failed_criteria` / `passed_criteria` properties | `eval_result.py` | Convenience | Cleaner assertions and debugging |
