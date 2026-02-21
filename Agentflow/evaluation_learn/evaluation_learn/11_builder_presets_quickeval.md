# 11 — Builder, Presets, and QuickEval: Convenience APIs

**Source files:**
- `agentflow/evaluation/builder.py` (~260 lines)
- `agentflow/evaluation/presets.py` (~243 lines)
- `agentflow/evaluation/quick_eval.py` (~340 lines)

These three files provide **convenience layers** over the core evaluation system. They're designed to reduce boilerplate and make common evaluation patterns one-liners.

---

## EvalSetBuilder — Fluent API for Test Cases

**File:** `builder.py`

A builder pattern for constructing `EvalSet` objects with a chainable API.

### Basic Usage

```python
from agentflow.evaluation import EvalSetBuilder, ToolCall

eval_set = (
    EvalSetBuilder("Weather Agent Tests")
    .add_case(
        eval_id="test_1",
        user_query="Weather in Tokyo?",
        expected_response="It's sunny and 25°C",
        expected_tools=[ToolCall(name="get_weather", args={"city": "Tokyo"})],
        tags=["weather", "smoke"],
    )
    .add_case(
        eval_id="test_2",
        user_query="Weather in London?",
        expected_response="It's rainy and 15°C",
        expected_tools=[ToolCall(name="get_weather", args={"city": "London"})],
        tags=["weather"],
    )
    .build()
)
```

### Multi-Turn Cases

```python
eval_set = (
    EvalSetBuilder("Conversation Tests")
    .add_multi_turn(
        eval_id="multi_1",
        turns=[
            ("Hello!", "Hi there! How can I help?"),
            ("Weather in Tokyo?", "Sunny, 25°C"),
            ("Thanks!", "You're welcome!"),
        ],
        tags=["multi-turn"],
    )
    .build()
)
```

Each tuple is `(user_query, expected_response)`.

### Tool-Specific Tests

```python
eval_set = (
    EvalSetBuilder("Tool Tests")
    .add_tool_test(
        eval_id="tool_1",
        user_query="What's the weather in Tokyo?",
        expected_tools=[
            ToolCall(name="get_weather", args={"city": "Tokyo"}),
        ],
        expected_response="Sunny and 25°C",
    )
    .build()
)
```

### Save to File

```python
(
    EvalSetBuilder("My Tests")
    .add_case(...)
    .add_case(...)
    .save("tests/fixtures/my_tests.json")  # Builds and saves
)
```

### Class Methods

```python
# Quick creation with minimal args:
eval_set = EvalSetBuilder.quick(
    name="Quick Tests",
    queries=["Weather in Tokyo?", "Weather in NYC?"],
    responses=["Sunny", "Cloudy"],
)

# From file:
builder = EvalSetBuilder.from_file("tests/fixtures/existing.json")
builder.add_case(...)  # Add more cases
new_set = builder.build()

# From conversations (list of (query, response) pairs):
eval_set = EvalSetBuilder.from_conversations(
    name="Conversation Tests",
    conversations=[
        ("Hello", "Hi!"),
        ("Goodbye", "Bye!"),
    ],
)
```

---

## EvalPresets — Pre-configured Evaluation Setups

**File:** `presets.py`

Provides ready-made `EvalConfig` objects for common evaluation scenarios.

### Available Presets

```python
from agentflow.evaluation import EvalPresets
```

**`response_quality()`** — Focus on response text quality:
```python
config = EvalPresets.response_quality(threshold=0.8)
# Enables: response_match_score (ROUGE-1)
```

**`tool_usage()`** — Focus on correct tool calling:
```python
config = EvalPresets.tool_usage(
    threshold=1.0,
    match_type=MatchType.EXACT,
    check_args=True,
)
# Enables: tool_trajectory_avg_score
```

**`conversation_flow()`** — Multi-turn conversation testing:
```python
config = EvalPresets.conversation_flow()
# Enables: response_match_score + tool_trajectory_avg_score
# with relaxed thresholds for natural conversation variation
```

**`quick_check()`** — Fast smoke-test configuration:
```python
config = EvalPresets.quick_check()
# Enables: response_match_score with low threshold (0.5)
# Good for verifying agent doesn't crash
```

**`comprehensive()`** — Full evaluation suite:
```python
config = EvalPresets.comprehensive(judge_model="gpt-4o-mini")
# Enables ALL criteria:
#   - response_match_score
#   - tool_trajectory_avg_score
#   - final_response_match_v2 (LLM judge)
#   - rubric_based (if rubrics provided)
```

### Combining Presets

```python
config = EvalPresets.combine(
    EvalPresets.response_quality(threshold=0.8),
    EvalPresets.tool_usage(threshold=1.0),
)
# Merges criteria from both presets
```

### Custom Preset

```python
config = EvalPresets.custom(
    criteria={
        "response_match": CriterionConfig(threshold=0.7),
        "trajectory_match": CriterionConfig(threshold=0.9),
    },
    parallel=True,
    timeout=60.0,
)
```

---

## QuickEval — One-Line Evaluation

**File:** `quick_eval.py`

The highest-level convenience API. Wraps everything into simple class methods.

### `QuickEval.check()` — Simple Pass/Fail

```python
from agentflow.evaluation import QuickEval

report = await QuickEval.check(
    graph=compiled_graph,
    user_query="Weather in Tokyo?",
    expected_response="Sunny and 25°C",
    expected_tools=[ToolCall(name="get_weather")],
)

print(report.passed)  # True/False
```

Under the hood, this:
1. Creates an `EvalSet` with a single `EvalCase`
2. Uses `EvalConfig.default()`
3. Creates an `AgentEvaluator`
4. Runs evaluation
5. Returns `EvalReport`

### `QuickEval.preset()` — With a Preset Config

```python
report = await QuickEval.preset(
    graph=compiled_graph,
    preset="comprehensive",     # "response_quality", "tool_usage", etc.
    user_query="Weather in Tokyo?",
    expected_response="Sunny",
)
```

Maps preset names to `EvalPresets` methods.

### `QuickEval.batch()` — Multiple Queries

```python
report = await QuickEval.batch(
    graph=compiled_graph,
    queries_and_responses=[
        ("Weather in Tokyo?", "Sunny"),
        ("Weather in NYC?", "Cloudy"),
        ("Weather in London?", "Rainy"),
    ],
)

print(f"Pass rate: {report.summary.pass_rate:.0%}")
```

### `QuickEval.tool_usage()` — Tool-Focused Evaluation

```python
report = await QuickEval.tool_usage(
    graph=compiled_graph,
    user_query="Weather in Tokyo?",
    expected_tools=[
        ToolCall(name="get_weather", args={"city": "Tokyo"}),
    ],
    match_type=MatchType.EXACT,
)
```

### `QuickEval.conversation_flow()` — Multi-Turn

```python
report = await QuickEval.conversation_flow(
    graph=compiled_graph,
    turns=[
        ("Hello", "Hi! How can I help?"),
        ("Weather in Tokyo?", "Sunny, 25°C"),
    ],
)
```

### `QuickEval.from_builder()` — Use a Builder

```python
builder = (
    EvalSetBuilder("Tests")
    .add_case(eval_id="t1", user_query="Hello", expected_response="Hi")
    .add_case(eval_id="t2", user_query="Bye", expected_response="Goodbye")
)

report = await QuickEval.from_builder(
    graph=compiled_graph,
    builder=builder,
    config=EvalConfig.strict(),
)
```

### `QuickEval.run_sync()` — Synchronous Wrapper

For use outside async contexts (e.g., scripts, notebooks):

```python
report = QuickEval.run_sync(
    graph=compiled_graph,
    user_query="Weather?",
    expected_response="Sunny",
)
```

Uses `asyncio.run()` internally.

---

## When to Use Which API

| API | Complexity | Use Case |
|-----|-----------|----------|
| `QuickEval.check()` | Minimal | Verify a single interaction |
| `QuickEval.batch()` | Low | Test several inputs at once |
| `EvalPresets.comprehensive()` | Medium | Full evaluation suite |
| `EvalSetBuilder` | Medium | Build reusable test sets |
| `AgentEvaluator` | Full | Custom criteria, parallel, reporting |
| `EvaluationRunner` | Full | Multiple eval sets, A/B testing |

**Progression path for beginners:**
1. Start with `QuickEval.check()` for quick smoke tests
2. Move to `EvalSetBuilder` + `EvalPresets` for structured testing
3. Graduate to `AgentEvaluator` for full control

---

## Next

Proceed to [12_pytest_integration.md](12_pytest_integration.md) to learn about pytest integration.
