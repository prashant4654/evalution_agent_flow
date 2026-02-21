"""
test7 — Simulator-based evaluation tests.

Demonstrates the full UserSimulator and BatchSimulator workflow with
ConversationGoalsCriterion from a real user's perspective.

Scenarios:
  1. Travel planner — multi-turn weather lookup for trip planning
  2. Forecast planning — ask forecast for packing decisions
  3. Quick info — single question answered immediately
  4. Multi-topic — user asks multiple unrelated things

Run:
    pytest agentflow/evaluation/evaluation_tests/test7/ -v -s
"""

import pytest

from agentflow.evaluation import (
    BatchSimulator,
    ConversationGoalsCriterion,
    ConversationScenario,
    CriterionConfig,
    UserSimulator,
)

# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

TRAVEL_PLANNER = ConversationScenario(
    scenario_id="travel_planner",
    description="User is planning a trip and wants weather info for their destination",
    starting_prompt="I'm planning a vacation to Tokyo next month. Can you help?",
    conversation_plan=(
        "1. User mentions travel interest\n"
        "2. User asks about Tokyo weather\n"
        "3. User asks about what to pack\n"
        "4. User confirms satisfaction"
    ),
    goals=["Get weather information for Tokyo", "Get packing or preparation advice"],
    max_turns=5,
)

FORECAST_PLANNING = ConversationScenario(
    scenario_id="forecast_planning",
    description="User wants a multi-day forecast to plan outdoor activities",
    starting_prompt="I need to plan some outdoor activities this week.",
    conversation_plan=(
        "1. User mentions outdoor plans\n"
        "2. User asks for a weather forecast\n"
        "3. User reacts to forecast info"
    ),
    goals=["Get a weather forecast"],
    max_turns=4,
)

QUICK_INFO = ConversationScenario(
    scenario_id="quick_info",
    description="User needs a quick weather check — single question",
    starting_prompt="What's the weather in Berlin right now?",
    conversation_plan="1. User asks directly\n2. Agent answers",
    goals=["Get Berlin weather information"],
    max_turns=2,
)

MULTI_TOPIC = ConversationScenario(
    scenario_id="multi_topic",
    description="User asks about weather and then a general knowledge question",
    starting_prompt="Hey, I have two questions for you.",
    conversation_plan=(
        "1. User greets\n"
        "2. User asks weather for London\n"
        "3. User asks a general knowledge question\n"
        "4. User thanks the agent"
    ),
    goals=["Get weather for London", "Get answer to a knowledge question"],
    max_turns=5,
)

ALL_SCENARIOS = [TRAVEL_PLANNER, FORECAST_PLANNING, QUICK_INFO, MULTI_TOPIC]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_judge(threshold: float = 0.5) -> ConversationGoalsCriterion:
    return ConversationGoalsCriterion(
        config=CriterionConfig(enabled=True, threshold=threshold)
    )


def _failure_msg(result) -> str:
    lines = [
        f"Scenario: {result.scenario_id}",
        f"Turns: {result.turns}",
        f"Completed: {result.completed}",
        f"Error: {result.error}",
    ]
    for name, score in result.criterion_scores.items():
        reasoning = result.criterion_details.get(name, {}).get("reasoning", "")
        lines.append(f"  [{name}] score={score:.2f}  {reasoning}")
    lines.append("Conversation:")
    for msg in result.conversation:
        lines.append(f"  {msg['role'].upper()}: {msg['content'][:120]}")
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════
# 1. UserSimulator basics — no criteria
# ═══════════════════════════════════════════════════════════════════════

class TestSimulatorBasics:
    """Validate that UserSimulator drives a conversation correctly."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scenario", ALL_SCENARIOS, ids=lambda s: s.scenario_id)
    async def test_scenario_completes(self, weather_app, scenario):
        """Each scenario should run to completion without errors."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=scenario.max_turns)
        result = await simulator.run(weather_app, scenario)

        assert result.error is None, f"Simulation error: {result.error}"
        assert result.turns >= 1
        assert len(result.conversation) >= 2  # at least user + assistant

    @pytest.mark.asyncio
    async def test_conversation_alternates_roles(self, weather_app):
        """Messages should alternate between user and assistant."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=4)
        result = await simulator.run(weather_app, TRAVEL_PLANNER)

        roles = [msg["role"] for msg in result.conversation]
        for i in range(1, len(roles)):
            assert roles[i] != roles[i - 1], (
                f"Consecutive same role at index {i}: {roles}"
            )

    @pytest.mark.asyncio
    async def test_no_criteria_means_empty_scores(self, weather_app):
        """Without criteria, scores and details must be empty."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=2)
        result = await simulator.run(weather_app, QUICK_INFO)

        assert result.criterion_scores == {}
        assert result.criterion_details == {}


# ═══════════════════════════════════════════════════════════════════════
# 2. UserSimulator + ConversationGoalsCriterion
# ═══════════════════════════════════════════════════════════════════════

class TestSimulatorWithGoals:

    @pytest.mark.asyncio
    async def test_travel_goals_scored(self, weather_app):
        """Travel planner goals should produce a valid score."""
        judge = _make_judge(threshold=0.4)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        result = await simulator.run(weather_app, TRAVEL_PLANNER)

        assert "conversation_goals_achieved" in result.criterion_scores, _failure_msg(result)
        score = result.criterion_scores["conversation_goals_achieved"]
        assert 0.0 <= score <= 1.0

    @pytest.mark.asyncio
    async def test_quick_info_meets_goal(self, weather_app):
        """Quick info scenario (single question) should achieve its goal."""
        judge = _make_judge(threshold=0.5)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        result = await simulator.run(weather_app, QUICK_INFO)

        score = result.criterion_scores.get("conversation_goals_achieved", 0.0)
        assert score >= 0.5, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_goals_details_structure(self, weather_app):
        """criterion_details must contain reasoning or achieved_goals."""
        judge = _make_judge(threshold=0.4)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        result = await simulator.run(weather_app, FORECAST_PLANNING)

        details = result.criterion_details.get("conversation_goals_achieved", {})
        assert details, "criterion_details should not be empty"
        # At minimum, the details should contain some reasoning
        assert "reasoning" in details or "achieved_goals" in details

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "scenario",
        [TRAVEL_PLANNER, QUICK_INFO, FORECAST_PLANNING],
        ids=lambda s: s.scenario_id,
    )
    async def test_all_key_scenarios_produce_scores(self, weather_app, scenario):
        """All key scenarios should produce a valid goals score."""
        judge = _make_judge(threshold=0.3)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        result = await simulator.run(weather_app, scenario)

        assert result.error is None, f"Error: {result.error}"
        assert "conversation_goals_achieved" in result.criterion_scores, _failure_msg(result)
        print(f"\n  [{scenario.scenario_id}] score={result.criterion_scores['conversation_goals_achieved']:.2f}, turns={result.turns}")


# ═══════════════════════════════════════════════════════════════════════
# 3. BatchSimulator — run multiple scenarios
# ═══════════════════════════════════════════════════════════════════════

class TestBatchSimulator:

    @pytest.mark.asyncio
    async def test_batch_runs_all(self, weather_app):
        """BatchSimulator must return one result per scenario."""
        judge = _make_judge(threshold=0.3)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        batch = BatchSimulator(simulator=simulator)

        results = await batch.run_batch(weather_app, [TRAVEL_PLANNER, QUICK_INFO])

        assert len(results) == 2
        assert results[0].scenario_id == "travel_planner"
        assert results[1].scenario_id == "quick_info"

    @pytest.mark.asyncio
    async def test_batch_summary(self, weather_app):
        """BatchSimulator.summary() provides correct aggregate statistics."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=3)
        batch = BatchSimulator(simulator=simulator)

        results = await batch.run_batch(weather_app, [QUICK_INFO, FORECAST_PLANNING])
        summary = batch.summary(results)

        assert summary["total_scenarios"] == 2
        assert 0.0 <= summary["completion_rate"] <= 1.0
        assert summary["average_turns"] > 0
        print(f"\n  Batch summary: {summary}")

    @pytest.mark.asyncio
    async def test_batch_all_scored(self, weather_app):
        """Every batch result carries goals scores when criteria are set."""
        judge = _make_judge(threshold=0.3)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        batch = BatchSimulator(simulator=simulator)

        results = await batch.run_batch(weather_app, [TRAVEL_PLANNER, QUICK_INFO, MULTI_TOPIC])

        for result in results:
            assert "conversation_goals_achieved" in result.criterion_scores, (
                f"Missing score for {result.scenario_id}"
            )
            print(f"\n  [{result.scenario_id}] score={result.criterion_scores['conversation_goals_achieved']:.2f}")
