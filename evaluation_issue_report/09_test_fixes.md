# Test Fixes and Validation

Documents the 8 broken tests that were fixed and the full validation results across 4 test suites.

---

## Broken Tests Fixed (8 total)

### Group 1: ResponseMatchCriterion → RougeMatchCriterion (3 tests)

**File:** `tests/evaluation/test_phase2_criteria.py`

**Root cause:** Three tests in `TestResponseMatchCriterion` instantiated `ResponseMatchCriterion`, a class that does not exist in the criterion registry. The actual class registered under `"response_match"` is `RougeMatchCriterion`.

**Tests affected:**
1. `test_response_match_high_similarity`
2. `test_response_match_low_similarity`
3. `test_response_match_threshold`

**Fix:**
- Changed `ResponseMatchCriterion` → `RougeMatchCriterion` in all 3 tests
- Changed the `actual` argument from `TrajectoryCollector` to `ExecutionResult(actual_response=...)`
- Updated import to `from agentflow.evaluation.criteria import RougeMatchCriterion`

**Before:**
```python
criterion = ResponseMatchCriterion(threshold=0.8)
result = criterion.evaluate_sync(collector, case)
```

**After:**
```python
criterion = RougeMatchCriterion(threshold=0.8)
execution = ExecutionResult(actual_response="The weather is sunny")
result = criterion.evaluate_sync(execution, case)
```

---

### Group 2: ExactMatch / ContainsKeywords — wrong input type (4 tests)

**File:** `tests/evaluation/test_phase2_criteria.py`

**Root cause:** Four tests passed a `TrajectoryCollector` instance as the `actual` argument to `evaluate_sync()`. These criteria expect an `ExecutionResult` object (specifically, they access `actual.actual_response`). The method signature accepts `ExecutionResult`, not `TrajectoryCollector`.

**Tests affected:**
1. `test_exact_match_pass`
2. `test_exact_match_fail`
3. `test_contains_keywords_pass`
4. `test_contains_keywords_fail`

**Fix:**
- Created `ExecutionResult(actual_response=collector.final_response)` and passed that instead
- Added import: `from agentflow.evaluation.execution.result import ExecutionResult`

**Before:**
```python
result = criterion.evaluate_sync(collector, case)
```

**After:**
```python
execution = ExecutionResult(actual_response=collector.final_response)
result = criterion.evaluate_sync(execution, case)
```

---

### Group 3: Collector test — END event path (1 test)

**File:** `tests/evaluation/test_trajectory_collector.py`

**Root cause:** `test_collect_tool_execution_event` sent a `TOOL_EXECUTION` event with `EventType.START`. After the START/END merging fix, START events are parked (not committed) — so the test found 0 tool calls instead of 1.

**Fix:**
- Changed the event to use `EventType.END` with both `args` and `result` fields
- This exercises the production path where an END event with no prior START creates the ToolCall directly

**Before:**
```python
event = EventModel(
    event_type=EventType.START,
    args={"location": "NYC"},
    result=None,
)
```

**After:**
```python
event = EventModel(
    event_type=EventType.END,
    args={"location": "NYC"},
    result="Weather is sunny",
)
```

---

## Validation Results

### Suite 1: Core Evaluation Tests (pytest)

```
Command:  pytest tests/evaluation/ -v
Result:   130 passed, 0 failed
Duration: ~8s
```

Covers: criterion unit tests, evaluator integration tests, config validation, dataset parsing, collector logic, result model tests.

### Suite 2: Reporter Tests (pytest)

```
Command:  python reporter_test.py
Result:   97 passed, 0 failed
Duration: ~3s
```

Covers: console output formatting, HTML generation, JSON serialisation, JUnit XML generation, ReporterManager orchestration, config flag propagation.

### Suite 3: Evaluation Test 1 (integration)

```
Command:  python -m pytest agentflow/evaluation/evaluation_tests/test1/ -v
Result:   33 passed, 0 failed
Duration: ~12s
```

Covers: basic agent evaluation, tool matching, response matching, trajectory matching, multi-turn conversations.

### Suite 4: Evaluation Test 3 (integration)

```
Command:  python -m pytest agentflow/evaluation/evaluation_tests/test3/ -v
Result:   12 passed, 0 failed
Duration: ~5s
```

Covers: advanced criteria combinations, edge cases, error handling.

### Suite 5: Evaluation Test 2 (integration — partial)

```
Command:  python -m pytest agentflow/evaluation/evaluation_tests/test2/ -v
Result:   Variable — see Known Issues (10_known_issues.md)
```

Contains LLM-dependent criteria (`rubric_based`, `hallucination`) that produce variable scores. See [10_known_issues.md](10_known_issues.md) for analysis.

---

## Test Coverage by Component

| Component | Test File(s) | Tests |
|-----------|-------------|-------|
| `ExecutionResult` | `test_phase2_criteria.py` | 7 |
| `NodeResponseData` | `test_phase2_criteria.py`, integration tests | 5 |
| `TrajectoryCollector` | `test_trajectory_collector.py` | 12 |
| `AgentEvaluator` | `test1/`, `test3/`, core tests | 45+ |
| Criterion registry | `test_phase2_criteria.py` | 20+ |
| `ConsoleReporter` | `reporter_test.py` | 25+ |
| `HTMLReporter` | `reporter_test.py` | 20+ |
| `JSONReporter` | `reporter_test.py` | 25+ |
| `JUnitXMLReporter` | `reporter_test.py` | 10+ |
| `ReporterManager` | `reporter_test.py` | 15+ |
| `ReporterConfig` flags | `reporter_test.py` | 10+ |
