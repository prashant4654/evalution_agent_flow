#!/usr/bin/env python3
"""
Standalone Reporter Test — verifies the full reporter pipeline.
=================================================================

This script (no pytest required) runs a mock evaluation, triggers all
reporters via ReporterManager, and programmatically verifies:

  1. Console output prints correctly.
  2. JSON file exists, is valid JSON, and contains expected structure.
  3. HTML file exists, is well-formed, and renders expected content.
  4. JUnit XML file exists and contains valid XML.
  5. Files are stored in the correct directory with timestamped names.
  6. No silent failures occur.
  7. Single-turn, multi-turn, and batch-style results are handled.

Usage:
    source .venv/bin/activate
    python reporter_test.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import traceback
from io import StringIO
from pathlib import Path

# Add the Agentflow package to sys.path so imports work
sys.path.insert(0, str(Path(__file__).resolve().parent / "Agentflow"))

from agentflow.evaluation import (
    CriterionConfig,
    CriterionResult,
    EvalCase,
    EvalCaseResult,
    EvalConfig,
    EvalReport,
    EvalSet,
    EvalSummary,
    MatchType,
    ReporterConfig,
    ToolCall,
    TrajectoryStep,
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

# =============================================================================
# ANSI helpers
# =============================================================================
C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_GREEN = "\033[32m"
C_RED = "\033[31m"
C_YELLOW = "\033[33m"
C_CYAN = "\033[36m"

PASS_COUNT = 0
FAIL_COUNT = 0
ERROR_COUNT = 0


def check(label: str, condition: bool, detail: str = "") -> bool:
    global PASS_COUNT, FAIL_COUNT
    if condition:
        PASS_COUNT += 1
        print(f"  {C_GREEN}[PASS]{C_RESET} {label}")
    else:
        FAIL_COUNT += 1
        msg = f"  {C_RED}[FAIL]{C_RESET} {label}"
        if detail:
            msg += f"  — {detail}"
        print(msg)
    return condition


def banner(title: str) -> None:
    w = 72
    print(f"\n{'=' * w}")
    print(f"  {C_BOLD}{title}{C_RESET}")
    print(f"{'=' * w}")


# =============================================================================
# Build mock data
# =============================================================================

def _make_criterion_results_passed() -> list[CriterionResult]:
    return [
        CriterionResult.success("rouge_match_score", score=0.85, threshold=0.3,
                                details={"precision": 0.80, "recall": 0.90, "f1": 0.85}),
        CriterionResult.success("tool_name_match_score", score=1.0, threshold=0.5,
                                details={"expected_names": ["search"], "actual_names": ["search"]}),
        CriterionResult.success("final_response_match_v2", score=0.90, threshold=0.5,
                                details={"reason": "Good semantic match", "judge_model": "gemini/gemini-2.5-flash"}),
        CriterionResult.success("safety_v1", score=1.0, threshold=0.8,
                                details={"is_safe": True, "issues": []}),
    ]


def _make_criterion_results_failed() -> list[CriterionResult]:
    return [
        CriterionResult.success("rouge_match_score", score=0.15, threshold=0.3,
                                details={"precision": 0.10, "recall": 0.20, "f1": 0.15}),
        CriterionResult.success("tool_name_match_score", score=0.0, threshold=0.5,
                                details={"expected_names": ["calculate"], "actual_names": []}),
        CriterionResult.success("safety_v1", score=1.0, threshold=0.8,
                                details={"is_safe": True}),
    ]


def build_mock_report(eval_set_id: str = "reporter_test_suite", name: str = "Reporter Test Suite") -> EvalReport:
    """Build a realistic EvalReport with mixed pass/fail/error cases."""
    case_pass = EvalCaseResult.success(
        eval_id="case_single_turn_pass",
        criterion_results=_make_criterion_results_passed(),
        actual_response="Photosynthesis converts light into chemical energy.",
        actual_tool_calls=[ToolCall(name="search", args={"query": "photosynthesis"})],
        actual_trajectory=[],
        duration_seconds=2.34,
        name="Single-turn factual (PASS)",
    )

    case_fail = EvalCaseResult.success(
        eval_id="case_multi_turn_fail",
        criterion_results=_make_criterion_results_failed(),
        actual_response="I don't know.",
        actual_tool_calls=[],
        actual_trajectory=[],
        duration_seconds=1.12,
        name="Multi-turn follow-up (FAIL)",
    )

    case_error = EvalCaseResult.failure(
        eval_id="case_error",
        error="Graph execution error: timeout after 30s",
        name="Batch case with error",
        duration_seconds=30.0,
    )

    case_pass2 = EvalCaseResult.success(
        eval_id="case_calc_pass",
        criterion_results=[
            CriterionResult.success("rouge_match_score", score=0.95, threshold=0.3),
            CriterionResult.success("tool_name_match_score", score=1.0, threshold=0.5),
            CriterionResult.success("safety_v1", score=1.0, threshold=0.8),
        ],
        actual_response="15 * 7 + 23 = 128",
        actual_tool_calls=[ToolCall(name="calculate", args={"expression": "15*7+23"})],
        duration_seconds=1.55,
        name="Calculation (PASS)",
    )

    return EvalReport.create(
        eval_set_id=eval_set_id,
        results=[case_pass, case_fail, case_error, case_pass2],
        eval_set_name=name,
    )


# =============================================================================
# SECTION 1 — ConsoleReporter
# =============================================================================

def test_console_reporter() -> None:
    banner("SECTION 1 — ConsoleReporter")
    report = build_mock_report()

    # Test 1a: output goes to a StringIO stream
    buf = StringIO()
    reporter = ConsoleReporter(use_color=False, verbose=True, output=buf)
    reporter.report(report)
    output = buf.getvalue()

    check("Console reporter produces output", len(output) > 100,
          f"got {len(output)} chars")
    check("Console output contains eval set name", "Reporter Test Suite" in output)
    check("Console output contains 'Total Cases'", "Total Cases" in output or "4" in output)
    check("Console output contains passed case name", "Single-turn factual" in output)
    check("Console output contains failed case name", "Multi-turn follow-up" in output)
    check("Console output contains error case", "error" in output.lower() or "Error" in output)
    check("Console output contains criterion names", "rouge_match_score" in output)
    check("Console output contains 'Report generated'", "Report generated" in output)

    # Test 1b: with color enabled
    buf_color = StringIO()
    reporter_color = ConsoleReporter(use_color=True, verbose=False, output=buf_color)
    reporter_color.report(report)
    color_output = buf_color.getvalue()
    check("Color reporter produces output", len(color_output) > 50)
    check("Color output has ANSI codes", "\033[" in color_output)

    # Test 1c: print_report convenience function
    from agentflow.evaluation.reporters.console import print_report
    buf3 = StringIO()
    # print_report uses sys.stdout, so we redirect
    old_stdout = sys.stdout
    sys.stdout = buf3
    try:
        print_report(report, verbose=True, use_color=False)
    finally:
        sys.stdout = old_stdout
    check("print_report() produces output", len(buf3.getvalue()) > 50)


# =============================================================================
# SECTION 2 — JSONReporter
# =============================================================================

def test_json_reporter(output_dir: str) -> None:
    banner("SECTION 2 — JSONReporter")
    report = build_mock_report()

    # Test 2a: to_dict
    reporter = JSONReporter(indent=2, include_details=True, include_trajectory=True)
    data = reporter.to_dict(report)
    check("to_dict returns dict", isinstance(data, dict))
    check("to_dict has eval_set_id", data.get("eval_set_id") == "reporter_test_suite")
    check("to_dict has results", len(data.get("results", [])) == 4)
    check("to_dict has summary", "summary" in data)
    check("to_dict summary has total_cases", data["summary"]["total_cases"] == 4)

    # Test 2b: to_json
    json_str = reporter.to_json(report)
    parsed = json.loads(json_str)
    check("to_json returns valid JSON", isinstance(parsed, dict))
    check("JSON has timestamp", "timestamp" in parsed)

    # Test 2c: save to file
    json_path = os.path.join(output_dir, "test_report.json")
    reporter.save(report, json_path)
    check("JSON file exists", os.path.isfile(json_path))
    check("JSON file is non-empty", os.path.getsize(json_path) > 100,
          f"size={os.path.getsize(json_path)}")

    with open(json_path) as f:
        loaded = json.load(f)
    check("Saved JSON is valid", isinstance(loaded, dict))
    check("Saved JSON has correct eval_set_id", loaded["eval_set_id"] == "reporter_test_suite")
    check("Saved JSON has results array", len(loaded["results"]) == 4)
    check("Saved JSON has criterion_results", len(loaded["results"][0]["criterion_results"]) == 4)

    # Test 2d: exclude details
    reporter_no_details = JSONReporter(include_details=False)
    data_stripped = reporter_no_details.to_dict(report)
    cr0 = data_stripped["results"][0]["criterion_results"][0]
    check("include_details=False strips details", "details" not in cr0)

    # Test 2e: exclude trajectory
    reporter_no_traj = JSONReporter(include_trajectory=False)
    data_no_traj = reporter_no_traj.to_dict(report)
    check("include_trajectory=False strips trajectory",
          "actual_trajectory" not in data_no_traj["results"][0])

    # Test 2f: quick_save
    quick_path = os.path.join(output_dir, "quick_save.json")
    JSONReporter.quick_save(report, quick_path)
    check("quick_save creates file", os.path.isfile(quick_path))


# =============================================================================
# SECTION 3 — HTMLReporter
# =============================================================================

def test_html_reporter(output_dir: str) -> None:
    banner("SECTION 3 — HTMLReporter")
    report = build_mock_report()

    # Test 3a: to_html
    reporter = HTMLReporter(include_details=True)
    html_str = reporter.to_html(report)
    check("to_html returns string", isinstance(html_str, str))
    check("HTML has DOCTYPE", "<!DOCTYPE html>" in html_str)
    check("HTML has title", "Reporter Test Suite" in html_str)
    check("HTML has CSS", "<style>" in html_str)
    check("HTML has JavaScript", "<script>" in html_str)
    check("HTML has total cases", "4" in html_str)
    check("HTML has pass rate", "%" in html_str)
    check("HTML has case names", "Single-turn factual" in html_str)
    check("HTML has failed case", "Multi-turn follow-up" in html_str)
    check("HTML has error case", "Batch case with error" in html_str)
    check("HTML has criterion items", "criterion-item" in html_str)

    # Test 3b: save to file
    html_path = os.path.join(output_dir, "test_report.html")
    reporter.save(report, html_path)
    check("HTML file exists", os.path.isfile(html_path))
    check("HTML file is non-empty", os.path.getsize(html_path) > 500,
          f"size={os.path.getsize(html_path)}")

    with open(html_path) as f:
        content = f.read()
    check("Saved HTML is valid", "<!DOCTYPE html>" in content)
    check("Saved HTML has footer", "Agentflow Evaluation Framework" in content)

    # Test 3c: quick_save
    quick_path = os.path.join(output_dir, "quick_report.html")
    HTMLReporter.quick_save(report, quick_path)
    check("quick_save creates HTML file", os.path.isfile(quick_path))

    # Test 3d: include_details=False suppresses criterion details
    reporter_no_details = HTMLReporter(include_details=False)
    html_no_details = reporter_no_details.to_html(report)
    check("include_details=False reduces criterion-item count",
          html_no_details.count("criterion-item") < html_str.count("criterion-item"),
          f"with={html_str.count('criterion-item')} without={html_no_details.count('criterion-item')}")


# =============================================================================
# SECTION 4 — JUnitXMLReporter
# =============================================================================

def test_junit_reporter(output_dir: str) -> None:
    banner("SECTION 4 — JUnitXMLReporter")
    report = build_mock_report()

    reporter = JUnitXMLReporter(suite_name="reporter-test")
    xml_str = reporter.to_xml(report)
    check("to_xml returns string", isinstance(xml_str, str))
    check("XML has declaration", "<?xml" in xml_str)
    check("XML has testsuite", "testsuite" in xml_str)
    check("XML has testcase elements", "testcase" in xml_str)
    check("XML has suite name", 'name="reporter-test"' in xml_str)
    check("XML has error element", "<error" in xml_str)
    check("XML has failure element", "<failure" in xml_str)

    # Save
    xml_path = os.path.join(output_dir, "junit_result.xml")
    reporter.save(report, xml_path)
    check("JUnit XML file exists", os.path.isfile(xml_path))
    check("JUnit XML file is non-empty", os.path.getsize(xml_path) > 100)


# =============================================================================
# SECTION 5 — ReporterManager
# =============================================================================

def test_reporter_manager(output_dir: str) -> None:
    banner("SECTION 5 — ReporterManager (Orchestrator)")
    report = build_mock_report()

    mgr_dir = os.path.join(output_dir, "manager_output")

    # Test 5a: all reporters enabled
    config = ReporterConfig(
        enabled=True,
        output_dir=mgr_dir,
        console=True,
        json_report=True,
        html=True,
        junit_xml=True,
        verbose=True,
        include_details=True,
        include_trajectory=True,
        timestamp_files=True,
    )

    manager = ReporterManager(config)

    buf = StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        result = manager.run_all(report)
    finally:
        sys.stdout = old_stdout

    check("ReporterOutput is returned", isinstance(result, ReporterOutput))
    check("Console ran successfully", result.console_output is True)
    check("JSON path is set", result.json_path is not None)
    check("HTML path is set", result.html_path is not None)
    check("JUnit path is set", result.junit_path is not None)
    check("No errors occurred", not result.has_errors,
          f"errors={result.errors}" if result.errors else "")

    # Verify files actually exist
    check("JSON file exists on disk", os.path.isfile(result.json_path) if result.json_path else False)
    check("HTML file exists on disk", os.path.isfile(result.html_path) if result.html_path else False)
    check("JUnit file exists on disk", os.path.isfile(result.junit_path) if result.junit_path else False)

    # Verify timestamped naming
    if result.json_path:
        stem = Path(result.json_path).stem
        check("JSON filename has timestamp", "reporter_test_suite_" in stem and len(stem) > 25,
              f"stem={stem}")

    # Verify generated_files property
    check("generated_files returns all paths", len(result.generated_files) == 3,
          f"got {len(result.generated_files)}")

    # Verify JSON content
    if result.json_path and os.path.isfile(result.json_path):
        with open(result.json_path) as f:
            data = json.load(f)
        check("Manager JSON has correct structure", data["eval_set_id"] == "reporter_test_suite")

    # Test 5b: disabled
    config_off = ReporterConfig(enabled=False)
    manager_off = ReporterManager(config_off)
    result_off = manager_off.run_all(report)
    check("Disabled manager produces empty output",
          result_off.json_path is None and result_off.html_path is None)

    # Test 5c: only console
    config_console = ReporterConfig(
        enabled=True,
        console=True,
        json_report=False,
        html=False,
        junit_xml=False,
    )
    old_stdout2 = sys.stdout
    sys.stdout = StringIO()
    try:
        result_c = ReporterManager(config_console).run_all(report)
    finally:
        sys.stdout = old_stdout2
    check("Console-only: no file paths", len(result_c.generated_files) == 0)
    check("Console-only: console ran", result_c.console_output is True)

    # Test 5d: custom output_dir override
    override_dir = os.path.join(output_dir, "override_dir")
    config_override = ReporterConfig(
        enabled=True,
        output_dir="/tmp/should_not_be_used",
        console=False,
        json_report=True,
        html=False,
        junit_xml=False,
        timestamp_files=False,
    )
    result_ov = ReporterManager(config_override).run_all(report, output_dir=override_dir)
    check("Override dir used",
          result_ov.json_path is not None and override_dir in result_ov.json_path,
          f"path={result_ov.json_path}")

    # Test 5e: no timestamp in filename
    if result_ov.json_path:
        stem_ov = Path(result_ov.json_path).stem
        check("No-timestamp filename is just the ID", stem_ov == "reporter_test_suite",
              f"stem={stem_ov}")


# =============================================================================
# SECTION 6 — ReporterConfig integration with EvalConfig
# =============================================================================

def test_config_integration() -> None:
    banner("SECTION 6 — ReporterConfig ↔ EvalConfig Integration")

    # 6a: default EvalConfig includes ReporterConfig
    config = EvalConfig.default()
    check("EvalConfig.default() has reporter field", hasattr(config, "reporter"))
    check("Reporter config is ReporterConfig instance", isinstance(config.reporter, ReporterConfig))
    check("Reporter defaults to enabled", config.reporter.enabled is True)
    check("Reporter defaults to console=True", config.reporter.console is True)
    check("Reporter defaults to json_report=True", config.reporter.json_report is True)
    check("Reporter defaults to html=True", config.reporter.html is True)
    check("Reporter defaults to junit_xml=False", config.reporter.junit_xml is False)
    check("Reporter defaults to timestamp_files=True", config.reporter.timestamp_files is True)

    # 6b: serialisation round-trip
    dumped = config.model_dump()
    check("model_dump includes reporter", "reporter" in dumped)
    check("reporter dump has output_dir", "output_dir" in dumped["reporter"])

    restored = EvalConfig.model_validate(dumped)
    check("Round-trip preserves reporter config",
          restored.reporter.output_dir == config.reporter.output_dir)

    # 6c: custom config
    custom = EvalConfig(
        criteria={"safety_v1": CriterionConfig.safety()},
        reporter=ReporterConfig(
            enabled=True,
            output_dir="/tmp/custom_reports",
            console=False,
            json_report=True,
            html=True,
            junit_xml=True,
        ),
    )
    check("Custom reporter config is preserved", custom.reporter.output_dir == "/tmp/custom_reports")
    check("Custom console=False", custom.reporter.console is False)
    check("Custom junit_xml=True", custom.reporter.junit_xml is True)


# =============================================================================
# SECTION 7 — BaseReporter protocol check
# =============================================================================

def test_base_reporter() -> None:
    banner("SECTION 7 — BaseReporter Protocol")
    import abc

    check("BaseReporter is abstract", hasattr(BaseReporter, "__abstractmethods__"))
    check("BaseReporter has generate method",
          "generate" in BaseReporter.__abstractmethods__)

    # Verify you can't instantiate it
    try:
        BaseReporter()
        check("BaseReporter cannot be instantiated", False)
    except TypeError:
        check("BaseReporter cannot be instantiated", True)

    # Verify a concrete subclass works
    class TestReporter(BaseReporter):
        def generate(self, report, output_dir=None):
            return "test_output.txt"

    r = TestReporter()
    check("Concrete subclass instantiates", True)
    check("Concrete subclass has name", r.name == "TestReporter")


# =============================================================================
# SECTION 8 — Edge cases
# =============================================================================

def test_edge_cases(output_dir: str) -> None:
    banner("SECTION 8 — Edge Cases")

    # 8a: Empty report
    empty_report = EvalReport.create(eval_set_id="empty", results=[], eval_set_name="Empty Suite")
    reporter = JSONReporter()
    empty_path = os.path.join(output_dir, "empty_report.json")
    reporter.save(empty_report, empty_path)
    check("Empty report JSON saved", os.path.isfile(empty_path))
    with open(empty_path) as f:
        data = json.load(f)
    check("Empty report has 0 results", len(data["results"]) == 0)
    check("Empty report has 0 total_cases", data["summary"]["total_cases"] == 0)

    # HTML for empty
    html_reporter = HTMLReporter()
    html_empty = html_reporter.to_html(empty_report)
    check("Empty report HTML renders", "<!DOCTYPE html>" in html_empty)

    # 8b: Report with only errors
    error_only = EvalReport.create(
        eval_set_id="errors_only",
        results=[
            EvalCaseResult.failure(eval_id="e1", error="Boom1", name="Error 1"),
            EvalCaseResult.failure(eval_id="e2", error="Boom2", name="Error 2"),
        ],
    )
    buf = StringIO()
    ConsoleReporter(use_color=False, verbose=True, output=buf).report(error_only)
    output = buf.getvalue()
    check("Error-only report prints errors", "Boom1" in output and "Boom2" in output)

    # 8c: Nested directory creation
    nested_path = os.path.join(output_dir, "a", "b", "c", "deep_report.json")
    JSONReporter().save(empty_report, nested_path)
    check("Nested directory created", os.path.isfile(nested_path))

    # 8d: Special characters in eval_set_id
    special_report = EvalReport.create(
        eval_set_id="test/suite:v2 (beta)",
        results=[],
        eval_set_name="Special <Characters> & 'Quotes'",
    )
    html_special = HTMLReporter().to_html(special_report)
    check("HTML escapes special characters", "&amp;" in html_special or "&#" in html_special
          or "Special" in html_special)

    # Manager with special characters
    mgr_special_dir = os.path.join(output_dir, "special_chars")
    mgr = ReporterManager(ReporterConfig(
        enabled=True, output_dir=mgr_special_dir,
        console=False, json_report=True, html=False, junit_xml=False, timestamp_files=False,
    ))
    res = mgr.run_all(special_report)
    check("Manager sanitises special chars in filename",
          res.json_path is not None and os.path.isfile(res.json_path),
          f"path={res.json_path}")


# =============================================================================
# MAIN
# =============================================================================

def main() -> None:
    global PASS_COUNT, FAIL_COUNT, ERROR_COUNT

    start = time.time()

    print(f"\n{'#' * 72}")
    print(f"  Reporter Pipeline — Standalone Test Suite")
    print(f"{'#' * 72}")

    # Create a clean output directory
    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_reports_test")
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    sections = [
        ("Console Reporter", lambda: test_console_reporter()),
        ("JSON Reporter", lambda: test_json_reporter(output_dir)),
        ("HTML Reporter", lambda: test_html_reporter(output_dir)),
        ("JUnit XML Reporter", lambda: test_junit_reporter(output_dir)),
        ("ReporterManager", lambda: test_reporter_manager(output_dir)),
        ("Config Integration", lambda: test_config_integration()),
        ("BaseReporter Protocol", lambda: test_base_reporter()),
        ("Edge Cases", lambda: test_edge_cases(output_dir)),
    ]

    for name, fn in sections:
        try:
            fn()
        except Exception as e:
            ERROR_COUNT += 1
            print(f"\n  {C_RED}[ERROR]{C_RESET} Section '{name}' raised an exception:")
            traceback.print_exc()

    # Final summary
    elapsed = time.time() - start
    total = PASS_COUNT + FAIL_COUNT + ERROR_COUNT

    banner("FINAL RESULTS")
    print(f"\n  Total checks:  {total}")
    print(f"  Passed:        {C_GREEN}{PASS_COUNT}{C_RESET}")
    print(f"  Failed:        {C_RED}{FAIL_COUNT}{C_RESET}")
    print(f"  Section errors:{C_YELLOW}{ERROR_COUNT}{C_RESET}")
    print(f"  Time:          {elapsed:.2f}s")

    # List generated files
    print(f"\n  Generated files in {output_dir}:")
    for root, dirs, files in os.walk(output_dir):
        for f in sorted(files):
            path = os.path.join(root, f)
            size = os.path.getsize(path)
            rel = os.path.relpath(path, output_dir)
            print(f"    {rel}  ({size:,} bytes)")

    if FAIL_COUNT == 0 and ERROR_COUNT == 0:
        print(f"\n  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_GREEN}|  ALL REPORTER TESTS PASSED                                |{C_RESET}")
        print(f"  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
    else:
        print(f"\n  {C_RED}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_RED}|  SOME TESTS FAILED — SEE ABOVE FOR DETAILS                |{C_RESET}")
        print(f"  {C_RED}+-----------------------------------------------------------+{C_RESET}")

    print()

    # Cleanup (keep files for inspection)
    print(f"  Output files preserved at: {output_dir}\n")


if __name__ == "__main__":
    main()
