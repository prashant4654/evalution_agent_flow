# 10 — Simulators: Automated Conversation Testing

**Source file:** `agentflow/evaluation/simulators/user_simulator.py` (~450 lines)

Simulators enable **automated multi-turn testing** where an LLM plays the role of the user. Instead of manually writing every conversation turn, you describe a scenario and goals, and the simulator generates realistic user messages.

---

## Why Simulators?

Manually writing multi-turn test cases is tedious and limited:

```python
# Manual approach — only tests exact scripts:
case = EvalCase(conversation=[
    Invocation.simple("Book me a flight to Tokyo", "..."),
    Invocation.simple("Cheapest one please", "..."),
    Invocation.simple("Confirm booking", "..."),
])
```

With simulators, you describe intent and let an LLM improvise:

```python
# Simulator approach — tests natural conversation patterns:
scenario = ConversationScenario(
    description="User wants to book a cheap flight to Tokyo",
    starting_prompt="I need to fly to Tokyo next week",
    goals=["Find flights", "Compare prices", "Make booking"],
    max_turns=10,
)
```

---

## ConversationScenario

```python
class ConversationScenario(BaseModel):
    scenario_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    description: str              # Human-readable scenario description
    starting_prompt: str          # First user message
    conversation_plan: str = ""   # Detailed plan for the simulated user
    goals: list[str] = []         # What the user wants to achieve
    max_turns: int = 10           # Maximum conversation turns
    metadata: dict[str, Any] = {} # Extra data
```

### Fields Explained

| Field | Purpose | Example |
|-------|---------|---------|
| `description` | Overall scenario context | "Customer wants to return a product" |
| `starting_prompt` | First message sent to agent | "I'd like to return the shoes I bought" |
| `conversation_plan` | (Optional) Detailed instructions for the simulated user | "First ask about return policy, then provide order number" |
| `goals` | Success criteria as keywords | ["return_initiated", "refund_confirmed"] |
| `max_turns` | Safety limit | 10 |

---

## SimulationResult

```python
class SimulationResult(BaseModel):
    scenario_id: str
    turns: int                          # How many turns occurred
    conversation: list[dict[str, str]]  # Full conversation history
    goals_achieved: list[str]           # Which goals were met
    completed: bool                     # All goals met OR max turns reached
    error: str | None = None            # Error if simulation failed
    duration_seconds: float = 0.0
    metadata: dict[str, Any] = {}
```

---

## UserSimulator

```python
class UserSimulator:
    def __init__(
        self,
        compiled_graph: CompiledGraph,
        config: UserSimulatorConfig | None = None,
    ):
        self.graph = compiled_graph
        self.config = config or UserSimulatorConfig()
```

### The Simulation Loop: `run()`

```python
async def run(self, scenario: ConversationScenario) -> SimulationResult:
```

```
run(scenario)
       │
       ▼
  1. Send starting_prompt to agent
       │
       ▼
  2. Get agent response
       │
       ▼
  3. Check goals → any achieved?
       │
       ├── All goals met → completed=True, return
       │
       ├── Max turns reached → completed=True, return
       │
       └── Goals remaining → continue
              │
              ▼
  4. Generate next user message via LLM
       │
       ├── Context: scenario description + conversation history + remaining goals
       │
       └── Prompt: USER_RESPONSE_PROMPT template
       │
       ▼
  5. Send generated message to agent → Go to step 2
```

### Prompt Templates

**USER_SIMULATOR_PROMPT** — System prompt for the simulated user:
```
You are simulating a user in a conversation with an AI agent.

Scenario: {description}
Plan: {conversation_plan}
Remaining Goals: {remaining_goals}

Guidelines:
- Stay in character as described in the scenario
- Work towards achieving the remaining goals
- Be natural and conversational
- Don't reveal that you're a simulator
```

**USER_RESPONSE_PROMPT** — Turn-by-turn response generation:
```
Based on the conversation so far and the remaining goals,
generate the next user message.

Conversation History:
{conversation_history}

Remaining Goals: {remaining_goals}

Respond with ONLY the user's next message.
```

### Goal Checking

Goals are checked via **keyword matching** in the agent's response:

```python
def _check_goals(self, response: str, goals: list[str], achieved: list[str]) -> list[str]:
    """Check which goals are met based on keyword presence in response."""
    newly_achieved = []
    for goal in goals:
        if goal not in achieved:
            # Simple keyword matching (case-insensitive)
            if goal.lower() in response.lower():
                newly_achieved.append(goal)
    return newly_achieved
```

**Important limitation:** This is keyword matching, not semantic understanding. Goals should be written as words or phrases likely to appear in the agent's response.

### LLM Provider Fallback

Like `LLMJudgeCriterion`, the simulator uses the same fallback chain:

```
litellm.acompletion → openai.AsyncOpenAI → mock response
```

---

## BatchSimulator

```python
class BatchSimulator:
    def __init__(
        self,
        compiled_graph: CompiledGraph,
        scenarios: list[ConversationScenario],
        config: UserSimulatorConfig | None = None,
    ):
```

**Purpose:** Runs multiple scenarios sequentially or in parallel.

### Usage

```python
scenarios = [
    ConversationScenario(
        description="Flight booking",
        starting_prompt="I need a flight to Tokyo",
        goals=["search_flights", "book_flight"],
    ),
    ConversationScenario(
        description="Hotel search",
        starting_prompt="Find me a hotel in Paris",
        goals=["search_hotels", "show_prices"],
    ),
]

batch = BatchSimulator(
    compiled_graph=agent_graph,
    scenarios=scenarios,
    config=UserSimulatorConfig(model="gpt-4o", max_invocations=8),
)

results = await batch.run_batch()
# → list[SimulationResult]

# Summary statistics:
summary = batch.summary(results)
# → {
#     "total": 2,
#     "completed": 2,
#     "errors": 0,
#     "avg_turns": 5.5,
#     "goal_achievement_rate": 0.75,
# }
```

---

## Complete Simulation Example

```python
from agentflow.evaluation import (
    UserSimulator, BatchSimulator,
    ConversationScenario, UserSimulatorConfig,
)

# 1. Define scenario
scenario = ConversationScenario(
    scenario_id="booking_test_1",
    description="A customer wants to book a round-trip flight from NYC to Tokyo. "
                "They have a budget of $1500 and prefer direct flights.",
    starting_prompt="Hi, I'm looking for flights from New York to Tokyo for next month.",
    conversation_plan=(
        "1. Ask about available flights\n"
        "2. Ask about prices\n"
        "3. Request a specific flight\n"
        "4. Confirm the booking"
    ),
    goals=["flights_found", "price_shown", "booking_confirmed"],
    max_turns=15,
)

# 2. Configure simulator
config = UserSimulatorConfig(
    model="gpt-4o",
    max_invocations=15,
    temperature=0.7,
)

# 3. Run simulation
simulator = UserSimulator(compiled_graph=my_agent, config=config)
result = await simulator.run(scenario)

# 4. Analyze results
print(f"Turns: {result.turns}")
print(f"Goals achieved: {result.goals_achieved}")
print(f"Completed: {result.completed}")
print(f"Duration: {result.duration_seconds:.1f}s")

# 5. Review conversation
for msg in result.conversation:
    role = msg["role"]
    content = msg["content"][:100]
    print(f"  [{role}] {content}...")
```

---

## When to Use Simulators vs. Static Test Cases

| Approach | Best For | Pros | Cons |
|----------|----------|------|------|
| Static (`EvalCase`) | Regression testing, exact behavior | Deterministic, fast, no LLM cost | Limited coverage |
| Simulator | Exploratory testing, robustness | Natural patterns, edge cases | Non-deterministic, LLM cost |

**Best practice:** Use static test cases for core functionality, simulators for discovering edge cases.

---

## Next

Proceed to [11_builder_presets_quickeval.md](11_builder_presets_quickeval.md) for convenience APIs that make evaluation easier.
