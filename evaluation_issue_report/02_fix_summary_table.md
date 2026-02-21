# Fix Summary Table

All 15 implementation steps with severity, status, and affected files.

---

## Phase 1 — Critical Fixes

| Step | Fix Title | File(s) | Severity | Status |
|------|-----------|---------|----------|--------|
| 1 | **Parallel eval race condition** — shared `TrajectoryCollector` across concurrent cases | `evaluator.py` | **Critical** | Fixed |
| 2 | **Multi-turn evaluation** — only first conversation turn evaluated | `evaluator.py` | **Critical** | Fixed |
| 3 | **Node responses not propagated** — `node_responses` lost between collector and reporters | `evaluator.py`, `eval_result.py`, `execution/result.py` | **High** | Fixed |
| 4 | **Trajectory truncated** — only TOOL steps kept, NODE steps discarded | `evaluator.py` | **High** | Fixed |
| 5 | **Criterion registry gaps** — 7 criteria not registered in `_create_criterion()` | `evaluator.py` | **High** | Fixed |
| 6 | **Data-integrity in collector** — START/END tool events duplicated, empty-string handling | `collectors/trajectory_collector.py` | **High** | Fixed |
| 7 | **`ExecutionResult` not Pydantic** — plain class, no validation, no serialisation | `execution/result.py`, `execution/__init__.py` | **Medium** | Fixed |

## Phase 2 — Architecture Cleanup

| Step | Fix Title | File(s) | Severity | Status |
|------|-----------|---------|----------|--------|
| 8 | **`BaseReporter` ABC enforcement** — reporters did not inherit from `BaseReporter` | `console.py`, `html.py`, `json.py` | **Medium** | Fixed |
| 9 | **Duplicate collector removed** — top-level `trajectory_collector.py` was a stale copy | `trajectory_collector.py` (deleted) | **Low** | Fixed |
| 10 | **Shared utilities + manager refactor** — duplicated formatting logic, config flags not passed | `reporters/_utils.py` (new), `reporters/manager.py` | **Medium** | Fixed |

## Phase 3 — Reporter Completeness

| Step | Fix Title | File(s) | Severity | Status |
|------|-----------|---------|----------|--------|
| 11 | **Console reporter rich display** — missing agent response, tool calls, trajectory, node responses | `reporters/console.py` | **Medium** | Fixed |
| 12 | **HTML reporter rich display** — only showed criteria scores, no execution data | `reporters/html.py` | **Medium** | Fixed |
| 13 | **JSON `include_trajectory` inconsistency** — only trajectory filtered, tool calls and response not | `reporters/json.py` | **Medium** | Fixed |
| 14 | **`ReporterConfig` new fields** — no granular control over reporter content | `config/eval_config.py` | **Low** | Fixed |

## Verification

| Step | Fix Title | File(s) | Severity | Status |
|------|-----------|---------|----------|--------|
| 15 | **Test suite validation** — 8 broken tests fixed, 272+ tests verified | `test_phase2_criteria.py`, `test_trajectory_collector.py` | — | Verified |

---

## Severity Key

| Level | Meaning |
|-------|---------|
| **Critical** | Produces incorrect evaluation results; data corruption or loss |
| **High** | Significant data loss or missing functionality |
| **Medium** | Architectural debt, incomplete features, or inconsistent behaviour |
| **Low** | Code hygiene, configuration gaps, redundant files |
