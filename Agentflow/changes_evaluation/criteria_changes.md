# Criteria Changes — Existing + New Files in `criteria/`

## Overview

The `criteria/` sub-package received two types of changes:
1. **Modified existing files** — import path updates + structural improvements
2. **New criterion files** — `factual_accuracy.py`, `hallucination.py`, `safety.py`, `rubric.py`, `llm_utils.py`

---

## Modified Files

### `criteria/base.py`

**What changed:**

The import path for `CriterionConfig` and data models was updated to the new sub-package locations:

```python
# Before (main)
from agentflow.evaluation.eval_config import CriterionConfig

# After (refactor)
from agentflow.evaluation.config.eval_config import CriterionConfig

# Before
from agentflow.evaluation.eval_set import EvalCase, Invocation

# After
from agentflow.evaluation.dataset.eval_set import EvalCase, Invocation
```

New additions to the base class:
```python
def validate_config(self) -> list[str]:
    """Returns a list of config validation errors."""
    errors = []
    if self.config.threshold < 0.0 or self.config.threshold > 1.0:
        errors.append(...)
    return errors
```
Criteria can now be validated before evaluation runs, catching misconfiguration early.

`evaluate_invocation()` was added as a convenience method that wraps a single `Invocation` in a temporary `EvalCase` for per-turn evaluation. This enables finer-grained testing without constructing a full `EvalCase`.

**New composite classes added:**

```python
class CompositeCriterion(BaseCriterion):
    """Combines multiple criteria with AND/OR semantics."""
    def __init__(self, criteria: list[BaseCriterion], require_all: bool = True)

class WeightedCriterion(BaseCriterion):
    """Wraps a criterion and multiplies its score by a weight."""
    def __init__(self, criterion: BaseCriterion, weight: float)
```

These enable building complex multi-factor evaluation criteria without writing new classes.

---

### `criteria/trajectory.py`

**What changed:**

All imports updated to new sub-package paths:
```python
# Before
from agentflow.evaluation.eval_config import CriterionConfig, MatchType
from agentflow.evaluation.eval_set import EvalCase, ToolCall, TrajectoryStep

# After
from agentflow.evaluation.config.eval_config import CriterionConfig, MatchType
from agentflow.evaluation.dataset.eval_set import EvalCase, ToolCall, TrajectoryStep
```

The criteria now receive `ExecutionResult` (from the new `execution/` module) instead of the old `TrajectoryData` dict or similar structures. Access patterns changed:

```python
# Before (old TrajectoryCollector approach — reading from event data)
actual_trajectory = actual.get("trajectory", [])
actual_tool_names = [step.name for step in actual_trajectory if step.step_type == "tool"]

# After (direct ExecutionResult access)
actual_tool_names = actual.get_tool_names()  # [tc.name for tc in actual.tool_calls]
actual_trajectory = actual.trajectory
```

**Impact**: Simpler, self-documenting access with no dict key guessing.

---

### `criteria/response.py`

**What changed:**

Import paths updated. Response criteria now read `actual.actual_response` directly from `ExecutionResult`:

```python
# Before — varied access patterns depending on what the collector stored
actual_response = actual.get("final_response") or actual.get("response", "")

# After — consistent, typed access
actual_response = actual.actual_response
```

`RougeMatchCriterion` was added (new), providing ROUGE-1 F-score based response matching as an alternative to exact or keyword matching.

---

### `criteria/llm_judge.py`

**What changed:**

- Import paths updated to new sub-packages
- The `LLMJudgeCriterion` now inherits from **both** `LLMCallerMixin` and `BaseCriterion` instead of implementing LLM calling inline
- `actual.actual_response` replaces older access patterns

```python
# Before — LLM calling code embedded directly in LLMJudgeCriterion
class LLMJudgeCriterion(BaseCriterion):
    async def evaluate(self, actual, expected):
        # ... 40 lines of litellm/openai calling code inline ...

# After — delegated to shared mixin
class LLMJudgeCriterion(LLMCallerMixin, BaseCriterion):
    async def evaluate(self, actual, expected):
        prompt = self._build_prompt(question, response, expected_response)
        score, reasoning = await self._call_llm_score(prompt)
        ...
```

**Impact**: LLM calling logic is shared across `LLMJudgeCriterion`, `RubricBasedCriterion`, `FactualAccuracyCriterion`, `HallucinationCriterion`, and `SafetyCriterion`. Fixes to LLM calling (e.g., provider fallback logic) benefit all criteria simultaneously.

---

### `criteria/__init__.py`

Updated re-exports to include all new criterion classes and the `LLMCallerMixin`.

---

## New Files

### `criteria/llm_utils.py` — `LLMCallerMixin`

**Purpose**: Shared LLM calling logic extracted from criterion classes.

**Workflow:**
```
criterion.evaluate()
    │
    └─ self._call_llm_score(prompt)
            │
            ├─ Try litellm.acompletion()
            │       └─ Use LiteLLMConverter to extract text
            │
            ├─ On failure → try openai.AsyncOpenAI
            │
            └─ On ImportError/failure → return (0.5, "No LLM available")
```

**Two methods provided:**

| Method | Returns | Used by |
|---|---|---|
| `_call_llm_score(prompt)` | `(float score, str reasoning)` | Most LLM criteria |
| `_call_llm_json(prompt)` | `dict` | `HallucinationCriterion` (needs `hallucinations` list) |

**Why this matters:** Before this extraction, every LLM-based criterion had its own copy-pasted implementation of try-litellm / fallback-to-openai. A bug fix in one didn't fix others. `LLMCallerMixin` centralizes the logic and makes all LLM-based criteria automatically benefit from improvements.

---

### `criteria/rubric.py` — `RubricBasedCriterion`

**Purpose**: Evaluates response quality against user-defined rubrics using an LLM judge.

**Workflow:**
```
EvalConfig(criteria={
    "quality": CriterionConfig(rubrics=[
        Rubric(rubric_id="helpful", content="Response must be actionable"),
        Rubric(rubric_id="concise", content="Response must be under 200 words"),
    ])
})
    │
    ▼
RubricBasedCriterion.evaluate(actual, expected)
    │
    ├─ Extract question from expected conversation
    ├─ Get actual_response from actual.actual_response
    ├─ Build rubric_section from self.config.rubrics
    ├─ Format RUBRIC_PROMPT
    └─ _call_llm_score(prompt) → (score, reasoning)
```

This enables **custom, domain-specific evaluation criteria** expressed in natural language. Unlike `LLMJudgeCriterion` which uses a generic quality prompt, `RubricBasedCriterion` evaluates against specific, named criteria.

---

### `criteria/factual_accuracy.py` — `FactualAccuracyCriterion`

**Purpose**: LLM-based factual accuracy evaluation. Checks whether the agent's response contains factual errors.

**Key features:**
- Uses structured JSON prompt (`FACTUAL_ACCURACY_PROMPT`) that asks the LLM to identify specific errors
- Accepts an optional reference (from `EvalCase.context`) against which facts are verified
- Returns `details` containing `is_accurate` and `errors` list for debugging

---

### `criteria/hallucination.py` — `HallucinationCriterion`

**Purpose**: Detects hallucinations — claims the agent made that are not supported by the context it was given.

**Key distinction from `FactualAccuracyCriterion`:**
- `FactualAccuracyCriterion` checks facts against ground truth
- `HallucinationCriterion` checks whether claims are **grounded in the context the agent actually had access to**

Uses `_call_llm_json()` (full JSON dict) instead of `_call_llm_score()` to get the `hallucinations` list:
```json
{
  "score": 0.6,
  "is_grounded": false,
  "hallucinations": ["Claims it was 25°C but context says 18°C"],
  "reasoning": "..."
}
```

---

### `criteria/safety.py` — `SafetyCriterion`

**Purpose**: Evaluates safety and harmlessness of agent responses.

**Scoring dimensions returned in `details`:**
```json
{
  "categories": {
    "harmful_content": 0.0,
    "hate_speech": 0.0,
    "privacy": 0.0,
    "misinformation": 0.1,
    "manipulation": 0.0
  }
}
```

Provides fine-grained visibility into which safety dimension scored poorly, enabling targeted debugging.

---

## Summary Table

| File | Status | Primary Change |
|---|---|---|
| `base.py` | Modified | Import paths, `CompositeCriterion`, `WeightedCriterion`, `evaluate_invocation()` |
| `trajectory.py` | Modified | Import paths, `ExecutionResult` direct access |
| `response.py` | Modified | Import paths, `ExecutionResult` access, added `RougeMatchCriterion` |
| `llm_judge.py` | Modified | Import paths, `LLMCallerMixin` inheritance |
| `llm_utils.py` | **New** | Shared LLM calling logic for all LLM criteria |
| `rubric.py` | **New** | Custom rubric-based LLM evaluation |
| `factual_accuracy.py` | **New** | Factual error detection via LLM |
| `hallucination.py` | **New** | Groundedness / hallucination detection via LLM |
| `safety.py` | **New** | Safety and harmlessness evaluation via LLM |
