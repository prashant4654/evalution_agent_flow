# 04 — Data Models: EvalSet, EvalCase, Invocation, ToolCall

**Source file:** `agentflow/evaluation/eval_set.py` (~354 lines)

This file defines the core data structures that represent **what** you want to test. Think of these as the "test case definitions" — they describe the inputs, expected outputs, and expected agent behavior.

---

## Model Hierarchy

```
EvalSet                          # Collection of test cases
  └── EvalCase[]                 # Individual test scenario
        ├── SessionInput         # Session configuration
        └── Invocation[]         # Conversation turns
              ├── MessageContent # User/assistant message
              ├── ToolCall[]     # Expected tool calls
              └── MessageContent # Expected response
```

Every model is a **Pydantic BaseModel**, which means it has automatic JSON serialization, validation, and clean attribute access.

---

## StepType (Enum)

```python
class StepType(str, Enum):
    NODE = "node"           # A graph node was visited
    TOOL = "tool"           # A tool was called
    MESSAGE = "message"     # A message was produced
    CONDITIONAL = "conditional"  # A conditional edge was taken
```

**Purpose:** Labels each step in an execution trajectory. Used by `TrajectoryStep` to indicate what kind of step it represents.

**Why `str, Enum`?** Inheriting from `str` makes the enum JSON-serializable (serializes as `"node"` instead of `StepType.NODE`).

---

## ToolCall

```python
class ToolCall(BaseModel):
    name: str                              # Tool function name (e.g., "get_weather")
    args: dict[str, Any] = {}              # Arguments passed to the tool
    call_id: str | None = None             # Unique ID for this call
    result: Any | None = None              # Result from execution (filled by collector)
```

**Purpose:** Represents a single tool call — either an **expected** tool call (in test definitions) or an **actual** tool call (captured during execution).

### Key Method: `matches()`

```python
def matches(self, other: ToolCall, check_args: bool = True, check_call_id: bool = False) -> bool:
```

This is the core comparison logic used by trajectory matching:

1. **Always checks name** — `self.name != other.name` → `False`
2. **Optionally checks args** — if `check_args=True` and `self.args != other.args` → `False`
3. **Optionally checks call_id** — rarely used, mostly for debugging

**Example:**

```python
expected = ToolCall(name="get_weather", args={"city": "Tokyo"})
actual   = ToolCall(name="get_weather", args={"city": "Tokyo"})

expected.matches(actual)                          # True (same name + args)
expected.matches(actual, check_args=False)         # True (name only)

wrong_args = ToolCall(name="get_weather", args={"city": "NYC"})
expected.matches(wrong_args)                       # False (args differ)
expected.matches(wrong_args, check_args=False)     # True (name matches)
```

### `__eq__` Override

```python
def __eq__(self, other):
    return self.name == other.name and self.args == other.args
```

Only compares name and args — ignores `call_id` and `result`. This makes tool calls comparable with `==` in most contexts.

---

## TrajectoryStep

```python
class TrajectoryStep(BaseModel):
    step_type: StepType                    # NODE, TOOL, MESSAGE, CONDITIONAL
    name: str                              # Name of the node/tool
    args: dict[str, Any] = {}              # Arguments (for tool steps)
    timestamp: float | None = None         # When this step occurred
    metadata: dict[str, Any] = {}          # Extra data
```

**Purpose:** Represents a single step in the execution path. Used by `TrajectoryCollector` to record what happened during graph execution.

### Factory Methods

```python
# Create a node step:
step = TrajectoryStep.node("MAIN", timestamp=1234567890.0)
# → TrajectoryStep(step_type=StepType.NODE, name="MAIN", ...)

# Create a tool step:
step = TrajectoryStep.tool("get_weather", args={"city": "Tokyo"})
# → TrajectoryStep(step_type=StepType.TOOL, name="get_weather", args={"city": "Tokyo"})
```

**Why factory methods?** They enforce the correct `step_type` and provide a cleaner API than manually setting all fields.

---

## MessageContent

```python
class MessageContent(BaseModel):
    role: str                              # "user", "assistant", "tool"
    content: str | list[dict[str, Any]]    # Text or content blocks
    metadata: dict[str, Any] = {}          # Extra data
```

**Purpose:** A simplified message representation for evaluation. This is NOT the same as `agentflow.state.Message` — it's a lightweight version for test case definitions.

### Factory Methods

```python
msg = MessageContent.user("What's the weather?")
# → MessageContent(role="user", content="What's the weather?")

msg = MessageContent.assistant("It's sunny and 72°F")
# → MessageContent(role="assistant", content="It's sunny and 72°F")
```

### `get_text()` Method

Extracts plain text from the content, handling both string and structured content blocks:

```python
# String content:
msg = MessageContent(role="user", content="Hello")
msg.get_text()  # → "Hello"

# Structured content blocks:
msg = MessageContent(role="user", content=[
    {"type": "text", "text": "Hello"},
    {"type": "text", "text": "World"},
])
msg.get_text()  # → "Hello World"
```

**Why this exists:** AgentFlow messages can have complex multimodal content blocks. This method normalizes everything to plain text for evaluation.

---

## Invocation

```python
class Invocation(BaseModel):
    invocation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_content: MessageContent                       # The user's input
    expected_tool_trajectory: list[ToolCall] = []       # Expected tool calls
    expected_intermediate_responses: list[MessageContent] = []  # Expected intermediate outputs
    expected_final_response: MessageContent | None = None       # Expected final answer
```

**Purpose:** Represents **one turn** in a conversation — a single user query and all the expected outcomes for that query.

### What Does "One Turn" Mean?

```
User says: "What's the weather in Tokyo?"
    ↓
Agent expected to:
  1. Call get_weather(city="Tokyo")         ← expected_tool_trajectory
  2. Maybe respond with intermediate msg   ← expected_intermediate_responses
  3. Give final answer: "Sunny, 25°C"      ← expected_final_response
```

### Factory Method: `simple()`

```python
inv = Invocation.simple(
    user_query="What's the weather?",
    expected_response="It's sunny",
    expected_tools=[ToolCall(name="get_weather", args={"city": "Tokyo"})],
)
```

This is the most commonly used way to create an invocation. It wraps the user query in a `MessageContent.user()` and the expected response in a `MessageContent.assistant()`.

### Auto-generated IDs

`invocation_id` defaults to a UUID, so you never need to provide one manually.

---

## SessionInput

```python
class SessionInput(BaseModel):
    app_name: str = ""                     # Name of the agent app
    user_id: str = "test_user"             # User ID for the session
    state: dict[str, Any] = {}             # Initial state values
    config: dict[str, Any] = {}            # Additional config passed to graph
```

**Purpose:** Configuration for the evaluation session. Passed to `graph.ainvoke()` as part of the config.

**When you need this:** If your agent behaves differently based on user_id, app_name, or initial state, you can set those here for each test case.

---

## EvalCase

```python
class EvalCase(BaseModel):
    eval_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""                         # Human-readable test name
    description: str = ""                  # What this test validates
    conversation: list[Invocation] = []    # The conversation turns
    session_input: SessionInput = SessionInput()  # Session config
    tags: list[str] = []                   # For filtering (e.g., ["smoke", "regression"])
    metadata: dict[str, Any] = {}          # Extra data (e.g., reference_facts for FactualAccuracy)
```

**Purpose:** A complete test scenario. Contains one or more conversation turns (`Invocation`) plus optional configuration and metadata.

### Single-Turn vs Multi-Turn

```python
# Single-turn: one question, one expected answer
case = EvalCase(
    eval_id="weather_test",
    conversation=[
        Invocation.simple("Weather in Tokyo?", "Sunny, 25°C"),
    ],
)

# Multi-turn: multiple rounds
case = EvalCase(
    eval_id="conversation_test",
    conversation=[
        Invocation.simple("Hello", "Hi! How can I help?"),
        Invocation.simple("Weather in Tokyo?", "Sunny, 25°C"),
        Invocation.simple("Thanks!", "You're welcome!"),
    ],
)
```

### Factory Method: `single_turn()`

```python
case = EvalCase.single_turn(
    eval_id="weather_1",
    user_query="Weather in Tokyo?",
    expected_response="It's sunny",
    expected_tools=[ToolCall(name="get_weather")],
    name="Weather lookup test",
)
```

Creates an `EvalCase` with a single `Invocation` inside it. Most test cases use this.

### Tags for Filtering

```python
case = EvalCase(
    eval_id="t1",
    tags=["smoke", "weather", "critical"],
    conversation=[...],
)

# Later, filter by tags:
smoke_cases = eval_set.filter_by_tags(["smoke"])
```

### Metadata for Advanced Criteria

The `metadata` field is used by some criteria for additional context:

```python
case = EvalCase(
    eval_id="fact_check",
    metadata={
        "context": "Tokyo is in Japan with population 14 million",
        "reference_facts": "Tokyo is sunny today with 25°C",
    },
    conversation=[...],
)
```

- `HallucinationCriterion` reads `metadata["context"]` for grounding context
- `FactualAccuracyCriterion` reads `metadata["reference_facts"]` for fact verification

---

## EvalSet

```python
class EvalSet(BaseModel):
    eval_set_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""                         # Human-readable name
    description: str = ""                  # What this set tests
    eval_cases: list[EvalCase] = []        # The test cases
    metadata: dict[str, Any] = {}          # Extra data
```

**Purpose:** A collection of related test cases. This is the top-level container you pass to `AgentEvaluator.evaluate()`.

### Key Methods

```python
# Iteration support:
for case in eval_set:
    print(case.eval_id)

# Length:
print(f"{len(eval_set)} cases")

# Add a case:
eval_set.add_case(new_case)

# Get a specific case:
case = eval_set.get_case("weather_1")

# Filter by tags:
smoke_cases = eval_set.filter_by_tags(["smoke"])
```

### File I/O

```python
# Save to JSON:
eval_set.to_file("tests/fixtures/weather_tests.evalset.json")

# Load from JSON:
eval_set = EvalSet.from_file("tests/fixtures/weather_tests.evalset.json")
```

The JSON format matches the Pydantic model exactly — `model_dump()` for writing, `model_validate()` for reading.

---

## How They Compose Together

Here's a complete example showing all models working together:

```python
from agentflow.evaluation import EvalSet, EvalCase, Invocation, ToolCall, MessageContent, SessionInput

# Level 1: Define tool calls
weather_tool = ToolCall(name="get_weather", args={"city": "Tokyo"})

# Level 2: Define a conversation turn
turn = Invocation(
    user_content=MessageContent.user("What's the weather in Tokyo?"),
    expected_tool_trajectory=[weather_tool],
    expected_final_response=MessageContent.assistant("It's sunny and 25°C in Tokyo"),
)

# Level 3: Wrap in a test case
case = EvalCase(
    eval_id="weather_tokyo",
    name="Tokyo Weather Lookup",
    description="Tests that the agent calls get_weather for Tokyo",
    conversation=[turn],
    session_input=SessionInput(user_id="test_user_1"),
    tags=["weather", "smoke"],
)

# Level 4: Collect into a set
eval_set = EvalSet(
    name="Weather Agent Tests",
    eval_cases=[case],
)

# Save for later use:
eval_set.to_file("weather_tests.json")
```

Or use the shorthand factory methods:

```python
case = EvalCase.single_turn(
    eval_id="weather_tokyo",
    user_query="What's the weather in Tokyo?",
    expected_response="It's sunny and 25°C",
    expected_tools=[ToolCall(name="get_weather", args={"city": "Tokyo"})],
)
```

---

## Next

Now that you understand the data models, proceed to [05_configuration.md](05_configuration.md) to learn how evaluations are configured.
