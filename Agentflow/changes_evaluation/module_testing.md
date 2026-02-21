# New Module: `testing/` — pytest Plugin & Test Helpers

## Purpose

The `testing/` sub-package provides **pytest integration and test utility functions** for writing evaluation-based tests. It is a direct replacement for the deleted monolithic `testing.py` file, split into two files based on responsibility.

---

## Files

| File | Responsibility |
|---|---|
| `pytest_plugin.py` | All pytest-specific code: `eval_test` decorator, `EvalTestCase`, `parametrize_eval_cases`, `EvalFixtures` |
| `helpers.py` | Framework-agnostic helpers: `run_eval`, `create_simple_eval_set`, `assert_eval_passed`, `assert_criterion_passed` |
| `__init__.py` | Re-exports public symbols |

---

## Workflow: pytest Integration

```
conftest.py or test file
    │
    ├─ @eval_test("tests/fixtures/weather_agent.evalset.json", threshold=1.0)
    │   async def test_weather_agent():
    │       return compiled_graph
    │
    │   When pytest runs this test:
    │   1. Calls the function → gets compiled_graph
    │   2. Creates AgentEvaluator(compiled_graph, EvalConfig.default())
    │   3. Calls evaluator.evaluate(eval_file)
    │   4. Checks report.summary.pass_rate >= threshold
    │   5. If below → pytest.fail() with detailed failure message
    │
    ├─ @parametrize_eval_cases("tests/fixtures/cases.evalset.json")
    │   async def test_single_case(graph, eval_case):
    │       # pytest parametrizes this test once per EvalCase in the file
    │       result = await evaluator.evaluate_case(eval_case)
    │       assert result.passed
    │
    └─ Direct helpers:
        report = await run_eval(graph, "path/to/eval_set.json")
        assert_eval_passed(report, min_pass_rate=0.9)
        assert_criterion_passed(report, "llm_judge", min_score=0.8)
```

---

## `pytest_plugin.py` — Key Components

### `eval_test` Decorator

```python
@eval_test("tests/fixtures/weather.evalset.json", threshold=0.9)
async def test_weather_agent():
    return build_weather_agent_graph()
```

Wraps a test function so that it:
1. Calls the test function to obtain a `CompiledGraph`
2. Auto-locates the eval file (with fallback path discovery if not specified)
3. Runs evaluation
4. Calls `pytest.fail()` with a detailed breakdown of which cases failed and why

**Change from `testing.py`**: The old version imported from `agentflow.evaluation` (old flat imports). The new version imports from the correct sub-packages (`agentflow.evaluation.config.eval_config`, `agentflow.evaluation` for `AgentEvaluator`).

### `EvalTestCase`

A lightweight wrapper providing pytest-friendly string representation for parametrized test IDs:
```python
EvalTestCase(eval_id="case_001", name="Weather Query")
# repr → "EvalTestCase(Weather Query)"
```

### `parametrize_eval_cases`

```python
@parametrize_eval_cases("tests/fixtures/cases.evalset.json")
async def test_each_case(eval_case):
    ...
```

Uses `pytest.mark.parametrize` to create one test instance per `EvalCase` in the file, with the `eval_id` as the parametrize ID for easy identification in test output.

---

## `helpers.py` — Key Components

### `run_eval`

```python
report = await run_eval(graph, "my_tests.evalset.json", verbose=True)
```

A convenience wrapper around `AgentEvaluator.evaluate()`. Suitable for non-pytest usage (e.g., scripts, notebooks, CI pipelines that don't use pytest's assertion model).

### `create_simple_eval_set`

```python
eval_set = create_simple_eval_set(
    "smoke_tests",
    [
        ("What is 2+2?", "4", "basic_math"),
        ("Hello", "Hi there!", "greeting"),
    ],
)
```

Creates an `EvalSet` from a list of `(query, expected_response, name)` tuples. Eliminates the boilerplate of constructing `EvalCase.single_turn(...)` objects manually when writing quick tests.

---

## Why the Split (vs. Old `testing.py`)

The critical issue with the old `testing.py` was that importing `assert_eval_passed` required pulling in `pytest` because both lived in the same file:

```python
# Old: importing a simple assertion helper pulled in pytest
from agentflow.evaluation.testing import assert_eval_passed  # ← imports pytest at module level
```

In the new structure:
```python
# New: clean import, no pytest dependency
from agentflow.evaluation.testing.helpers import assert_eval_passed
```

| Old `testing.py` | New `testing/` |
|---|---|
| Mixed pytest + framework-agnostic code | Clean separation |
| pytest imported at module level (always) | pytest only imported in `pytest_plugin.py` |
| 327 lines in one file | Two focused files, ~120 lines each |
| Single import path for everything | Logical grouping by use case |

---

## [NEW CHANGE] `testing/helpers.py` — `run_eval()` added `collector` parameter

### What changed

`run_eval()` in `testing/helpers.py` now requires a `collector` argument (second positional, after `graph`).

```python
# Before
async def run_eval(
    graph: CompiledGraph,
    eval_set_path: str,
    config: EvalConfig | None = None,
    verbose: bool = False,
) -> EvalReport:
    evaluator = AgentEvaluator(graph, config or _EvalConfig.default())
    return await evaluator.evaluate(eval_set_path, verbose=verbose)

# After
async def run_eval(
    graph: CompiledGraph,
    collector: Any,                          # ← NEW required arg
    eval_set_path: str,
    config: EvalConfig | None = None,
    verbose: bool = False,
) -> EvalReport:
    evaluator = AgentEvaluator(graph, collector, config or _EvalConfig.default())
    return await evaluator.evaluate(eval_set_path, verbose=verbose)
```

### Updated usage pattern in docstring

```python
# Before
async def test_agent():
    graph = my_agent.compile()
    report = await run_eval(graph, "tests/fixtures/my_agent.evalset.json")
    assert report.summary.pass_rate == 1.0

# After
async def test_agent():
    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)
    graph = my_agent.compile(callback_manager=callback_mgr)
    report = await run_eval(graph, collector, "tests/fixtures/my_agent.evalset.json")
    assert report.summary.pass_rate == 1.0
```

### Why
`AgentEvaluator.__init__` now requires `collector` as a mandatory second argument (see `evaluator_changes.md`). Every call site that creates an `AgentEvaluator` must provide one.
