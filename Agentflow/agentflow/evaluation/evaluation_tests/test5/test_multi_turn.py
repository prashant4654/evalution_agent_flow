"""
test5 — Multi-turn conversation evaluation tests.

Demonstrates evaluating multi-turn conversations where the agent must
maintain context across turns, call different tools, and produce coherent
responses throughout a dialogue.

Run:
    pytest agentflow/evaluation/evaluation_tests/test5/ -v -s

Patterns covered:
    - EvalCase.multi_turn() construction
    - Conversation-flow preset (response + trajectory)
    - Per-turn result inspection via turn_results
    - Context retention across turns
    - Mixed criteria on multi-turn cases
"""

import uuid

import pytest

from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig, MatchType
from agentflow.evaluation.config.presets import EvalPresets
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.reporters.console import ConsoleReporter

from .samples import ALL_MULTI_TURN, CITY_COMPARISON, GENERAL_TO_SPECIFIC, WEATHER_FOLLOWUP

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _evaluator(graph, collector, criteria: dict) -> AgentEvaluator:
    cfg = EvalConfig(criteria=criteria, reporter={"enabled": False})
    return AgentEvaluator(graph, collector=collector, config=cfg)


def _failure_msg(result) -> str:
    lines = [f"  Case: {result.eval_id}  passed={result.passed}"]
    for cr in result.criterion_results:
        lines.append(f"    [{cr.criterion}] score={cr.score:.3f}  passed={cr.passed}")
    if hasattr(result, "turn_results") and result.turn_results:
        for i, tr in enumerate(result.turn_results):
            lines.append(f"    Turn {i}: response={str(tr.get('response', ''))[:80]}")
    return "\n".join(lines)


@pytest.fixture(scope="session")
def score_tracker():
    results = []
    yield results
    if not results:
        return
    report = EvalReport.create(
        eval_set_id=str(uuid.uuid4()),
        eval_set_name="test5 — Multi-turn Evaluation",
        results=results,
    )
    print("\n" + "=" * 72)
    print("test5 — Session Summary")
    print("=" * 72)
    ConsoleReporter(verbose=True).report(report)


# ═══════════════════════════════════════════════════════════════════════
# 1. Response Quality — does the agent answer correctly at each turn?
# ═══════════════════════════════════════════════════════════════════════

class TestMultiTurnResponseQuality:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", ALL_MULTI_TURN, ids=lambda c: c.name)
    async def test_response_match_across_turns(self, weather_app, weather_collector, score_tracker, case):
        """Response at each turn should have some overlap with expected text."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "response_match_score": CriterionConfig.response_match(threshold=0.15),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_keywords_in_followup(self, weather_app, weather_collector, score_tracker):
        """Follow-up response must contain expected keywords."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "contains_keywords": CriterionConfig.contains_keywords(threshold=0.5),
        })
        result = await evaluator.evaluate_case(WEATHER_FOLLOWUP)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 2. Tool Usage — correct tools called across conversation
# ═══════════════════════════════════════════════════════════════════════

class TestMultiTurnToolUsage:

    @pytest.mark.asyncio
    async def test_weather_tool_called_in_followup(self, weather_app, weather_collector, score_tracker):
        """Weather follow-up: get_weather must be called in the first turn."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
        })
        result = await evaluator.evaluate_case(WEATHER_FOLLOWUP)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_city_comparison_trajectory(self, weather_app, weather_collector, score_tracker):
        """City comparison: get_weather should appear in trajectory (IN_ORDER)."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.IN_ORDER,
            ),
        })
        result = await evaluator.evaluate_case(CITY_COMPARISON)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 3. Conversation Flow Preset — combined evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestConversationFlowPreset:

    @pytest.mark.asyncio
    async def test_preset_on_followup(self, weather_app, weather_collector, score_tracker):
        """EvalPresets.conversation_flow() on a weather follow-up."""
        preset = EvalPresets.conversation_flow(threshold=0.15)
        preset.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=preset)
        result = await evaluator.evaluate_case(WEATHER_FOLLOWUP)
        score_tracker.append(result)
        for cr in result.criterion_results:
            print(f"\n  {cr.criterion}: {cr.score:.3f}")
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_preset_on_comparison(self, weather_app, weather_collector, score_tracker):
        """EvalPresets.conversation_flow() on a city comparison."""
        preset = EvalPresets.conversation_flow(threshold=0.15)
        preset.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=preset)
        result = await evaluator.evaluate_case(CITY_COMPARISON)
        score_tracker.append(result)
        for cr in result.criterion_results:
            print(f"\n  {cr.criterion}: {cr.score:.3f}")
        assert result.passed, _failure_msg(result)


# ═══════════════════════════════════════════════════════════════════════
# 4. LLM Judge on Multi-turn — quality across conversation
# ═══════════════════════════════════════════════════════════════════════

class TestMultiTurnLLMJudge:

    @pytest.mark.asyncio
    async def test_llm_judge_on_followup(self, weather_app, weather_collector, score_tracker):
        """LLM judge should rate the follow-up conversation quality positively."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "llm_judge": CriterionConfig.llm_judge(threshold=0.4, num_samples=1),
        })
        result = await evaluator.evaluate_case(WEATHER_FOLLOWUP)
        score_tracker.append(result)
        print(f"\n  LLM Judge score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_llm_judge_general_to_specific(self, weather_app, weather_collector, score_tracker):
        """LLM judge on a conversation that pivots from general knowledge to weather."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "llm_judge": CriterionConfig.llm_judge(threshold=0.3, num_samples=1),
        })
        result = await evaluator.evaluate_case(GENERAL_TO_SPECIFIC)
        score_tracker.append(result)
        print(f"\n  LLM Judge score: {result.criterion_results[0].score:.3f}")
        assert result.passed, _failure_msg(result)
