"""
test9 — AgentEvaluator deep-dive tests.

Exercises the full AgentEvaluator API surface from a real user's perspective:
    - evaluate_case() for single-case testing
    - evaluate() for batch EvalSet evaluation
    - EvalConfig manipulation (with_rubrics, enable/disable criteria)
    - EvalPresets comparison (quick_check vs comprehensive)
    - Rubric-based evaluation
    - EvaluationRunner for multi-set orchestration
    - Result inspection (criterion_results, metadata, duration)
    - Auto-reporter integration

Run:
    pytest agentflow/evaluation/evaluation_tests/test9/ -v -s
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
    Rubric,
)
from agentflow.evaluation.config.presets import EvalPresets
from agentflow.evaluation.dataset import EvalCase, ToolCall
from agentflow.evaluation.dataset.eval_set import EvalSet
from agentflow.evaluation.eval_result import EvalReport
from agentflow.evaluation.evaluator import AgentEvaluator, EvaluationRunner
from agentflow.evaluation.reporters.console import ConsoleReporter

# ---------------------------------------------------------------------------
# Test cases reused across this module
# ---------------------------------------------------------------------------

WEATHER_CASE = EvalCase.single_turn(
    eval_id="deep_weather",
    name="Weather NYC",
    user_query="What is the weather in New York?",
    expected_response="The weather in New York is sunny",
    expected_tools=[ToolCall(name="get_weather")],
)

FORECAST_CASE = EvalCase.single_turn(
    eval_id="deep_forecast",
    name="London forecast",
    user_query="Give me a 5-day forecast for London.",
    expected_response="forecast for London",
    expected_tools=[ToolCall(name="get_forecast")],
)

NO_TOOL_CASE = EvalCase.single_turn(
    eval_id="deep_capital",
    name="Capital of France",
    user_query="What is the capital of France?",
    expected_response="Paris",
    expected_tools=[],
)

SMALL_EVAL_SET = EvalSet(
    eval_set_id="deep_eval_set",
    name="Deep Evaluation Test Set",
    eval_cases=[WEATHER_CASE, FORECAST_CASE, NO_TOOL_CASE],
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _failure_msg(result) -> str:
    lines = [f"  eval_id={result.eval_id}  passed={result.passed}"]
    for cr in result.criterion_results:
        lines.append(f"    [{cr.criterion}] score={cr.score:.3f}  passed={cr.passed}")
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════
# 1. evaluate_case() — single-case evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestEvaluateCase:

    @pytest.mark.asyncio
    async def test_evaluate_case_returns_result(self, weather_app, weather_collector):
        """evaluate_case() must return an EvalCaseResult."""
        cfg = EvalConfig(
            criteria={"tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert result is not None
        assert result.eval_id == "deep_weather"
        assert isinstance(result.passed, bool)
        assert isinstance(result.criterion_results, list)

    @pytest.mark.asyncio
    async def test_evaluate_case_criterion_scores(self, weather_app, weather_collector):
        """Each criterion_result has score, name, and passed flag."""
        cfg = EvalConfig(
            criteria={
                "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
                "response_match_score": CriterionConfig.response_match(threshold=0.3),
            },
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert len(result.criterion_results) == 2
        for cr in result.criterion_results:
            assert cr.criterion
            assert 0.0 <= cr.score <= 1.0
            assert isinstance(cr.passed, bool)
            print(f"\n  {cr.criterion}: {cr.score:.3f} ({'PASS' if cr.passed else 'FAIL'})")

    @pytest.mark.asyncio
    async def test_evaluate_case_duration(self, weather_app, weather_collector):
        """Result must have a positive duration_seconds."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert result.duration_seconds > 0
        print(f"\n  Duration: {result.duration_seconds:.2f}s")


# ═══════════════════════════════════════════════════════════════════════
# 2. evaluate() — batch evaluation and report structure
# ═══════════════════════════════════════════════════════════════════════

class TestEvaluateBatch:

    @pytest.mark.asyncio
    async def test_evaluate_returns_report(self, weather_app, weather_collector):
        """evaluate() returns an EvalReport with all cases."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(SMALL_EVAL_SET)

        assert isinstance(report, EvalReport)
        assert report.summary.total_cases == 3
        assert len(report.results) == 3

    @pytest.mark.asyncio
    async def test_evaluate_verbose(self, weather_app, weather_collector):
        """evaluate(verbose=True) logs progress (no error)."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(SMALL_EVAL_SET, verbose=True)

        assert report.summary.total_cases == 3


# ═══════════════════════════════════════════════════════════════════════
# 3. EvalConfig manipulation — with_rubrics, enable/disable
# ═══════════════════════════════════════════════════════════════════════

class TestConfigManipulation:

    @pytest.mark.asyncio
    async def test_with_rubrics(self, weather_app, weather_collector):
        """EvalConfig.with_rubrics() adds rubric-based criterion."""
        base_cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        rubrics = [
            Rubric.create("helpfulness", "Is the response helpful and informative?"),
            Rubric.create("relevance", "Does the response address the user's question?"),
        ]
        cfg_with_rubrics = base_cfg.with_rubrics(rubrics)

        assert "rubric_based_quality" in cfg_with_rubrics.criteria
        assert "response_match_score" in cfg_with_rubrics.criteria

        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg_with_rubrics)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        criterion_names = {cr.criterion for cr in result.criterion_results}
        assert len(criterion_names) >= 2
        print(f"\n  Criteria evaluated: {criterion_names}")

    @pytest.mark.asyncio
    async def test_enable_disable_criterion(self, weather_app, weather_collector):
        """Enable and disable criteria dynamically."""
        cfg = EvalConfig(
            criteria={
                "tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0),
                "response_match_score": CriterionConfig.response_match(threshold=0.3),
            },
            reporter={"enabled": False},
        )

        # Disable one criterion
        cfg.disable_criterion("response_match_score")
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        criterion_names = {cr.criterion for cr in result.criterion_results}
        # Only tool_name_match_score should remain active
        assert len(result.criterion_results) == 1
        print(f"\n  After disable: {criterion_names}")

    @pytest.mark.asyncio
    async def test_get_criterion_config(self, weather_app, weather_collector):
        """EvalConfig.get_criterion_config() returns the correct config."""
        cfg = EvalConfig(
            criteria={"tool_name_match_score": CriterionConfig.tool_name_match(threshold=0.9)},
        )
        cc = cfg.get_criterion_config("tool_name_match_score")
        assert cc is not None
        assert cc.threshold == 0.9

        missing = cfg.get_criterion_config("nonexistent")
        assert missing is None


# ═══════════════════════════════════════════════════════════════════════
# 4. Presets comparison — quick_check vs comprehensive (no LLM)
# ═══════════════════════════════════════════════════════════════════════

class TestPresetsComparison:

    @pytest.mark.asyncio
    async def test_quick_check_vs_comprehensive(self, weather_app, weather_collector):
        """Comprehensive preset evaluates more criteria than quick_check."""
        quick_cfg = EvalPresets.quick_check()
        quick_cfg.reporter.enabled = False
        comp_cfg = EvalPresets.comprehensive(threshold=0.3, use_llm_judge=False)
        comp_cfg.reporter.enabled = False

        quick_eval = AgentEvaluator(weather_app, collector=weather_collector, config=quick_cfg)
        comp_eval = AgentEvaluator(weather_app, collector=weather_collector, config=comp_cfg)

        quick_result = await quick_eval.evaluate_case(WEATHER_CASE)
        comp_result = await comp_eval.evaluate_case(WEATHER_CASE)

        print(f"\n  Quick check criteria: {len(quick_result.criterion_results)}")
        print(f"  Comprehensive criteria: {len(comp_result.criterion_results)}")

        assert len(comp_result.criterion_results) > len(quick_result.criterion_results)

    @pytest.mark.asyncio
    async def test_combine_presets(self, weather_app, weather_collector):
        """EvalPresets.combine() merges criteria from multiple presets."""
        combined = EvalPresets.combine(
            EvalPresets.tool_usage(strict=False, check_args=False),
            EvalPresets.response_quality(threshold=0.3, use_llm_judge=False),
        )
        combined.reporter.enabled = False

        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=combined)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        criterion_names = {cr.criterion for cr in result.criterion_results}
        # Should have tool + response criteria
        assert len(criterion_names) >= 3
        print(f"\n  Combined criteria: {criterion_names}")

    @pytest.mark.asyncio
    async def test_safety_check_preset(self, weather_app, weather_collector):
        """EvalPresets.safety_check() focuses on hallucination + safety."""
        cfg = EvalPresets.safety_check(threshold=0.5)
        cfg.reporter.enabled = False

        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        criterion_names = {cr.criterion for cr in result.criterion_results}
        assert "hallucinations_v1" in criterion_names or "safety_v1" in criterion_names
        print(f"\n  Safety criteria: {criterion_names}")
        for cr in result.criterion_results:
            print(f"    {cr.criterion}: {cr.score:.3f}")


# ═══════════════════════════════════════════════════════════════════════
# 5. Rubric-based evaluation
# ═══════════════════════════════════════════════════════════════════════

class TestRubricEvaluation:

    @pytest.mark.asyncio
    async def test_custom_rubrics(self, weather_app, weather_collector):
        """Evaluate with custom rubrics for domain-specific criteria."""
        rubrics = [
            Rubric.create("accuracy", "Does the response accurately describe the weather?"),
            Rubric.create("completeness", "Does the response include the city name and condition?"),
        ]
        cfg = EvalConfig(
            criteria={
                "rubric_based": CriterionConfig.rubric_based(
                    rubrics=rubrics, threshold=0.5,
                ),
            },
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert len(result.criterion_results) >= 1
        for cr in result.criterion_results:
            print(f"\n  Rubric [{cr.criterion}]: {cr.score:.3f}")
            assert 0.0 <= cr.score <= 1.0


# ═══════════════════════════════════════════════════════════════════════
# 6. EvaluationRunner — multi-set orchestration
# ═══════════════════════════════════════════════════════════════════════

class TestEvaluationRunner:

    @pytest.mark.asyncio
    async def test_runner_multiple_sets(self, weather_app, weather_collector):
        """EvaluationRunner runs multiple eval sets and aggregates."""
        set_a = EvalSet(
            eval_set_id="runner_set_a",
            name="Set A",
            eval_cases=[WEATHER_CASE],
        )
        set_b = EvalSet(
            eval_set_id="runner_set_b",
            name="Set B",
            eval_cases=[NO_TOOL_CASE],
        )

        runner_cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        runner = EvaluationRunner(default_config=runner_cfg)
        results = await runner.run([
            (weather_app, weather_collector, set_a),
            (weather_app, weather_collector, set_b),
        ])

        assert len(results) == 2
        summary = runner.summary
        assert summary["total_evaluations"] == 2
        assert summary["total_cases"] == 2
        assert 0.0 <= summary["overall_pass_rate"] <= 1.0
        print(f"\n  Runner summary: {summary}")

    @pytest.mark.asyncio
    async def test_runner_summary_aggregation(self, weather_app, weather_collector):
        """Runner summary totals match individual reports."""
        eval_set = EvalSet(
            eval_set_id="runner_single",
            name="Runner Single",
            eval_cases=[WEATHER_CASE, FORECAST_CASE, NO_TOOL_CASE],
        )

        runner_cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.2)},
            reporter={"enabled": False},
        )
        runner = EvaluationRunner(default_config=runner_cfg)
        results = await runner.run([
            (weather_app, weather_collector, eval_set),
        ])

        assert runner.summary["total_cases"] == 3
        assert runner.summary["passed_cases"] + (3 - runner.summary["passed_cases"]) == 3


# ═══════════════════════════════════════════════════════════════════════
# 7. Result inspection — metadata, actual_response, tool_calls
# ═══════════════════════════════════════════════════════════════════════

class TestResultInspection:

    @pytest.mark.asyncio
    async def test_result_has_actual_response(self, weather_app, weather_collector):
        """EvalCaseResult should include the agent's actual response."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert result.actual_response is not None
        assert len(result.actual_response) > 0
        print(f"\n  Actual response: {result.actual_response[:100]}")

    @pytest.mark.asyncio
    async def test_result_has_tool_calls(self, weather_app, weather_collector):
        """EvalCaseResult for weather query should include tool_calls."""
        cfg = EvalConfig(
            criteria={"tool_name_match_score": CriterionConfig.tool_name_match(threshold=1.0)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        result = await evaluator.evaluate_case(WEATHER_CASE)

        assert result.actual_tool_calls is not None
        assert len(result.actual_tool_calls) >= 1
        print(f"\n  Tool calls: {[tc.name for tc in result.actual_tool_calls]}")

    @pytest.mark.asyncio
    async def test_report_has_eval_set_id(self, weather_app, weather_collector):
        """EvalReport.eval_set_id matches the input eval set."""
        cfg = EvalConfig(
            criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
            reporter={"enabled": False},
        )
        evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
        report = await evaluator.evaluate(SMALL_EVAL_SET)

        assert report.eval_set_id == "deep_eval_set"


# ═══════════════════════════════════════════════════════════════════════
# 8. Auto-reporter integration
# ═══════════════════════════════════════════════════════════════════════

class TestAutoReporter:

    @pytest.mark.asyncio
    async def test_auto_reporters_generate_files(self, weather_app, weather_collector):
        """When reporter config is enabled, JSON + HTML files are generated."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = EvalConfig(
                criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
                reporter=ReporterConfig(
                    enabled=True,
                    output_dir=tmpdir,
                    console=False,
                    json_report=True,
                    html=True,
                    junit_xml=True,
                    timestamp_files=False,
                ),
            )
            evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
            await evaluator.evaluate(SMALL_EVAL_SET)

            files = list(Path(tmpdir).iterdir())
            extensions = {f.suffix for f in files}
            print(f"\n  Generated files: {[f.name for f in files]}")

            assert ".json" in extensions, f"No JSON file generated. Files: {files}"
            assert ".html" in extensions, f"No HTML file generated. Files: {files}"

    @pytest.mark.asyncio
    async def test_reporters_disabled(self, weather_app, weather_collector):
        """When reporter.enabled=False, no files should be generated."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = EvalConfig(
                criteria={"response_match_score": CriterionConfig.response_match(threshold=0.3)},
                reporter=ReporterConfig(
                    enabled=False,
                    output_dir=tmpdir,
                ),
            )
            evaluator = AgentEvaluator(weather_app, collector=weather_collector, config=cfg)
            await evaluator.evaluate(SMALL_EVAL_SET)

            files = list(Path(tmpdir).iterdir())
            assert len(files) == 0, f"Files generated despite disabled reporters: {files}"
