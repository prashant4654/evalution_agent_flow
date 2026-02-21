# 15 — Learning Plan: From Beginner to Contributor

A phased progression guide for understanding and eventually modifying the evaluation module.

---

## Phase 1: Orientation (Day 1)

**Goal:** Understand what the evaluation module does and how documents are organized.

### Reading Order
1. [01_overview.md](01_overview.md) — What the module does, file inventory
2. [02_concepts_background.md](02_concepts_background.md) — Evaluation theory
3. [03_architecture.md](03_architecture.md) — Design patterns and layers

### Exercises
- [ ] List all 22 files in `agentflow/evaluation/` and write a one-sentence description for each
- [ ] Draw the 6-layer architecture from memory
- [ ] Open `agentflow/evaluation/__init__.py` and trace each import to its source file
- [ ] Identify which design patterns you recognize (Strategy, Builder, Facade, etc.)

### Verify Understanding
Can you answer: "How does a user go from defining a test case to getting a pass/fail result?"

---

## Phase 2: Data Models (Day 2)

**Goal:** Understand how test cases are structured.

### Reading
4. [04_data_models.md](04_data_models.md) — EvalSet, EvalCase, Invocation, ToolCall

### Exercises
- [ ] Create an `EvalSet` with 3 test cases by hand (write the Python code)
- [ ] Use `EvalCase.single_turn()` to create a test for a weather agent
- [ ] Create a multi-turn `EvalCase` with 3 conversation turns
- [ ] Serialize an `EvalSet` to JSON with `to_file()` and inspect the output
- [ ] Load it back with `from_file()` and verify it matches

### Code Lab
```python
# Create this eval set and save it:
# 1. A single-turn test: "What is 2+2?" → "4"
# 2. A single-turn test with tools: "Weather in Paris?" → expects get_weather tool
# 3. A multi-turn test: greeting → weather question → thanks
```

---

## Phase 3: Configuration (Day 3)

**Goal:** Understand configuration options and their effects.

### Reading
5. [05_configuration.md](05_configuration.md) — EvalConfig, CriterionConfig, presets

### Exercises
- [ ] Create `EvalConfig.default()`, `.strict()`, and `.relaxed()` — compare their criteria dicts
- [ ] Create a custom config with `response_match` threshold=0.6 and `trajectory_match` with `ANY_ORDER`
- [ ] Add a rubric to an existing config using `with_rubrics()`
- [ ] Disable a criterion and re-enable it
- [ ] Save and load a config from JSON

### Investigate
```python
# Compare these three configs — which criteria does each enable?
c1 = EvalConfig.default()
c2 = EvalConfig.strict()
c3 = EvalConfig.relaxed()
for name, config in [(c1, "default"), (c2, "strict"), (c3, "relaxed")]:
    print(f"\n{config}:")
    for k, v in name.criteria.items():
        print(f"  {k}: threshold={v.threshold}, match_type={v.match_type}")
```

---

## Phase 4: Criteria Deep Dive (Days 4-5)

**Goal:** Understand how each criterion scores agent output.

### Reading
7. [07_criteria_system.md](07_criteria_system.md) — All criteria explained

### Exercises

**Day 4 — Sync Criteria:**
- [ ] Open `criteria/response.py` and trace the ROUGE-1 calculation by hand with sample strings
- [ ] Write test inputs where ROUGE gives a high score but meaning is wrong
- [ ] Write test inputs where ROUGE gives a low score but meaning is correct
- [ ] Open `criteria/trajectory.py` and trace all three match modes with sample tool lists

**Day 5 — LLM Criteria:**
- [ ] Read the `SEMANTIC_MATCH_PROMPT` in `criteria/llm_judge.py`
- [ ] Trace the majority voting flow in `LLMJudgeCriterion`
- [ ] Read the `HALLUCINATION_PROMPT` in `criteria/advanced.py`
- [ ] Understand how `SafetyCriterion` uses the minimum across 5 categories
- [ ] Trace the LLM provider fallback chain (litellm → openai → mock)

### Code Lab
```python
# Manually instantiate and test a ResponseMatchCriterion:
from agentflow.evaluation.criteria.response import ResponseMatchCriterion
from agentflow.evaluation import CriterionConfig, EvalCase

criterion = ResponseMatchCriterion(config=CriterionConfig(threshold=0.8))
case = EvalCase.single_turn(
    eval_id="test",
    user_query="Hello",
    expected_response="Hello, how are you doing today?",
)

# What score do you expect for actual_response = "Hi, how are you?"
# Calculate by hand, then verify with criterion.evaluate_sync()
```

---

## Phase 5: Execution Pipeline (Day 6)

**Goal:** Understand the full evaluation execution flow.

### Reading
8. [08_collectors.md](08_collectors.md) — Event collection
9. [09_evaluator_engine.md](09_evaluator_engine.md) — Orchestration
13. [13_data_flow.md](13_data_flow.md) — Step-by-step traces

### Exercises
- [ ] Trace the `TrajectoryCollector.on_event()` method for a 3-event sequence
- [ ] Explain what `_seen_tool_starts` prevents and why it's needed
- [ ] Walk through `AgentEvaluator._build_criteria()` with `EvalConfig.strict()`
- [ ] Walk through `_evaluate_case()` for a single-turn case with 1 tool call
- [ ] Explain the difference between sequential and parallel evaluation

### Comprehension Check
Draw a sequence diagram (on paper) showing:
1. User calls `evaluate()`
2. Evaluator builds criteria
3. For each case: register collector → invoke graph → collect events → score criteria
4. Assemble report

---

## Phase 6: Results and Reporting (Day 7)

**Goal:** Understand result models and output formats.

### Reading
6. [06_results_and_reporting.md](06_results_and_reporting.md) — Results + reporters

### Exercises
- [ ] Create a mock `EvalReport` by hand with 3 case results (2 pass, 1 fail)
- [ ] Compute `EvalSummary.from_results()` by hand
- [ ] Generate output with all 4 reporters (Console, HTML, JSON, JUnit XML)
- [ ] Open the HTML report in a browser and explore the interactive features
- [ ] Verify the JUnit XML format matches what CI systems expect

---

## Phase 7: Convenience APIs (Day 8)

**Goal:** Use the high-level APIs efficiently.

### Reading
11. [11_builder_presets_quickeval.md](11_builder_presets_quickeval.md)

### Exercises
- [ ] Build an eval set with `EvalSetBuilder` using all three methods (`.add_case()`, `.add_multi_turn()`, `.add_tool_test()`)
- [ ] Use each `EvalPresets` method and inspect the resulting config
- [ ] Run `QuickEval.check()` against a simple agent
- [ ] Run `QuickEval.batch()` with 5 test queries
- [ ] Use `QuickEval.from_builder()` to connect builder and evaluator

---

## Phase 8: Advanced Topics (Days 9-10)

### Day 9 — Simulators
**Reading:** [10_simulators.md](10_simulators.md)

- [ ] Create a `ConversationScenario` for a customer support agent
- [ ] Run a `UserSimulator` and examine the generated conversation
- [ ] Use `BatchSimulator` with 3 different scenarios
- [ ] Analyze goal achievement rates across scenarios

### Day 10 — Pytest Integration
**Reading:** [12_pytest_integration.md](12_pytest_integration.md)

- [ ] Write a test using `@eval_test` decorator
- [ ] Write a test using `parametrize_eval_cases`
- [ ] Use `assert_eval_passed` with both pass-rate and required-criteria targets
- [ ] Run tests with `pytest -v` and read the output

---

## Phase 9: Extension (Days 11-12)

**Goal:** Build your own components.

### Reading
14. [14_extension_points.md](14_extension_points.md)

### Project
Build a complete custom evaluation for a specific agent:

1. **Custom Criterion** — Create `SentimentCriterion` that checks if the response sentiment is positive
2. **Custom Reporter** — Create `SlackReporter` that formats results for Slack webhook
3. **Custom Preset** — Create a preset combining your new criterion with standard ones
4. **Integration Test** — Use `eval_test` to run everything in pytest

---

## Phase 10: Contribution (Day 13+)

**Goal:** Be ready to modify the evaluation module.

### Checklist
- [ ] Read all source files at least once (use your docs as a map)
- [ ] Run the existing test suite: `pytest tests/evaluation/ -v`
- [ ] Read [examples/evaluation/quick_eval_example.py](../../examples/evaluation/quick_eval_example.py) and run it
- [ ] Make a small change (e.g., add a detail field to a criterion) and verify tests pass
- [ ] Review the `__init__.py` export list — understand what's public API

### Common Modification Patterns

| Task | Files to Modify |
|------|----------------|
| Add new criterion | `criteria/new_file.py` + `evaluator.py` (registry) + `__init__.py` (export) |
| Add criterion config | `eval_config.py` (CriterionConfig fields) |
| Add result field | `eval_result.py` (model) + relevant reporter |
| Add reporter | `reporters/new_file.py` + `__init__.py` |
| Add preset | `presets.py` (new classmethod) + `__init__.py` |
| Add eval set field | `eval_set.py` (model) + `evaluator.py` (usage) |
| Fix scoring bug | Relevant `criteria/*.py` file |

---

## Quick Reference: File Map

| File | What It Contains | When You Need It |
|------|-----------------|-----------------|
| `__init__.py` | Public API exports | Check what's exported |
| `eval_set.py` | Test case data models | Define test cases |
| `eval_config.py` | Configuration models | Configure evaluations |
| `eval_result.py` | Result data models | Inspect results |
| `evaluator.py` | Core orchestration | Understand execution |
| `criteria/base.py` | Abstract criteria | Build custom criteria |
| `criteria/response.py` | Text scoring | Understand ROUGE |
| `criteria/trajectory.py` | Tool matching | Understand matching |
| `criteria/llm_judge.py` | LLM evaluation | Understand LLM judging |
| `criteria/advanced.py` | Safety/hallucination | Understand advanced evals |
| `collectors/trajectory_collector.py` | Event capture | Understand data capture |
| `quick_eval.py` | One-liner API | Quick evaluations |
| `presets.py` | Config presets | Standard configurations |
| `builder.py` | Fluent test builder | Build test sets |
| `testing.py` | Pytest integration | Write eval tests |
| `simulators/user_simulator.py` | User simulation | Automated conversations |
| `reporters/console.py` | Terminal output | Console reporting |
| `reporters/html.py` | HTML reports | Visual reporting |
| `reporters/json.py` | JSON/JUnit export | Data export / CI |

---

## Congratulations!

If you've completed all phases, you now have a deep understanding of the evaluation module. You're ready to:
- ✓ Write comprehensive evaluation test suites
- ✓ Configure evaluations for different quality standards
- ✓ Build custom criteria for domain-specific needs
- ✓ Integrate evaluations into CI/CD pipelines
- ✓ Modify and extend the evaluation framework itself

Go build something great!
