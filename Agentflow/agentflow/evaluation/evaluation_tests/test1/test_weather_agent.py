"""
Weather agent per-behaviour evaluation tests.

Each test function targets one specific behaviour using AgentEvaluator.evaluate_case().
Criteria are chosen per test — no shared config, no conversion helpers needed.

Run:
    pytest agentflow/evaluation/evaluation_tests/test1/ -v -s
"""

import uuid

import pytest

from agentflow.evaluation.collectors import TrajectoryCollector
from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig, MatchType
from agentflow.evaluation.dataset.eval_set import StepType
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.reporters.console import ConsoleReporter
from agentflow.state.message import Message

from .samples import CAPITAL_QUESTION, HAPPY_PATH_CASES, LONDON, MULTI_CITY, NYC, TOKYO


# ---------------------------------------------------------------------------
# Score tracker — collects EvalCaseResults and prints a report at teardown
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def score_tracker():
    results = []
    yield results

    if not results:
        return

    report = EvalReport.create(
        eval_set_id=str(uuid.uuid4()),
        eval_set_name="Weather Agent Evaluation",
        results=results,
    )
    ConsoleReporter(verbose=True).report(report)


# ---------------------------------------------------------------------------
# Shared helper — build an evaluator with the given criteria
# ---------------------------------------------------------------------------

def _evaluator(graph, collector, criteria: dict) -> AgentEvaluator:
    return AgentEvaluator(graph, collector=collector, config=EvalConfig(criteria=criteria))


# ---------------------------------------------------------------------------
# 1. Tool-call tests
# ---------------------------------------------------------------------------

class TestToolCalls:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", HAPPY_PATH_CASES, ids=lambda c: c.name)
    async def test_correct_tool_called(self, weather_app, weather_collector, score_tracker, case):
        """get_weather must be called for every weather query."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig(threshold=1.0),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", HAPPY_PATH_CASES, ids=lambda c: c.name)
    async def test_trajectory_is_correct(self, weather_app, weather_collector, score_tracker, case):
        """Trajectory must follow: tool_call → tool result → final response."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0, match_type=MatchType.EXACT,
            ),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_multi_city_calls_tool(self, weather_app, weather_collector, score_tracker):
        """For multi-city queries the agent must call get_weather at least once."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig(threshold=1.0),
        })
        result = await evaluator.evaluate_case(MULTI_CITY)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ---------------------------------------------------------------------------
# 2. Response output tests
# ---------------------------------------------------------------------------

class TestResponseOutput:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", HAPPY_PATH_CASES, ids=lambda c: c.name)
    async def test_response_matches_expected(self, weather_app, weather_collector, score_tracker, case):
        """Final response must semantically match expected_response."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "response_match_score": CriterionConfig.llm_judge(threshold=0.8),
        })
        result = await evaluator.evaluate_case(case)
        score_tracker.append(result)
        print(f"\n  LLM judge — case '{case.name}':")
        _print_llm_scores(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_response_is_never_empty(self, trajectory_run):
        """Agent must always produce a non-empty final response."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(NYC.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "test-empty-check", "recursion_limit": 10})
        assert collector.final_response and collector.final_response.strip(), \
            "Agent returned an empty response"

    @pytest.mark.asyncio
    async def test_tool_result_is_attached(self, trajectory_run):
        """Every ToolCall must have its result populated by TrajectoryCollector."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(NYC.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "test-tool-result-check", "recursion_limit": 10})
        assert collector.tool_calls, "No tool calls found"
        assert all(tc.result is not None for tc in collector.tool_calls), (
            f"Unresolved: {[tc.name for tc in collector.tool_calls if tc.result is None]}"
        )


# ---------------------------------------------------------------------------
# 3. No-tool tests
# ---------------------------------------------------------------------------

class TestNoToolCalls:

    @pytest.mark.asyncio
    async def test_no_tool_called_for_general_query(self, weather_app, weather_collector, score_tracker):
        """General knowledge questions must not invoke any tools."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_name_match_score": CriterionConfig(threshold=1.0),
        })
        result = await evaluator.evaluate_case(CAPITAL_QUESTION)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_general_response_is_correct(self, weather_app, weather_collector, score_tracker):
        """For non-weather queries the response must contain the expected keyword(s)."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "contains_keywords": CriterionConfig(threshold=1.0),
        })
        result = await evaluator.evaluate_case(CAPITAL_QUESTION)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)


# ---------------------------------------------------------------------------
# 4. Robustness
# ---------------------------------------------------------------------------

class TestRobustness:

    @pytest.mark.asyncio
    async def test_no_infinite_loop(self, weather_app, weather_collector):
        """Graph must complete within recursion_limit — no routing loops."""
        evaluator = _evaluator(weather_app, weather_collector, {
            "tool_trajectory_avg_score": CriterionConfig.trajectory(threshold=1.0),
        })
        result = await evaluator.evaluate_case(NYC)
        assert result is not None

    @pytest.mark.asyncio
    async def test_tool_call_count_is_reasonable(self, trajectory_run):
        """Single-city query should trigger get_weather exactly once."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(NYC.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "test-call-count", "recursion_limit": 10})
        weather_calls = [t for t in collector.tool_calls if t.name == "get_weather"]
        assert len(weather_calls) == 1, \
            f"Expected exactly 1 get_weather call, got {len(weather_calls)}"


# ---------------------------------------------------------------------------
# 5. Trajectory collector — intermediate execution path verification
# ---------------------------------------------------------------------------

class TestTrajectoryExecution:
    """Verify graph execution flow using TrajectoryCollector.

    These tests check not just the final answer but the *intermediate* path:
    which nodes ran, in what order, what tools were called, what results came
    back, and how long the run took.  This proves the TrajectoryCollector is
    correctly hooked into the graph via the callback_manager mechanism.
    """

    # ------------------------------------------------------------------
    # 5a. Node visit ordering
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_main_node_visited_twice_for_tool_query(self, trajectory_run):
        """MAIN must run before the tool call and again after the tool result.

        Expected node_visits: ['MAIN', 'MAIN']
          - 1st MAIN: decides to call get_weather
          - 2nd MAIN: receives tool result and produces final response
        """
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(LONDON.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "traj-node-order", "recursion_limit": 10})

        print(f"\n  node_visits = {collector.node_visits}")
        assert "MAIN" in collector.node_visits, "MAIN node was never visited"
        assert collector.node_visits.count("MAIN") >= 2, (
            f"Expected MAIN to be visited at least twice (pre-tool + post-tool), "
            f"got: {collector.node_visits}"
        )

    @pytest.mark.asyncio
    async def test_execution_order_node_then_tool_then_node(self, trajectory_run):
        """Trajectory steps must follow the pattern: node → tool → node.

        This verifies the intermediate execution path, not just the final output.
        The collector captures each step in order, so we can assert the sequence.
        """
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Tell me the weather in Paris")]}
        await app.ainvoke(inp, config={"thread_id": "traj-order", "recursion_limit": 10})

        steps = [(s.step_type, s.name) for s in collector.trajectory]
        print(f"\n  trajectory = {steps}")

        step_types = [s.step_type for s in collector.trajectory]
        assert StepType.NODE in step_types, "No node steps captured"
        assert StepType.TOOL in step_types, "No tool steps captured"

        # First step must be a node (MAIN deciding what to do)
        assert step_types[0] == StepType.NODE, (
            f"First trajectory step should be a NODE, got: {step_types[0]}"
        )

        # A tool step must appear after the first node step
        first_tool_idx = next(i for i, t in enumerate(step_types) if t == StepType.TOOL)
        first_node_idx = next(i for i, t in enumerate(step_types) if t == StepType.NODE)
        assert first_tool_idx > first_node_idx, (
            "Tool step appeared before the first node step — routing is wrong"
        )

        # After the tool step there must be another node step (MAIN synthesising result)
        post_tool_nodes = [t for t in step_types[first_tool_idx + 1:] if t == StepType.NODE]
        assert post_tool_nodes, (
            "No node step found after the tool call — MAIN never ran again to produce response"
        )

    # ------------------------------------------------------------------
    # 5b. Tool call details
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_tool_call_captured_with_correct_name(self, trajectory_run):
        """get_weather must appear in tool_calls with the correct function name."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(TOKYO.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "traj-tool-name", "recursion_limit": 10})

        print(f"\n  tool_calls = {collector.tool_calls}")
        assert collector.tool_calls, "No tool calls captured"
        assert any(tc.name == "get_weather" for tc in collector.tool_calls), (
            f"Expected get_weather in tool_calls, got: {collector.get_tool_names()}"
        )

    @pytest.mark.asyncio
    async def test_tool_call_args_contain_location(self, trajectory_run):
        """The captured tool call args must include the location the user asked about."""
        app, collector = trajectory_run
        location = "Berlin"
        inp = {"messages": [Message.text_message(f"Get the weather in {location}")]}
        await app.ainvoke(inp, config={"thread_id": "traj-tool-args", "recursion_limit": 10})

        weather_calls = [tc for tc in collector.tool_calls if tc.name == "get_weather"]
        print(f"\n  get_weather calls = {weather_calls}")
        assert weather_calls, "get_weather was never called"

        args_values = " ".join(str(v) for v in weather_calls[0].args.values()).lower()
        assert location.lower() in args_values, (
            f"Expected '{location}' in tool args, got: {weather_calls[0].args}"
        )

    @pytest.mark.asyncio
    async def test_tool_result_populated_in_collector(self, trajectory_run):
        """Each captured tool call must have its result field populated.

        PublisherCallback fires after tool execution completes (END event),
        so result should always be present.
        """
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Madrid please")]}
        await app.ainvoke(inp, config={"thread_id": "traj-tool-result", "recursion_limit": 10})

        print(f"\n  tool_calls = {collector.tool_calls}")
        assert collector.tool_calls, "No tool calls captured"
        for tc in collector.tool_calls:
            assert tc.result is not None, (
                f"Tool call '{tc.name}' has no result — END event not captured"
            )
            assert "sunny" in str(tc.result).lower(), (
                f"Tool result doesn't contain 'sunny': {tc.result}"
            )

    # ------------------------------------------------------------------
    # 5c. Timing
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_duration_is_positive_after_run(self, trajectory_run):
        """duration must be > 0 and reflect actual wall-clock time."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Rome?"
                                                  " Use get_weather tool.")]}
        await app.ainvoke(inp, config={"thread_id": "traj-duration", "recursion_limit": 10})

        print(f"\n  duration     = {collector.duration:.3f}s")
        print(f"  start_time   = {collector.start_time}")
        print(f"  end_time     = {collector.end_time}")
        assert collector.start_time is not None, "start_time not set"
        assert collector.end_time is not None, "end_time not set"
        assert collector.end_time >= collector.start_time
        assert collector.duration > 0, f"duration={collector.duration} — expected > 0"

    # ------------------------------------------------------------------
    # 5d. No-tool path — collector stays clean
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_no_tool_calls_for_general_query(self, trajectory_run):
        """For a general knowledge question MAIN runs once and calls no tools.

        Verifies the collector correctly captures the shorter execution path.
        """
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message(CAPITAL_QUESTION.conversation[0].user_content.get_text())]}
        await app.ainvoke(inp, config={"thread_id": "traj-no-tool", "recursion_limit": 10})

        print(f"\n  node_visits = {collector.node_visits}")
        print(f"  tool_calls  = {collector.tool_calls}")
        assert "MAIN" in collector.node_visits, "MAIN node was never visited"
        assert len(collector.tool_calls) == 0, (
            f"Expected no tool calls for general query, got: {collector.get_tool_names()}"
        )
        assert collector.node_visits.count("MAIN") == 1, (
            f"Expected MAIN visited exactly once (no tool → no second pass), "
            f"got: {collector.node_visits}"
        )

    # ------------------------------------------------------------------
    # 5e. to_dict serialisation
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_collector_to_dict_is_complete(self, trajectory_run):
        """to_dict() must include all fields and be JSON-serialisable."""
        import json

        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Sydney please")]}
        await app.ainvoke(inp, config={"thread_id": "traj-dict", "recursion_limit": 10})

        d = collector.to_dict()
        serialized = json.dumps(d, default=str)  # must not raise

        assert "trajectory" in d
        assert "tool_calls" in d
        assert "node_visits" in d
        assert "duration_seconds" in d
        assert d["duration_seconds"] > 0
        assert len(d["node_visits"]) >= 1
        print(f"\n  to_dict = {json.loads(serialized).keys()}")
        print(f"  node_visits = {d['node_visits']}")
        print(f"  tool_calls  = {[t['name'] for t in d['tool_calls']]}")
        print(f"  duration    = {d['duration_seconds']:.3f}s")


# ---------------------------------------------------------------------------
# 6. AgentEvaluator backed by TrajectoryCollector
# ---------------------------------------------------------------------------

class TestCollectorEvaluator:
    """Verify AgentEvaluator works end-to-end using TrajectoryCollector.

    Uses the collector_evaluator_app fixture which compiles the graph with
    the collector's callback_manager and passes both to AgentEvaluator.
    AgentEvaluator resets the collector before each evaluate_case() call.
    """

    @pytest.mark.asyncio
    async def test_tool_name_match_via_collector(self, collector_evaluator_app, score_tracker):
        """Tool name criterion should pass using collector-backed evaluator."""
        evaluator, _ = collector_evaluator_app
        result = await evaluator.evaluate_case(NYC)
        score_tracker.append(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_response_match_via_collector(self, collector_evaluator_app, score_tracker):
        """Response match criterion should pass using collector's final_response."""
        from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig
        evaluator, collector = collector_evaluator_app
        evaluator.config = EvalConfig(criteria={
            "response_match_score": CriterionConfig.llm_judge(threshold=0.8),
        })
        evaluator.criteria = evaluator._build_criteria()
        result = await evaluator.evaluate_case(NYC)
        score_tracker.append(result)
        print(f"\n  LLM judge — case '{NYC.name}':")
        _print_llm_scores(result)
        assert result.passed, _failure_msg(result)

    @pytest.mark.asyncio
    async def test_collector_resets_between_cases(self, collector_evaluator_app):
        """Collector must be reset between cases so data doesn't bleed across runs."""
        evaluator, collector = collector_evaluator_app
        await evaluator.evaluate_case(NYC)
        first_tool_count = len(collector.tool_calls)

        await evaluator.evaluate_case(LONDON)
        second_tool_count = len(collector.tool_calls)

        # After reset, each case starts fresh — tool_calls should reflect one case only
        assert second_tool_count == first_tool_count, (
            f"Collector not reset between cases: "
            f"first={first_tool_count}, second={second_tool_count}"
        )

    @pytest.mark.asyncio
    async def test_collector_final_response_populated(self, collector_evaluator_app):
        """After evaluate_case(), collector.final_response must be non-empty."""
        evaluator, collector = collector_evaluator_app
        await evaluator.evaluate_case(NYC)
        assert collector.final_response, (
            "collector.final_response is empty after evaluate_case()"
        )


# ---------------------------------------------------------------------------
# 7. Intermediate node response tracking
# ---------------------------------------------------------------------------

class TestIntermediateNodeResponses:
    """Verify that input + output are captured per AI node invocation.

    Uses TrajectoryCollector.node_responses — one NodeResponse per node visit —
    to assert that both the input context and the LLM output are recorded at
    each intermediate step, not just at the final answer.
    """

    @pytest.mark.asyncio
    async def test_node_responses_captured(self, trajectory_run):
        """node_responses must have one entry per AI node visit after a tool-using run."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("What is the weather in Amsterdam?")]}
        await app.ainvoke(inp, config={"thread_id": "traj-nr-basic", "recursion_limit": 10})

        print(f"\n  node_responses = {collector.node_responses}")
        assert len(collector.node_responses) > 0, "No node responses captured"
        assert len(collector.node_responses) == len(collector.node_visits), (
            "node_responses count should match node_visits count — one entry per node invocation"
        )

    @pytest.mark.asyncio
    async def test_input_messages_populated(self, trajectory_run):
        """Each node_response must have input_messages (the context going into that node)."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Vienna? Use get_weather.")]}
        await app.ainvoke(inp, config={"thread_id": "traj-nr-input", "recursion_limit": 10})

        print(f"\n  node_responses = {collector.node_responses}")
        # At least the second MAIN visit (after tool result) should have input_messages
        assert any(
            len(nr.input_messages) > 0 for nr in collector.node_responses
        ), "No node_response has input_messages — input extraction from state failed"

    @pytest.mark.asyncio
    async def test_intermediate_turn_has_tool_call_flag(self, trajectory_run):
        """The first MAIN invocation (routing to tool) must have has_tool_calls=True."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Vienna?")]}
        await app.ainvoke(inp, config={"thread_id": "traj-nr-flag", "recursion_limit": 10})

        routing_turns = [nr for nr in collector.node_responses if nr.has_tool_calls]
        print(f"\n  routing_turns = {routing_turns}")
        assert routing_turns, (
            "No node_response with has_tool_calls=True — intermediate tool decision not captured"
        )

    @pytest.mark.asyncio
    async def test_final_response_is_non_empty(self, trajectory_run):
        """collector.final_response must be a non-empty string after a successful run."""
        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("What is the weather in Oslo?")]}
        await app.ainvoke(inp, config={"thread_id": "traj-nr-final", "recursion_limit": 10})

        print(f"\n  final_response = {collector.final_response!r}")
        assert collector.final_response, "final_response is empty — is_final node not captured"
        assert len(collector.final_response.strip()) > 0

    @pytest.mark.asyncio
    async def test_to_dict_includes_node_responses_and_final_response(self, trajectory_run):
        """to_dict() must include 'node_responses' and 'final_response' keys with valid data."""
        import json

        app, collector = trajectory_run
        inp = {"messages": [Message.text_message("Weather in Stockholm?")]}
        await app.ainvoke(inp, config={"thread_id": "traj-nr-dict", "recursion_limit": 10})

        d = collector.to_dict()
        json.dumps(d, default=str)  # must not raise

        assert "node_responses" in d, "to_dict() missing 'node_responses'"
        assert "final_response" in d, "to_dict() missing 'final_response'"
        assert isinstance(d["node_responses"], list)
        assert len(d["node_responses"]) > 0
        print(f"\n  node_responses count = {len(d['node_responses'])}")
        print(f"  final_response = {d['final_response']!r}")

        # Each entry must have required keys
        required_keys = {"node_name", "input_messages", "response_text", "has_tool_calls",
                         "tool_call_names", "is_final", "timestamp"}
        for entry in d["node_responses"]:
            assert required_keys.issubset(entry.keys()), (
                f"node_response entry missing keys: {required_keys - entry.keys()}"
            )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _failure_msg(result) -> str:
    lines = [f"Case '{result.name}' failed:"]
    for cr in result.criterion_results:
        if not cr.passed:
            lines.append(f"  [{cr.criterion}] score={cr.score:.2f}  reason={cr.reason}")
    return "\n".join(lines)


def _print_llm_scores(result) -> None:
    """Print score + reasoning for every criterion that used an LLM judge."""
    for cr in result.criterion_results:
        if cr.reason is not None:  # only LLM-judge criteria populate reason
            status = "PASS" if cr.passed else "FAIL"
            print(f"  [{status}] {cr.criterion}: score={cr.score:.2f}")
            print(f"         reason: {cr.reason}")
