# 13 — Data Flow: Step-by-Step Execution Traces

This document traces the complete data flow through the evaluation system for different scenarios. Follow these flows to understand exactly what happens when you run an evaluation.

---

## Flow 1: Single-Turn Evaluation with Tool Usage

**Scenario:** Agent should look up weather and respond.

### Step 1 — Input

```python
eval_set = EvalSet(eval_cases=[
    EvalCase.single_turn(
        eval_id="weather_1",
        user_query="Weather in Tokyo?",
        expected_response="Sunny, 25°C",
        expected_tools=[ToolCall(name="get_weather", args={"city": "Tokyo"})],
    ),
])
config = EvalConfig.default()
# → criteria: {response_match_score: 0.8, tool_trajectory_avg_score: 1.0}
```

### Step 2 — Evaluator Setup

```
AgentEvaluator.__init__(eval_set, config)
       │
       ▼
evaluate(compiled_graph)
       │
       ▼
_build_criteria()
       ├── "response_match_score"     → ResponseMatchCriterion(threshold=0.8)
       └── "tool_trajectory_avg_score" → TrajectoryMatchCriterion(threshold=1.0, EXACT)
```

### Step 3 — Case Execution

```
_evaluate_case(graph, case, criteria)
       │
       ▼
  Create TrajectoryCollector
  Register collector.on_event as callback
       │
       ▼
  Build input message:
    Message.text_message(role="user", content="Weather in Tokyo?")
       │
       ▼
  graph.ainvoke(state={context: [user_msg]}, config={thread_id: uuid})
       │
       ▼
  Graph execution emits events:
    ┌─────────────────────────────────────────────┐
    │ Event: NODE_EXECUTION, name="agent", started │
    │   → collector: trajectory.append(Step.node("agent"))
    │   → collector: node_visits.append("agent")
    │
    │ Event: TOOL_EXECUTION, name="get_weather",  │
    │        args={"city":"Tokyo"}, started         │
    │   → collector: trajectory.append(Step.tool("get_weather",...))
    │   → collector: tool_calls.append(ToolCall("get_weather",...))
    │
    │ Event: TOOL_EXECUTION, name="get_weather",  │
    │        result="Sunny, 25°C", completed        │
    │   → collector: update tool_calls[0].result
    │
    │ Event: NODE_EXECUTION, name="agent", completed│
    │   → collector: messages.append(final_message)
    └─────────────────────────────────────────────┘
       │
       ▼
  Extract actual_response from result:
    "It's sunny and 25 degrees Celsius in Tokyo today"
```

### Step 4 — Criterion Scoring

```
  For each criterion:
       │
       ├── ResponseMatchCriterion.evaluate_sync()
       │     Expected: "Sunny, 25°C"
       │     Actual:   "It's sunny and 25 degrees Celsius in Tokyo today"
       │     Tokenize → overlap → ROUGE-1 F1
       │       expected_tokens: {sunny, 25°c}
       │       actual_tokens:   {it's, sunny, and, 25, degrees, celsius, in, tokyo, today}
       │       overlap: {sunny}  →  1 match
       │       precision: 1/9 = 0.11
       │       recall: 1/2 = 0.50  (note: "25°c" ≠ "25")
       │       F1: 0.18
       │     Result: CriterionResult(score=0.18, passed=False, threshold=0.8)
       │
       └── TrajectoryMatchCriterion.evaluate_sync()
             Expected: [ToolCall("get_weather", {"city": "Tokyo"})]
             Actual:   [ToolCall("get_weather", {"city": "Tokyo"})]
             _exact_match: 1/1 = 1.0
             Result: CriterionResult(score=1.0, passed=True, threshold=1.0)
```

### Step 5 — Result Assembly

```
EvalCaseResult(
    eval_id="weather_1",
    passed=False,           # Not all criteria passed
    criterion_results=[
        CriterionResult("response_match_score", 0.18, passed=False),
        CriterionResult("tool_trajectory_avg_score", 1.0, passed=True),
    ],
    actual_trajectory=[Step.node("agent"), Step.tool("get_weather",...)],
    actual_tool_calls=[ToolCall("get_weather",{"city":"Tokyo"}, result="Sunny,25°C")],
    actual_response="It's sunny and 25 degrees Celsius in Tokyo today",
    duration_seconds=1.23,
)
```

**Lesson:** The low ROUGE score here illustrates why ROUGE alone may not be sufficient — the response is semantically correct but uses different words. This is where `LLMJudgeCriterion` adds value.

---

## Flow 2: Multi-Turn Conversation

**Scenario:** Two-turn conversation with shared state.

```python
case = EvalCase(
    eval_id="multi_1",
    conversation=[
        Invocation.simple("Hello!", "Hi! How can I help?"),
        Invocation.simple("Weather in Tokyo?", "Sunny, 25°C"),
    ],
)
```

### Execution Timeline

```
Turn 1:
  graph.ainvoke(
    state={context: [user("Hello!")]},
    config={thread_id: "abc-123"},    # Same thread for all turns
  )
  → Collector captures: [Step.node("agent")]
  → Actual response: "Hi there! How can I help you today?"

Turn 2:
  graph.ainvoke(
    state={context: [user("Weather in Tokyo?")]},
    config={thread_id: "abc-123"},    # Same thread — graph has memory
  )
  → Collector captures: [Step.node("agent"), Step.tool("get_weather",...), ...]
  → Actual response: "It's sunny and 25°C in Tokyo"

Scoring uses data from ALL turns:
  → collector.trajectory has steps from both turns
  → collector.tool_calls has tools from both turns
  → actual_response = last turn's response
```

---

## Flow 3: LLM Judge Evaluation

**Scenario:** Using LLM-as-Judge for semantic evaluation.

```python
config = EvalConfig(criteria={
    "llm_judge": CriterionConfig.llm_judge(
        threshold=0.8,
        judge_model="gpt-4o-mini",
        num_samples=3,
    ),
})
```

### LLM Judge Scoring Flow

```
LLMJudgeCriterion.evaluate()
       │
       ▼
  Build prompt from SEMANTIC_MATCH_PROMPT:
    "Expected: Sunny, 25°C"
    "Actual: It's sunny and 25 degrees Celsius"
       │
       ▼
  Run LLM num_samples=3 times:
    ┌──────────────────────────────┐
    │ Sample 1: LLM returns "0.9" │
    │ Sample 2: LLM returns "0.85"│
    │ Sample 3: LLM returns "0.88"│
    └──────────────────────────────┘
       │
       ▼
  Parse scores: [0.9, 0.85, 0.88]
  Average: (0.9 + 0.85 + 0.88) / 3 = 0.877
       │
       ▼
  CriterionResult(
    criterion="final_response_match_v2",
    score=0.877,
    passed=True,         # 0.877 >= 0.8
    threshold=0.8,
    details={
        "individual_scores": [0.9, 0.85, 0.88],
        "samples": 3,
        "judge_model": "gpt-4o-mini",
        "reasonings": ["...", "...", "..."],
    },
  )
```

---

## Flow 4: Simulation-Based Testing

**Scenario:** LLM simulates user behavior.

```
ConversationScenario
  description: "User wants weather info"
  starting_prompt: "I need weather info"
  goals: ["weather_found", "satisfied"]
       │
       ▼
UserSimulator.run(scenario)
       │
       ▼
  Turn 1:
    User (scenario): "I need weather info"
    → graph.ainvoke(user_msg) → Agent: "Sure! Which city?"
    → Check goals: "weather_found" not in response ❌
       │
       ▼
  Turn 2:
    → Generate next user msg via LLM:
      Prompt: "Scenario: want weather. History: [...]. Goals remaining: [weather_found, satisfied]"
      → LLM generates: "Can you check Tokyo please?"
    → graph.ainvoke(user_msg) → Agent: "Tokyo weather_found: sunny, 25°C!"
    → Check goals: "weather_found" in response ✓
       │
       ▼
  Turn 3:
    → Generate: "That's exactly what I needed, I'm satisfied"
    → graph.ainvoke(user_msg) → Agent: "Glad I could help!"
    → Check goals: "satisfied" in response ✓
       │
       ▼
  All goals achieved → return SimulationResult(
    turns=3,
    goals_achieved=["weather_found", "satisfied"],
    completed=True,
    conversation=[
      {role: "user", content: "I need weather info"},
      {role: "assistant", content: "Sure! Which city?"},
      {role: "user", content: "Can you check Tokyo please?"},
      {role: "assistant", content: "Tokyo weather_found: sunny, 25°C!"},
      {role: "user", content: "That's exactly what I needed, I'm satisfied"},
      {role: "assistant", content: "Glad I could help!"},
    ],
  )
```

---

## Flow 5: Complete QuickEval Pipeline

**Scenario:** One-liner evaluation.

```python
report = await QuickEval.check(
    graph=compiled_graph,
    user_query="Weather in Tokyo?",
    expected_response="Sunny, 25°C",
)
```

### Expansion

```
QuickEval.check()
       │
       ├── 1. Create EvalCase.single_turn("Weather in Tokyo?", "Sunny, 25°C")
       ├── 2. Wrap in EvalSet(eval_cases=[case])
       ├── 3. Use EvalConfig.default()
       ├── 4. Create AgentEvaluator(eval_set, config)
       ├── 5. await evaluator.evaluate(graph)
       │         │
       │         ├── _build_criteria()
       │         │     ├── ResponseMatchCriterion
       │         │     └── TrajectoryMatchCriterion
       │         │
       │         ├── _evaluate_case()
       │         │     ├── TrajectoryCollector → register callback
       │         │     ├── graph.ainvoke()
       │         │     ├── Score criteria
       │         │     └── EvalCaseResult
       │         │
       │         └── EvalReport.create()
       │
       └── 6. Return EvalReport
```

---

## Data Type Transformations

```
User Input                    Internal Representation              Output
─────────────────────────    ──────────────────────────────    ────────────────
user_query (str)         →   MessageContent.user(query)    →   (used for invoke)
expected_response (str)  →   MessageContent.assistant(resp) →   (used for scoring)
expected_tools (list)    →   [ToolCall(...)]               →   (used for matching)

Graph Execution              Collector Processing               Criterion Input
─────────────────────────    ──────────────────────────────    ────────────────
Event(NODE_EXECUTION)    →   TrajectoryStep.node(name)     →   actual_trajectory
Event(TOOL_EXECUTION)    →   ToolCall(name, args, result)  →   actual_tool_calls
Result messages          →   str (extracted text)          →   actual_response
```

---

## Next

Proceed to [14_extension_points.md](14_extension_points.md) to learn how to extend the framework.
