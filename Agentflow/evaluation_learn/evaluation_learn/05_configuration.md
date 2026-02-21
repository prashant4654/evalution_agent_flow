# 05 — Configuration: EvalConfig, CriterionConfig, and Presets

**Source file:** `agentflow/evaluation/eval_config.py` (~285 lines)

This file defines **how** evaluations are configured — which criteria to use, what thresholds to apply, what judge models to use, and how to run the evaluation.

---

## Configuration Hierarchy

```
EvalConfig                           # Master configuration
  ├── criteria: dict[str, CriterionConfig]   # Per-criterion settings
  ├── user_simulator_config: UserSimulatorConfig | None
  ├── parallel: bool
  ├── max_concurrency: int
  ├── timeout: float
  ├── verbose: bool
  └── mock_mode: bool
```

---

## MatchType (Enum)

```python
class MatchType(str, Enum):
    EXACT = "EXACT"           # Same tools, same order, same count
    IN_ORDER = "IN_ORDER"     # Expected sequence preserved, extras ok
    ANY_ORDER = "ANY_ORDER"   # All expected tools present, any order
```

**Purpose:** Controls how `TrajectoryMatchCriterion` compares actual vs. expected tool calls. See [02_concepts_background.md](02_concepts_background.md) for detailed examples.

---

## Rubric

```python
class Rubric(BaseModel):
    rubric_id: str       # e.g., "helpfulness"
    content: str         # e.g., "Response should directly address the user's question"
    weight: float = 1.0  # Importance relative to other rubrics
```

**Purpose:** Defines a custom quality criterion for `RubricBasedCriterion`. Each rubric is a text description of what "good" looks like.

### Factory Method

```python
rubric = Rubric.create(
    rubric_id="helpfulness",
    content="The response should directly address the user's question with actionable information",
    weight=1.5,  # This rubric counts 1.5x
)
```

### Example: Multiple Rubrics

```python
rubrics = [
    Rubric.create("accuracy", "All facts should be verifiable and correct"),
    Rubric.create("completeness", "The response should cover all aspects of the question"),
    Rubric.create("clarity", "The response should be easy to understand", weight=0.5),
]
```

---

## CriterionConfig

```python
class CriterionConfig(BaseModel):
    threshold: float = 0.8           # Minimum score to pass (0.0-1.0)
    match_type: MatchType = MatchType.EXACT   # Trajectory matching mode
    judge_model: str = "gpt-4o-mini" # LLM model for judge criteria
    num_samples: int = 3             # Majority voting samples
    rubrics: list[Rubric] = []       # Custom rubrics
    check_args: bool = True          # Check tool arguments
    enabled: bool = True             # Whether criterion is active
```

**Purpose:** Settings for a single criterion. Different criteria use different subsets of these fields.

### Which Fields Matter for Which Criteria?

| Field | ResponseMatch | TrajectoryMatch | LLMJudge | RubricBased | Hallucination | Safety |
|-------|:---:|:---:|:---:|:---:|:---:|:---:|
| `threshold` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `match_type` | — | ✓ | — | — | — | — |
| `judge_model` | — | — | ✓ | ✓ | ✓ | ✓ |
| `num_samples` | — | — | ✓ | ✓ | ✓ | ✓ |
| `rubrics` | — | — | — | ✓ | — | — |
| `check_args` | — | ✓ | — | — | — | — |
| `enabled` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

### Factory Methods

```python
# Trajectory matching:
config = CriterionConfig.trajectory(
    threshold=1.0,
    match_type=MatchType.EXACT,
    check_args=True,
)

# Response matching (ROUGE-1):
config = CriterionConfig.response_match(threshold=0.7)

# LLM-as-Judge:
config = CriterionConfig.llm_judge(
    threshold=0.8,
    judge_model="gpt-4o-mini",
    num_samples=3,
)

# Rubric-based:
config = CriterionConfig.rubric_based(
    rubrics=[Rubric.create("quality", "Must be helpful")],
    threshold=0.8,
    judge_model="gpt-4o-mini",
)
```

---

## UserSimulatorConfig

```python
class UserSimulatorConfig(BaseModel):
    model: str = "gpt-4o"               # LLM for user simulation
    max_invocations: int = 10            # Max conversation turns
    temperature: float = 0.7            # Generation temperature
    thinking_enabled: bool = False       # Enable reasoning mode
    thinking_budget: int = 10240         # Token budget for thinking
```

**Purpose:** Configuration for the `UserSimulator` (see [10_simulators.md](10_simulators.md)).

---

## EvalConfig — The Master Configuration

```python
class EvalConfig(BaseModel):
    criteria: dict[str, CriterionConfig] = {}   # Criterion name → settings
    user_simulator_config: UserSimulatorConfig | None = None
    parallel: bool = False              # Run cases in parallel
    max_concurrency: int = 4            # Max concurrent evaluations
    timeout: float = 300.0              # Timeout per case (seconds)
    verbose: bool = False               # Detailed logging
    mock_mode: bool = False             # Skip actual execution
```

### The `criteria` Dictionary

The `criteria` dictionary maps **criterion names** to their **configurations**. The name determines which criterion class is instantiated:

```python
config = EvalConfig(
    criteria={
        "response_match_score": CriterionConfig(threshold=0.8),          # → ResponseMatchCriterion
        "tool_trajectory_avg_score": CriterionConfig(threshold=1.0),     # → TrajectoryMatchCriterion
        "final_response_match_v2": CriterionConfig(judge_model="gpt-4"), # → LLMJudgeCriterion
    }
)
```

### Name → Class Mapping

Each criterion has two accepted names (legacy + short alias):

| Config Key (Legacy) | Config Key (Short) | Criterion Class |
|---------------------|-------------------|-----------------|
| `tool_trajectory_avg_score` | `trajectory_match` | `TrajectoryMatchCriterion` |
| `response_match_score` | `response_match` | `ResponseMatchCriterion` |
| `final_response_match_v2` | `llm_judge` | `LLMJudgeCriterion` |
| `rubric_based_final_response_quality_v1` | `rubric_based` | `RubricBasedCriterion` |

**Important:** If you use a name not in this mapping, the evaluator logs a warning and skips it.

### Preset Factory Methods

```python
# Default: trajectory (EXACT, 1.0) + response (ROUGE, 0.8)
config = EvalConfig.default()

# Strict: trajectory (EXACT, 1.0) + response (0.9) + LLM judge (0.9, 5 samples)
config = EvalConfig.strict()

# Relaxed: trajectory (IN_ORDER, 0.8, no args) + response (0.6)
config = EvalConfig.relaxed()
```

#### What Each Preset Contains

**`EvalConfig.default()`:**
```python
{
    "tool_trajectory_avg_score": CriterionConfig(threshold=1.0, match_type=MatchType.EXACT),
    "response_match_score": CriterionConfig(threshold=0.8),
}
```

**`EvalConfig.strict()`:**
```python
{
    "tool_trajectory_avg_score": CriterionConfig(threshold=1.0, match_type=MatchType.EXACT, check_args=True),
    "response_match_score": CriterionConfig(threshold=0.9),
    "final_response_match_v2": CriterionConfig(threshold=0.9, num_samples=5),
}
```

**`EvalConfig.relaxed()`:**
```python
{
    "tool_trajectory_avg_score": CriterionConfig(threshold=0.8, match_type=MatchType.IN_ORDER, check_args=False),
    "response_match_score": CriterionConfig(threshold=0.6),
}
```

### Mutation Methods

```python
# Enable a criterion:
config.enable_criterion("llm_judge", CriterionConfig.llm_judge(threshold=0.8))

# Disable a criterion:
config.disable_criterion("response_match_score")  # Sets enabled=False

# Add rubrics (returns a new config):
new_config = config.with_rubrics([
    Rubric.create("helpfulness", "Response must be helpful"),
])
```

### File I/O

```python
# Save config:
config.to_file("eval_config.json")

# Load config:
config = EvalConfig.from_file("eval_config.json")
```

---

## Summary: Configuration Flow

```
User chooses a config approach:
  │
  ├──► EvalConfig.default()          Factory preset
  ├──► EvalConfig.strict()           Factory preset
  ├──► EvalConfig.relaxed()          Factory preset
  ├──► EvalPresets.response_quality() Preset class (see 11_builder_presets_quickeval.md)
  ├──► EvalConfig.from_file("...")    Load from JSON
  └──► EvalConfig(criteria={...})     Manual construction
  │
  ▼
EvalConfig                           Master config object
  │
  ├── criteria["response_match_score"] → CriterionConfig(threshold=0.8)
  ├── criteria["trajectory_match"]     → CriterionConfig(threshold=1.0, match_type=EXACT)
  └── criteria["llm_judge"]            → CriterionConfig(threshold=0.8, judge_model="gpt-4o-mini")
  │
  ▼
AgentEvaluator._build_criteria()     Converts to criterion instances
  │
  ├── ResponseMatchCriterion(config=CriterionConfig(threshold=0.8))
  ├── TrajectoryMatchCriterion(config=CriterionConfig(threshold=1.0, ...))
  └── LLMJudgeCriterion(config=CriterionConfig(threshold=0.8, ...))
```

---

## Next

Now that you understand configuration, proceed to [06_results_and_reporting.md](06_results_and_reporting.md) to learn about evaluation outputs.
