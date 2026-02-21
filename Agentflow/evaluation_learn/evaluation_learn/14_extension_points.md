# 14 — Extension Points: Building Custom Components

The evaluation framework is designed to be extended. This document shows how to create your own criteria, reporters, presets, and simulators.

---

## 1. Custom Criterion — Sync (No LLM)

If your criterion doesn't need to call an LLM, extend `SyncCriterion`:

```python
from agentflow.evaluation.criteria.base import SyncCriterion
from agentflow.evaluation import CriterionResult, CriterionConfig, EvalCase, TrajectoryStep, ToolCall


class ResponseLengthCriterion(SyncCriterion):
    """Checks that the response is between min_length and max_length characters."""

    name = "response_length"

    def __init__(self, config: CriterionConfig, min_length: int = 10, max_length: int = 500):
        super().__init__(config=config)
        self.min_length = min_length
        self.max_length = max_length

    def evaluate_sync(
        self,
        eval_case: EvalCase,
        actual_response: str,
        actual_trajectory: list[TrajectoryStep],
        actual_tool_calls: list[ToolCall],
    ) -> CriterionResult:
        length = len(actual_response)

        if length < self.min_length:
            score = length / self.min_length
        elif length > self.max_length:
            score = max(0.0, 1.0 - (length - self.max_length) / self.max_length)
        else:
            score = 1.0

        return CriterionResult(
            criterion=self.name,
            score=score,
            passed=score >= self.config.threshold,
            threshold=self.config.threshold,
            details={
                "length": length,
                "min_length": self.min_length,
                "max_length": self.max_length,
            },
        )
```

### Key Points:
- Override `evaluate_sync()` (not `evaluate()`)
- Set `name` as a class attribute — this is how it appears in reports
- Always return a `CriterionResult` (never raise exceptions)
- Use `self.config.threshold` for the pass/fail threshold
- Put debugging data in `details`

---

## 2. Custom Criterion — Async (With LLM)

If your criterion needs LLM calls, extend `BaseCriterion` directly:

```python
from agentflow.evaluation.criteria.base import BaseCriterion

class ToneCriterion(BaseCriterion):
    """Evaluates whether the response matches a desired tone (formal, casual, etc.)."""

    name = "tone_match"

    def __init__(self, config: CriterionConfig, desired_tone: str = "professional"):
        super().__init__(config=config)
        self.desired_tone = desired_tone

    async def evaluate(
        self,
        eval_case: EvalCase,
        actual_response: str,
        actual_trajectory: list[TrajectoryStep],
        actual_tool_calls: list[ToolCall],
    ) -> CriterionResult:
        try:
            score = await self._judge_tone(actual_response)
            return CriterionResult(
                criterion=self.name,
                score=score,
                passed=score >= self.config.threshold,
                threshold=self.config.threshold,
                details={"desired_tone": self.desired_tone},
            )
        except Exception as e:
            return CriterionResult.failure(
                criterion=self.name,
                error=str(e),
            )

    async def _judge_tone(self, response: str) -> float:
        """Call LLM to evaluate tone."""
        prompt = f"""Rate how well this response matches a {self.desired_tone} tone.
Response: {response}
Score (0.0-1.0):"""

        # Use litellm/openai fallback (same pattern as LLMJudgeCriterion)
        try:
            import litellm
            result = await litellm.acompletion(
                model=self.config.judge_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
            )
            import re
            match = re.search(r"(\d+\.?\d*)", result.choices[0].message.content)
            return min(max(float(match.group(1)), 0.0), 1.0) if match else 0.5
        except ImportError:
            return 0.5  # Mock fallback
```

### Key Points:
- Override `evaluate()` (async)
- Wrap errors with try/except → `CriterionResult.failure()`
- Use `self.config.judge_model` for the LLM model
- Handle the import fallback chain for flexibility

---

## 3. Registering Custom Criteria with AgentEvaluator

The evaluator uses an internal registry. To use custom criteria, you have two approaches:

### Approach A: Manual Evaluation Loop

```python
from agentflow.evaluation import AgentEvaluator, EvalConfig, CriterionConfig

# Create custom criterion instances
length_criterion = ResponseLengthCriterion(
    config=CriterionConfig(threshold=0.8),
    min_length=20,
    max_length=300,
)
tone_criterion = ToneCriterion(
    config=CriterionConfig(threshold=0.7, judge_model="gpt-4o-mini"),
    desired_tone="professional",
)

# Use AgentEvaluator but inject custom criteria
evaluator = AgentEvaluator(eval_set=eval_set, config=EvalConfig.default())

# Override the built criteria
evaluator._criteria_override = [length_criterion, tone_criterion]
report = await evaluator.evaluate(graph)
```

### Approach B: Subclass AgentEvaluator

```python
class CustomEvaluator(AgentEvaluator):
    def _build_criteria(self):
        # Start with standard criteria
        criteria = super()._build_criteria()

        # Add custom ones
        criteria.append(ResponseLengthCriterion(
            config=CriterionConfig(threshold=0.8),
            min_length=20,
        ))

        return criteria
```

---

## 4. Custom Reporter

```python
from agentflow.evaluation import EvalReport

class CSVReporter:
    """Export evaluation results as CSV."""

    def __init__(self, include_details: bool = False):
        self.include_details = include_details

    def to_csv(self, report: EvalReport) -> str:
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)

        # Header
        header = ["eval_id", "name", "passed", "duration_s"]
        # Add criterion columns
        criterion_names = set()
        for result in report.results:
            for cr in result.criterion_results:
                criterion_names.add(cr.criterion)
        header.extend(sorted(criterion_names))
        writer.writerow(header)

        # Rows
        for result in report.results:
            row = [
                result.eval_id,
                result.name,
                result.passed,
                f"{result.duration_seconds:.2f}",
            ]
            scores = {cr.criterion: cr.score for cr in result.criterion_results}
            for cname in sorted(criterion_names):
                row.append(f"{scores.get(cname, 'N/A')}")
            writer.writerow(row)

        return output.getvalue()

    def save(self, report: EvalReport, path: str):
        with open(path, "w") as f:
            f.write(self.to_csv(report))

    @classmethod
    def quick_save(cls, report: EvalReport, path: str):
        cls().save(report, path)
```

### Usage:

```python
CSVReporter.quick_save(report, "results/eval.csv")
```

---

## 5. Custom Preset

```python
from agentflow.evaluation import EvalConfig, CriterionConfig, MatchType, Rubric

class MyPresets:
    @staticmethod
    def customer_support() -> EvalConfig:
        """Preset for customer support agents."""
        return EvalConfig(
            criteria={
                "response_match": CriterionConfig(threshold=0.6),  # Relaxed ROUGE
                "llm_judge": CriterionConfig(
                    threshold=0.85,
                    judge_model="gpt-4o-mini",
                    num_samples=3,
                ),
                "rubric_based": CriterionConfig.rubric_based(
                    rubrics=[
                        Rubric.create("empathy", "Shows understanding of customer's problem"),
                        Rubric.create("solution", "Provides a clear solution or next steps"),
                        Rubric.create("professionalism", "Maintains professional tone"),
                    ],
                    threshold=0.8,
                ),
            },
            timeout=60.0,
        )

    @staticmethod
    def code_assistant() -> EvalConfig:
        """Preset for coding assistants."""
        return EvalConfig(
            criteria={
                "trajectory_match": CriterionConfig.trajectory(
                    threshold=1.0,
                    match_type=MatchType.IN_ORDER,
                    check_args=False,  # Tool names matter, exact args less so
                ),
                "llm_judge": CriterionConfig.llm_judge(
                    threshold=0.8,
                    judge_model="gpt-4o",  # Use stronger model for code eval
                    num_samples=5,
                ),
            },
        )
```

---

## 6. Custom Simulator Goal Checker

The built-in goal checker uses keyword matching. You can override it:

```python
from agentflow.evaluation.simulators.user_simulator import UserSimulator


class SemanticGoalSimulator(UserSimulator):
    """Uses LLM to check if goals are semantically achieved."""

    async def _check_goals_semantic(
        self,
        response: str,
        goals: list[str],
        achieved: list[str],
    ) -> list[str]:
        newly_achieved = []
        for goal in goals:
            if goal in achieved:
                continue

            prompt = f"""Does this response indicate that the goal "{goal}" has been achieved?
Response: {response}
Answer YES or NO only."""

            try:
                import litellm
                result = await litellm.acompletion(
                    model=self.config.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.0,
                )
                answer = result.choices[0].message.content.strip().upper()
                if answer.startswith("YES"):
                    newly_achieved.append(goal)
            except Exception:
                pass

        return newly_achieved
```

---

## Extension Checklist

When building a custom component:

| Step | Criterion | Reporter | Preset | Simulator |
|------|:---------:|:--------:|:------:|:---------:|
| Extend base class | `BaseCriterion`/`SyncCriterion` | (none) | (none) | `UserSimulator` |
| Set `name` attribute | ✓ | — | — | — |
| Return proper result | `CriterionResult` | string/file | `EvalConfig` | `SimulationResult` |
| Handle errors | try/except → `.failure()` | try/except | — | try/except |
| Add to registry | via subclass/override | N/A | N/A | N/A |
| Write tests | ✓ | ✓ | ✓ | ✓ |

---

## Next

Proceed to [15_learning_plan.md](15_learning_plan.md) for a phased learning progression with exercises.
