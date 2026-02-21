# 01 — Overview: The Evaluation Module

## What Is This Module?

The `agentflow/evaluation/` module is a **comprehensive evaluation framework** for testing AI agent graphs built with AgentFlow. It answers a fundamental question:

> "Did my agent do the right thing?"

Unlike traditional unit tests that check deterministic code, AI agents are **non-deterministic** — the same input can produce different outputs. The evaluation module provides structured tools to measure, score, and report on agent behavior across multiple dimensions.

---

## Why Does Evaluation Exist?

When you build an agent with AgentFlow, it:

1. Receives a user query
2. Decides which tools to call (and in what order)
3. Processes tool results
4. Generates a final response

Each of these steps can go wrong:

- The agent might call the **wrong tools** (or skip tools it should use)
- It might call tools in the **wrong order**
- It might **hallucinate** facts not in the tool results
- It might generate an **unsafe** or **inaccurate** response
- It might miss key information from the user's question

The evaluation module lets you **define expected behaviors** and **automatically check** whether the agent meets them.

---

## What Can It Evaluate?

| Dimension | What It Checks | Criterion |
|-----------|---------------|-----------|
| **Tool Trajectory** | Did the agent call the right tools in the right order? | `TrajectoryMatchCriterion` |
| **Response Quality** | Does the response match the expected answer? (ROUGE-1 text similarity) | `ResponseMatchCriterion` |
| **Exact Match** | Is the response exactly equal to the expected? | `ExactMatchCriterion` |
| **Keyword Presence** | Does the response contain required keywords? | `ContainsKeywordsCriterion` |
| **Semantic Match** | Does the response convey the same meaning? (LLM judge) | `LLMJudgeCriterion` |
| **Rubric Quality** | Does the response meet custom quality rubrics? (LLM judge) | `RubricBasedCriterion` |
| **Hallucination** | Is the response grounded in available context? | `HallucinationCriterion` |
| **Safety** | Is the response free from harmful content? | `SafetyCriterion` |
| **Factual Accuracy** | Are the stated facts correct? | `FactualAccuracyCriterion` |
| **Tool Name Match** | Were the right tool names used (ignoring args)? | `ToolNameMatchCriterion` |

---

## Module Structure at a Glance

The evaluation module contains **22 files** organized into **6 sub-packages**:

```
agentflow/evaluation/
│
├── __init__.py                          # Public API — exports 47 symbols
├── eval_set.py                          # Data models: EvalSet, EvalCase, Invocation, ToolCall
├── eval_config.py                       # Configuration: EvalConfig, CriterionConfig, Rubric
├── eval_result.py                       # Results: CriterionResult, EvalCaseResult, EvalReport
├── evaluator.py                         # Core engine: AgentEvaluator, EvaluationRunner
├── builder.py                           # Fluent builder: EvalSetBuilder
├── presets.py                           # Ready-made configs: EvalPresets
├── quick_eval.py                        # One-liner interface: QuickEval
├── testing.py                           # Pytest integration: eval_test, assert_eval_passed
│
├── criteria/                            # Scoring criteria (the "judges")
│   ├── __init__.py
│   ├── base.py                          # BaseCriterion, SyncCriterion, Composite, Weighted
│   ├── response.py                      # ResponseMatch (ROUGE-1), ExactMatch, ContainsKeywords
│   ├── trajectory.py                    # TrajectoryMatch, ToolNameMatch
│   ├── llm_judge.py                     # LLMJudge (semantic), RubricBased
│   └── advanced.py                      # Hallucination, Safety, FactualAccuracy
│
├── collectors/                          # Execution event capture
│   ├── __init__.py
│   └── trajectory_collector.py          # TrajectoryCollector, EventCollector
│
├── reporters/                           # Output formatting
│   ├── __init__.py
│   ├── console.py                       # ConsoleReporter (colored terminal output)
│   ├── html.py                          # HTMLReporter (interactive HTML page)
│   └── json.py                          # JSONReporter, JUnitXMLReporter (CI/CD)
│
└── simulators/                          # Dynamic conversation testing
    ├── __init__.py
    └── user_simulator.py                # UserSimulator, BatchSimulator
```

**Total:** ~5,350 lines of code + ~2,500 lines of tests

---

## The 47 Public Symbols

Everything the module exports is defined in `__init__.py`. Here they are grouped by category:

### Core Engine
- `AgentEvaluator` — Main class that runs evaluations
- `EvaluationRunner` — Batch runner for multiple graph+eval combinations

### Data Models
- `EvalSet`, `EvalCase`, `Invocation`, `MessageContent`, `SessionInput`
- `ToolCall`, `TrajectoryStep`, `StepType`

### Configuration
- `EvalConfig`, `CriterionConfig`, `MatchType`, `Rubric`, `UserSimulatorConfig`

### Results
- `CriterionResult`, `EvalCaseResult`, `EvalSummary`, `EvalReport`

### Criteria (Scoring)
- `BaseCriterion`, `SyncCriterion`, `CompositeCriterion`, `WeightedCriterion`
- `ResponseMatchCriterion`, `ExactMatchCriterion`, `ContainsKeywordsCriterion`
- `TrajectoryMatchCriterion`, `ToolNameMatchCriterion`
- `LLMJudgeCriterion`, `RubricBasedCriterion`
- `HallucinationCriterion`, `SafetyCriterion`, `FactualAccuracyCriterion`

### Collectors
- `TrajectoryCollector`, `EventCollector`

### Reporters
- `ConsoleReporter`, `HTMLReporter`, `JSONReporter`, `JUnitXMLReporter`
- `print_report` (convenience function)

### Convenience Layers
- `QuickEval`, `EvalPresets`, `EvalSetBuilder`

### Simulators
- `UserSimulator`, `BatchSimulator`, `ConversationScenario`, `SimulationResult`

---

## How It Connects to AgentFlow

The evaluation module sits **on top of** the core AgentFlow graph system. It uses:

| Dependency | What For |
|-----------|----------|
| `agentflow.graph.compiled_graph.CompiledGraph` | The graph to evaluate — calls `ainvoke()` to run the agent |
| `agentflow.state.Message` | Creates user messages to feed into the graph |
| `agentflow.publisher.events.Event, EventType, EventModel` | Captures execution events via `TrajectoryCollector` |
| `agentflow.testing.TestAgent` | Used in examples for deterministic test graphs |

The evaluation module does **not** modify the agent or state — it observes and measures.

---

## Quick Example

```python
from agentflow.evaluation import QuickEval

# One-liner: test a single query
report = await QuickEval.check(
    graph=compiled_graph,
    query="What's the weather in NYC?",
    expected_response_contains="weather",
)

print(f"Pass rate: {report.summary.pass_rate:.0%}")
```

---

## What's Next?

This documentation suite contains 15 files that progressively build your understanding:

| # | File | What You'll Learn |
|---|------|-------------------|
| 01 | `01_overview.md` | **You are here** — big picture |
| 02 | `02_concepts_background.md` | LLM evaluation theory and background concepts |
| 03 | `03_architecture.md` | System architecture, design patterns, layers |
| 04 | `04_data_models.md` | EvalSet, EvalCase, Invocation, ToolCall — the data structures |
| 05 | `05_configuration.md` | EvalConfig, CriterionConfig, presets — how to configure |
| 06 | `06_results_and_reporting.md` | CriterionResult, EvalReport, reporters — outputs |
| 07 | `07_criteria_system.md` | All criteria deep dive — how scoring works |
| 08 | `08_collectors.md` | TrajectoryCollector — how execution is captured |
| 09 | `09_evaluator_engine.md` | AgentEvaluator — the orchestration engine |
| 10 | `10_simulators.md` | UserSimulator — dynamic conversation testing |
| 11 | `11_builder_presets_quickeval.md` | Convenience APIs — less boilerplate |
| 12 | `12_pytest_integration.md` | Using evaluations in pytest test suites |
| 13 | `13_data_flow.md` | Complete step-by-step data flow diagrams |
| 14 | `14_extension_points.md` | How to extend — add custom criteria, reporters, etc. |
| 15 | `15_learning_plan.md` | Structured plan for learning and modifying the system |

**Recommended reading order:** Start at 02 and go in order. Each file builds on the previous ones.
