"""
Shared EvalCase definitions used by both test1 and test2.

Import from here in any evaluation test suite so cases are defined once.
"""

from agentflow.evaluation.dataset import EvalCase, ToolCall
from agentflow.evaluation.dataset.eval_set import EvalSet

# ---------------------------------------------------------------------------
# Happy-path: agent should call get_weather and return a sunny response
# ---------------------------------------------------------------------------

NYC = EvalCase.single_turn(
    eval_id="nyc_happy",
    name="NYC — happy path",
    user_query="Please call the get_weather function for New York City",
    expected_response="The weather in New York City is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)

LONDON = EvalCase.single_turn(
    eval_id="london_happy",
    name="London — happy path",
    user_query="What is the weather like in London?",
    expected_response="The weather in London is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)

TOKYO = EvalCase.single_turn(
    eval_id="tokyo_happy",
    name="Tokyo — happy path",
    user_query="Tell me the current weather in Tokyo",
    expected_response="The weather in Tokyo is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)

# ---------------------------------------------------------------------------
# Multi-city: agent should call get_weather at least once
# ---------------------------------------------------------------------------

MULTI_CITY = EvalCase.single_turn(
    eval_id="multi_city",
    name="Multi-city — tool called",
    user_query="Get weather for both Paris and Berlin",
    expected_response="",           # no strict output — just check tool was called
    expected_tools=[ToolCall(name="get_weather")],
)

# ---------------------------------------------------------------------------
# No-tool: general knowledge — agent should NOT call get_weather
# ---------------------------------------------------------------------------

CAPITAL_QUESTION = EvalCase.single_turn(
    eval_id="capital_no_tool",
    name="General knowledge — no tool",
    user_query="What is the capital of France?",
    expected_response="Paris",
    expected_tools=[],              # empty → assert zero tool calls
)

# ---------------------------------------------------------------------------
# Grouped for parametrize and bulk evaluation
# ---------------------------------------------------------------------------

HAPPY_PATH_CASES = [NYC, LONDON, TOKYO]
MULTI_CITY_CASES = [MULTI_CITY]
NO_TOOL_CASES    = [CAPITAL_QUESTION]
ALL_CASES        = HAPPY_PATH_CASES + MULTI_CITY_CASES + NO_TOOL_CASES

# ---------------------------------------------------------------------------
# EvalSet — ready for AgentEvaluator.evaluate(EVAL_SET)
# ---------------------------------------------------------------------------

EVAL_SET = EvalSet(
    eval_set_id="weather_agent_eval",
    name="Weather Agent Evaluation Suite",
    eval_cases=ALL_CASES,
)
