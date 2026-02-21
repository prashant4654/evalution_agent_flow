# Agentflow Evaluation Framework

A complete framework for testing your compiled `CompiledGraph` agents — checking tool calls, execution order, and response quality using configurable criteria and LLM-as-judge scoring.

---

## Table of Contents

1. [Quick Start](#1-quick-start)
2. [Core Concepts](#2-core-concepts)
3. [Full Flow: What Happens When You Run a Test](#3-full-flow-what-happens-when-you-run-a-test)
4. [Step 1 — Wire the Collector into Your Graph](#4-step-1--wire-the-collector-into-your-graph)
5. [Step 2 — Define Your Test Cases](#5-step-2--define-your-test-cases)
6. [Step 3 — Configure Criteria](#6-step-3--configure-criteria)
7. [Step 4 — Run Evaluation](#7-step-4--run-evaluation)
8. [Step 5 — Read the Report](#8-step-5--read-the-report)
9. [pytest Integration](#9-pytest-integration)
10. [Available Criteria Reference](#10-available-criteria-reference)
11. [EvalSet JSON Format](#11-evalset-json-format)
12. [QuickEval — One-Liner Helpers](#12-quickeval--one-liner-helpers)
13. [Package Structure](#13-package-structure)

---

## 1. Quick Start

```python
import asyncio
from agentflow.evaluation import AgentEvaluator, EvalConfig
from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback
from agentflow.evaluation.config.eval_config import CriterionConfig
from agentflow.evaluation.dataset import EvalCase, ToolCall
from agentflow.checkpointer import InMemoryCheckpointer

# 1. Create the collector and wire it into graph compilation
collector = TrajectoryCollector(capture_all_events=True)
_, callback_mgr = make_trajectory_callback(collector)

# 2. Compile your graph WITH the callback_manager
compiled_graph = my_state_graph.compile(
    checkpointer=InMemoryCheckpointer(),
    callback_manager=callback_mgr,
)

# 3. Define a test case
case = EvalCase.single_turn(
    eval_id="weather_nyc",
    user_query="What is the weather in New York?",
    expected_response="The weather in New York is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)

# 4. Create evaluator and run
evaluator = AgentEvaluator(
    compiled_graph,
    collector,
    config=EvalConfig(criteria={
        "tool_name_match_score": CriterionConfig(threshold=1.0),
        "response_match_score":  CriterionConfig.llm_judge(threshold=0.8),
    }),
)

report = asyncio.run(evaluator.evaluate(case))  # or await in async context
print(report.format_summary())
```

---

## 2. Core Concepts

| Concept | Class | Responsibility |
|---|---|---|
| **Collector** | `TrajectoryCollector` | Records everything the graph does during a run (tool calls, node visits, final response) |
| **Test case** | `EvalCase` | One scenario: user query + expected response + expected tools |
| **Test set** | `EvalSet` | Collection of `EvalCase` objects, loadable from JSON |
| **Criterion** | `BaseCriterion` subclass | One scoring rule (e.g. "did the agent call the right tools?") |
| **Config** | `EvalConfig` + `CriterionConfig` | Which criteria to run and at what thresholds |
| **Evaluator** | `AgentEvaluator` | Orchestrates: runs graph → reads collector → scores criteria |
| **Result** | `EvalCaseResult`, `EvalReport` | Per-case scores + aggregate summary |
| **Reporter** | `ConsoleReporter` | Prints results to terminal |

---

## 3. Full Flow: What Happens When You Run a Test

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  SETUP (once per session)                                                   │
│                                                                             │
│  TrajectoryCollector ──┐                                                    │
│  make_trajectory_callback()                                                 │
│         │              └──► CallbackManager                                 │
│         │                          │                                        │
│         └──────────────────────────▼                                        │
│                    graph.compile(callback_manager=...)                      │
│                          ↑                                                  │
│               collector is now permanently wired in                         │
└─────────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────────┐
│  PER TEST CASE (runs once per EvalCase)                                     │
│                                                                             │
│  1. collector.reset()          ← clear data from previous case              │
│                                                                             │
│  2. graph.ainvoke(state_dict) ← graph runs                                  │
│         │                                                                   │
│         │  (during execution, PublisherCallback fires on every:)            │
│         ├── AI node END   → NodeResponse(input_messages, response_text,     │
│         │                               has_tool_calls, tool_call_names)    │
│         └── TOOL/MCP END  → ToolCall(name, args, result)                    │
│                                                                             │
│  3. _execution_from_collector(collector)                                    │
│         │                                                                   │
│         ├── actual_response  ← collector.final_response                     │
│         ├── tool_calls       ← collector.tool_calls                         │
│         ├── trajectory       ← TOOL steps from collector.trajectory         │
│         └── messages         ← deduplicated from node_responses             │
│                                                                             │
│  4. For each criterion in self.criteria:                                    │
│         criterion.evaluate(execution, case)                                 │
│              │                                                              │
│              ├── TrajectoryMatchCriterion  → compare actual vs expected     │
│              │                               tool call sequence             │
│              ├── ToolNameMatchCriterion    → check tool names match         │
│              ├── ResponseMatchCriterion    → ROUGE similarity score         │
│              ├── LLMJudgeCriterion         → LLM-as-judge (async API call)  │
│              └── RubricBasedCriterion      → custom rubric LLM scoring      │
│                                                                             │
│  5. EvalCaseResult.success(criterion_results, actual_trajectory, ...)       │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────────┐
│  AFTER ALL CASES                                                            │
│                                                                             │
│  EvalReport.create(results=[...])                                           │
│       ├── EvalSummary (total_cases, passed_cases, pass_rate, per-criterion) │
│       └── list[EvalCaseResult]                                              │
│                                                                             │
│  ConsoleReporter(report).print()   ← pretty terminal output                 │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Step 1 — Wire the Collector into Your Graph

**This is the most important step.** The collector must be wired at `compile()` time. If you call `compile()` twice, the second call will not override the already-resolved `CallbackManager` in the DI container.

```python
from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback
from agentflow.checkpointer import InMemoryCheckpointer

# Create once per session
collector = TrajectoryCollector(capture_all_events=True)
_, callback_mgr = make_trajectory_callback(collector)

# Pass callback_manager to compile — do this ONCE
compiled_graph = my_state_graph.compile(
    checkpointer=InMemoryCheckpointer(),
    callback_manager=callback_mgr,
)
```

> **Why `capture_all_events=True`?**
> When set, every raw `EventModel` is also stored in `collector.events` for debugging. Safe to use in tests. Only disable it in production to reduce memory usage.

> **What does `make_trajectory_callback()` do?**
> It creates a `PublisherCallback` and registers it on the `CallbackManager` for `InvocationType.TOOL`, `InvocationType.MCP`, and `InvocationType.AI`. Every time one of these node types finishes, the callback fires and pushes data into the collector.

---

## 5. Step 2 — Define Your Test Cases

### Option A — `EvalCase.single_turn()` (most common)

```python
from agentflow.evaluation.dataset import EvalCase, ToolCall

case = EvalCase.single_turn(
    eval_id="my_test_1",           # unique ID
    name="Weather NYC",            # human-readable name (optional)
    user_query="What is the weather in New York?",
    expected_response="The weather in New York is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)
```

### Option B — `EvalSetBuilder` (multiple cases, fluent)

```python
from agentflow.evaluation.dataset.builder import EvalSetBuilder

eval_set = (
    EvalSetBuilder("weather_tests")
    .add_case(
        query="Weather in NYC?",
        expected="sunny",
        expected_tools=["get_weather"],
    )
    .add_case(
        query="What is the capital of France?",
        expected="Paris",
        expected_tools=[],          # no tool calls expected
    )
    .build()
)
```

### Option C — Load from JSON file

```python
from agentflow.evaluation.dataset.eval_set import EvalSet

eval_set = EvalSet.from_file("tests/fixtures/my_agent.evalset.json")
```

See [Section 11](#11-evalset-json-format) for the JSON schema.

### `EvalCase` fields explained

| Field | Type | Description |
|---|---|---|
| `eval_id` | `str` | Unique ID for the case |
| `name` | `str \| None` | Display name shown in reports |
| `conversation` | `list[Invocation]` | One or more turns (single_turn gives you one) |
| `expected_trajectory` | `list[TrajectoryStep]` | Expected TOOL steps in order |
| `session_input` | `SessionInput` | Optional `thread_id`, `user_id`, extra `config` |

---

## 6. Step 3 — Configure Criteria

Criteria are the scoring rules. You enable them by name in `EvalConfig`.

```python
from agentflow.evaluation.config.eval_config import EvalConfig, CriterionConfig, MatchType, Rubric

config = EvalConfig(criteria={

    # Check tool names match (no LLM needed)
    "tool_name_match_score": CriterionConfig(threshold=1.0),

    # Check the full tool call sequence in order (no LLM needed)
    "tool_trajectory_avg_score": CriterionConfig.trajectory(
        threshold=1.0,
        match_type=MatchType.EXACT,   # EXACT | IN_ORDER | ANY_ORDER
    ),

    # ROUGE-1 similarity between actual and expected response (no LLM)
    "response_match_score": CriterionConfig.response_match(threshold=0.7),

    # Check specific keywords appear in the response (no LLM)
    "contains_keywords": CriterionConfig(threshold=1.0),

    # LLM-as-judge: overall response quality
    "llm_judge": CriterionConfig.llm_judge(
        threshold=0.8,
        judge_model="gemini/gemini-2.5-flash",
        num_samples=3,               # majority vote over 3 independent calls
    ),

    # LLM rubric-based scoring with custom criteria
    "rubric_based": CriterionConfig.rubric_based(
        rubrics=[
            Rubric.create("accuracy",  "Does the response contain factually correct information?"),
            Rubric.create("tone",      "Is the response polite and professional?"),
            Rubric.create("concise",   "Is the response concise and to the point?", weight=0.5),
        ],
        threshold=0.8,
    ),
})
```

### Using presets

```python
from agentflow.evaluation.config.presets import EvalPresets

config = EvalPresets.tool_usage()        # tool_name + trajectory criteria
config = EvalPresets.response_quality()  # llm_judge + response_match
config = EvalPresets.quick_check()       # lightweight response_match only
config = EvalPresets.conversation_flow() # multi-turn specific
```

### Disabling a criterion without removing it

```python
config = EvalConfig(criteria={
    "tool_name_match_score": CriterionConfig(threshold=1.0, enabled=True),
    "llm_judge":             CriterionConfig.llm_judge(enabled=False),  # skipped
})
```

---

## 7. Step 4 — Run Evaluation

### Single case

```python
result = await evaluator.evaluate_case(case)
print(result.passed)             # True / False
print(result.actual_response)    # what the agent said
print(result.actual_tool_calls)  # what tools were called
```

### Full eval set (sequential)

```python
report = await evaluator.evaluate(eval_set, verbose=True)
```

### Full eval set (parallel)

```python
report = await evaluator.evaluate(
    eval_set,
    parallel=True,
    max_concurrency=4,   # run up to 4 cases at the same time
    verbose=True,
)
```

> Parallel mode uses `asyncio.Semaphore`. One failing case does not abort the others — it is captured as an `EvalCaseResult.failure` entry and the rest continue.

### From a JSON file path

```python
report = await evaluator.evaluate("tests/fixtures/my_agent.evalset.json")
```

### Synchronous (scripts, no event loop)

```python
report = AgentEvaluator.evaluate_sync(
    compiled_graph,
    collector,
    eval_set,
    config=config,
    verbose=True,
)
```

---

## 8. Step 5 — Read the Report

### Summary

```python
s = report.summary
print(f"Pass rate: {s.pass_rate:.1%}")          # e.g. 75.0%
print(f"Passed: {s.passed_cases}/{s.total_cases}")
print(f"Errors: {s.error_cases}")               # graph execution errors
print(f"Failed: {s.failed_cases}")              # ran but scored below threshold
```

### Per-case results

```python
for result in report.results:
    status = "PASS" if result.passed else "FAIL"
    print(f"[{status}] {result.name or result.eval_id} ({result.duration_seconds:.2f}s)")

    for cr in result.criterion_results:
        print(f"  {cr.criterion}: {cr.score:.2f} ({'PASS' if cr.passed else 'FAIL'})")
        if cr.reason:                            # LLM judge reasoning
            print(f"    reason: {cr.reason}")
```

### Console reporter

```python
from agentflow.evaluation.reporters.console import ConsoleReporter, print_report

ConsoleReporter(use_color=True).print(report)

# or shorthand
print_report(report)
```

### Access actual execution data from the last case

```python
# After evaluate_case(), the collector still holds the last run's data
print(collector.final_response)
print(collector.tool_calls)
print(collector.node_visits)
print(collector.node_responses)    # per-node input + output snapshots
print(f"Duration: {collector.duration:.3f}s")
```

---

## 9. pytest Integration

### Recommended fixture pattern (`conftest.py`)

```python
import pytest
from dotenv import load_dotenv
load_dotenv()


def _build_my_graph():
    """Build the graph without compiling."""
    from agentflow.graph import StateGraph
    # ... your node definitions ...
    return graph


@pytest.fixture(scope="session")
def trajectory_app():
    """Compile once per session — never call compile() a second time."""
    from agentflow.checkpointer import InMemoryCheckpointer
    from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback

    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)

    graph = _build_my_graph()
    app = graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=callback_mgr,
    )
    return app, collector


@pytest.fixture(scope="session")
def my_app(trajectory_app):
    app, _ = trajectory_app
    return app


@pytest.fixture(scope="session")
def my_collector(trajectory_app):
    _, collector = trajectory_app
    return collector


@pytest.fixture
def trajectory_run(trajectory_app):
    """Per-test: resets collector and returns (app, collector)."""
    app, collector = trajectory_app
    collector.reset()
    return app, collector
```

> **Why `scope="session"` for compilation?**
> InjectQ caches the resolved `CallbackManager` on first use. If you compile a second time, the collector from the second compile will not be used — the cached one from the first call wins. Always compile once and share across all tests in the session.

### Writing test classes

```python
import pytest
from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig
from agentflow.state.message import Message
from .samples import NYC, LONDON, HAPPY_PATH_CASES


class TestToolCalls:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", HAPPY_PATH_CASES, ids=lambda c: c.name)
    async def test_correct_tool_called(self, my_app, my_collector, case):
        evaluator = AgentEvaluator(my_app, my_collector, config=EvalConfig(criteria={
            "tool_name_match_score": CriterionConfig(threshold=1.0),
        }))
        result = await evaluator.evaluate_case(case)
        assert result.passed, _failure_msg(result)


class TestTrajectoryExecution:
    """Verify intermediate execution path using the collector directly."""

    @pytest.mark.asyncio
    async def test_node_visited_twice_for_tool_query(self, trajectory_run):
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in London?")]}
        await app.ainvoke(inp, config={"thread_id": "test-1", "recursion_limit": 10})

        assert collector.node_visits.count("MAIN") >= 2
        assert len(collector.tool_calls) >= 1
        assert collector.final_response


def _failure_msg(result) -> str:
    lines = [f"Case '{result.name or result.eval_id}' FAILED:"]
    for cr in result.criterion_results:
        if not cr.passed:
            lines.append(f"  [{cr.criterion}] score={cr.score:.2f}  reason={cr.reason}")
    return "\n".join(lines)
```

### Running the tests

```bash
# Run all evaluation tests
pytest agentflow/evaluation/evaluation_tests/ -v -s

# Run only one test suite
pytest agentflow/evaluation/evaluation_tests/test1/ -v -s

# Run a specific test class
pytest agentflow/evaluation/evaluation_tests/test1/ -k "TestTrajectoryExecution" -v -s

# With coverage
pytest agentflow/evaluation/evaluation_tests/ --cov=agentflow/evaluation
```

---

## 10. Available Criteria Reference

| Criterion name (in EvalConfig) | Class | LLM? | What it checks |
|---|---|---|---|
| `tool_name_match_score` | `ToolNameMatchCriterion` | No | Tool names match expected list |
| `tool_trajectory_avg_score` | `TrajectoryMatchCriterion` | No | Full tool sequence (names + optional args) |
| `trajectory_match` | `TrajectoryMatchCriterion` | No | Alias for `tool_trajectory_avg_score` |
| `response_match_score` | `ResponseMatchCriterion` | No | ROUGE-1 similarity to expected response |
| `response_match` | `ResponseMatchCriterion` | No | Alias for `response_match_score` |
| `contains_keywords` | `ContainsKeywordsCriterion` | No | Keywords from expected response are present |
| `llm_judge` | `LLMJudgeCriterion` | **Yes** | Overall quality judge — `0.0` to `1.0` |
| `final_response_match_v2` | `LLMJudgeCriterion` | **Yes** | Alias for `llm_judge` |
| `rubric_based` | `RubricBasedCriterion` | **Yes** | Custom named rubrics, each scored separately |
| `rubric_based_final_response_quality_v1` | `RubricBasedCriterion` | **Yes** | Alias for `rubric_based` |

### `MatchType` for trajectory criteria

| Value | Behaviour |
|---|---|
| `EXACT` | Same tools, same order, no extras allowed |
| `IN_ORDER` | Expected tools appear in order, extras allowed |
| `ANY_ORDER` | Expected tools appear in any order, extras allowed |

### Score semantics

- All scores are `float` in `[0.0, 1.0]`.
- `passed = score >= threshold`.
- LLM-based criteria run `num_samples` independent LLM calls and average the scores (majority vote against threshold).
- `CriterionResult.reason` is populated only by LLM-based criteria — it contains the judge's textual explanation.

---

## 11. EvalSet JSON Format

Save test cases as `.evalset.json` files for reuse across runs and CI pipelines.

```json
{
  "eval_set_id": "weather_agent_v1",
  "name": "Weather Agent Test Suite",
  "eval_cases": [
    {
      "eval_id": "nyc_happy",
      "name": "NYC — happy path",
      "conversation": [
        {
          "user_content": {
            "role": "user",
            "content": "What is the weather in New York?"
          },
          "expected_response": "The weather in New York is sunny",
          "expected_trajectory": [
            {
              "step_type": "tool",
              "name": "get_weather",
              "args": {}
            }
          ]
        }
      ],
      "session_input": {
        "config": {},
        "user_id": null
      }
    },
    {
      "eval_id": "capital_no_tool",
      "name": "General knowledge — no tool",
      "conversation": [
        {
          "user_content": {
            "role": "user",
            "content": "What is the capital of France?"
          },
          "expected_response": "Paris",
          "expected_trajectory": []
        }
      ],
      "session_input": {
        "config": {},
        "user_id": null
      }
    }
  ]
}
```

Load it:
```python
report = await evaluator.evaluate("tests/fixtures/weather_agent_v1.evalset.json")
```

---

## 12. QuickEval — One-Liner Helpers

For scripts or notebooks where you don't want to set up a full `AgentEvaluator`.

```python
from agentflow.evaluation.quick_eval import QuickEval

# Single query check
report = await QuickEval.check(
    graph=compiled_graph,
    collector=collector,
    query="What is the weather in NYC?",
    expected_response_contains="sunny",
    expected_tools=["get_weather"],
    threshold=0.8,
)

# Batch test pairs
report = await QuickEval.batch(
    graph=compiled_graph,
    collector=collector,
    test_pairs=[
        ("Weather in NYC?", "sunny"),
        ("Capital of France?", "Paris"),
    ],
    threshold=0.7,
)

# Tool usage check
report = await QuickEval.tool_usage(
    graph=compiled_graph,
    collector=collector,
    test_cases=[
        ("Weather in London?", "sunny", ["get_weather"]),
        ("What is 2+2?",       "4",     []),
    ],
    strict=True,
)

# From an EvalSetBuilder
from agentflow.evaluation.dataset.builder import EvalSetBuilder
builder = (
    EvalSetBuilder("my_tests")
    .add_case("Weather?", "sunny", expected_tools=["get_weather"])
)
report = await QuickEval.from_builder(compiled_graph, collector, builder)

# Synchronous
report = QuickEval.run_sync(compiled_graph, collector, "tests/my_tests.evalset.json")
```

---

## 13. Package Structure

```
agentflow/evaluation/
│
├── evaluator.py              ← AgentEvaluator (main entry point)
├── eval_result.py            ← CriterionResult, EvalCaseResult, EvalReport, EvalSummary
├── quick_eval.py             ← QuickEval one-liner helpers
│
├── collectors/               ← Event-callback trajectory capture
│   ├── trajectory_collector.py  ← TrajectoryCollector, PublisherCallback,
│   │                               NodeResponse, EventCollector,
│   │                               make_trajectory_callback()
│   └── __init__.py
│
├── config/                   ← Evaluation configuration
│   ├── eval_config.py        ← EvalConfig, CriterionConfig, MatchType, Rubric
│   ├── presets.py            ← EvalPresets factory methods
│   └── __init__.py
│
├── dataset/                  ← Test-case data models
│   ├── eval_set.py           ← EvalSet, EvalCase, ToolCall, TrajectoryStep,
│   │                            Invocation, MessageContent, SessionInput
│   ├── builder.py            ← EvalSetBuilder (fluent test set builder)
│   ├── test_sample.py        ← Pre-built sample cases
│   └── __init__.py
│
├── execution/                ← ExecutionResult container
│   ├── result.py             ← ExecutionResult (built by _execution_from_collector)
│   └── __init__.py
│
├── criteria/                 ← Scoring logic
│   ├── base.py               ← BaseCriterion, SyncCriterion, CompositeCriterion
│   ├── trajectory.py         ← TrajectoryMatchCriterion, ToolNameMatchCriterion
│   ├── response.py           ← ResponseMatchCriterion, ContainsKeywordsCriterion,
│   │                            RougeMatchCriterion
│   ├── llm_judge.py          ← LLMJudgeCriterion
│   ├── llm_utils.py          ← LLMCallerMixin (shared LLM call logic)
│   ├── rubric.py             ← RubricBasedCriterion
│   └── __init__.py
│
├── reporters/
│   └── console.py            ← ConsoleReporter, print_report()
│
├── testing/                  ← pytest utilities
│   ├── pytest_plugin.py      ← eval_test decorator, parametrize_eval_cases
│   ├── helpers.py            ← run_eval(), assert_eval_passed(), create_simple_eval_set()
│   └── __init__.py
│
├── simulators/
│   └── user_simulator.py     ← Multi-turn user simulation
│
└── evaluation_tests/         ← Reference test suites (real examples)
    ├── test1/                ← Per-behaviour pytest tests
    │   ├── conftest.py       ← session fixtures (trajectory_app, weather_app, ...)
    │   ├── samples.py        ← EvalCase definitions
    │   └── test_weather_agent.py
    └── test2/                ← Bulk EvalSet tests
        ├── conftest.py
        └── test_weather_agent.py
```

---

## Key Rules and Gotchas

| Rule | Why |
|---|---|
| Compile the graph **once** per session | InjectQ caches the `CallbackManager` on first resolution — a second `compile()` call is ignored |
| Call `collector.reset()` before each `ainvoke()` if running manually | `AgentEvaluator` does this for you; direct `ainvoke` calls do not |
| Pass `callback_manager=callback_mgr` to `compile()` | Without this, no callbacks fire and `collector` stays empty |
| Use `scope="session"` for the compiled graph fixture | Prevents recompilation across test functions |
| `collector.final_response` is set by the last `is_final=True` node event | If your graph never reaches a final non-tool node, it will be empty — check routing logic |
| LLM criteria require an API key | Set `OPENAI_API_KEY`, `GEMINI_API_KEY`, or whichever key matches `judge_model` in `.env` |
