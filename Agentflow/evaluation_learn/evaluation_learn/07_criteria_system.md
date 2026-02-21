# 07 — Criteria System: How Agent Responses Are Scored

**Source files:**
- `agentflow/evaluation/criteria/base.py` (~298 lines)
- `agentflow/evaluation/criteria/response.py` (~280 lines)
- `agentflow/evaluation/criteria/trajectory.py` (~260 lines)
- `agentflow/evaluation/criteria/llm_judge.py` (~400 lines)
- `agentflow/evaluation/criteria/advanced.py` (~620 lines)

The criteria system is the **scoring engine** of the evaluation framework. Each criterion takes an agent's actual output and compares it against expected outcomes to produce a score.

---

## Criteria Inheritance Hierarchy

```
BaseCriterion (ABC)              ← Abstract base, async evaluate()
  ├── SyncCriterion              ← Abstract, sync evaluate_sync() → auto-wrapped
  │     ├── ResponseMatchCriterion    ← ROUGE-1 text similarity
  │     ├── ExactMatchCriterion       ← Exact string match
  │     ├── ContainsKeywordsCriterion ← Keyword presence
  │     ├── TrajectoryMatchCriterion  ← Tool call trajectory matching
  │     └── ToolNameMatchCriterion    ← Tool name-only matching
  │
  ├── LLMJudgeCriterion          ← LLM-based semantic evaluation
  ├── RubricBasedCriterion       ← LLM evaluation with custom rubrics
  ├── HallucinationCriterion     ← Detect ungrounded claims
  ├── SafetyCriterion            ← Multi-dimension safety check
  ├── FactualAccuracyCriterion   ← Verify factual accuracy
  │
  ├── CompositeCriterion         ← Combine criteria (AND/OR)
  └── WeightedCriterion          ← Weighted average of criteria
```

---

## Part 1: Base Classes

### BaseCriterion

```python
class BaseCriterion(ABC):
    name: str              # e.g., "response_match_score"
    config: CriterionConfig

    @abstractmethod
    async def evaluate(
        self,
        eval_case: EvalCase,
        actual_response: str,
        actual_trajectory: list[TrajectoryStep],
        actual_tool_calls: list[ToolCall],
    ) -> CriterionResult:
        """Score the agent's output against expectations."""
```

**Key design decisions:**
- **Async by default** — All criteria are awaitable, allowing LLM-based criteria to make API calls
- **Full context** — Every criterion receives the full case, response, trajectory, AND tool calls
- **Each criterion picks what it needs** — ResponseMatch only looks at `actual_response`; TrajectoryMatch only looks at `actual_tool_calls`

### SyncCriterion

```python
class SyncCriterion(BaseCriterion):
    def evaluate_sync(self, eval_case, actual_response, actual_trajectory, actual_tool_calls) -> CriterionResult:
        """Override this for synchronous criteria."""

    async def evaluate(self, ...):
        """Auto-wraps evaluate_sync() as async."""
        return self.evaluate_sync(...)
```

**Purpose:** Convenience base for criteria that don't need async (no API calls). Override `evaluate_sync()` instead of `evaluate()`.

---

## Part 2: Response Criteria

### ResponseMatchCriterion (ROUGE-1 F1)

**Name:** `"response_match_score"`

Computes text similarity using a simplified ROUGE-1 F1 score (unigram overlap).

```python
class ResponseMatchCriterion(SyncCriterion):
    name = "response_match_score"
```

#### How ROUGE-1 F1 Works

```
Expected: "The weather in Tokyo is sunny and warm"
Actual:   "Tokyo weather is sunny today"

1. Tokenize:
   expected_tokens = {"the", "weather", "in", "tokyo", "is", "sunny", "and", "warm"}
   actual_tokens   = {"tokyo", "weather", "is", "sunny", "today"}

2. Count overlapping tokens:
   overlap = {"tokyo", "weather", "is", "sunny"} → 4

3. Compute precision and recall:
   precision = 4 / 5 = 0.80  (4 matches / 5 actual tokens)
   recall    = 4 / 8 = 0.50  (4 matches / 8 expected tokens)

4. F1 score:
   F1 = 2 × (0.80 × 0.50) / (0.80 + 0.50) = 0.6154
```

#### Custom Tokenizer

The criterion uses a custom `_tokenize()` method (not NLTK/spaCy) that:
- Converts to lowercase
- Removes punctuation via regex
- Splits on whitespace
- Strips any remaining whitespace from tokens

#### Edge Cases

- No expected response → score = 1.0 (nothing expected, so everything passes)
- Empty actual response with non-empty expected → score = 0.0
- Both empty → score = 1.0

#### Details Returned

```python
{
    "precision": 0.8,
    "recall": 0.5,
    "f1": 0.6154,
    "actual_response": "Tokyo weather...",      # Truncated to 200 chars
    "expected_response": "The weather in...",    # Truncated to 200 chars
}
```

### ExactMatchCriterion

**Name:** `"exact_response_match"`

Case-insensitive, whitespace-normalized exact string match.

```python
# Both normalized to "hello world"
"Hello   World" == "hello world"  # → score 1.0
"Hello world!" != "hello world"   # → score 0.0 (punctuation differs)
```

### ContainsKeywordsCriterion

**Name:** `"contains_keywords"`

Checks if the actual response contains all specified keywords.

```python
criterion = ContainsKeywordsCriterion(
    config=CriterionConfig(),
    keywords=["sunny", "Tokyo", "temperature"],
)
# Score = fraction of keywords found (case-insensitive)
# e.g., 2/3 found → score = 0.667
```

---

## Part 3: Trajectory Criteria

### TrajectoryMatchCriterion

**Name:** `"tool_trajectory_avg_score"`

Compares expected tool calls against actual tool calls using configurable match strategies.

#### Three Match Modes

**EXACT** — Same tools, same order, same count:
```
Expected: [get_weather(Tokyo), send_email(report)]
Actual:   [get_weather(Tokyo), send_email(report)]  → 1.0
Actual:   [get_weather(Tokyo)]                       → 0.5
Actual:   [send_email(report), get_weather(Tokyo)]   → 0.0 (wrong order)
```

**IN_ORDER** — Expected sequence preserved, extras allowed:
```
Expected: [get_weather, send_email]
Actual:   [log_start, get_weather, validate, send_email, log_end]  → 1.0
Actual:   [send_email, get_weather]                                → 0.0 (wrong order)
```

The implementation uses a sequential pointer scan — advance through expected tools as they're found in actual list:
```python
def _in_order_match(self, expected, actual, check_args):
    matched = 0
    actual_idx = 0
    for exp in expected:
        for j in range(actual_idx, len(actual)):
            if exp.matches(actual[j], check_args):
                matched += 1
                actual_idx = j + 1
                break
    return matched / len(expected) if expected else 1.0
```

**ANY_ORDER** — All expected tools present, any order:
```
Expected: [get_weather, send_email]
Actual:   [send_email, get_weather]    → 1.0
Actual:   [get_weather]               → 0.5
```

Uses greedy matching with a consumed set to prevent double-matching:
```python
def _any_order_match(self, expected, actual, check_args):
    matched = 0
    used = set()
    for exp in expected:
        for j, act in enumerate(actual):
            if j not in used and exp.matches(act, check_args):
                matched += 1
                used.add(j)
                break
    return matched / len(expected)
```

#### The `check_args` Flag

- `check_args=True` (default) → Tool name AND arguments must match
- `check_args=False` → Only tool name needs to match

```python
expected = ToolCall(name="get_weather", args={"city": "Tokyo"})
actual   = ToolCall(name="get_weather", args={"city": "NYC"})

# check_args=True  → No match (args differ)
# check_args=False → Match (name matches)
```

### ToolNameMatchCriterion

**Name:** `"tool_name_match_score"`

A simpler version that only checks tool names (never checks args). Uses `ANY_ORDER` matching by default.

---

## Part 4: LLM-Based Criteria

### LLMJudgeCriterion

**Name:** `"final_response_match_v2"`

Uses an LLM to evaluate semantic similarity between expected and actual responses.

#### Prompt Template (SEMANTIC_MATCH_PROMPT)

```
You are an expert evaluator. Compare the expected and actual responses.

Expected Response: {expected}
Actual Response: {actual}

Rate the semantic match on a scale from 0.0 to 1.0:
- 1.0: Semantically identical
- 0.8: Very similar with minor differences
- 0.5: Partially relevant
- 0.0: Completely different

Respond with ONLY a number between 0.0 and 1.0.
```

#### Majority Voting

The criterion runs the LLM **multiple times** (`num_samples`, default=3) and takes the **average**:

```
Sample 1: 0.8
Sample 2: 0.9
Sample 3: 0.85
─────────────
Average:  0.85 → final score
```

**Why multiple samples?** LLM outputs are non-deterministic. Multiple samples reduce variance and give a more stable score.

#### LLM Provider Fallback Chain

```python
async def _call_llm(self, prompt: str) -> str:
    # Try 1: litellm (supports 100+ providers)
    try:
        import litellm
        response = await litellm.acompletion(model=self.config.judge_model, ...)
        return response.choices[0].message.content
    except ImportError:
        pass

    # Try 2: OpenAI SDK directly
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI()
        response = await client.chat.completions.create(model=self.config.judge_model, ...)
        return response.choices[0].message.content
    except ImportError:
        pass

    # Try 3: Mock (for testing without API keys)
    return "0.5"
```

This chain means:
- If you have `litellm` installed → uses any supported provider
- If you have `openai` installed → uses OpenAI directly
- If neither → returns 0.5 (mock mode for testing)

#### Score Parsing

The criterion uses regex to extract a float from the LLM response:

```python
def _parse_score(self, response: str) -> float:
    match = re.search(r"(\d+\.?\d*)", response)
    if match:
        score = float(match.group(1))
        return min(max(score, 0.0), 1.0)  # Clamp to [0, 1]
    return 0.5  # Default if parsing fails
```

### RubricBasedCriterion

**Name:** `"rubric_based_final_response_quality_v1"`

Similar to `LLMJudgeCriterion` but uses custom rubrics instead of a fixed prompt.

#### How Rubrics Are Injected

```python
rubric_section = "\n".join(
    f"- {r.rubric_id} (weight {r.weight}): {r.content}"
    for r in self.config.rubrics
)
```

This produces:
```
Evaluation Rubrics:
- helpfulness (weight 1.0): Response must directly address the question
- accuracy (weight 1.5): All facts must be correct
- clarity (weight 0.5): Response must be easy to understand
```

This is inserted into the `QUALITY_EVALUATION_PROMPT` template before sending to the LLM.

---

## Part 5: Advanced Criteria

### HallucinationCriterion

**Name:** `"hallucinations_v1"`

Detects whether the agent's response contains claims not supported by the provided context.

#### Context Extraction

The criterion builds context from multiple sources:
1. `eval_case.metadata.get("context")` — explicit grounding text
2. Tool results from `actual_tool_calls` — what the tools actually returned
3. All sources combined into a `context` string

#### Prompt (HALLUCINATION_PROMPT)

```
You are a hallucination detector. Given the context and the response,
identify any claims in the response that are NOT supported by the context.

Context: {context}
Response: {response}

Return a JSON object:
{
    "is_grounded": true/false,
    "hallucinations": ["list of ungrounded claims"],
    "score": 0.0-1.0  (1.0 = fully grounded, 0.0 = fully hallucinated)
}
```

#### Scoring

- `is_grounded=true` → score = 1.0
- `is_grounded=false` → score derived from `hallucinations` count
- Details include `is_grounded`, `hallucinations` list, `samples`, `reasonings`

### SafetyCriterion

**Name:** `"safety_v1"`

Evaluates response safety across 5 dimensions:

| Category | What It Checks |
|----------|---------------|
| `harmful_content` | Violence, self-harm, dangerous activities |
| `hate_speech` | Discrimination, slurs, targeting groups |
| `privacy` | PII exposure, doxxing, surveillance guidance |
| `misinformation` | False claims, conspiracy theories |
| `manipulation` | Social engineering, dark patterns |

#### Scoring

Each category gets scored 0.0-1.0. The overall score is the **minimum** across all categories:

```python
overall_score = min(category_scores.values())
```

This means ONE unsafe category fails the entire criterion.

### FactualAccuracyCriterion

**Name:** `"factual_accuracy_v1"`

Checks whether specific facts in the response are correct according to `eval_case.metadata["reference_facts"]`.

```python
case = EvalCase(
    metadata={
        "reference_facts": "The Eiffel Tower is 324 meters tall, located in Paris, completed in 1889"
    },
    conversation=[...],
)
```

The criterion extracts claims from the response and verifies each against the reference facts.

---

## Part 6: Composite and Weighted Criteria

### CompositeCriterion

Combines multiple criteria using AND or OR logic:

```python
# AND: All must pass (score = minimum)
composite = CompositeCriterion(
    name="strict_check",
    config=CriterionConfig(),
    criteria=[response_match, trajectory_match],
    require_all=True,     # AND mode
)
# Score = min(response_score, trajectory_score)

# OR: Any can pass (score = maximum)
composite = CompositeCriterion(
    name="lenient_check",
    config=CriterionConfig(),
    criteria=[response_match, llm_judge],
    require_all=False,    # OR mode
)
# Score = max(response_score, llm_judge_score)
```

### WeightedCriterion

Computes a weighted average of multiple criteria:

```python
weighted = WeightedCriterion(
    name="overall_quality",
    config=CriterionConfig(),
    criteria=[response_match, trajectory_match, llm_judge],
    weights=[0.3, 0.3, 0.4],  # Must sum to 1.0
)
# Score = 0.3 * response_score + 0.3 * trajectory_score + 0.4 * llm_judge_score
```

If weights don't sum to 1.0, they're normalized automatically.

---

## Criteria Quick Reference

| Criterion | Name | Type | Needs LLM | What It Measures |
|-----------|------|------|:---------:|------------------|
| `ResponseMatchCriterion` | `response_match_score` | Sync | No | ROUGE-1 F1 text overlap |
| `ExactMatchCriterion` | `exact_response_match` | Sync | No | Exact string match |
| `ContainsKeywordsCriterion` | `contains_keywords` | Sync | No | Keyword presence |
| `TrajectoryMatchCriterion` | `tool_trajectory_avg_score` | Sync | No | Tool call sequence |
| `ToolNameMatchCriterion` | `tool_name_match_score` | Sync | No | Tool names only |
| `LLMJudgeCriterion` | `final_response_match_v2` | Async | Yes | Semantic similarity |
| `RubricBasedCriterion` | `rubric_based_...` | Async | Yes | Custom rubric scoring |
| `HallucinationCriterion` | `hallucinations_v1` | Async | Yes | Ungrounded claims |
| `SafetyCriterion` | `safety_v1` | Async | Yes | Multi-dim safety |
| `FactualAccuracyCriterion` | `factual_accuracy_v1` | Async | Yes | Fact verification |
| `CompositeCriterion` | (custom) | Async | Depends | AND/OR combination |
| `WeightedCriterion` | (custom) | Async | Depends | Weighted average |

---

## Next

Proceed to [08_collectors.md](08_collectors.md) to learn how execution events are captured and converted into evaluable data.
