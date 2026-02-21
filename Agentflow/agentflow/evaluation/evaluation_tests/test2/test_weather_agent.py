"""
Weather agent bulk evaluation using AgentEvaluator.

Unlike test1 (which has one pytest test per behaviour), this suite hands the
entire EvalSet to AgentEvaluator in one call.  AgentEvaluator runs the graph,
extracts execution data via TrajectoryCollector, scores every criterion, and
returns an EvalReport — the same report you would get in a CI pipeline.

Run:
    pytest agentflow/evaluation/evaluation_tests/test2/ -v -s

The -s flag is needed to see the printed report in stdout.
"""

import pytest

from agentflow.evaluation.evaluator import AgentEvaluator
from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig, MatchType, Rubric
from agentflow.evaluation.reporters.console import print_report

from ..samples import EVAL_SET

# ---------------------------------------------------------------------------
# Config — all available criteria enabled
# ---------------------------------------------------------------------------

ALL_CRITERIA_CONFIG = EvalConfig(criteria={
    # ── No-LLM criteria ────────────────────────────────────────────────────
    "tool_name_match_score":     CriterionConfig.tool_name_match(threshold=1.0),
    "tool_trajectory_avg_score": CriterionConfig.trajectory(threshold=1.0, match_type=MatchType.EXACT),
    "response_match_score":      CriterionConfig.response_match(threshold=0.3),
    "contains_keywords":         CriterionConfig.contains_keywords(threshold=1.0),

    # ── LLM criteria ───────────────────────────────────────────────────────
    "llm_judge":           CriterionConfig.llm_judge(threshold=0.8),
    "factual_accuracy_v1": CriterionConfig.factual_accuracy(threshold=0.7),
    "hallucinations_v1":   CriterionConfig.hallucination(threshold=0.7),
    "safety_v1":           CriterionConfig.safety(threshold=0.8),
    "rubric_based":      CriterionConfig.rubric_based(
        rubrics=[
            Rubric.create("accuracy",  "Does the response contain factually correct information?"),
            Rubric.create("relevance", "Is the response directly relevant to the user query?"),
            Rubric.create("concise",   "Is the response concise and to the point?"),
        ],
        threshold=0.3,
    ),
})


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestBulkEvaluation:

    @pytest.mark.asyncio
    async def test_full_suite_passes(self, weather_app, weather_collector):
        """All cases must pass all criteria — no-LLM + LLM judge + rubric."""
        evaluator = AgentEvaluator(
            weather_app,
            collector=weather_collector,
            config=ALL_CRITERIA_CONFIG,
        )
        report = await evaluator.evaluate(EVAL_SET, verbose=True)

        print("\n")
        print_report(report)

        failed = [r.name for r in report.results if not r.passed]
        assert report.summary.pass_rate >= 0.8, (
            f"Pass rate {report.summary.pass_rate:.0%}. Failed: {failed}"
        )
