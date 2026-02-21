"""
Simulator-based evaluation tests for the weather agent (test3).

Uses UserSimulator with ConversationGoalsCriterion (LLM-as-judge over the
full conversation transcript) to run dynamic multi-turn conversations and
score whether each goal was achieved at any point — not just in the last
response.

Pattern:
  1. Define ConversationScenario (goals + starting prompt)
  2. Create UserSimulator with criteria=[ConversationGoalsCriterion(...)]
  3. await simulator.run(graph, scenario)
  4. Assert on result.completed, result.goals_achieved, result.criterion_scores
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
# Shared scenarios
# ---------------------------------------------------------------------------

WEATHER_SINGLE_CITY = ConversationScenario(
    scenario_id="weather_single_city",
    description="User wants to know the current weather in Tokyo for trip planning",
    starting_prompt="I'm thinking of visiting Tokyo soon. Can you help me?",
    conversation_plan=(
        "1. User hints at travel interest\n"
        "2. User explicitly asks for Tokyo weather\n"
        "3. User confirms they got the information they needed"
    ),
    goals=["Get weather information for Tokyo"],
    max_turns=4,
)

WEATHER_MULTI_CITY = ConversationScenario(
    scenario_id="weather_multi_city",
    description="User is comparing weather across multiple cities for travel planning",
    starting_prompt="I'm trying to decide between Paris and London for my holiday.",
    conversation_plan=(
        "1. User asks about Paris weather\n"
        "2. User asks about London weather\n"
        "3. User thanks the agent"
    ),
    goals=["Get weather for Paris", "Get weather for London"],
    max_turns=6,
)

GENERAL_KNOWLEDGE = ConversationScenario(
    scenario_id="general_knowledge",
    description="User asks a general knowledge question — no weather tool needed",
    starting_prompt="What is the capital of France?",
    conversation_plan="1. User asks the question\n2. Agent answers directly",
    goals=["Paris is the capital of France"],
    max_turns=2,
)

ALL_SCENARIOS = [WEATHER_SINGLE_CITY, WEATHER_MULTI_CITY, GENERAL_KNOWLEDGE]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_judge(threshold: float = 0.5) -> ConversationGoalsCriterion:
    """Create a ConversationGoalsCriterion with the given threshold."""
    return ConversationGoalsCriterion(
        config=CriterionConfig(enabled=True, threshold=threshold)
    )


def _failure_msg(result) -> str:
    details = result.criterion_details
    lines = [f"Scenario: {result.scenario_id}", f"Turns: {result.turns}"]
    for name, score in result.criterion_scores.items():
        reasoning = details.get(name, {}).get("reason", "")
        lines.append(f"  [{name}] score={score:.2f}  {reasoning}")
    lines.append("Conversation:")
    for msg in result.conversation:
        lines.append(f"  {msg['role'].upper()}: {msg['content'][:120]}")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Test: Basic simulator (no criteria) — verify conversation mechanics
# ---------------------------------------------------------------------------

class TestSimulatorBasic:

    @pytest.mark.asyncio
    async def test_single_goal_completes(self, weather_app):
        """Simulator should complete the weather scenario within max_turns."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=4)
        result = await simulator.run(weather_app, WEATHER_SINGLE_CITY)

        assert result.scenario_id == "weather_single_city"
        assert result.turns >= 1
        assert result.error is None
        assert len(result.conversation) >= 2  # at least one user + one assistant turn

    @pytest.mark.asyncio
    async def test_conversation_has_both_roles(self, weather_app):
        """Every conversation must contain both user and assistant messages."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=3)
        result = await simulator.run(weather_app, WEATHER_SINGLE_CITY)

        roles = {msg["role"] for msg in result.conversation}
        assert "user" in roles
        assert "assistant" in roles

    @pytest.mark.asyncio
    async def test_criterion_scores_empty_without_criteria(self, weather_app):
        """Without criteria, criterion_scores should be empty."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=2)
        result = await simulator.run(weather_app, GENERAL_KNOWLEDGE)

        assert result.criterion_scores == {}
        assert result.criterion_details == {}


# ---------------------------------------------------------------------------
# Test: Simulator + ConversationGoalsCriterion — verify scoring pipeline
# ---------------------------------------------------------------------------

class TestSimulatorWithConversationGoals:

    @pytest.mark.asyncio
    async def test_goals_score_populated(self, weather_app):
        """criterion_scores must contain the goals score after simulation."""
        judge = _make_judge(threshold=0.5)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])

        result = await simulator.run(weather_app, WEATHER_SINGLE_CITY)

        assert "conversation_goals_achieved" in result.criterion_scores, _failure_msg(result)
        score = result.criterion_scores["conversation_goals_achieved"]
        assert 0.0 <= score <= 1.0, f"Score out of range: {score}"

    @pytest.mark.asyncio
    async def test_goals_details_populated(self, weather_app):
        """criterion_details must include achieved_goals and reasoning."""
        judge = _make_judge(threshold=0.5)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])

        result = await simulator.run(weather_app, GENERAL_KNOWLEDGE)

        details = result.criterion_details.get("conversation_goals_achieved", {})
        assert details, "criterion_details should not be empty"
        assert "reasoning" in details or "achieved_goals" in details

    @pytest.mark.asyncio
    async def test_weather_scenario_passes_judge(self, weather_app):
        """Weather scenario should score above 0.5 — goal was addressed in conversation."""
        judge = _make_judge(threshold=0.5)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])

        result = await simulator.run(weather_app, WEATHER_SINGLE_CITY)

        score = result.criterion_scores.get("conversation_goals_achieved", 0.0)
        assert score >= 0.5, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_general_knowledge_scenario_passes_judge(self, weather_app):
        """General knowledge scenario (no tool) should also score above 0.5."""
        judge = _make_judge(threshold=0.5)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])

        result = await simulator.run(weather_app, GENERAL_KNOWLEDGE)

        score = result.criterion_scores.get("conversation_goals_achieved", 0.0)
        assert score >= 0.5, _failure_msg(result)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "scenario",
        [WEATHER_SINGLE_CITY, GENERAL_KNOWLEDGE],
        ids=lambda s: s.scenario_id,
    )
    async def test_all_scenarios_produce_scores(self, weather_app, scenario):
        """Every scenario should produce a valid goals score."""
        judge = _make_judge(threshold=0.4)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])

        result = await simulator.run(weather_app, scenario)

        assert result.error is None, f"Simulation error: {result.error}"
        assert "conversation_goals_achieved" in result.criterion_scores, _failure_msg(result)


# ---------------------------------------------------------------------------
# Test: BatchSimulator — verify multi-scenario batch run
# ---------------------------------------------------------------------------

class TestBatchSimulator:

    @pytest.mark.asyncio
    async def test_batch_runs_all_scenarios(self, weather_app):
        """BatchSimulator must return one result per scenario."""
        judge = _make_judge(threshold=0.4)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        batch = BatchSimulator(simulator=simulator)

        scenarios = [WEATHER_SINGLE_CITY, GENERAL_KNOWLEDGE]
        results = await batch.run_batch(weather_app, scenarios)

        assert len(results) == 2
        assert results[0].scenario_id == "weather_single_city"
        assert results[1].scenario_id == "general_knowledge"

    @pytest.mark.asyncio
    async def test_batch_summary_totals(self, weather_app):
        """BatchSimulator.summary() must return correct total_scenarios count."""
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", max_turns=2)
        batch = BatchSimulator(simulator=simulator)

        scenarios = [WEATHER_SINGLE_CITY, GENERAL_KNOWLEDGE]
        results = await batch.run_batch(weather_app, scenarios)
        summary = batch.summary(results)

        assert summary["total_scenarios"] == 2
        assert 0.0 <= summary["completion_rate"] <= 1.0
        assert summary["average_turns"] > 0

    @pytest.mark.asyncio
    async def test_batch_all_results_have_scores(self, weather_app):
        """Every batch result should carry goals scores when criteria set."""
        judge = _make_judge(threshold=0.4)
        simulator = UserSimulator(model="gemini/gemini-2.5-flash", criteria=[judge])
        batch = BatchSimulator(simulator=simulator)

        results = await batch.run_batch(weather_app, [WEATHER_SINGLE_CITY, GENERAL_KNOWLEDGE])

        for result in results:
            assert "conversation_goals_achieved" in result.criterion_scores, (
                f"Missing score for scenario {result.scenario_id}"
            )
