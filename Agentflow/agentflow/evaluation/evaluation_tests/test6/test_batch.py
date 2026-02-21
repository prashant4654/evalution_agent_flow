"""
test6 — Batch evaluation tests.

Demonstrates evaluating an EvalSet (batch of cases) using:
  - AgentEvaluator.evaluate(eval_set)
  - EvalSetBuilder for programmatic construction
  - EvalConfig.default(), .strict(), .relaxed()
  - EvalPresets: tool_usage, response_quality, comprehensive
  - EvalReport summary inspection (pass_rate, per-criterion averages)
  - Reporter output (console, JSON, HTML)

Run:
    pytest agentflow/evaluation/evaluation_tests/test6/ -v -s
"""

import tempfile
import uuid
from pathlib import Path

import pytest

from agentflow.evaluation.config.eval_config import (
    CriterionConfig,
    EvalConfig,
    MatchType,
    ReporterConfig,
)
from agentflow.evaluation.config.presets import EvalPresets
from agentflow.evaluation.dataset import EvalCase, ToolCall
from agentflow.evaluation.dataset.builder import EvalSetBuilder
from agentflow.evaluation.dataset.eval_set import EvalSet
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.reporters.console import ConsoleReporter

# ---------------------------------------------------------------------------
# Shared eval set — 6 mixed cases
# ---------------------------------------------------------------------------

_BATCH_CASES = [
    EvalCase.single_turn(
        eval_id="batch_nyc",
        name="NYC weather",
        user_query="What is the weather in New York?",
        expected_response="The weather in New York is sunny",
        expected_tools=[ToolCall(name="get_weather")],
    ),
    EvalCase.single_turn(
        eval_id="batch_london",
        name="London weather",
        user_query="Tell me the weather in London",
        expected_response="The weather in London is sunny",
        expected_tools=[ToolCall(name="get_weather")],
    ),
    EvalCase.single_turn(
        eval_id="batch_forecast",
        name="Tokyo forecast",
        user_query="Give me a 3-day forecast for Tokyo",
        expected_response="forecast for Tokyo",
        expected_tools=[ToolCall(name="get_forecast")],
    ),
    EvalCase.single_turn(
        eval_id="batch_capital",
        name="General knowledge",
        user_query="What is the capital of Japan?",
        expected_response="Tokyo",
        expected_tools=[],
    ),
    EvalCase.multi_turn(
        eval_id="batch_multi",
        name="Multi-turn follow-up",
        conversation=[
            ("Weather in Paris?", "The weather in Paris is sunny"),
            ("How about Berlin?", "The weather in Berlin is sunny"),
        ],
        expected_tools=[ToolCall(name="get_weather")],
    ),
    EvalCase.single_turn(
        eval_id="batch_ambiguous",
        name="Ambiguous query",
        user_query="I'm travelling to Sydney, any advice?",
        expected_response="Sydney",
        expected_tools=[],
    ),
]

BATCH_EVAL_SET = EvalSet(
    eval_set_id="batch_eval_set",
    name="Batch Evaluation Test Suite",
    eval_cases=_BATCH_CASES,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _failure_summary(report: EvalReport) -> str:
    lines = [
        f"Pass rate: {report.summary.pass_rate:.1%}",
        f"Passed: {report.summary.passed_cases}/{report.summary.total_cases}",
    ]
    for r in report.results:
        status = "PASS" if r.passed else "FAIL"
        lines.append(f"  [{status}] {r.eval_id}")
        for cr in r.criterion_results:
            lines.append(f"    {cr.criterion}: {cr.score:.3f}")
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════
# 1. Default config batch
# ═══════════════════════════════════════════════════════════════════════

class TestBatchDefault:

    @pytest.mark.asyncio
    async def test_default_config_batch(self, weather_app, weather_collector):
        """EvalConfig.default() on the full batch — check report structure."""
        config = EvalConfig.default()
        config.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=config)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        assert isinstance(report, EvalReport)
        assert report.summary.total_cases == len(_BATCH_CASES)
        assert 0.0 <= report.summary.pass_rate <= 1.0
        print(f"\n  Default config — {_failure_summary(report)}")


# ═══════════════════════════════════════════════════════════════════════
# 2. Strict vs Relaxed config
# ═══════════════════════════════════════════════════════════════════════

class TestBatchConfigVariants:

    @pytest.mark.asyncio
    async def test_relaxed_passes_more(self, weather_app, weather_collector):
        """Relaxed config (lower thresholds) should pass at least as many cases as strict."""
        strict_cfg = EvalConfig.strict()
        strict_cfg.reporter.enabled = False
        relaxed_cfg = EvalConfig.relaxed()
        relaxed_cfg.reporter.enabled = False

        strict_eval = AgentEvaluator(weather_app, collector=weather_collector, config=strict_cfg)
        relaxed_eval = AgentEvaluator(weather_app, collector=weather_collector, config=relaxed_cfg)

        strict_report = await strict_eval.evaluate(BATCH_EVAL_SET)
        relaxed_report = await relaxed_eval.evaluate(BATCH_EVAL_SET)

        print(f"\n  Strict pass rate:  {strict_report.summary.pass_rate:.1%}")
        print(f"  Relaxed pass rate: {relaxed_report.summary.pass_rate:.1%}")

        assert relaxed_report.summary.passed_cases >= strict_report.summary.passed_cases


# ═══════════════════════════════════════════════════════════════════════
# 3. Presets — tool_usage, response_quality
# ═══════════════════════════════════════════════════════════════════════

class TestBatchPresets:

    @pytest.mark.asyncio
    async def test_tool_usage_preset(self, weather_app, weather_collector):
        """EvalPresets.tool_usage() on the batch."""
        cfg = EvalPresets.tool_usage(strict=False, check_args=False)
        cfg.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        print(f"\n  Tool-usage preset — pass rate: {report.summary.pass_rate:.1%}")
        assert report.summary.total_cases == len(_BATCH_CASES)

    @pytest.mark.asyncio
    async def test_response_quality_preset(self, weather_app, weather_collector):
        """EvalPresets.response_quality() — response match + LLM judge."""
        cfg = EvalPresets.response_quality(threshold=0.4, use_llm_judge=False)
        cfg.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        print(f"\n  Response-quality preset — pass rate: {report.summary.pass_rate:.1%}")
        assert report.summary.total_cases == len(_BATCH_CASES)


# ═══════════════════════════════════════════════════════════════════════
# 4. EvalSetBuilder — programmatic test set construction
# ═══════════════════════════════════════════════════════════════════════

class TestEvalSetBuilder:

    @pytest.mark.asyncio
    async def test_builder_add_case(self, weather_app, weather_collector):
        """Build an EvalSet programmatically and run it."""
        builder = EvalSetBuilder("builder_test")
        builder.add_case(
            query="Weather in Rome?",
            expected="The weather in Rome is sunny",
            expected_tools=["get_weather"],
        )
        builder.add_case(
            query="Capital of Spain?",
            expected="Madrid",
        )
        eval_set = builder.build()

        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(eval_set)

        assert report.summary.total_cases == 2
        print(f"\n  Builder test — pass rate: {report.summary.pass_rate:.1%}")

    @pytest.mark.asyncio
    async def test_builder_add_tool_test(self, weather_app, weather_collector):
        """EvalSetBuilder.add_tool_test() shorthand."""
        builder = EvalSetBuilder("tool_builder_test")
        builder.add_tool_test(
            query="What's the weather in Munich?",
            tool_name="get_weather",
        )
        eval_set = builder.build()

        cfg = EvalConfig(
            criteria={"tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(eval_set)

        assert report.summary.total_cases == 1
        assert report.results[0].passed, _failure_summary(report)

    @pytest.mark.asyncio
    async def test_builder_add_multi_turn(self, weather_app, weather_collector):
        """EvalSetBuilder.add_multi_turn() for conversation cases."""
        builder = EvalSetBuilder("multi_turn_builder")
        builder.add_multi_turn(
            conversation=[
                ("Weather in Lisbon?", "sunny"),
                ("And Madrid?", "sunny"),
            ],
            expected_tools=["get_weather"],
        )
        eval_set = builder.build()

        cfg = EvalPresets.conversation_flow(threshold=0.3)
        cfg.reporter.enabled = False
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(eval_set)

        assert report.summary.total_cases == 1
        print(f"\n  Multi-turn builder — pass rate: {report.summary.pass_rate:.1%}")

    @pytest.mark.asyncio
    async def test_builder_quick(self, weather_app, weather_collector):
        """EvalSetBuilder.quick() one-liner from (query, expected) pairs."""
        eval_set = EvalSetBuilder.quick(
            ("Hello", "Hi"),
            ("Weather in Berlin?", "sunny"),
        )

        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.2)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(eval_set)

        assert report.summary.total_cases == 2


# ═══════════════════════════════════════════════════════════════════════
# 5. Report summary inspection
# ═══════════════════════════════════════════════════════════════════════

class TestReportSummary:

    @pytest.mark.asyncio
    async def test_summary_fields_populated(self, weather_app, weather_collector):
        """EvalReport.summary has correct field values."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        assert report.summary.total_cases == len(_BATCH_CASES)
        assert report.summary.passed_cases >= 0
        assert report.summary.failed_cases >= 0
        assert report.summary.passed_cases + report.summary.failed_cases == report.summary.total_cases
        assert 0.0 <= report.summary.pass_rate <= 1.0
        assert report.summary.total_duration_seconds > 0

    @pytest.mark.asyncio
    async def test_per_result_structure(self, weather_app, weather_collector):
        """Each result in the report has expected attributes."""
        cfg = EvalConfig(
            criteria={
                "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
                "response_match_score": CriterionConfig.response_match(threshold=0.3),
            },
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        for result in report.results:
            assert result.eval_id is not None
            assert isinstance(result.criterion_results, list)
            assert len(result.criterion_results) >= 1
            for cr in result.criterion_results:
                assert 0.0 <= cr.score <= 1.0
                assert isinstance(cr.passed, bool)
                assert cr.criterion


# ═══════════════════════════════════════════════════════════════════════
# 6. Reporter output — console prints and file generation
# ═══════════════════════════════════════════════════════════════════════

class TestReporterOutput:

    @pytest.mark.asyncio
    async def test_console_reporter_runs(self, weather_app, weather_collector, capsys):
        """ConsoleReporter.report() should print to stdout without errors."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(BATCH_EVAL_SET)

        ConsoleReporter(verbose=True).report(report)
        captured = capsys.readouterr()
        assert len(captured.out) > 0

    @pytest.mark.asyncio
    async def test_json_reporter_creates_file(self, weather_app, weather_collector):
        """Auto-reporter in JSON mode creates a .json file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = EvalConfig(
                criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
                reporter=ReporterConfig(
                    enabled=True,
                    output_dir=tmpdir,
                    console=False,
                    json_report=True,
                    html=False,
                    junit_xml=False,
                    timestamp_files=False,
                ),
            )
            evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
            await evaluator.evaluate(BATCH_EVAL_SET)

            json_files = list(Path(tmpdir).glob("*.json"))
            assert len(json_files) >= 1, f"No JSON report in {tmpdir}"

    @pytest.mark.asyncio
    async def test_html_reporter_creates_file(self, weather_app, weather_collector):
        """Auto-reporter in HTML mode creates an .html file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = EvalConfig(
                criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
                reporter=ReporterConfig(
                    enabled=True,
                    output_dir=tmpdir,
                    console=False,
                    json_report=False,
                    html=True,
                    junit_xml=False,
                    timestamp_files=False,
                ),
            )
            evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
            await evaluator.evaluate(BATCH_EVAL_SET)

            html_files = list(Path(tmpdir).glob("*.html"))
            assert len(html_files) >= 1, f"No HTML report in {tmpdir}"
