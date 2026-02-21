"""
test8 — QuickEval tests.

Demonstrates the QuickEval simplified evaluation interface — the easiest
way to run evaluations with minimal setup.

Methods covered:
    - QuickEval.check()              — single query/expected quick check
    - QuickEval.batch()              — batch from (query, expected) pairs
    - QuickEval.tool_usage()         — tool usage validation
    - QuickEval.conversation_flow()  — multi-turn conversation
    - QuickEval.preset()             — use any EvalPresets config
    - QuickEval.from_builder()       — use EvalSetBuilder
    - QuickEval.run_sync()           — synchronous wrapper

Run:
    pytest agentflow/evaluation/evaluation_tests/test8/ -v -s
"""

import pytest

from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig
from agentflow.evaluation.config.presets import EvalPresets
from agentflow.evaluation.dataset.builder import EvalSetBuilder
from agentflow.evaluation.dataset.eval_set import EvalCase, EvalSet, ToolCall
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.quick_eval import QuickEval

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _assert_report_valid(report: EvalReport):
    """Basic structural checks on an EvalReport."""
    assert isinstance(report, EvalReport)
    assert report.summary.total_cases >= 1
    assert 0.0 <= report.summary.pass_rate <= 1.0
    for r in report.results:
        assert r.eval_id is not None


# ═══════════════════════════════════════════════════════════════════════
# 1. QuickEval.check() — simplest one-liner evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalCheck:

    @pytest.mark.asyncio
    async def test_check_weather_query(self, weather_app, weather_collector):
        """Quick check: weather query with expected tool."""
        report = await QuickEval.check(
            graph=weather_app,
            collector=weather_collector,
            query="What is the weather in London?",
            expected_response_contains="sunny",
            expected_tools=["get_weather"],
            threshold=0.5,
            print_results=False,
        )
        _assert_report_valid(report)
        print(f"\n  check() pass rate: {report.summary.pass_rate:.1%}")

    @pytest.mark.asyncio
    async def test_check_without_tools(self, weather_app, weather_collector):
        """Quick check: general knowledge, no tools expected."""
        report = await QuickEval.check(
            graph=weather_app,
            collector=weather_collector,
            query="What is the capital of France?",
            expected_response_contains="Paris",
            threshold=0.3,
            print_results=False,
        )
        _assert_report_valid(report)

    @pytest.mark.asyncio
    async def test_check_with_exact_response(self, weather_app, weather_collector):
        """Quick check: use expected_response_equals for strict matching."""
        report = await QuickEval.check(
            graph=weather_app,
            collector=weather_collector,
            query="What's the weather in Tokyo?",
            expected_response_equals="The weather in Tokyo is sunny",
            expected_tools=["get_weather"],
            threshold=0.4,
            print_results=False,
        )
        _assert_report_valid(report)


# ═══════════════════════════════════════════════════════════════════════
# 2. QuickEval.batch() — multiple queries at once
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalBatch:

    @pytest.mark.asyncio
    async def test_batch_weather_queries(self, weather_app, weather_collector):
        """Batch test with three query-response pairs."""
        report = await QuickEval.batch(
            graph=weather_app,
            collector=weather_collector,
            test_pairs=[
                ("Weather in NYC?", "sunny"),
                ("Weather in London?", "sunny"),
                ("Capital of Spain?", "Madrid"),
            ],
            threshold=0.3,
            print_results=False,
        )
        _assert_report_valid(report)
        assert report.summary.total_cases == 3
        print(f"\n  batch() pass rate: {report.summary.pass_rate:.1%}")

    @pytest.mark.asyncio
    async def test_batch_returns_per_case_results(self, weather_app, weather_collector):
        """Each pair produces a separate result in the report."""
        report = await QuickEval.batch(
            graph=weather_app,
            collector=weather_collector,
            test_pairs=[
                ("Hello", "Hi"),
                ("Weather in Berlin?", "sunny"),
            ],
            threshold=0.2,
            print_results=False,
        )
        assert len(report.results) == 2
        for r in report.results:
            assert len(r.criterion_results) >= 1


# ═══════════════════════════════════════════════════════════════════════
# 3. QuickEval.tool_usage() — validate tool calling
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalToolUsage:

    @pytest.mark.asyncio
    async def test_tool_usage_strict(self, weather_app, weather_collector):
        """Validate tool usage with strict matching."""
        report = await QuickEval.tool_usage(
            graph=weather_app,
            collector=weather_collector,
            test_cases=[
                ("Weather in Paris?", "sunny", ["get_weather"]),
                ("Forecast for Tokyo?", "forecast", ["get_forecast"]),
            ],
            strict=True,
            print_results=False,
        )
        _assert_report_valid(report)
        assert report.summary.total_cases == 2
        print(f"\n  tool_usage() pass rate: {report.summary.pass_rate:.1%}")

    @pytest.mark.asyncio
    async def test_tool_usage_relaxed(self, weather_app, weather_collector):
        """Validate tool usage with relaxed (IN_ORDER) matching."""
        report = await QuickEval.tool_usage(
            graph=weather_app,
            collector=weather_collector,
            test_cases=[
                ("Weather in London?", "sunny", ["get_weather"]),
            ],
            strict=False,
            print_results=False,
        )
        _assert_report_valid(report)
        assert report.results[0].passed


# ═══════════════════════════════════════════════════════════════════════
# 4. QuickEval.conversation_flow() — multi-turn evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalConversation:

    @pytest.mark.asyncio
    async def test_conversation_flow(self, weather_app, weather_collector):
        """Multi-turn conversation evaluation via QuickEval."""
        report = await QuickEval.conversation_flow(
            graph=weather_app,
            collector=weather_collector,
            conversation=[
                ("What's the weather in London?", "sunny"),
                ("And in Paris?", "sunny"),
            ],
            threshold=0.3,
            print_results=False,
        )
        _assert_report_valid(report)
        assert report.summary.total_cases == 1
        print(f"\n  conversation_flow() pass rate: {report.summary.pass_rate:.1%}")


# ═══════════════════════════════════════════════════════════════════════
# 5. QuickEval.preset() — use any EvalPresets config
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalPreset:

    @pytest.mark.asyncio
    async def test_preset_quick_check(self, weather_app, weather_collector):
        """QuickEval.preset() with EvalPresets.quick_check()."""
        eval_set = EvalSet(
            eval_set_id="preset_test",
            name="Preset Quick Check",
            eval_cases=[
                EvalCase.single_turn(
                    eval_id="preset_1",
                    user_query="Weather in Rome?",
                    expected_response="sunny",
                    expected_tools=[ToolCall(name="get_weather")],
                ),
            ],
        )
        report = await QuickEval.preset(
            graph=weather_app,
            collector=weather_collector,
            preset=EvalPresets.quick_check(),
            eval_set=eval_set,
            print_results=False,
        )
        _assert_report_valid(report)

    @pytest.mark.asyncio
    async def test_preset_tool_usage(self, weather_app, weather_collector):
        """QuickEval.preset() with EvalPresets.tool_usage()."""
        eval_set = EvalSet(
            eval_set_id="preset_tool",
            name="Preset Tool Usage",
            eval_cases=[
                EvalCase.single_turn(
                    eval_id="tool_1",
                    user_query="Get weather for Beijing",
                    expected_response="sunny",
                    expected_tools=[ToolCall(name="get_weather")],
                ),
            ],
        )
        report = await QuickEval.preset(
            graph=weather_app,
            collector=weather_collector,
            preset=EvalPresets.tool_usage(strict=False, check_args=False),
            eval_set=eval_set,
            print_results=False,
        )
        _assert_report_valid(report)
        print(f"\n  preset(tool_usage) pass rate: {report.summary.pass_rate:.1%}")


# ═══════════════════════════════════════════════════════════════════════
# 6. QuickEval.from_builder() — EvalSetBuilder integration
# ═══════════════════════════════════════════════════════════════════════

class TestQuickEvalBuilder:

    @pytest.mark.asyncio
    async def test_from_builder(self, weather_app, weather_collector):
        """QuickEval.from_builder() runs evaluation from a builder."""
        builder = EvalSetBuilder("quick_builder")
        builder.add_case(
            query="Weather in Amsterdam?",
            expected="sunny",
            expected_tools=["get_weather"],
        )
        builder.add_case(
            query="Capital of Brazil?",
            expected="Brasilia",
        )

        report = await QuickEval.from_builder(
            graph=weather_app,
            collector=weather_collector,
            builder=builder,
            print_results=False,
        )
        _assert_report_valid(report)
        assert report.summary.total_cases == 2

    @pytest.mark.asyncio
    async def test_from_builder_with_custom_config(self, weather_app, weather_collector):
        """QuickEval.from_builder() with a custom EvalConfig."""
        builder = EvalSetBuilder("custom_builder")
        builder.add_case(query="Weather in Oslo?", expected="sunny")

        config = EvalConfig(
            criteria={
                "response_match_score": CriterionConfig.response_match(threshold=0.3),
                "contains_keywords": CriterionConfig.contains_keywords(threshold=0.5),
            },
        )

        report = await QuickEval.from_builder(
            graph=weather_app,
            collector=weather_collector,
            builder=builder,
            config=config,
            print_results=False,
        )
        _assert_report_valid(report)
        # Should have 2 criterion results per case
        for r in report.results:
            assert len(r.criterion_results) == 2
