# 12 — Pytest Integration: eval_test, Assertions, and Fixtures

**Source file:** `agentflow/evaluation/testing.py` (~340 lines)

This file bridges the evaluation framework with pytest. It provides decorators, assertions, and fixtures that turn evaluation runs into standard test cases.

---

## Why Integrate with Pytest?

Without integration:
```python
# Manual approach — runs evaluation, but doesn't integrate with pytest reporting
report = await evaluator.evaluate(graph)
if not report.passed:
    print("FAILED!")  # No pytest output, no CI integration
```

With integration:
```python
# Pytest approach — shows in test output, CI dashboards, `pytest -v`
@eval_test("tests/fixtures/weather_tests.json")
async def test_weather_agent(report: EvalReport):
    assert_eval_passed(report, min_pass_rate=0.9)
```

---

## EvalTestCase

```python
class EvalTestCase(BaseModel):
    """Wrapper for running an EvalSet as a pytest test."""
    eval_set: EvalSet
    config: EvalConfig = EvalConfig.default()
    graph_factory: Callable[[], CompiledGraph] | None = None
```

---

## `eval_test()` Decorator

The main integration point. Wraps an async test function with automatic evaluation setup.

```python
def eval_test(
    eval_set_path: str | None = None,
    eval_set: EvalSet | None = None,
    config: EvalConfig | None = None,
    graph_factory: Callable | None = None,
    min_pass_rate: float = 1.0,
):
```

### Usage Patterns

**Pattern 1: From File**
```python
@eval_test("tests/fixtures/weather_tests.json")
async def test_weather_agent(report: EvalReport):
    # report is automatically generated
    assert report.summary.pass_rate >= 0.9
```

**Pattern 2: From EvalSet Object**
```python
@eval_test(eval_set=my_eval_set, config=EvalConfig.strict())
async def test_weather_strict(report: EvalReport):
    assert_eval_passed(report)
```

**Pattern 3: With Graph Factory**
```python
@eval_test(
    eval_set_path="tests/fixtures/tests.json",
    graph_factory=build_weather_agent,
    min_pass_rate=0.8,
)
async def test_with_custom_graph(report: EvalReport):
    # Automatically asserts pass_rate >= 0.8
    pass
```

### What the Decorator Does

1. **Loads the eval set** from file path or uses the provided object
2. **Builds criteria** from config
3. **Creates or uses** a compiled graph (from factory or fixture)
4. **Runs** `AgentEvaluator.evaluate()`
5. **Passes** the `EvalReport` to your test function
6. **Auto-asserts** `pass_rate >= min_pass_rate` if specified

### Auto-Discovery

If `eval_set_path` is a directory, the decorator discovers all `.json` files in it and runs each as a separate test:

```python
@eval_test("tests/fixtures/eval_sets/")  # Directory with multiple .json files
async def test_all_scenarios(report: EvalReport):
    assert_eval_passed(report)
```

---

## Assertion Helpers

### `assert_eval_passed()`

```python
def assert_eval_passed(
    report: EvalReport,
    min_pass_rate: float = 1.0,
    required_criteria: list[str] | None = None,
):
```

**What it checks:**
1. `report.summary.pass_rate >= min_pass_rate` — Overall pass rate
2. If `required_criteria` specified, each must have 100% pass rate

```python
# Basic: all cases must pass
assert_eval_passed(report)

# Relaxed: 80% pass rate acceptable
assert_eval_passed(report, min_pass_rate=0.8)

# Specific criteria must pass even if others don't:
assert_eval_passed(
    report,
    min_pass_rate=0.7,
    required_criteria=["tool_trajectory_avg_score"],
)
```

**Failure message example:**
```
AssertionError: Evaluation failed: pass_rate=0.60 < min_pass_rate=0.80
  Failed cases:
    - weather_3: response_match_score (0.65 < 0.80)
    - weather_7: response_match_score (0.72 < 0.80)
```

### `assert_criterion_passed()`

```python
def assert_criterion_passed(
    report: EvalReport,
    criterion_name: str,
    min_score: float = 0.0,
):
```

Asserts that a specific criterion passed across all cases:

```python
assert_criterion_passed(report, "tool_trajectory_avg_score", min_score=0.9)
```

---

## `parametrize_eval_cases()`

Converts an `EvalSet` into pytest parametrize markers, creating one test per case:

```python
from agentflow.evaluation import parametrize_eval_cases, EvalSet

eval_set = EvalSet.from_file("tests/fixtures/weather_tests.json")

@parametrize_eval_cases(eval_set)
async def test_individual_cases(eval_case: EvalCase, compiled_graph):
    evaluator = AgentEvaluator(
        eval_set=EvalSet(eval_cases=[eval_case]),
        config=EvalConfig.default(),
    )
    report = await evaluator.evaluate(compiled_graph)
    assert_eval_passed(report)
```

**Output in pytest:**
```
test_weather.py::test_individual_cases[weather_tokyo] PASSED
test_weather.py::test_individual_cases[weather_nyc] PASSED
test_weather.py::test_individual_cases[weather_london] FAILED
```

Each case becomes a separate test with its `eval_id` as the parameter ID.

---

## EvalFixtures

Pre-built pytest fixtures for common evaluation needs:

```python
class EvalFixtures:
    @staticmethod
    @pytest.fixture
    def default_config() -> EvalConfig:
        return EvalConfig.default()

    @staticmethod
    @pytest.fixture
    def strict_config() -> EvalConfig:
        return EvalConfig.strict()

    @staticmethod
    @pytest.fixture
    def relaxed_config() -> EvalConfig:
        return EvalConfig.relaxed()
```

### Usage in Tests

```python
class TestWeatherAgent(EvalFixtures):
    async def test_basic(self, default_config):
        evaluator = AgentEvaluator(eval_set=my_set, config=default_config)
        report = await evaluator.evaluate(graph)
        assert_eval_passed(report)

    async def test_strict(self, strict_config):
        evaluator = AgentEvaluator(eval_set=my_set, config=strict_config)
        report = await evaluator.evaluate(graph)
        assert_eval_passed(report)
```

---

## Helper Functions

### `run_eval()`

Convenience function that combines evaluator creation and execution:

```python
from agentflow.evaluation import run_eval

report = await run_eval(
    graph=compiled_graph,
    eval_set=my_eval_set,
    config=EvalConfig.default(),
)
```

### `create_simple_eval_set()`

Creates a minimal eval set for quick testing:

```python
from agentflow.evaluation import create_simple_eval_set

eval_set = create_simple_eval_set(
    queries=["Weather in Tokyo?", "Weather in NYC?"],
    responses=["Sunny", "Cloudy"],
    name="Quick Tests",
)
```

---

## Complete Pytest Example

```python
# tests/test_weather_eval.py
import pytest
from agentflow.evaluation import (
    eval_test, assert_eval_passed, assert_criterion_passed,
    EvalSet, EvalConfig, EvalPresets,
    parametrize_eval_cases,
)

# Load test data
eval_set = EvalSet.from_file("tests/fixtures/weather_tests.json")


# Test 1: Simple pass/fail
@eval_test(eval_set=eval_set, min_pass_rate=0.9)
async def test_weather_agent_basic(report):
    pass  # Auto-asserts min_pass_rate


# Test 2: Custom assertions
@eval_test(eval_set=eval_set, config=EvalPresets.comprehensive())
async def test_weather_comprehensive(report):
    assert_eval_passed(report, min_pass_rate=0.8)
    assert_criterion_passed(report, "tool_trajectory_avg_score", min_score=1.0)


# Test 3: Per-case parametrized
@parametrize_eval_cases(eval_set)
async def test_individual_weather_cases(eval_case, compiled_graph):
    from agentflow.evaluation import AgentEvaluator
    evaluator = AgentEvaluator(
        eval_set=EvalSet(eval_cases=[eval_case]),
        config=EvalConfig.default(),
    )
    report = await evaluator.evaluate(compiled_graph)
    assert_eval_passed(report)
```

---

## Next

Proceed to [13_data_flow.md](13_data_flow.md) for complete step-by-step data flow diagrams.
