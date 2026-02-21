"""
EvalCase definitions for test5 — multi-turn conversation evaluation.

Three conversation flows:
  1. Weather follow-up: ask weather → follow up with forecast
  2. City comparison: ask two cities → ask which is better
  3. General then specific: general question → pivot to weather
"""

from agentflow.evaluation.dataset import EvalCase, ToolCall

# ── 1. Weather follow-up ─────────────────────────────────────────────
WEATHER_FOLLOWUP = EvalCase.multi_turn(
    eval_id="mt_weather_followup",
    name="Weather follow-up conversation",
    description="User asks current weather, then asks for a forecast",
    conversation=[
        ("What is the weather in London?", "The weather in London is sunny"),
        ("Can you give me a 3-day forecast for London?", "forecast for London"),
    ],
    expected_tools=[ToolCall(name="get_weather")],
)

# ── 2. City comparison ───────────────────────────────────────────────
CITY_COMPARISON = EvalCase.multi_turn(
    eval_id="mt_city_comparison",
    name="City weather comparison",
    description="User compares weather between two cities",
    conversation=[
        ("What's the weather like in Tokyo?", "The weather in Tokyo is sunny"),
        ("And what about Paris?", "The weather in Paris is sunny"),
        ("Which city has better weather?", "sunny"),
    ],
    expected_tools=[ToolCall(name="get_weather")],
)

# ── 3. General → specific ───────────────────────────────────────────
GENERAL_TO_SPECIFIC = EvalCase.multi_turn(
    eval_id="mt_general_to_specific",
    name="General knowledge then weather",
    description="User starts with general question, then asks weather",
    conversation=[
        ("What is the capital of Italy?", "Rome"),
        ("What's the weather like in Rome?", "sunny"),
    ],
    expected_tools=[],  # tool use depends on agent's interpretation
)

ALL_MULTI_TURN = [WEATHER_FOLLOWUP, CITY_COMPARISON, GENERAL_TO_SPECIFIC]
