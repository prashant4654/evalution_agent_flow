# New Module: `config/` — EvalConfig, CriterionConfig, MatchType, EvalPresets

## Purpose

The `config/` sub-package is the **single source of truth for all evaluation configuration**. It houses all Pydantic models that control how evaluations are run: which criteria to enable, what thresholds to use, how trajectories should be matched, and how LLM judges should be invoked.

---

## Files

| File | Responsibility |
|---|---|
| `eval_config.py` | `EvalConfig`, `CriterionConfig`, `MatchType`, `Rubric`, `UserSimulatorConfig` |
| `presets.py` | `EvalPresets` — factory methods for common `EvalConfig` patterns |
| `__init__.py` | Re-exports all public config symbols |

---

## Workflow: How Configuration Flows

```
User Code
    │
    ├─ EvalConfig(criteria={"my_criterion": CriterionConfig(threshold=0.8)})
    │   └─ or: EvalConfig.default()
    │   └─ or: EvalPresets.response_quality()
    │
    ▼
AgentEvaluator(graph, config=eval_config)
    │
    └─ _build_criteria()
            │
            ├─ For each name/config in eval_config.criteria:
            │       └─ _create_criterion(name, criterion_config)
            │               └─ returns a BaseCriterion subclass instance
            │                  with criterion_config injected into it
            │
            └─ returns list[BaseCriterion]
```

The `EvalConfig` is consumed once at `AgentEvaluator.__init__()` to construct the list of live criterion objects. After that, each `CriterionConfig` travels inside its criterion and is read at evaluation time for threshold, judge model, num_samples, etc.

---

## `eval_config.py` — Key Components

### `MatchType` Enum

```python
class MatchType(str, Enum):
    EXACT    = "EXACT"     # all tools, exact args, exact order
    IN_ORDER = "IN_ORDER"  # expected tools must appear in order, extras OK
    ANY_ORDER = "ANY_ORDER" # expected tools must all appear, order doesn't matter
```

Controls how `TrajectoryMatchCriterion` compares the actual tool call sequence to the expected sequence. The three modes cover strict regression testing (EXACT), ordered-but-flexible checking (IN_ORDER), and presence-only checking (ANY_ORDER).

### `Rubric` Model

```python
class Rubric(BaseModel):
    rubric_id: str       # unique name for this rubric
    content: str         # the instruction given to the LLM judge
    weight: float = 1.0  # relative weight in aggregate scoring
```

Rubrics allow users to express domain-specific quality criteria in natural language, which are then evaluated by an LLM. Example:

```python
Rubric(rubric_id="cites_sources", content="The response must cite its sources", weight=2.0)
```

### `CriterionConfig` Convenience Constructors

```python
CriterionConfig.trajectory(threshold=1.0, match_type=MatchType.EXACT)
CriterionConfig.response_match(threshold=0.7)
CriterionConfig.llm_judge(threshold=0.8, judge_model="gemini/gemini-2.5-flash")
```

These named constructors express intent in code far more clearly than bare `CriterionConfig(threshold=0.8, match_type=MatchType.EXACT, check_args=False)`, especially for multi-criteria configs.

### `EvalConfig.default()`

```python
@classmethod
def default(cls) -> EvalConfig:
    return cls(criteria={
        "response_match": CriterionConfig(threshold=0.7),
    })
```

Provides a sensible starting point — response-only matching with a moderate threshold. Used when no config is passed to `AgentEvaluator`.

### `UserSimulatorConfig`

```python
class UserSimulatorConfig(BaseModel):
    simulator_model: str = "gemini/gemini-2.5-flash"
    max_turns: int = 5
    system_prompt: str | None = None
```

Configuration for `UserSimulator` multi-turn conversations. Lives in `config/` because it is purely declarative data used to parameterize the simulator.

---

## `presets.py` — EvalPresets

`EvalPresets` is a collection of static factory methods that bundle common criterion combinations into a single named preset. Available presets:

| Method | Criteria included | Use case |
|---|---|---|
| `response_quality()` | `response_match` + optional `llm_judge` | General response quality check |
| `tool_usage()` | `trajectory_match` | Validate correct tool selection |
| `conversation_flow()` | `response_match` + `trajectory_match` | Multi-turn flow check |
| `quick_check()` | `response_match` (threshold=0.5) | Fast sanity check |
| `comprehensive()` | All three + optional `llm_judge` | Full regression suite |
| `combine(*configs)` | Merges multiple `EvalConfig` instances | Build custom combinations |
| `custom(...)` | Build from individual thresholds | Fine-grained control |

### Why presets are in `config/` not at top level

In the old code, `presets.py` was at `evaluation/presets.py` and `eval_config.py` was at `evaluation/eval_config.py`. They were at the same level as `evaluator.py`, `reporters/`, and `criteria/`. The boundary was invisible. Moving both into `config/` makes the dependency direction explicit: everything can import from `config/`, but `config/` imports nothing from execution or criteria.

---

## Reasons for Change vs. Main Branch

| Before (main) | After (refactor) |
|---|---|
| `evaluation/eval_config.py` — flat | `evaluation/config/eval_config.py` — sub-package |
| `evaluation/presets.py` — flat | `evaluation/config/presets.py` — grouped with config |
| Default judge model: `gpt-4o-mini` | Default judge model: `gemini/gemini-2.5-flash` |
| No convenience constructors on `CriterionConfig` | `CriterionConfig.trajectory()`, `.response_match()`, `.llm_judge()` factory methods |
| `check_args` default: `True` | `check_args` default: `False` (safer default — avoids false negatives on arg differences) |

---

## Impact

- **Discoverability**: All configuration concerns are in one place. New contributors immediately know where to look.
- **Import safety**: `config/` imports only standard library and Pydantic. No circular risks.
- **Extensibility**: Adding a new config field (e.g., `timeout_seconds`) only requires editing `CriterionConfig` in one file.
- **Default model change**: Switching the default LLM judge from `gpt-4o-mini` to `gemini/gemini-2.5-flash` reflects updated performance and cost requirements.
