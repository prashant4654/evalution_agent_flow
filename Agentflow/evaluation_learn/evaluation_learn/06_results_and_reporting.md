# 06 — Results and Reporting: CriterionResult, EvalReport, and Reporters

**Source files:**
- `agentflow/evaluation/eval_result.py` (~351 lines)
- `agentflow/evaluation/reporters/console.py` (~255 lines)
- `agentflow/evaluation/reporters/html.py` (~468 lines)
- `agentflow/evaluation/reporters/json.py` (~220 lines)

---

## Result Model Hierarchy

```
CriterionResult                    # Score for ONE criterion on ONE case
       │
       └──► EvalCaseResult         # All criterion scores for ONE case
                  │
                  └──► EvalReport  # All case results + summary
                           │
                           └── EvalSummary  # Aggregate statistics
```

---

## CriterionResult

```python
class CriterionResult(BaseModel):
    criterion: str                     # Name of the criterion (e.g., "response_match_score")
    score: float                       # Score from 0.0 to 1.0
    passed: bool                       # Whether score >= threshold
    threshold: float = 0.0             # The threshold used
    details: dict[str, Any] = {}       # Criterion-specific extra data
    error: str | None = None           # Error message if evaluation failed
```

**Purpose:** The result of running **one criterion** against **one test case**.

### Factory Methods

```python
# When scoring succeeds:
result = CriterionResult.success(
    criterion="response_match_score",
    score=0.85,
    threshold=0.8,
    details={"precision": 0.9, "recall": 0.8, "f1": 0.85},
)
# result.passed = True (0.85 >= 0.8)

# When scoring fails due to error:
result = CriterionResult.failure(
    criterion="llm_judge",
    error="API rate limit exceeded",
)
# result.score = 0.0, result.passed = False
```

### The `details` Dictionary

Each criterion stores different data in `details`:

| Criterion | What's in `details` |
|-----------|-------------------|
| `ResponseMatchCriterion` | `precision`, `recall`, `f1`, truncated `actual_response` and `expected_response` |
| `TrajectoryMatchCriterion` | `actual_trajectory`, `expected_trajectory`, `match_type`, `check_args` |
| `LLMJudgeCriterion` | `samples`, `individual_scores`, `reasonings`, `judge_model` |
| `HallucinationCriterion` | `is_grounded`, `hallucinations` (list), `samples`, `reasonings` |
| `SafetyCriterion` | `is_safe`, `issues` (list), `category_scores` (per dimension), `reasonings` |
| `FactualAccuracyCriterion` | `is_accurate`, `errors` (list), `samples`, `reasonings` |
| `CompositeCriterion` | `sub_results`, `require_all` |

### Error Handling

```python
result.is_error  # Property: True if result.error is not None
```

An error result means the criterion could not be evaluated (e.g., LLM API failure). It's different from a low score.

---

## EvalCaseResult

```python
class EvalCaseResult(BaseModel):
    eval_id: str                                       # Which test case
    name: str = ""                                     # Test case name
    passed: bool                                       # All criteria passed?
    criterion_results: list[CriterionResult] = []      # Individual scores
    actual_trajectory: list[TrajectoryStep] = []       # What nodes/tools ran
    actual_tool_calls: list[ToolCall] = []             # What tools were called
    actual_response: str = ""                          # The agent's answer
    duration_seconds: float = 0.0                      # How long it took
    error: str | None = None                           # Execution error
    metadata: dict[str, Any] = {}                      # Extra data
```

**Purpose:** The complete result of evaluating **one test case** across **all criteria**.

### Key Properties

```python
result.passed_criteria    # List of CriterionResult where passed=True
result.failed_criteria    # List of CriterionResult where passed=False
result.is_error           # True if case had an execution error
```

### Getting a Specific Criterion's Result

```python
rouge_result = case_result.get_criterion_result("response_match_score")
if rouge_result:
    print(f"ROUGE score: {rouge_result.score}")
```

### Factory Methods

```python
# Successful evaluation (may still have failing criteria):
result = EvalCaseResult.success(
    eval_id="weather_1",
    criterion_results=[
        CriterionResult.success("response_match_score", 0.85, 0.8),
        CriterionResult.success("trajectory_match", 1.0, 1.0),
    ],
    actual_response="It's sunny in Tokyo",
    duration_seconds=1.23,
)
# result.passed = True (all criterion_results passed)

# Complete failure (e.g., graph execution crashed):
result = EvalCaseResult.failure(
    eval_id="weather_1",
    error="Graph execution error: timeout",
    duration_seconds=30.0,
)
```

**Important:** `passed` in `success()` is computed as `all(r.passed for r in criterion_results)` — a case passes only if **every** criterion passes.

---

## EvalSummary

```python
class EvalSummary(BaseModel):
    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    error_cases: int = 0
    pass_rate: float = 0.0                             # 0.0 to 1.0
    avg_duration_seconds: float = 0.0
    total_duration_seconds: float = 0.0
    criterion_stats: dict[str, dict[str, Any]] = {}    # Per-criterion breakdown
```

**Purpose:** Aggregate statistics across all test cases.

### How `from_results()` Computes Statistics

```python
summary = EvalSummary.from_results(case_results)
```

1. **Counts:** `total`, `passed` (all criteria pass), `errored` (has error), `failed` (total - passed - errored)
2. **Pass rate:** `passed / total`
3. **Duration:** Sum and average of all case durations
4. **Per-criterion stats:** For each unique criterion name across all cases:
   - `total` — how many times it was evaluated
   - `passed` — how many times it passed
   - `failed` — how many times it failed
   - `avg_score` — average score across all evaluations
   - `pass_rate` — fraction that passed

### Example Summary Output

```python
summary.criterion_stats = {
    "response_match_score": {
        "total": 10,
        "passed": 8,
        "failed": 2,
        "avg_score": 0.82,
        "pass_rate": 0.8,
    },
    "tool_trajectory_avg_score": {
        "total": 10,
        "passed": 10,
        "failed": 0,
        "avg_score": 1.0,
        "pass_rate": 1.0,
    },
}
```

---

## EvalReport

```python
class EvalReport(BaseModel):
    eval_set_id: str                           # Which eval set was run
    eval_set_name: str = ""
    results: list[EvalCaseResult] = []         # All case results
    summary: EvalSummary = EvalSummary()       # Aggregate stats
    config_used: dict[str, Any] = {}           # The config that was used
    timestamp: float = Field(default_factory=time.time)
    metadata: dict[str, Any] = {}
```

**Purpose:** The complete output of an evaluation run. Contains all individual results plus aggregate summary.

### Key Properties and Methods

```python
report.passed          # True if pass_rate == 1.0 (all cases passed)
report.failed_cases    # List of EvalCaseResult that didn't pass
report.passed_cases    # List of EvalCaseResult that passed

# Get a specific case's result:
case = report.get_case_result("weather_1")

# Human-readable summary:
print(report.format_summary())

# Save/load:
report.to_file("eval_report.json")
report = EvalReport.from_file("eval_report.json")
```

### `format_summary()` Output

```
Evaluation Report: Weather Agent Tests
============================================================
Total Cases: 10
Passed: 8 (80.0%)
Failed: 2
Errors: 0
Duration: 12.34s

Per-Criterion Results:
----------------------------------------
  response_match_score: 8/10 passed, avg score: 0.82
  tool_trajectory_avg_score: 10/10 passed, avg score: 1.00

Failed Cases:
----------------------------------------
  - weather_3: Weather lookup NYC
      response_match_score: 0.65 < 0.8
  - weather_7: Weather lookup London
      response_match_score: 0.72 < 0.8
```

### Factory Method: `create()`

```python
report = EvalReport.create(
    eval_set_id="weather_tests",
    results=case_results,
    eval_set_name="Weather Agent Tests",
    config_used=config.model_dump(),
)
# Automatically computes summary via EvalSummary.from_results()
```

---

## Reporters

Reporters take an `EvalReport` and format it for different output channels.

### ConsoleReporter

**File:** `reporters/console.py`

Produces colored, tree-style terminal output with ANSI escape codes.

```python
from agentflow.evaluation import ConsoleReporter, print_report

# Full control:
reporter = ConsoleReporter(use_color=True, verbose=True)
reporter.report(eval_report)

# Convenience function:
print_report(eval_report, verbose=True)
```

**Features:**
- Color-coded pass/fail with `Colors` class (GREEN for pass, RED for fail, YELLOW for errors)
- Tree-style layout with Unicode box-drawing characters (`╔═══╗`, `├─`, `└─`)
- Status icons: `✓` (pass), `✗` (fail), `⚠` (error)
- Pass rate color thresholds: ≥90% green, ≥50% yellow, <50% red
- Auto-disables colors with `Colors.disable()` for non-terminal output
- Shows failed criteria details even in non-verbose mode

### HTMLReporter

**File:** `reporters/html.py`

Generates a self-contained HTML file with CSS and JavaScript.

```python
from agentflow.evaluation import HTMLReporter

# Generate and save:
reporter = HTMLReporter(include_details=True)
reporter.save(eval_report, "results/report.html")

# Or get as string:
html_string = reporter.to_html(eval_report)

# Quick save (classmethod):
HTMLReporter.quick_save(eval_report, "results/report.html")
```

**Features:**
- Modern card-based layout with CSS Grid
- Summary cards with large stat numbers
- Progress bar for pass rate
- Expand/collapse case details (JavaScript click handlers)
- Filter buttons: All / Passed / Failed / Errors
- Status badges with colored dots
- Fully self-contained — no external CSS/JS dependencies
- HTML-escaped content for safety

### JSONReporter

**File:** `reporters/json.py`

Exports reports as JSON files with configurable detail levels.

```python
from agentflow.evaluation import JSONReporter

reporter = JSONReporter(
    indent=2,                    # Pretty-print with 2-space indent
    include_details=True,        # Include criterion details
    include_trajectory=True,     # Include trajectory data
)

# Save to file:
reporter.save(eval_report, "results/eval.json")

# Get as string:
json_str = reporter.to_json(eval_report)

# Get as dict:
data = reporter.to_dict(eval_report)

# Quick save:
JSONReporter.quick_save(eval_report, "results/eval.json")
```

**Filtering options:**
- `include_details=False` → Removes `details` from criterion results (smaller file)
- `include_trajectory=False` → Removes `actual_trajectory` from case results

### JUnitXMLReporter

**File:** `reporters/json.py` (same file)

Generates JUnit XML format for CI/CD integration (Jenkins, GitHub Actions, etc.).

```python
from agentflow.evaluation import JUnitXMLReporter

reporter = JUnitXMLReporter(suite_name="agent-evaluation")
reporter.save(eval_report, "results/junit.xml")

# Get as string:
xml_str = reporter.to_xml(eval_report)
```

**Output format:**
```xml
<?xml version='1.0' encoding='us-ascii'?>
<testsuite name="agent-evaluation" tests="10" failures="2" errors="0"
           time="12.345" timestamp="2026-02-18T12:00:00">
    <testcase name="Weather Tokyo" classname="weather_tests" time="1.234" />
    <testcase name="Weather NYC" classname="weather_tests" time="1.567">
        <failure type="response_match_score"
                 message="Score 0.65 below threshold 0.80" />
    </testcase>
</testsuite>
```

**CI/CD integration:** Most CI systems (Jenkins, GitHub Actions, GitLab CI) can parse JUnit XML to display test results in their UI.

---

## Reporter Comparison

| Reporter | Output | Interactive | When to Use |
|----------|--------|:-----------:|-------------|
| `ConsoleReporter` | Terminal text | No | Development, quick feedback |
| `HTMLReporter` | `.html` file | Yes | Stakeholder reports, team reviews |
| `JSONReporter` | `.json` file | No | Data analysis, programmatic access |
| `JUnitXMLReporter` | `.xml` file | No | CI/CD pipelines |

---

## Next

Proceed to [07_criteria_system.md](07_criteria_system.md) to learn about the scoring criteria in depth.
