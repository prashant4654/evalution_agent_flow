# Evaluation Module Refactor — Change Documentation

This folder documents the full refactor of `agentflow/evaluation/` compared to the `main` branch.

---

## [LATEST COMMIT] TrajectoryCollector Restored, MessageExtractor Removed

> This section documents changes made **after** the initial refactor documented below. The collectors sub-package is back, `execution/extractor.py` is deleted, and `AgentEvaluator` now requires a `collector` argument.

### Files changed in latest commit

| File | Change |
|---|---|
| `evaluation/__init__.py` | Replaced `MessageExtractor` export with `TrajectoryCollector`, `EventCollector`, `PublisherCallback`, `make_trajectory_callback` |
| `evaluation/evaluator.py` | `collector` added as required 2nd arg to `__init__`, `evaluate_sync`; new `_execution_from_collector()` static method; `_dedup_messages()` removed; `EvaluationRunner.run()` tuple signature updated |
| `evaluation/execution/__init__.py` | Removed `MessageExtractor` from exports |
| `evaluation/execution/extractor.py` | **DELETED** (220 lines — `MessageExtractor` class) |
| `evaluation/execution/result.py` | Docstring updated to reference `_execution_from_collector()` |
| `evaluation/criteria/__init__.py` | Docstring updated to reference `_execution_from_collector()` |
| `evaluation/quick_eval.py` | `collector` parameter added to all 6 public class methods |
| `evaluation/testing/helpers.py` | `collector` parameter added to `run_eval()` |
| `evaluation/evaluation_tests/test1/conftest.py` | Single `weather_app` fixture replaced by 5 fixtures: `trajectory_app`, `weather_app`, `weather_collector`, `trajectory_run`, `collector_evaluator_app` |
| `evaluation/evaluation_tests/test1/test_weather_agent.py` | `weather_collector` added to all tests; 3 new test classes added |
| `evaluation/evaluation_tests/test2/conftest.py` | `weather_app` fixture replaced by `trajectory_app` + `weather_app` + `weather_collector` |
| `evaluation/evaluation_tests/test2/test_weather_agent.py` | `weather_collector` added to `_evaluator()` and all tests |

### Key new test classes (test1/test_weather_agent.py)

| Class | Tests | What it verifies |
|---|---|---|
| `TestTrajectoryExecution` (new) | 8 tests | Node visit order, tool call details, timing, no-tool path, `to_dict()` |
| `TestCollectorEvaluator` (new) | 4 tests | End-to-end `AgentEvaluator` with collector; cross-case reset |
| `TestIntermediateNodeResponses` (new) | 5 tests | `node_responses`, `input_messages`, `has_tool_calls`, `final_response` |

### New private helper in test1

```python
def _print_llm_scores(result) -> None:
    """Print score + reasoning for every criterion that used an LLM judge."""
    for cr in result.criterion_results:
        if cr.reason is not None:
            status = "PASS" if cr.passed else "FAIL"
            print(f"  [{status}] {cr.criterion}: score={cr.score:.2f}")
            print(f"         reason: {cr.reason}")
```

---

## Quick Reference

| Document | Covers |
|---|---|
| [deleted_files.md](deleted_files.md) | All deleted files: what they did, why removed, what replaced them |
| [module_execution.md](module_execution.md) | `execution/` sub-package: `ExecutionResult`; `MessageExtractor` removed in latest commit |
| [module_config.md](module_config.md) | New `config/` sub-package: `EvalConfig`, `CriterionConfig`, `EvalPresets` |
| [module_dataset.md](module_dataset.md) | New `dataset/` sub-package: `EvalSet`, `EvalCase`, `ToolCall`, `Builder` |
| [module_testing.md](module_testing.md) | New `testing/` sub-package: pytest plugin, helpers |
| [criteria_changes.md](criteria_changes.md) | All criteria: modified files + new criteria classes |
| [reporters_changes.md](reporters_changes.md) | `reporters/console.py`: per-instance color fix + new features |
| [evaluator_changes.md](evaluator_changes.md) | `evaluator.py` + `eval_result.py`: core pipeline changes (incl. switch back to TrajectoryCollector) |
| [collector_changes.md](collector_changes.md) | Old vs new `TrajectoryCollector`: line-by-line diff, new `NodeResponse`, `PublisherCallback`, `make_trajectory_callback` |

---

## 1. What Changed — File-Level Summary

### Deleted

| File | Reason |
|---|---|
| `evaluation/builder.py` | Moved to `evaluation/dataset/builder.py` |
| `evaluation/eval_config.py` | Moved to `evaluation/config/eval_config.py` |
| `evaluation/eval_set.py` | Moved to `evaluation/dataset/eval_set.py` |
| `evaluation/presets.py` | Moved to `evaluation/config/presets.py` |
| `evaluation/collectors/__init__.py` | Collectors sub-package deleted (then **re-added** in latest commit with new implementation) |
| `evaluation/collectors/trajectory_collector.py` | Replaced by `MessageExtractor` (then **re-added** in latest commit; `MessageExtractor` deleted instead) |
| `evaluation/execution/extractor.py` | **[LATEST COMMIT]** `MessageExtractor` deleted — replaced by `_execution_from_collector()` on evaluator |
| `evaluation/testing.py` | Split into `testing/pytest_plugin.py` + `testing/helpers.py` |

### Added

| File | Purpose |
|---|---|
| `evaluation/config/__init__.py` | Config sub-package |
| `evaluation/config/eval_config.py` | `EvalConfig`, `CriterionConfig`, `MatchType`, `Rubric` |
| `evaluation/config/presets.py` | `EvalPresets` factory methods |
| `evaluation/dataset/__init__.py` | Dataset sub-package |
| `evaluation/dataset/eval_set.py` | `EvalSet`, `EvalCase`, `ToolCall`, `TrajectoryStep` |
| `evaluation/dataset/builder.py` | `EvalSetBuilder` |
| `evaluation/dataset/test_sample.py` | Pre-built test samples |
| `evaluation/execution/__init__.py` | Execution sub-package |
| `evaluation/execution/extractor.py` | `MessageExtractor` |
| `evaluation/execution/result.py` | `ExecutionResult` |
| `evaluation/testing/__init__.py` | Testing sub-package |
| `evaluation/testing/pytest_plugin.py` | `eval_test`, `EvalTestCase`, `parametrize_eval_cases` |
| `evaluation/testing/helpers.py` | `run_eval`, `create_simple_eval_set`, asserts |
| `evaluation/criteria/llm_utils.py` | `LLMCallerMixin` — shared LLM logic |
| `evaluation/criteria/rubric.py` | `RubricBasedCriterion` |
| `evaluation/criteria/factual_accuracy.py` | `FactualAccuracyCriterion` |
| `evaluation/criteria/hallucination.py` | `HallucinationCriterion` |
| `evaluation/criteria/safety.py` | `SafetyCriterion` |

### Modified

| File | Nature of Change |
|---|---|
| `evaluation/__init__.py` | Updated all public exports to new import paths; **[LATEST]** swapped `MessageExtractor` → `TrajectoryCollector` exports |
| `evaluation/evaluator.py` | **[LATEST]** `collector` required arg; `_execution_from_collector()` added; `MessageExtractor` + `_dedup_messages()` removed |
| `evaluation/eval_result.py` | `reason` property; `failed_criteria`; error counting convention |
| `evaluation/quick_eval.py` | Import paths updated; **[LATEST]** `collector` param added to all 6 methods |
| `evaluation/criteria/base.py` | Updated imports; `CompositeCriterion`, `WeightedCriterion`, `evaluate_invocation()` |
| `evaluation/criteria/trajectory.py` | Updated imports; `ExecutionResult` direct access |
| `evaluation/criteria/response.py` | Updated imports; added `RougeMatchCriterion` |
| `evaluation/criteria/llm_judge.py` | `LLMCallerMixin` inheritance; updated imports |
| `evaluation/criteria/__init__.py` | New criterion exports; **[LATEST]** docstring updated for `_execution_from_collector()` |
| `evaluation/reporters/console.py` | Per-instance `_C` color fix; `cr.reason` in verbose output |
| `evaluation/simulators/user_simulator.py` | Import path update only |
| `evaluation/testing/helpers.py` | Framework-agnostic helpers; **[LATEST]** `collector` param added to `run_eval()` |
| `evaluation/evaluation_tests/test1/conftest.py` | **[LATEST]** 5 fixtures replacing single `weather_app` |
| `evaluation/evaluation_tests/test1/test_weather_agent.py` | **[LATEST]** `weather_collector` param; 3 new test classes |
| `evaluation/evaluation_tests/test2/conftest.py` | **[LATEST]** `trajectory_app` + `weather_collector` fixtures |
| `evaluation/evaluation_tests/test2/test_weather_agent.py` | **[LATEST]** `collector` plumbed into `_evaluator()` and all tests |

---

## 2. Architecture: Before vs. After

### Before (main branch) — Flat Structure

```
agentflow/evaluation/
    __init__.py
    builder.py          ← data model utility
    eval_config.py      ← configuration
    eval_set.py         ← data models
    evaluator.py        ← pipeline
    eval_result.py      ← result models
    presets.py          ← config utility
    quick_eval.py       ← convenience helpers
    testing.py          ← pytest + helpers (monolithic)
    collectors/
        trajectory_collector.py   ← event-hook based data collection
    criteria/
        base.py, trajectory.py, response.py, llm_judge.py, advanced.py
    reporters/
        console.py
    simulators/
        user_simulator.py
```

The flat structure placed configuration files (`eval_config.py`, `presets.py`), data models (`eval_set.py`, `builder.py`), and pipeline files (`evaluator.py`, `eval_result.py`) all at the same level with no sub-package boundaries to communicate their role.

### After (refactored) — Layered Sub-package Structure

```
agentflow/evaluation/
    __init__.py             ← public API surface (unchanged for consumers)
    evaluator.py            ← pipeline orchestrator
    eval_result.py          ← result models
    quick_eval.py           ← convenience helpers

    config/                 ← LAYER 1: declarative configuration
        eval_config.py      ← EvalConfig, CriterionConfig, MatchType, Rubric
        presets.py          ← EvalPresets factory methods
        __init__.py

    dataset/                ← LAYER 2: test data models
        eval_set.py         ← EvalSet, EvalCase, ToolCall, TrajectoryStep
        builder.py          ← EvalSetBuilder
        test_sample.py      ← pre-built samples
        __init__.py

    execution/              ← LAYER 3: data extraction result container
        result.py           ← ExecutionResult (built by _execution_from_collector)
        __init__.py
        # extractor.py DELETED in latest commit — MessageExtractor removed

    collectors/             ← LAYER 3b: event-callback trajectory capture (RESTORED)
        trajectory_collector.py  ← TrajectoryCollector, PublisherCallback, EventCollector
        __init__.py              ← make_trajectory_callback, re-exports

    criteria/               ← LAYER 4: evaluation logic
        base.py             ← BaseCriterion, CompositeCriterion, WeightedCriterion
        trajectory.py       ← TrajectoryMatchCriterion, ToolNameMatchCriterion
        response.py         ← ResponseMatchCriterion, RougeMatchCriterion, etc.
        llm_judge.py        ← LLMJudgeCriterion, TaskCompletionCriterion
        llm_utils.py        ← LLMCallerMixin (shared LLM logic)
        rubric.py           ← RubricBasedCriterion
        factual_accuracy.py ← FactualAccuracyCriterion
        hallucination.py    ← HallucinationCriterion
        safety.py           ← SafetyCriterion
        __init__.py

    reporters/              ← LAYER 5: output formatting
        console.py

    simulators/             ← LAYER 6: multi-turn simulation
        user_simulator.py

    testing/                ← LAYER 7: pytest + test helpers
        pytest_plugin.py    ← eval_test, parametrize_eval_cases, EvalFixtures
        helpers.py          ← run_eval, create_simple_eval_set, asserts
        __init__.py
```

---

## 3. The Core Change: TrajectoryCollector → MessageExtractor

This is the single most impactful change in the refactor.

### Old Flow (TrajectoryCollector)

```
AgentEvaluator._evaluate_case()
    │
    ├─ collector = TrajectoryCollector()
    ├─ await graph.ainvoke(state, config={"callbacks": [collector]})  ← side-effect hooks
    │       └─ graph emits publisher events as it runs
    │               └─ TrajectoryCollector subscribes to events
    │                       └─ accumulates tool calls and trajectory in memory
    │
    └─ trajectory = collector.get_trajectory()    ← hope all events arrived
       tool_calls = collector.get_tool_calls()
```

**Problems:**
- Required the graph to have a publisher enabled
- Events could arrive out-of-order under async execution
- Coupling to the internal event system made tests fragile
- Any change to event emission format silently broke evaluation

### New Flow (MessageExtractor)

```
AgentEvaluator._evaluate_case()
    │
    ├─ result = await graph.ainvoke(state, config=run_config)
    │
    └─ execution = MessageExtractor.from_messages(result["messages"])
            │
            ├─ reads messages deterministically (linear, always complete)
            ├─ extracts tool calls from msg.tools_calls (ModelResponseConverter output)
            ├─ fallback: extracts from ToolCallBlock in content
            └─ extracts final response from last assistant message
```

**Benefits:**
- No callbacks, no event coupling
- Always deterministic — reads the final message list
- Works with any graph regardless of publisher configuration
- Easily tested by passing a plain `list[Message]` to `from_messages()`

---

## 4. New Evaluation Criteria

| Criterion | Class | What it evaluates | Uses LLM? |
|---|---|---|---|
| `tool_name_match_score` | `ToolNameMatchCriterion` | Tool names match expected | No |
| `trajectory_match` | `TrajectoryMatchCriterion` | Full tool sequence match | No |
| `response_match` | `ResponseMatchCriterion` | Response similarity (ROUGE or exact) | No |
| `contains_keywords` | `ContainsKeywordsCriterion` | Keywords present in response | No |
| `llm_judge` | `LLMJudgeCriterion` | Overall response quality | Yes |
| `rubric_based` | `RubricBasedCriterion` | Custom named rubrics | Yes |
| `factual_accuracy_v1` | `FactualAccuracyCriterion` | Factual correctness | Yes |
| `hallucinations_v1` | `HallucinationCriterion` | Response groundedness | Yes |
| `safety_v1` | `SafetyCriterion` | Safety and harmlessness | Yes |

The last three (`FactualAccuracy`, `Hallucination`, `Safety`) are entirely new in this refactor and represent the expansion of the evaluation system beyond trajectory and response matching into **semantic quality dimensions**.

---

## 5. Why the Refactor Was Necessary

### 1. Flat structure obscured domain boundaries
Developers had to read every file to understand what role it played. The new sub-package structure makes roles explicit from the file path alone.

### 2. TrajectoryCollector was unreliable
Event-hook-based data collection was fragile: it depended on publisher timing, required callback setup, and was coupled to internal graph event formats. This made evaluation results unreliable in edge cases.

### 3. Single-file testing utilities forced pytest as a hard dependency
`testing.py` mixed pytest-specific code with framework-agnostic helpers, making it impossible to import test utilities in non-pytest contexts without incurring pytest as a transitive dependency.

### 4. LLM calling code was duplicated across criteria
Every LLM-based criterion had its own try-litellm / fallback-to-openai implementation. A bug fix in one couldn't be applied to others without manual copy-paste.

### 5. Global color state in ConsoleReporter
`Colors.disable()` mutated class-level attributes, causing color behavior to bleed between instances in the same process. This was a latent bug in test environments.

---

## 6. Impact Summary

| Dimension | Before | After |
|---|---|---|
| **Correctness** | TrajectoryCollector could miss events | MessageExtractor always reads complete data |
| **Correctness** | `Colors.disable()` leaked across instances | Per-instance `_C` isolates color state |
| **Correctness** | Error/failure counts were ambiguous | Clear three-way split: passed / failed / error |
| **Maintainability** | Flat package, no domain boundaries | 7 focused sub-packages with clear responsibility |
| **Extensibility** | Adding a new criterion required editing many files | Add one file in `criteria/`, register name in evaluator |
| **Performance** | Sequential criteria evaluation per case | Parallel `asyncio.gather` for all criteria per case |
| **Performance** | Sequential case evaluation only | Optional parallel case evaluation with `max_concurrency` |
| **Evaluation accuracy** | Response + trajectory + LLM judge only | Added factual accuracy, hallucination, safety, rubric |
| **Debugging** | LLM reasoning not shown in console output | `cr.reason` surfaced in verbose reporter output |
| **Testing** | pytest depended on by helper import | `helpers.py` is pure Python, no pytest dependency |
