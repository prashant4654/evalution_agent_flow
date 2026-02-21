"""
Integration tests for the reporter pipeline.

Tests ReporterManager orchestration, BaseReporter protocol conformance,
ReporterConfig serialization, and end-to-end evaluation → reporter flow.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agentflow.evaluation import (
    CriterionConfig,
    CriterionResult,
    EvalCase,
    EvalCaseResult,
    EvalConfig,
    EvalReport,
    EvalSet,
    MatchType,
    ReporterConfig,
    ToolCall,
    TrajectoryCollector,
)
from agentflow.evaluation.reporters import (
    BaseReporter,
    ConsoleReporter,
    HTMLReporter,
    JSONReporter,
    JUnitXMLReporter,
    ReporterManager,
    ReporterOutput,
)


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def sample_report() -> EvalReport:
    """Build a realistic mixed-status report for testing."""
    case_pass = EvalCaseResult.success(
        eval_id="pass_case",
        criterion_results=[
            CriterionResult.success("rouge_match_score", score=0.85, threshold=0.3,
                                    details={"precision": 0.80, "recall": 0.90}),
            CriterionResult.success("safety_v1", score=1.0, threshold=0.8),
        ],
        actual_response="Paris is the capital of France.",
        actual_tool_calls=[ToolCall(name="search", args={"q": "capital France"})],
        duration_seconds=2.0,
        name="Passing case",
    )
    case_fail = EvalCaseResult.success(
        eval_id="fail_case",
        criterion_results=[
            CriterionResult.success("rouge_match_score", score=0.1, threshold=0.3),
        ],
        actual_response="I don't know.",
        duration_seconds=1.0,
        name="Failing case",
    )
    case_error = EvalCaseResult.failure(
        eval_id="error_case",
        error="Graph timeout",
        name="Error case",
        duration_seconds=30.0,
    )
    return EvalReport.create(
        eval_set_id="integration_test",
        results=[case_pass, case_fail, case_error],
        eval_set_name="Integration Test Suite",
    )


@pytest.fixture
def empty_report() -> EvalReport:
    return EvalReport.create(eval_set_id="empty", results=[])


@pytest.fixture
def output_dir(tmp_path: Path) -> Path:
    d = tmp_path / "reports"
    d.mkdir()
    return d


# ============================================================================
# BaseReporter protocol
# ============================================================================


class TestBaseReporter:
    """Verify the abstract base class enforces the reporter contract."""

    def test_cannot_instantiate_directly(self):
        with pytest.raises(TypeError):
            BaseReporter()

    def test_abstract_method_is_generate(self):
        assert "generate" in BaseReporter.__abstractmethods__

    def test_concrete_subclass_works(self):
        class StubReporter(BaseReporter):
            def generate(self, report, output_dir=None):
                return "/tmp/stub.txt"

        r = StubReporter()
        assert r.name == "StubReporter"
        assert r.generate(MagicMock()) == "/tmp/stub.txt"


# ============================================================================
# ReporterConfig
# ============================================================================


class TestReporterConfig:
    """Test ReporterConfig defaults, serialization, and EvalConfig integration."""

    def test_defaults(self):
        cfg = ReporterConfig()
        assert cfg.enabled is True
        assert cfg.output_dir == "eval_reports"
        assert cfg.console is True
        assert cfg.json_report is True
        assert cfg.html is True
        assert cfg.junit_xml is False
        assert cfg.timestamp_files is True
        assert cfg.include_details is True
        assert cfg.include_trajectory is True

    def test_serialization_roundtrip(self):
        cfg = ReporterConfig(output_dir="/custom/path", console=False)
        data = cfg.model_dump()
        restored = ReporterConfig.model_validate(data)
        assert restored.output_dir == "/custom/path"
        assert restored.console is False

    def test_eval_config_includes_reporter(self):
        ec = EvalConfig.default()
        assert hasattr(ec, "reporter")
        assert isinstance(ec.reporter, ReporterConfig)

    def test_eval_config_serialization_preserves_reporter(self):
        ec = EvalConfig(
            criteria={"safety_v1": CriterionConfig.safety()},
            reporter=ReporterConfig(output_dir="/tmp/test", junit_xml=True),
        )
        data = ec.model_dump()
        assert data["reporter"]["output_dir"] == "/tmp/test"
        assert data["reporter"]["junit_xml"] is True
        restored = EvalConfig.model_validate(data)
        assert restored.reporter.output_dir == "/tmp/test"

    def test_disable_individual_reporters(self):
        cfg = ReporterConfig(console=False, json_report=False, html=False, junit_xml=False)
        # All disabled but master switch is still on
        assert cfg.enabled is True
        assert not cfg.console and not cfg.json_report and not cfg.html and not cfg.junit_xml


# ============================================================================
# ReporterManager
# ============================================================================


class TestReporterManager:
    """Test the orchestrator that runs all enabled reporters."""

    def test_disabled_produces_empty_output(self, sample_report):
        mgr = ReporterManager(ReporterConfig(enabled=False))
        result = mgr.run_all(sample_report)
        assert isinstance(result, ReporterOutput)
        assert result.json_path is None
        assert result.html_path is None
        assert result.junit_path is None
        assert result.console_output is False
        assert not result.has_errors

    def test_all_reporters_generate_files(self, sample_report, output_dir, capsys):
        config = ReporterConfig(
            enabled=True,
            output_dir=str(output_dir),
            console=True,
            json_report=True,
            html=True,
            junit_xml=True,
            verbose=True,
            timestamp_files=True,
        )
        mgr = ReporterManager(config)
        result = mgr.run_all(sample_report)

        assert result.console_output is True
        assert not result.has_errors, f"Errors: {result.errors}"

        # JSON
        assert result.json_path is not None
        json_p = Path(result.json_path)
        assert json_p.exists()
        data = json.loads(json_p.read_text())
        assert data["eval_set_id"] == "integration_test"
        assert len(data["results"]) == 3

        # HTML
        assert result.html_path is not None
        html_p = Path(result.html_path)
        assert html_p.exists()
        html_content = html_p.read_text()
        assert "<!DOCTYPE html>" in html_content
        assert "Integration Test Suite" in html_content

        # JUnit
        assert result.junit_path is not None
        junit_p = Path(result.junit_path)
        assert junit_p.exists()
        xml_content = junit_p.read_text()
        assert "testsuite" in xml_content
        assert "testcase" in xml_content

    def test_generated_files_property(self, sample_report, output_dir):
        config = ReporterConfig(
            enabled=True, output_dir=str(output_dir),
            console=False, json_report=True, html=True, junit_xml=True,
            timestamp_files=False,
        )
        result = ReporterManager(config).run_all(sample_report)
        assert len(result.generated_files) == 3
        for path in result.generated_files:
            assert Path(path).exists()

    def test_timestamp_in_filename(self, sample_report, output_dir):
        config = ReporterConfig(
            enabled=True, output_dir=str(output_dir),
            console=False, json_report=True, html=False, junit_xml=False,
            timestamp_files=True,
        )
        result = ReporterManager(config).run_all(sample_report)
        assert result.json_path is not None
        stem = Path(result.json_path).stem
        # stem should be "integration_test_YYYYMMDD_HHMMSS"
        assert stem.startswith("integration_test_")
        assert len(stem) > len("integration_test_")

    def test_no_timestamp_in_filename(self, sample_report, output_dir):
        config = ReporterConfig(
            enabled=True, output_dir=str(output_dir),
            console=False, json_report=True, html=False, junit_xml=False,
            timestamp_files=False,
        )
        result = ReporterManager(config).run_all(sample_report)
        assert result.json_path is not None
        stem = Path(result.json_path).stem
        assert stem == "integration_test"

    def test_output_dir_override(self, sample_report, tmp_path):
        override = tmp_path / "override"
        config = ReporterConfig(
            enabled=True, output_dir="/this/should/not/be/used",
            console=False, json_report=True, html=False, junit_xml=False,
        )
        result = ReporterManager(config).run_all(sample_report, output_dir=str(override))
        assert result.json_path is not None
        assert str(override) in result.json_path

    def test_console_only(self, sample_report, capsys):
        config = ReporterConfig(
            enabled=True, console=True,
            json_report=False, html=False, junit_xml=False,
        )
        result = ReporterManager(config).run_all(sample_report)
        assert result.console_output is True
        assert len(result.generated_files) == 0

    def test_empty_report(self, empty_report, output_dir):
        config = ReporterConfig(
            enabled=True, output_dir=str(output_dir),
            console=False, json_report=True, html=True, junit_xml=True,
            timestamp_files=False,
        )
        result = ReporterManager(config).run_all(empty_report)
        assert not result.has_errors
        assert len(result.generated_files) == 3

    def test_nested_output_dir(self, sample_report, tmp_path):
        nested = tmp_path / "a" / "b" / "c"
        config = ReporterConfig(
            enabled=True, output_dir=str(nested),
            console=False, json_report=True, html=False, junit_xml=False,
            timestamp_files=False,
        )
        result = ReporterManager(config).run_all(sample_report)
        assert result.json_path is not None
        assert Path(result.json_path).exists()

    def test_special_chars_in_eval_set_id(self, output_dir):
        report = EvalReport.create(
            eval_set_id="test/suite:v2 (beta)",
            results=[],
            eval_set_name="Special <Chars>",
        )
        config = ReporterConfig(
            enabled=True, output_dir=str(output_dir),
            console=False, json_report=True, html=True, junit_xml=False,
            timestamp_files=False,
        )
        result = ReporterManager(config).run_all(report)
        assert result.json_path is not None
        assert "/" not in Path(result.json_path).name.replace(".json", "").replace(
            str(output_dir), ""
        )


# ============================================================================
# HTMLReporter include_details fix
# ============================================================================


class TestHTMLReporterIncludeDetails:
    """Verify the include_details flag is respected."""

    def test_include_details_true(self, sample_report):
        reporter = HTMLReporter(include_details=True)
        html = reporter.to_html(sample_report)
        assert html.count("criterion-item") > 0

    def test_include_details_false(self, sample_report):
        reporter = HTMLReporter(include_details=False)
        html = reporter.to_html(sample_report)
        # criterion-item divs should NOT appear in the body (may still appear in <style> CSS)
        # Count actual rendered criterion items only (in div tags)
        import re
        criterion_divs = re.findall(r'<div[^>]*class="criterion-item"', html)
        assert len(criterion_divs) == 0

    def test_include_details_false_still_shows_cases(self, sample_report):
        reporter = HTMLReporter(include_details=False)
        html = reporter.to_html(sample_report)
        assert "Passing case" in html
        assert "Failing case" in html
        assert "Error case" in html


# ============================================================================
# End-to-end: evaluation → reporter with mock graph
# ============================================================================


class TestEndToEndWithMockGraph:
    """Verify that AgentEvaluator.evaluate() triggers reporters."""

    @pytest.mark.asyncio
    async def test_evaluate_triggers_reporters(self, tmp_path):
        """When config.reporter is enabled, evaluate() should generate files."""
        from agentflow.evaluation import AgentEvaluator

        # Build a mock graph that returns a simple response
        mock_graph = MagicMock()

        async def fake_ainvoke(state, config=None):
            return {"messages": [{"role": "assistant", "content": "Hello!"}]}

        mock_graph.ainvoke = fake_ainvoke

        # Build a real collector
        collector = TrajectoryCollector(capture_all_events=True)

        report_dir = str(tmp_path / "auto_reports")
        eval_config = EvalConfig(
            criteria={
                "response_match_score": CriterionConfig.response_match(threshold=0.3),
            },
            reporter=ReporterConfig(
                enabled=True,
                output_dir=report_dir,
                console=False,
                json_report=True,
                html=True,
                junit_xml=False,
                timestamp_files=False,
            ),
        )

        evaluator = AgentEvaluator(mock_graph, collector, config=eval_config)

        eval_set = EvalSet(
            eval_set_id="auto_reporter_test",
            name="Auto Reporter Test",
            eval_cases=[
                EvalCase.single_turn(
                    eval_id="c1",
                    user_query="Hi",
                    expected_response="Hello!",
                ),
            ],
        )

        report = await evaluator.evaluate(eval_set)

        # Check that files were generated
        report_path = Path(report_dir)
        json_files = list(report_path.glob("*.json"))
        html_files = list(report_path.glob("*.html"))

        assert len(json_files) >= 1, f"Expected JSON file in {report_dir}"
        assert len(html_files) >= 1, f"Expected HTML file in {report_dir}"

        # Validate JSON content
        data = json.loads(json_files[0].read_text())
        assert data["eval_set_id"] == "auto_reporter_test"

    @pytest.mark.asyncio
    async def test_evaluate_with_reporters_disabled(self, tmp_path):
        """When reporter.enabled=False, no files should be generated."""
        from agentflow.evaluation import AgentEvaluator

        mock_graph = MagicMock()

        async def fake_ainvoke(state, config=None):
            return {"messages": [{"role": "assistant", "content": "Hi!"}]}

        mock_graph.ainvoke = fake_ainvoke
        collector = TrajectoryCollector(capture_all_events=True)

        report_dir = str(tmp_path / "disabled_reports")
        eval_config = EvalConfig(
            criteria={},
            reporter=ReporterConfig(enabled=False, output_dir=report_dir),
        )

        evaluator = AgentEvaluator(mock_graph, collector, config=eval_config)

        eval_set = EvalSet(
            eval_set_id="no_report",
            eval_cases=[
                EvalCase.single_turn(eval_id="c1", user_query="Hi", expected_response="Hello"),
            ],
        )

        report = await evaluator.evaluate(eval_set)
        assert isinstance(report, EvalReport)

        # No files should exist
        report_path = Path(report_dir)
        if report_path.exists():
            assert len(list(report_path.iterdir())) == 0


# ============================================================================
# ConsoleReporter formatting
# ============================================================================


class TestConsoleReporterFormatting:
    """Verify console output contains all required sections."""

    def test_output_has_all_sections(self, sample_report, capsys):
        reporter = ConsoleReporter(use_color=False, verbose=True)
        reporter.report(sample_report)
        out = capsys.readouterr().out

        assert "Integration Test Suite" in out
        assert "Passing case" in out
        assert "Failing case" in out
        assert "Graph timeout" in out
        assert "Report generated" in out

    def test_no_color_mode(self, sample_report, capsys):
        reporter = ConsoleReporter(use_color=False)
        reporter.report(sample_report)
        out = capsys.readouterr().out
        assert "\033[" not in out

    def test_custom_output_stream(self, sample_report):
        from io import StringIO
        buf = StringIO()
        reporter = ConsoleReporter(use_color=False, verbose=True, output=buf)
        reporter.report(sample_report)
        out = buf.getvalue()
        assert len(out) > 100
        assert "Integration Test Suite" in out
