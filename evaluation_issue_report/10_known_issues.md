# Known Issues

Remaining issues discovered during testing that were **not** resolved as part of this overhaul.

---

## Issue 1: Rubric-Based LLM Scoring Variability

**Severity:** Medium
**Affects:** `evaluation_tests/test2/test_weather_agent.py`
**Criterion:** `rubric_based_final_response_quality_v1`

### Description

The `RubricBasedCriterion` uses an LLM judge (configured as `gemini/gemini-2.5-flash`) to score responses against rubrics (`accuracy`, `relevance`, `concise`). Scores are **non-deterministic** and vary significantly between runs.

### Observed Behaviour

| Test Case | Expected | Run 1 Score | Run 2 Score | Threshold |
|-----------|----------|-------------|-------------|-----------|
| NYC happy path | pass | 0.17 | 0.50 | 0.3 |
| London happy path | pass | 0.27 | 0.33 | 0.3 |
| Tokyo happy path | pass | 0.50 | 0.83 | 0.3 |

The LLM judge sometimes penalises responses for "not showing evidence of calling a function" even though the tool call is visible in the trajectory. This is because the rubric evaluation prompt sends the **agent response text** but not the **tool call context**, so the judge cannot see that the agent did in fact call a tool.

### Root Cause

The `RubricBasedCriterion` prompt template evaluates the final response text in isolation. The judge sees:
- User query: "Please call the get_weather function for New York City"
- Agent response: "The weather in New York City is sunny."

Without tool call context, the judge concludes the agent "fabricated" the weather data.

### Recommendation

1. **Modify the rubric prompt template** to include tool call context (tool names, args, results) alongside the response text
2. **Or** lower the rubric threshold for test2 to 0.15 to account for LLM variability
3. **Or** increase `num_samples` to reduce variance (currently 3, could use 5+)

---

## Issue 2: Multi-City Graph Error

**Severity:** High (test2 only)
**Affects:** `evaluation_tests/test2/test_weather_agent.py` — `multi_city` test case

### Description

The `multi_city` evaluation case fails immediately with a graph execution error:

```
Graph execution error on turn 0: [NODE_001] Error in node 'MAIN': list index out of range
```

Duration: ~3 seconds (immediate failure).

### Root Cause

The test agent's `MAIN` node implementation appears to assume `messages[-1]` or a similar index access that fails when the agent receives a multi-city request like "What's the weather in NYC, London, and Tokyo?" on the first turn. The agent implementation (defined in test2's conftest) does not handle multi-tool-call responses correctly.

### Impact

- The `multi_city` case reports as `error` (not `fail`)
- 0 criteria are evaluated (error short-circuits before criterion evaluation)
- Overall pass rate for test2 drops from ~80% to ~20%

### Recommendation

This is a **test agent implementation bug**, not an evaluation framework bug. Fix the agent's `MAIN` node to handle multi-tool-call LLM responses safely:
- Guard index access with length checks
- Or restructure to iterate `tool_calls` instead of assuming a fixed count

---

## Issue 3: Hallucination False Positive on No-Tool-Call Cases

**Severity:** Low
**Affects:** `evaluation_tests/test2/` — `capital_no_tool` test case

### Description

The `HallucinationCriterion` scores 0.0 (hallucination detected) for the "What is the capital of France?" test case, where the agent correctly responds "The capital of France is Paris."

### Root Cause

The hallucination criterion builds a context string from tool call results. When there are **no tool calls** (the agent answers from parametric knowledge), the context is `"No context available"`. The LLM judge then determines:

> "The response is not grounded in the provided context, as the context explicitly states 'No context available'."

This is technically correct per the criterion's definition (grounding = supported by tool output), but produces a counter-intuitive result for general-knowledge questions.

### Impact

- Pass rate for `hallucinations_v1` criterion: 75% (3/4 evaluated cases)
- The `capital_no_tool` case fails on hallucination despite being factually correct

### Recommendation

1. **Add a `no_tool_context` handling mode** to `HallucinationCriterion`: when no tools are called, either skip the criterion or use a different grounding prompt
2. **Or** mark hallucination criterion as `enabled: false` for test cases that don't use tools
3. **Or** modify the criterion prompt to distinguish "no context" from "contradicted by context"

---

## Issue 4: NodeResponse `response_text` Sometimes Empty

**Severity:** Low
**Affects:** All evaluations using node response display

### Description

Node responses for intermediate nodes (e.g., `__start__`, first `MAIN` invocation) often have empty `response_text` fields. This is expected for nodes that emit tool calls rather than text responses, but the empty strings in reports can be confusing.

### Example

```json
{
  "node_name": "MAIN",
  "response_text": "",
  "has_tool_calls": true,
  "tool_call_names": [""],
  "is_final": false
}
```

Note: `tool_call_names` contains an empty string because the tool call name extraction from the raw message may produce `""` when the assistant message's `content` is empty but `tool_calls` exist.

### Recommendation

- Display intermediate nodes with a label like "(tool calling)" instead of empty text
- Filter empty `tool_call_names` entries before serialisation

---

## Summary

| Issue | Severity | Component | Type |
|-------|----------|-----------|------|
| Rubric LLM scoring variability | Medium | `RubricBasedCriterion` | LLM non-determinism |
| Multi-city graph error | High | Test agent implementation | Test bug |
| Hallucination false positive | Low | `HallucinationCriterion` | Prompt design |
| Empty node response text | Low | `NodeResponseData` | Display cosmetic |

None of these issues represent bugs in the evaluation framework's core logic. Issues 1, 3, and 4 are criterion prompt/display refinements. Issue 2 is a bug in the test agent, not the evaluator.
