# 09 — Evaluator Engine: AgentEvaluator and EvaluationRunner

**Source file:** `agentflow/evaluation/evaluator.py` (~560 lines)

This is the **orchestration heart** of the evaluation system. It connects all the pieces:
- Takes an `EvalSet` (what to test) and `EvalConfig` (how to test)
- Builds criterion instances from config
- Runs the agent graph for each test case
- Collects execution data via `TrajectoryCollector`
- Scores results with criteria
- Produces an `EvalReport`

---

## AgentEvaluator

```python
class AgentEvaluator:
    def __init__(
        self,
        eval_set: EvalSet,
        config: EvalConfig | None = None,
    ):
        self.eval_set = eval_set
        self.config = config or EvalConfig.default()
```

### The Main Entry Point: `evaluate()`

```python
async def evaluate(self, compiled_graph: CompiledGraph) -> EvalReport:
```

This is what you call to run a full evaluation. Here's the complete flow:

```
evaluate(compiled_graph)
       │
       ▼
  1. _build_criteria()          Convert config → criterion instances
       │
       ▼
  2. For each EvalCase:
       │
       ├── Sequential mode (parallel=False)
       │   └── _evaluate_case()  One at a time
       │
       └── Parallel mode (parallel=True)
           └── asyncio.gather()  Up to max_concurrency
       │
       ▼
  3. EvalReport.create()        Aggregate results + compute summary
       │
       ▼
  Return EvalReport
```

### Step 1: `_build_criteria()` — Config to Instances

This is the **registry/factory** that maps config names to criterion classes:

```python
def _build_criteria(self) -> list[BaseCriterion]:
    criterion_map = {
        "tool_trajectory_avg_score": TrajectoryMatchCriterion,
        "trajectory_match": TrajectoryMatchCriterion,           # Alias
        "response_match_score": ResponseMatchCriterion,
        "response_match": ResponseMatchCriterion,               # Alias
        "final_response_match_v2": LLMJudgeCriterion,
        "llm_judge": LLMJudgeCriterion,                        # Alias
        "rubric_based_final_response_quality_v1": RubricBasedCriterion,
        "rubric_based": RubricBasedCriterion,                   # Alias
    }

    criteria = []
    for name, criterion_config in self.config.criteria.items():
        if not criterion_config.enabled:
            continue  # Skip disabled criteria

        cls = criterion_map.get(name)
        if cls is None:
            logger.warning(f"Unknown criterion: {name}")
            continue

        criteria.append(cls(config=criterion_config))

    return criteria
```

**Key points:**
- Each criterion has a **legacy name** (verbose) and a **short alias**
- Unknown names are warned and skipped (not errors)
- Disabled criteria are filtered out
- Returns a list of instantiated criterion objects

### Step 2: `_evaluate_case()` — Single Case Execution

```python
async def _evaluate_case(
    self,
    compiled_graph: CompiledGraph,
    eval_case: EvalCase,
    criteria: list[BaseCriterion],
) -> EvalCaseResult:
```

This is where the actual agent runs. Here's the detailed flow:

```
_evaluate_case(graph, case, criteria)
       │
       ▼
  1. Create TrajectoryCollector
  2. Register collector callback on graph
       │
       ▼
  3. For each Invocation in case.conversation:
       │
       ├── a. Build input message from invocation.user_content
       ├── b. Prepare config (session_input, thread_id, etc.)
       ├── c. Call graph.ainvoke(state, config)
       └── d. Store result
       │
       ▼
  4. Extract actual_response from final result
       │
       ▼
  5. For each criterion:
       │
       ├── await criterion.evaluate(
       │       eval_case=eval_case,
       │       actual_response=actual_response,
       │       actual_trajectory=collector.trajectory,
       │       actual_tool_calls=collector.tool_calls,
       │   )
       └── Collect CriterionResult
       │
       ▼
  6. Build EvalCaseResult
       │
       ├── passed = all(cr.passed for cr in criterion_results)
       ├── actual_trajectory = collector.trajectory
       ├── actual_tool_calls = collector.tool_calls
       └── duration_seconds = time.time() - start_time
```

#### Multi-Turn Handling

For multi-turn conversations, the case has multiple `Invocation` objects. The evaluator runs them **sequentially** in the same session:

```
Turn 1: User says "Hello"
  → graph.ainvoke(messages=[user("Hello")], config={thread_id: "abc"})
  → Agent responds: "Hi! How can I help?"

Turn 2: User says "Weather in Tokyo?"
  → graph.ainvoke(messages=[user("Weather in Tokyo?")], config={thread_id: "abc"})
  → Agent responds: "Sunny, 25°C"
  → Collector has accumulated trajectory from ALL turns
```

The `thread_id` ensures the graph's checkpointer maintains conversation state across turns.

#### Error Handling

```python
try:
    # Run graph + score criteria
    ...
except asyncio.TimeoutError:
    return EvalCaseResult.failure(
        eval_id=eval_case.eval_id,
        error=f"Timeout after {self.config.timeout}s",
    )
except Exception as e:
    return EvalCaseResult.failure(
        eval_id=eval_case.eval_id,
        error=str(e),
    )
```

Errors don't crash the entire evaluation — they're captured as failed case results with error details.

### Step 3: Report Assembly

```python
report = EvalReport.create(
    eval_set_id=self.eval_set.eval_set_id,
    results=case_results,
    eval_set_name=self.eval_set.name,
    config_used=self.config.model_dump(),
)
# Automatically computes EvalSummary via EvalSummary.from_results()
```

### Parallel Execution

When `config.parallel=True`:

```python
if self.config.parallel:
    semaphore = asyncio.Semaphore(self.config.max_concurrency)

    async def run_with_semaphore(case):
        async with semaphore:
            return await self._evaluate_case(graph, case, criteria)

    results = await asyncio.gather(
        *[run_with_semaphore(case) for case in self.eval_set.eval_cases]
    )
```

The `Semaphore` limits concurrency to `max_concurrency` (default: 4) to avoid overwhelming the LLM API.

---

## EvaluationRunner

```python
class EvaluationRunner:
    """Higher-level runner for batch evaluation workflows."""

    def __init__(
        self,
        graph_factory: Callable[[], CompiledGraph],
        eval_sets: list[EvalSet],
        configs: list[EvalConfig] | None = None,
    ):
```

**Purpose:** Runs multiple evaluation sets against the same agent, optionally with different configurations. Useful for:
- Regression testing (same tests, repeated runs)
- A/B testing (same tests, different configs)
- Cross-validation (different test splits)

### Usage

```python
runner = EvaluationRunner(
    graph_factory=lambda: build_my_agent(),
    eval_sets=[weather_tests, booking_tests, general_tests],
    configs=[EvalConfig.default(), EvalConfig.strict()],
)

# Run all combinations:
reports = await runner.run()
# → 6 reports (3 eval_sets × 2 configs)

# With reporting:
reports = await runner.run_with_reports(
    reporter=ConsoleReporter(),
    output_dir="results/",
)
```

### Factory Pattern

The `graph_factory` is a **callable** (not a graph instance) because each evaluation run may need a fresh graph instance with clean state:

```python
def build_my_agent():
    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_fn)
    graph.set_entry_point("agent")
    graph.add_edge("agent", END)
    return graph.compile()

runner = EvaluationRunner(
    graph_factory=build_my_agent,  # Called fresh for each run
    eval_sets=[...],
)
```

---

## Complete Evaluation Flow

Here's the full picture from user code to results:

```python
from agentflow.evaluation import (
    EvalSet, EvalCase, EvalConfig, AgentEvaluator,
    ToolCall, ConsoleReporter, HTMLReporter,
)

# 1. Define test cases
eval_set = EvalSet(
    name="Weather Tests",
    eval_cases=[
        EvalCase.single_turn(
            eval_id="tokyo",
            user_query="Weather in Tokyo?",
            expected_response="Sunny, 25°C",
            expected_tools=[ToolCall(name="get_weather", args={"city": "Tokyo"})],
        ),
    ],
)

# 2. Configure evaluation
config = EvalConfig.default()

# 3. Create evaluator
evaluator = AgentEvaluator(eval_set=eval_set, config=config)

# 4. Run evaluation
report = await evaluator.evaluate(compiled_graph)

# 5. View results
ConsoleReporter().report(report)
HTMLReporter.quick_save(report, "report.html")

# 6. Check pass/fail programmatically
assert report.passed, f"Failed: {report.summary.pass_rate:.0%}"
```

---

## Next

Proceed to [10_simulators.md](10_simulators.md) to learn about automated conversation simulation.
