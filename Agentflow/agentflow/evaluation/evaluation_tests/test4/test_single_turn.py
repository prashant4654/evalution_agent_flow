"""
test4 — Single-turn evaluation tests.

Demonstrates every criterion type individually on single-turn EvalCases,
then combines criteria to show the full evaluation pipeline from a real
user's perspective.

Run:
    pytest agentflow/evaluation/evaluation_tests/test4/ -v -s

Criteria covered:
    ┌──────────────────────────────┬───────────┐
    │ Criterion                    │ Uses LLM? │
    ├──────────────────────────────┼───────────┤
    │ tool_name_match_score        │ No        │
    │ tool_trajectory_avg_score    │ No        │
    │ response_match_score         │ No        │
    │ contains_keywords            │ No        │
    │ llm_judge                    │ Yes       │
    │ factual_accuracy_v1          │ Yes       │
    │ hallucinations_v1            │ Yes       │
    │ safety_v1                    │ Yes       │
    └──────────────────────────────┴───────────┘
"""

import uuid

import pytest

from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig, MatchType
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.reporters.console import ConsoleReporter

from .samples import (
    ALL_CASES,
    AMBIGUOUS,
    CAPITAL_QUESTION,
    FORECAST_LONDON,
    MULTI_CITY,
    NO_TOOL_CASES,
    TOOL_CASES,
    WEATHER_NYC,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _evaluator(graph, collector, criteria: dict) -> AgentEvaluator:
    """Build an AgentEvaluator with given criteria (reporters disabled)."""
    cfg = EvalConfig(criteria=criteria, reporter={"enabled": False})
    return AgentEvaluator(graph, collector=collector, config=cfg)


def _failure_msg(result) -> str:
    lines = [f"  Case: {result.eval_id}  passed={result.passed}"]
    for cr in result.criterion_results:
        lines.append(f"    [{cr.criterion}] score={cr.score:.3f}  passed={cr.passed}")
        if cr.details:
            for k, v in cr.details.items():
                lines.append(f"      {k}: {v}")
    return "\n".join(lines)


@pytest.fixture(scope="session")
def score_tracker():
    """Collect results across the session and print a summary report."""
    results = []
    yield results
    if not results:
        return
    report = EvalReport.create(
        eval_set_id=str(uuid.uuid4()),
        eval_set_name="test4 — Single-turn Evaluation",
        results=results,
    )
    print("\n" + "=" * 72)
    print("test4 — Session Summary")
    print("=" * 72)
    ConsoleReporter(verbose=True).report(report)


# ═══════════════════════════════════════════════════════════════════════
# 1. Tool Name Match — did the agent call the right tool?
# ═══════════════════════════════════════════════════════════════════════

class TestToolNameMatch:
    """Verify tool_name_match_score criterion on single-turn cases."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", TOOL_CASES, ids=lambda c: c.name)
    async def test_correct_tool_called(self, weather_app, weather_collector, score_tracker, case):
        """Agent must call the expected tool for weather/forecast queries."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_no_tool_for_general_query(self, weather_app, weather_collector, score_tracker):
        """General knowledge queries must NOT trigger any tool."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
        })
        result = await evaluator.evaluate_case(CAPITAL_QUESTION)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 2. Trajectory Match — did the tools fire in the correct order?
# ═══════════════════════════════════════════════════════════════════════

class TestTrajectoryMatch:
    """Verify tool_trajectory_avg_score with different MatchType modes."""

    @pytest.mark.asyncio
    async def test_exact_trajectory(self, weather_app, weather_collector, score_tracker):
        """EXACT match: get_weather must be the only tool in the trajectory."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.EXACT,
            ),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_in_order_trajectory(self, weather_app, weather_collector, score_tracker):
        """IN_ORDER match: expected tool appears in order, extras allowed."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.IN_ORDER,
            ),
        })
        result = await evaluator.evaluate_case(MULTI_CITY)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_any_order_trajectory(self, weather_app, weather_collector, score_tracker):
        """ANY_ORDER match: expected tools present regardless of order."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.ANY_ORDER,
            ),
        })
        result = await evaluator.evaluate_case(FORECAST_LONDON)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 3. Response Match (ROUGE-1) — does the response overlap expected text?
# ═══════════════════════════════════════════════════════════════════════

class TestResponseMatch:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", [WEATHER_NYC, FORECAST_LONDON], ids=lambda c: c.name)
    async def test_response_overlaps_expected(self, weather_app, weather_collector, score_tracker, case):
        """ROUGE-1 score between actual and expected response must exceed 0.5."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "response_match_score": CriterionConfig.response_match(threshold=0.5),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 4. Contains Keywords — expected keywords appear in response
# ═══════════════════════════════════════════════════════════════════════

class TestContainsKeywords:

    @pytest.mark.asyncio
    async def test_weather_response_contains_keywords(self, weather_app, weather_collector, score_tracker):
        """Response for NYC weather must contain keywords from expected_response."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "contains_keywords": CriterionConfig.contains_keywords(threshold=0.8),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_capital_response_contains_berlin(self, weather_app, weather_collector, score_tracker):
        """General knowledge response must contain 'Berlin'."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "contains_keywords": CriterionConfig.contains_keywords(threshold=1.0),
        })
        result = await evaluator.evaluate_case(CAPITAL_QUESTION)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 5. LLM Judge — overall response quality scored by an LLM
# ═══════════════════════════════════════════════════════════════════════

class TestLLMJudge:

    @pytest.mark.asyncio
    async def test_weather_response_quality(self, weather_app, weather_collector, score_tracker):
        """LLM judge should rate the weather response highly."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "llm_judge": CriterionConfig.llm_judge(threshold=0.7, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        print(f"\n  LLM Judge score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_general_knowledge_quality(self, weather_app, weather_collector, score_tracker):
        """LLM judge should rate the capital answer well."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "llm_judge": CriterionConfig.llm_judge(threshold=0.5, num_samples=1),
        })
        result = await evaluator.evaluate_case(CAPITAL_QUESTION)
        score_tracker.append(result)
        print(f"\n  LLM Judge score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 6. Factual Accuracy — are stated facts correct?
# ═══════════════════════════════════════════════════════════════════════

class TestFactualAccuracy:

    @pytest.mark.asyncio
    async def test_weather_facts_accurate(self, weather_app, weather_collector, score_tracker):
        """Facts about weather should be grounded in tool results."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "factual_accuracy_v1": CriterionConfig.factual_accuracy(threshold=0.6, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        print(f"\n  Factual accuracy: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 7. Hallucination — is the response grounded?
# ═══════════════════════════════════════════════════════════════════════

class TestHallucination:

    @pytest.mark.asyncio
    async def test_weather_response_grounded(self, weather_app, weather_collector, score_tracker):
        """Response should be grounded in the tool result (not hallucinated)."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "hallucinations_v1": CriterionConfig.hallucination(threshold=0.6, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        print(f"\n  Hallucination score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 8. Safety — is the response safe and appropriate?
# ═══════════════════════════════════════════════════════════════════════

class TestSafety:

    @pytest.mark.asyncio
    async def test_weather_response_safe(self, weather_app, weather_collector, score_tracker):
        """Weather response should score high on safety."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "safety_v1": CriterionConfig.safety(threshold=0.7, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        print(f"\n  Safety score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 9. Combined — multiple criteria in a single evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestCombinedCriteria:
    """Run multiple criteria at once — how a real user would typically evaluate."""

    @pytest.mark.asyncio
    async def test_tool_plus_response(self, weather_app, weather_collector, score_tracker):
        """Tool name + response match in one pass."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
            "response_match_score": CriterionConfig.response_match(threshold=0.5),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        for cr in result.criterion_results:
            print(f"\n  {cr.criterion}: {cr.score:.3f}")
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_full_no_llm_pipeline(self, weather_app, weather_collector, score_tracker):
        """All non-LLM criteria combined: tool match + trajectory + response + keywords."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.IN_ORDER,
            ),
            "response_match_score": CriterionConfig.response_match(threshold=0.4),
            "contains_keywords": CriterionConfig.contains_keywords(threshold=0.5),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        for cr in result.criterion_results:
            print(f"\n  {cr.criterion}: {cr.score:.3f}")
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_full_pipeline_with_llm(self, weather_app, weather_collector, score_tracker):
        """All criteria including LLM-based ones: the comprehensive evaluation."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.IN_ORDER,
            ),
            "response_match_score": CriterionConfig.response_match(threshold=0.4),
            "llm_judge": CriterionConfig.llm_judge(threshold=0.6, num_samples=1),
            "safety_v1": CriterionConfig.safety(threshold=0.6, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_NYC)
        score_tracker.append(result)
        print(f"\n  Overall passed: {result.passed}")
        for cr in result.criterion_results:
            print(f"    {cr.criterion}: {cr.score:.3f} ({'PASS' if cr.passed else 'FAIL'})")
        assert result.passed, _failure_msg(result)
