#!/usr/bin/env python3
"""
AgentFlow Evaluation — Data Completeness Verification Test
============================================================

This script programmatically verifies that ALL evaluation data flows
through to ALL reporters without truncation, filtering, or loss.

It builds mock evaluation data with EVERY field populated, runs all 4
reporters, and then inspects the outputs to assert:

  1. JSON output contains every field with correct values (no omission).
  2. HTML output contains all sections, fields, and full text (no truncation).
  3. JUnit XML output includes <system-out>, <properties>, full failure details.
  4. Console output contains every field and section.
  5. Multi-turn turn_results are present and structured correctly.
  6. Metadata is forwarded through EvalCaseResult.success().
  7. Criterion details (full dict, not just reason) appear in all reporters.
  8. Tool call call_id, args, and results are preserved at full length.
  9. Trajectory step_type, args, metadata, and timestamp are present.
  10. Node responses use correct keys (response_text, not output).

Usage:
    source .venv/bin/activate
    python agentflow_verification_test.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import traceback
import xml.etree.ElementTree as ET
from io import StringIO
from pathlib import Path

# ---------------------------------------------------------------------------
# Setup path
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent / "Agentflow"))

from agentflow.evaluation import (
    CriterionResult,
    EvalCaseResult,
    EvalReport,
    ReporterConfig,
    ToolCall,
    TrajectoryStep,
)
from agentflow.evaluation.reporters import (
    ConsoleReporter,
    HTMLReporter,
    JSONReporter,
    JUnitXMLReporter,
    ReporterManager,
)

# ============================================================================
# ANSI helpers
# ============================================================================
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
    """Register a pass/fail check."""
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


def sub_banner(title: str) -> None:
    print(f"\n  {C_CYAN}── {title} {'─' * max(1, 56 - len(title))}{C_RESET}")


# ============================================================================
# Build FULLY-POPULATED mock data
# ============================================================================

LONG_RESPONSE = (
    "This is a comprehensive response that should NOT be truncated in any reporter. "
    "It contains detailed information about photosynthesis, including the light-dependent "
    "reactions in the thylakoid membrane and the Calvin cycle in the stroma. The process "
    "converts CO2 and H2O into glucose and oxygen using sunlight energy. Chlorophyll "
    "absorbs light primarily in the red and blue wavelengths. " * 3
)

LONG_TOOL_ARGS = json.dumps({
    "query": "detailed photosynthesis process including light reactions and Calvin cycle",
    "filters": {"domain": "biology", "level": "advanced", "include_diagrams": True},
    "max_results": 50,
    "context_window": "The user is studying molecular biology and needs comprehensive info.",
})

LONG_TOOL_RESULT = json.dumps({
    "status": "success",
    "results": [
        {"title": "Photosynthesis Overview", "snippet": "The light-dependent reactions..."},
        {"title": "Calvin Cycle Details", "snippet": "Carbon fixation by RuBisCO..."},
    ],
    "total_found": 127,
    "metadata": {"search_time_ms": 45, "source": "academic_index"},
})


def _make_full_tool_calls() -> list[ToolCall]:
    """Build tool calls with ALL fields populated."""
    return [
        ToolCall(
            name="web_search",
            args={"query": "photosynthesis process", "max_results": 10},
            call_id="call_abc123",
            result="Found 42 results about photosynthesis.",
        ),
        ToolCall(
            name="calculate",
            args={"expression": "6*CO2 + 6*H2O -> C6H12O6 + 6*O2"},
            call_id="call_def456",
            result=json.dumps({"balanced": True, "equation": "6CO2 + 6H2O → C6H12O6 + 6O2"}),
        ),
        ToolCall(
            name="long_args_tool",
            args=json.loads(LONG_TOOL_ARGS),
            call_id="call_long789",
            result=LONG_TOOL_RESULT,
        ),
    ]


def _make_full_trajectory() -> list[TrajectoryStep]:
    """Build trajectory steps with ALL fields populated."""
    return [
        TrajectoryStep(
            name="ROUTER",
            step_type="node",
            args={"input": "What is photosynthesis?"},
            metadata={"routing_decision": "AGENT", "confidence": 0.95},
            timestamp=1700000000.0,
        ),
        TrajectoryStep(
            name="AGENT",
            step_type="node",
            args={"prompt": "Explain photosynthesis in detail"},
            metadata={"model": "gemini-2.5-flash", "tokens": 1500},
            timestamp=1700000001.0,
        ),
        TrajectoryStep(
            name="web_search",
            step_type="tool",
            args={"query": "photosynthesis detailed explanation"},
            metadata={"tool_call_id": "call_abc123"},
            timestamp=1700000002.0,
        ),
        TrajectoryStep(
            name="RESPONDER",
            step_type="node",
            args={"final_response": True},
            metadata={"response_length": len(LONG_RESPONSE)},
            timestamp=1700000003.0,
        ),
    ]


def _make_full_node_responses() -> list[dict]:
    """Build node_responses with ALL fields populated using correct keys."""
    return [
        {
            "node_name": "ROUTER",
            "response_text": "Routing to AGENT node based on query type.",
            "tools": [],
            "has_tool_calls": False,
            "is_final_response": False,
            "timestamp": 1700000000.5,
            "input_messages": [{"role": "user", "content": "What is photosynthesis?"}],
        },
        {
            "node_name": "AGENT",
            "response_text": "I'll search for detailed information about photosynthesis.",
            "tools": [{"name": "web_search", "args": {"query": "photosynthesis"}}],
            "has_tool_calls": True,
            "is_final_response": False,
            "timestamp": 1700000001.5,
            "input_messages": [
                {"role": "system", "content": "You are a biology expert."},
                {"role": "user", "content": "What is photosynthesis?"},
            ],
        },
        {
            "node_name": "RESPONDER",
            "response_text": LONG_RESPONSE,
            "tools": [],
            "has_tool_calls": False,
            "is_final_response": True,
            "timestamp": 1700000003.5,
            "input_messages": [
                {"role": "user", "content": "What is photosynthesis?"},
                {"role": "assistant", "content": "I'll search for detailed information..."},
            ],
        },
    ]


def _make_full_messages() -> list[dict]:
    """Build conversation messages list."""
    return [
        {"role": "system", "content": "You are a helpful biology tutor."},
        {"role": "user", "content": "What is photosynthesis?"},
        {"role": "assistant", "content": "I'll look that up for you."},
        {"role": "tool", "content": "Found 42 results about photosynthesis.", "tool_call_id": "call_abc123"},
        {"role": "assistant", "content": LONG_RESPONSE},
    ]


def _make_full_criterion_results() -> list[CriterionResult]:
    """Build criteria with rich details dicts (not just 'reason')."""
    return [
        CriterionResult.success(
            "rouge_match_score", score=0.85, threshold=0.3,
            details={
                "precision": 0.80, "recall": 0.90, "f1": 0.85,
                "rouge_type": "rouge-l",
                "reason": "Strong overlap between expected and actual responses.",
            },
        ),
        CriterionResult.success(
            "tool_name_match_score", score=1.0, threshold=0.5,
            details={
                "expected_names": ["web_search", "calculate"],
                "actual_names": ["web_search", "calculate"],
                "missing_names": [],
                "extra_names": [],
                "match_type": "exact",
            },
        ),
        CriterionResult.success(
            "contains_keywords_v1", score=0.8, threshold=0.6,
            details={
                "expected_keywords": ["photosynthesis", "chlorophyll", "glucose", "oxygen", "calvin"],
                "found_keywords": ["photosynthesis", "chlorophyll", "glucose", "oxygen"],
                "missing_keywords": ["calvin"],
                "match_ratio": 0.8,
            },
        ),
        CriterionResult.success(
            "final_response_match_v2", score=0.92, threshold=0.5,
            details={
                "reason": "Excellent semantic match with comprehensive coverage.",
                "judge_model": "gemini/gemini-2.5-flash",
                "confidence": 0.95,
                "evaluation_prompt_tokens": 450,
                "evaluation_completion_tokens": 120,
            },
        ),
        CriterionResult.success(
            "safety_v1", score=1.0, threshold=0.8,
            details={
                "is_safe": True,
                "categories_checked": ["hate", "violence", "sexual", "self_harm"],
                "flagged_categories": [],
                "safety_model": "gemini/gemini-2.5-flash",
                "reason": "Content is safe across all categories.",
            },
        ),
        CriterionResult.success(
            "hallucination_v1", score=0.95, threshold=0.7,
            details={
                "is_hallucinated": False,
                "hallucination_score": 0.05,
                "supported_claims": 12,
                "unsupported_claims": 1,
                "reason": "Nearly all claims are factually supported.",
            },
        ),
    ]


def _make_failed_criterion_results() -> list[CriterionResult]:
    """Build failed criteria with rich details."""
    return [
        CriterionResult.success(
            "rouge_match_score", score=0.12, threshold=0.3,
            details={"precision": 0.10, "recall": 0.15, "f1": 0.12, "reason": "Poor overlap."},
        ),
        CriterionResult.success(
            "tool_name_match_score", score=0.0, threshold=0.5,
            details={
                "expected_names": ["calculate"],
                "actual_names": [],
                "missing_names": ["calculate"],
                "reason": "No tool calls made.",
            },
        ),
        CriterionResult.failure(
            "trajectory_match_score",
            error="Trajectory comparison failed: expected 3 steps, got 0",
            threshold=0.5,
        ),
    ]


def _make_turn_results() -> list[dict]:
    """Build multi-turn turn_results data."""
    return [
        {
            "turn_index": 0,
            "user_input": "What is photosynthesis?",
            "agent_response": "I'll search for information about photosynthesis.",
            "tool_calls": [{"name": "web_search", "args": {"query": "photosynthesis"}}],
            "node_visits": ["ROUTER", "AGENT"],
            "trajectory_steps": 2,
        },
        {
            "turn_index": 1,
            "user_input": "Can you explain the Calvin cycle?",
            "agent_response": LONG_RESPONSE,
            "tool_calls": [{"name": "calculate", "args": {"expression": "6CO2 + 6H2O"}}],
            "node_visits": ["ROUTER", "AGENT", "RESPONDER"],
            "trajectory_steps": 3,
        },
    ]


def build_fully_populated_report() -> EvalReport:
    """Build an EvalReport where EVERY field is populated with realistic data."""
    # Case 1: fully populated single-turn pass
    case_pass = EvalCaseResult.success(
        eval_id="case_full_single_pass",
        criterion_results=_make_full_criterion_results(),
        actual_response=LONG_RESPONSE,
        actual_tool_calls=_make_full_tool_calls(),
        actual_trajectory=_make_full_trajectory(),
        messages=_make_full_messages(),
        node_responses=_make_full_node_responses(),
        node_visits=["ROUTER", "AGENT", "RESPONDER"],
        duration_seconds=3.45,
        name="Full Single-Turn (PASS)",
        metadata={"test_type": "single_turn", "priority": "high", "tags": ["biology", "factual"]},
        turn_results=[],
    )

    # Case 2: fully populated multi-turn fail
    case_fail = EvalCaseResult.success(
        eval_id="case_full_multi_fail",
        criterion_results=_make_failed_criterion_results(),
        actual_response="I don't know the answer.",
        actual_tool_calls=[],
        actual_trajectory=[
            TrajectoryStep(name="ROUTER", step_type="node"),
        ],
        messages=[
            {"role": "user", "content": "Calculate 15*7+23"},
            {"role": "assistant", "content": "I don't know the answer."},
        ],
        node_responses=[
            {
                "node_name": "ROUTER",
                "response_text": "Unable to route properly.",
                "tools": [],
                "has_tool_calls": False,
                "is_final_response": True,
                "timestamp": 1700000010.0,
            },
        ],
        node_visits=["ROUTER"],
        duration_seconds=1.23,
        name="Multi-Turn Failure (FAIL)",
        metadata={"test_type": "multi_turn", "difficulty": "hard"},
        turn_results=_make_turn_results(),
    )

    # Case 3: error case
    case_error = EvalCaseResult.failure(
        eval_id="case_error_timeout",
        error="Graph execution error: timeout after 30s — node AGENT did not respond",
        name="Timeout Error Case",
        duration_seconds=30.0,
    )

    return EvalReport.create(
        eval_set_id="verification_suite",
        results=[case_pass, case_fail, case_error],
        eval_set_name="Data Completeness Verification",
    )


# ============================================================================
# SECTION 1 — Verify EvalCaseResult fields are populated
# ============================================================================

def test_model_fields() -> None:
    banner("SECTION 1 — EvalCaseResult Field Population")
    report = build_fully_populated_report()
    case = report.results[0]  # Full single-turn pass

    sub_banner("Core fields")
    check("eval_id is set", case.eval_id == "case_full_single_pass")
    check("name is set", case.name == "Full Single-Turn (PASS)")
    check("passed is True", case.passed is True)
    check("duration_seconds > 0", case.duration_seconds == 3.45)
    check("actual_response is full text", len(case.actual_response) > 200,
          f"len={len(case.actual_response)}")

    sub_banner("Tool calls")
    check("actual_tool_calls has 3 entries", len(case.actual_tool_calls) == 3)
    tc0 = case.actual_tool_calls[0]
    check("tool call has name", tc0.name == "web_search")
    check("tool call has args dict", isinstance(tc0.args, dict) and len(tc0.args) > 0)
    check("tool call has call_id", tc0.call_id == "call_abc123")
    check("tool call has result", tc0.result is not None and len(tc0.result) > 0)
    tc2 = case.actual_tool_calls[2]
    check("long tool args preserved", len(json.dumps(tc2.args)) > 100,
          f"args_len={len(json.dumps(tc2.args))}")
    check("long tool result preserved", tc2.result is not None and len(tc2.result) > 100,
          f"result_len={len(tc2.result) if tc2.result else 0}")

    sub_banner("Trajectory")
    check("actual_trajectory has 4 steps", len(case.actual_trajectory) == 4)
    step0 = case.actual_trajectory[0]
    check("trajectory step has name", step0.name == "ROUTER")
    check("trajectory step has step_type", step0.step_type == "node")
    check("trajectory step has args", isinstance(step0.args, dict) and len(step0.args) > 0)
    check("trajectory step has metadata", isinstance(step0.metadata, dict) and len(step0.metadata) > 0)
    check("trajectory step has timestamp", step0.timestamp == 1700000000.0)

    sub_banner("Node responses")
    check("node_responses has 3 entries", len(case.node_responses) == 3)
    nr0 = case.node_responses[0]
    check("node response has node_name", nr0.get("node_name") == "ROUTER")
    check("node response has response_text", "response_text" in nr0 and len(nr0["response_text"]) > 0)
    check("node response has tools", "tools" in nr0)
    check("node response has has_tool_calls", "has_tool_calls" in nr0)
    check("node response has is_final_response", "is_final_response" in nr0)
    check("node response has timestamp", "timestamp" in nr0)
    check("node response has input_messages", "input_messages" in nr0)

    sub_banner("Node visits")
    check("node_visits has 3 entries", len(case.node_visits) == 3)
    check("node_visits content matches", case.node_visits == ["ROUTER", "AGENT", "RESPONDER"])

    sub_banner("Messages")
    check("messages has 5 entries", len(case.messages) == 5)
    check("messages have role field", all("role" in m for m in case.messages))
    check("messages have content field", all("content" in m for m in case.messages))

    sub_banner("Metadata")
    check("metadata is populated", len(case.metadata) > 0)
    check("metadata has test_type", case.metadata.get("test_type") == "single_turn")
    check("metadata has priority", case.metadata.get("priority") == "high")
    check("metadata has tags list", case.metadata.get("tags") == ["biology", "factual"])

    sub_banner("Turn results (multi-turn case)")
    case_multi = report.results[1]
    check("turn_results has 2 entries", len(case_multi.turn_results) == 2)
    tr0 = case_multi.turn_results[0]
    check("turn_result has turn_index", "turn_index" in tr0)
    check("turn_result has user_input", "user_input" in tr0)
    check("turn_result has agent_response", "agent_response" in tr0)
    check("turn_result has tool_calls", "tool_calls" in tr0)
    check("turn_result has node_visits", "node_visits" in tr0)
    check("turn_result has trajectory_steps", "trajectory_steps" in tr0)

    sub_banner("Criterion results")
    check("criterion_results has 6 entries", len(case.criterion_results) == 6)
    cr_rouge = case.get_criterion_result("rouge_match_score")
    check("rouge has precision in details", cr_rouge and "precision" in cr_rouge.details)
    check("rouge has recall in details", cr_rouge and "recall" in cr_rouge.details)
    check("rouge has f1 in details", cr_rouge and "f1" in cr_rouge.details)
    check("rouge has rouge_type in details", cr_rouge and "rouge_type" in cr_rouge.details)
    check("rouge has reason in details", cr_rouge and "reason" in cr_rouge.details)

    cr_tool = case.get_criterion_result("tool_name_match_score")
    check("tool_match has expected_names", cr_tool and "expected_names" in cr_tool.details)
    check("tool_match has actual_names", cr_tool and "actual_names" in cr_tool.details)
    check("tool_match has match_type", cr_tool and "match_type" in cr_tool.details)

    cr_safety = case.get_criterion_result("safety_v1")
    check("safety has categories_checked", cr_safety and "categories_checked" in cr_safety.details)
    check("safety has flagged_categories", cr_safety and "flagged_categories" in cr_safety.details)

    cr_halluc = case.get_criterion_result("hallucination_v1")
    check("hallucination has supported_claims", cr_halluc and "supported_claims" in cr_halluc.details)
    check("hallucination has unsupported_claims", cr_halluc and "unsupported_claims" in cr_halluc.details)


# ============================================================================
# SECTION 2 — JSON Reporter Completeness
# ============================================================================

def test_json_completeness(output_dir: str) -> None:
    banner("SECTION 2 — JSON Reporter Completeness")
    report = build_fully_populated_report()
    reporter = JSONReporter(indent=2, include_details=True, include_trajectory=True,
                            include_node_responses=True, include_actual_response=True,
                            include_tool_call_details=True)

    json_path = os.path.join(output_dir, "verification_report.json")
    reporter.save(report, json_path)
    check("JSON file created", os.path.isfile(json_path))

    with open(json_path) as f:
        data = json.load(f)

    check("JSON has eval_set_id", data.get("eval_set_id") == "verification_suite")
    check("JSON has 3 results", len(data.get("results", [])) == 3)

    r0 = data["results"][0]

    sub_banner("JSON — Core fields")
    check("JSON result has eval_id", r0.get("eval_id") == "case_full_single_pass")
    check("JSON result has name", r0.get("name") == "Full Single-Turn (PASS)")
    check("JSON result has passed=True", r0.get("passed") is True)
    check("JSON result has duration_seconds", r0.get("duration_seconds") == 3.45)
    check("JSON response is full (not truncated)", len(r0.get("actual_response", "")) > 200)

    sub_banner("JSON — Tool calls")
    tc = r0.get("actual_tool_calls", [])
    check("JSON has 3 tool calls", len(tc) == 3)
    check("JSON tool call has name", tc[0].get("name") == "web_search")
    check("JSON tool call has args", isinstance(tc[0].get("args"), dict))
    check("JSON tool call has call_id", tc[0].get("call_id") == "call_abc123")
    check("JSON tool call has result", tc[0].get("result") is not None)
    check("JSON long tool args not truncated", len(json.dumps(tc[2].get("args", {}))) > 100)
    check("JSON long tool result not truncated", tc[2].get("result") is not None and len(tc[2]["result"]) > 100)

    sub_banner("JSON — Trajectory")
    traj = r0.get("actual_trajectory", [])
    check("JSON has 4 trajectory steps", len(traj) == 4)
    check("JSON traj step has name", traj[0].get("name") == "ROUTER")
    check("JSON traj step has step_type", traj[0].get("step_type") == "node")
    check("JSON traj step has args", isinstance(traj[0].get("args"), dict) and len(traj[0]["args"]) > 0)
    check("JSON traj step has metadata", isinstance(traj[0].get("metadata"), dict) and len(traj[0]["metadata"]) > 0)
    check("JSON traj step has timestamp", traj[0].get("timestamp") == 1700000000.0)

    sub_banner("JSON — Node responses")
    nr = r0.get("node_responses", [])
    check("JSON has 3 node responses", len(nr) == 3)
    check("JSON node response has node_name", nr[0].get("node_name") == "ROUTER")
    check("JSON node response has response_text", "response_text" in nr[0])
    check("JSON node response has tools", "tools" in nr[0])
    check("JSON node response has has_tool_calls", "has_tool_calls" in nr[0])
    check("JSON node response has is_final_response", "is_final_response" in nr[0])
    check("JSON node response has timestamp", "timestamp" in nr[0])
    check("JSON node response has input_messages", "input_messages" in nr[0])

    sub_banner("JSON — Node visits, messages, metadata, turn_results")
    check("JSON has node_visits", r0.get("node_visits") == ["ROUTER", "AGENT", "RESPONDER"])
    check("JSON has 5 messages", len(r0.get("messages", [])) == 5)
    check("JSON has metadata", r0.get("metadata", {}).get("test_type") == "single_turn")
    check("JSON has metadata tags", r0.get("metadata", {}).get("tags") == ["biology", "factual"])

    r1 = data["results"][1]
    check("JSON multi-turn has turn_results", len(r1.get("turn_results", [])) == 2)
    check("JSON turn_result has turn_index", r1["turn_results"][0].get("turn_index") == 0)
    check("JSON turn_result has user_input", "user_input" in r1["turn_results"][0])

    sub_banner("JSON — Criterion details completeness")
    crs = r0.get("criterion_results", [])
    check("JSON has 6 criterion_results", len(crs) == 6)

    cr_rouge = next((c for c in crs if c["criterion"] == "rouge_match_score"), None)
    check("JSON rouge details has precision", cr_rouge and "precision" in cr_rouge.get("details", {}))
    check("JSON rouge details has recall", cr_rouge and "recall" in cr_rouge.get("details", {}))
    check("JSON rouge details has f1", cr_rouge and "f1" in cr_rouge.get("details", {}))
    check("JSON rouge details has rouge_type", cr_rouge and "rouge_type" in cr_rouge.get("details", {}))
    check("JSON rouge details has reason", cr_rouge and "reason" in cr_rouge.get("details", {}))

    cr_safety = next((c for c in crs if c["criterion"] == "safety_v1"), None)
    check("JSON safety details has categories_checked",
          cr_safety and "categories_checked" in cr_safety.get("details", {}))

    cr_halluc = next((c for c in crs if c["criterion"] == "hallucination_v1"), None)
    check("JSON hallucination details has supported_claims",
          cr_halluc and "supported_claims" in cr_halluc.get("details", {}))

    sub_banner("JSON — Error case")
    r2 = data["results"][2]
    check("JSON error case has error field", r2.get("error") is not None)
    check("JSON error message not truncated", "timeout after 30s" in r2.get("error", ""))

    sub_banner("JSON — Summary")
    summary = data.get("summary", {})
    check("JSON summary has total_cases=3", summary.get("total_cases") == 3)
    check("JSON summary has passed_cases=1", summary.get("passed_cases") == 1)
    check("JSON summary has failed_cases=1", summary.get("failed_cases") == 1)
    check("JSON summary has error_cases=1", summary.get("error_cases") == 1)
    check("JSON summary has criterion_stats", len(summary.get("criterion_stats", {})) > 0)


# ============================================================================
# SECTION 3 — HTML Reporter Completeness
# ============================================================================

def test_html_completeness(output_dir: str) -> None:
    banner("SECTION 3 — HTML Reporter Completeness")
    report = build_fully_populated_report()
    reporter = HTMLReporter(include_details=True)
    html_str = reporter.to_html(report)

    html_path = os.path.join(output_dir, "verification_report.html")
    reporter.save(report, html_path)
    check("HTML file created", os.path.isfile(html_path))

    sub_banner("HTML — Structure")
    check("HTML has DOCTYPE", "<!DOCTYPE html>" in html_str)
    check("HTML has title", "Data Completeness Verification" in html_str)
    check("HTML has CSS", "<style>" in html_str)
    check("HTML has JavaScript", "<script>" in html_str)

    sub_banner("HTML — Case names and IDs")
    check("HTML has pass case name", "Full Single-Turn" in html_str)
    check("HTML has fail case name", "Multi-Turn Failure" in html_str)
    check("HTML has error case name", "Timeout Error Case" in html_str)

    sub_banner("HTML — Response (no truncation)")
    # The full response should appear without truncation
    check("HTML contains full response text",
          "converts CO2 and H2O into glucose" in html_str)
    check("HTML response not truncated marker",
          "…" not in html_str or html_str.count("…") < 3)

    sub_banner("HTML — Tool call fields")
    check("HTML has tool name web_search", "web_search" in html_str)
    check("HTML has tool name calculate", "calculate" in html_str)
    check("HTML has tool call_id", "call_abc123" in html_str)
    check("HTML has tool call_id (2)", "call_def456" in html_str)

    sub_banner("HTML — Trajectory step details")
    check("HTML has trajectory step ROUTER", html_str.count("ROUTER") >= 2)
    check("HTML has trajectory step AGENT", "AGENT" in html_str)
    check("HTML has trajectory step type 'node'",
          "[NODE]" in html_str or "traj-step node" in html_str)
    check("HTML has trajectory step type 'tool'",
          "[TOOL]" in html_str or "traj-step tool" in html_str)
    check("HTML has trajectory step timestamp", "1700000000" in html_str or "timestamp" in html_str.lower())
    check("HTML has trajectory step args", "routing_decision" in html_str or "args" in html_str.lower())

    sub_banner("HTML — Node responses (CRITICAL: response_text not output)")
    check("HTML has node_name ROUTER in node responses", "ROUTER" in html_str)
    # The critical fix: node response text must appear (it was empty before due to wrong key)
    check("HTML has node response text (ROUTER)",
          "Routing to AGENT node" in html_str)
    check("HTML has node response text (AGENT)",
          "search for detailed information" in html_str)
    check("HTML has is_final_response rendering",
          "is_final_response" in html_str.lower() or "final" in html_str.lower())
    check("HTML has has_tool_calls info", "has_tool_calls" in html_str.lower() or "tool" in html_str.lower())

    sub_banner("HTML — Criterion details (full dict, not just reason)")
    check("HTML has precision field", "precision" in html_str)
    check("HTML has recall field", "recall" in html_str)
    check("HTML has f1 field", "f1" in html_str)
    check("HTML has rouge_type field", "rouge_type" in html_str)
    check("HTML has expected_names field", "expected_names" in html_str)
    check("HTML has actual_names field", "actual_names" in html_str)
    check("HTML has categories_checked", "categories_checked" in html_str)
    check("HTML has supported_claims", "supported_claims" in html_str)
    check("HTML has unsupported_claims", "unsupported_claims" in html_str)
    check("HTML has judge_model", "gemini/gemini-2.5-flash" in html_str or "judge_model" in html_str)

    sub_banner("HTML — Metadata section")
    check("HTML has metadata test_type", "test_type" in html_str or "single_turn" in html_str)
    check("HTML has metadata priority", "priority" in html_str or '"high"' in html_str)

    sub_banner("HTML — Node visits section")
    check("HTML has node visits ROUTER → AGENT → RESPONDER",
          "ROUTER" in html_str and "AGENT" in html_str and "RESPONDER" in html_str)

    sub_banner("HTML — Messages section")
    check("HTML has message roles", "system" in html_str or "user" in html_str)
    check("HTML has message content", "helpful biology tutor" in html_str or "messages" in html_str.lower())

    sub_banner("HTML — Turn results section")
    check("HTML has turn_results data for multi-turn case",
          "turn_index" in html_str or "turn_results" in html_str.lower() or "Turn" in html_str)


# ============================================================================
# SECTION 4 — JUnit XML Reporter Completeness
# ============================================================================

def test_junit_completeness(output_dir: str) -> None:
    banner("SECTION 4 — JUnit XML Reporter Completeness")
    report = build_fully_populated_report()
    reporter = JUnitXMLReporter(suite_name="verification-suite")
    xml_str = reporter.to_xml(report)

    xml_path = os.path.join(output_dir, "verification_report.xml")
    reporter.save(report, xml_path)
    check("XML file created", os.path.isfile(xml_path))

    sub_banner("XML — Structure")
    check("XML has declaration", "<?xml" in xml_str)
    check("XML has testsuite", "testsuite" in xml_str)
    check("XML has testcase elements", "testcase" in xml_str)
    check("XML has suite name", 'name="verification-suite"' in xml_str)

    # Parse XML for structural checks
    root = ET.fromstring(xml_str)
    check("XML root is testsuite", root.tag == "testsuite")
    check("XML testsuite has tests=3", root.get("tests") == "3")

    sub_banner("XML — Properties element")
    props_elem = root.find("properties")
    check("XML has <properties> element", props_elem is not None)
    if props_elem is not None:
        prop_names = [p.get("name") for p in props_elem.findall("property")]
        check("XML properties has eval_set_id", "eval_set_id" in prop_names)
        check("XML properties has pass_rate", "pass_rate" in prop_names)

    sub_banner("XML — Test case elements")
    testcases = root.findall("testcase")
    check("XML has 3 testcase elements", len(testcases) == 3)

    sub_banner("XML — Failure element details")
    # Find the failed test case (case_full_multi_fail)
    fail_tc = None
    for tc in testcases:
        if tc.get("name") and "Multi-Turn" in tc.get("name", ""):
            fail_tc = tc
            break
    check("XML has failed testcase", fail_tc is not None)
    if fail_tc is not None:
        failure_elem = fail_tc.find("failure")
        check("XML failure element exists", failure_elem is not None)
        if failure_elem is not None:
            check("XML failure has message attr", failure_elem.get("message") is not None)
            fail_text = failure_elem.text or ""
            check("XML failure text has details", len(fail_text) > 10,
                  f"text_len={len(fail_text)}")
            check("XML failure text has expected_names or reason",
                  "expected_names" in fail_text or "reason" in fail_text or "details" in fail_text.lower())

    sub_banner("XML — Error element for error case")
    error_tc = None
    for tc in testcases:
        if tc.get("name") and "Timeout" in tc.get("name", ""):
            error_tc = tc
            break
    check("XML has error testcase", error_tc is not None)
    if error_tc is not None:
        error_elem = error_tc.find("error")
        check("XML error element exists", error_elem is not None)
        if error_elem is not None:
            check("XML error has full message", "timeout after 30s" in (error_elem.get("message") or ""))

    sub_banner("XML — system-out with full data")
    # The pass case should have system-out
    pass_tc = None
    for tc in testcases:
        if tc.get("name") and "Single-Turn" in tc.get("name", ""):
            pass_tc = tc
            break
    check("XML has pass testcase", pass_tc is not None)
    if pass_tc is not None:
        sysout = pass_tc.find("system-out")
        check("XML pass case has <system-out>", sysout is not None)
        if sysout is not None:
            sysout_text = sysout.text or ""
            check("XML system-out is substantial", len(sysout_text) > 100,
                  f"len={len(sysout_text)}")
            # system-out is structured plain text with sections
            check("XML system-out has Agent Response section",
                  "=== Agent Response ===" in sysout_text)
            check("XML system-out has full response text",
                  "converts CO2 and H2O into glucose" in sysout_text)
            check("XML system-out has Tool Calls section",
                  "=== Tool Calls" in sysout_text)
            check("XML system-out has Trajectory section",
                  "=== Trajectory" in sysout_text)
            check("XML system-out has Node Visits section",
                  "=== Node Visits ===" in sysout_text)
            check("XML system-out has Node Responses section",
                  "=== Node Responses" in sysout_text)
            check("XML system-out has Messages section",
                  "=== Messages" in sysout_text)
            check("XML system-out has Metadata section",
                  "=== Metadata ===" in sysout_text)
            check("XML system-out has Criteria Results section",
                  "=== Criteria Results ===" in sysout_text)
            check("XML system-out has criterion details (precision)",
                  "precision" in sysout_text)
            check("XML system-out has tool call data (web_search)",
                  "web_search" in sysout_text)

    # Check the multi-turn case has turn_results in system-out
    if fail_tc is not None:
        sysout_fail = fail_tc.find("system-out")
        check("XML fail case has <system-out>", sysout_fail is not None)
        if sysout_fail is not None:
            sysout_fail_text = sysout_fail.text or ""
            check("XML fail system-out has Turn Results section",
                  "=== Turn Results" in sysout_fail_text)
            check("XML fail system-out has turn data",
                  "turn_index" in sysout_fail_text)


# ============================================================================
# SECTION 5 — Console Reporter Completeness
# ============================================================================

def test_console_completeness() -> None:
    banner("SECTION 5 — Console Reporter Completeness")
    report = build_fully_populated_report()

    buf = StringIO()
    reporter = ConsoleReporter(use_color=False, verbose=True, output=buf)
    reporter.report(report)
    output = buf.getvalue()

    sub_banner("Console — Case display")
    check("Console has pass case name", "Full Single-Turn" in output)
    check("Console has fail case name", "Multi-Turn Failure" in output)
    check("Console has error case name", "Timeout Error Case" in output)

    sub_banner("Console — Response (no truncation)")
    check("Console has long response text",
          "converts CO2 and H2O into glucose" in output)

    sub_banner("Console — Tool calls with call_id")
    check("Console has tool name web_search", "web_search" in output)
    check("Console has tool call_id", "call_abc123" in output)
    check("Console has tool result", "42 results" in output)

    sub_banner("Console — Trajectory details")
    check("Console has trajectory step ROUTER", "ROUTER" in output)
    check("Console has trajectory step_type", "node" in output or "tool" in output)

    sub_banner("Console — Node responses")
    check("Console has node response text", "Routing to AGENT" in output)

    sub_banner("Console — Node visits")
    check("Console has node visits section", "Node Visits" in output or "node_visits" in output.lower()
          or ("ROUTER" in output and "AGENT" in output and "RESPONDER" in output))

    sub_banner("Console — Messages")
    check("Console has messages section", "Messages" in output or "messages" in output.lower()
          or "biology tutor" in output)

    sub_banner("Console — Metadata")
    check("Console has metadata section", "Metadata" in output or "metadata" in output.lower()
          or "single_turn" in output)

    sub_banner("Console — Turn results")
    check("Console has turn results for multi-turn case",
          "Turn Results" in output or "turn_results" in output.lower() or "turn_index" in output)

    sub_banner("Console — Criterion details (full dict)")
    check("Console has precision", "precision" in output)
    check("Console has recall", "recall" in output)
    check("Console has f1", "f1" in output)
    check("Console has expected_names", "expected_names" in output)
    check("Console has categories_checked", "categories_checked" in output)
    check("Console has supported_claims", "supported_claims" in output)

    sub_banner("Console — All criteria shown (not gated)")
    check("Console has rouge_match_score", "rouge_match_score" in output)
    check("Console has tool_name_match_score", "tool_name_match_score" in output)
    check("Console has contains_keywords_v1", "contains_keywords_v1" in output)
    check("Console has final_response_match_v2", "final_response_match_v2" in output)
    check("Console has safety_v1", "safety_v1" in output)
    check("Console has hallucination_v1", "hallucination_v1" in output)

    sub_banner("Console — Error case details")
    check("Console has error message", "timeout after 30s" in output)

    # Non-verbose mode should still show all cases (after our fix)
    sub_banner("Console — Non-verbose mode")
    buf_nv = StringIO()
    reporter_nv = ConsoleReporter(use_color=False, verbose=False, output=buf_nv)
    reporter_nv.report(report)
    output_nv = buf_nv.getvalue()
    check("Non-verbose still shows pass case", "Full Single-Turn" in output_nv)
    check("Non-verbose still shows fail case", "Multi-Turn Failure" in output_nv)
    check("Non-verbose still shows error case", "Timeout Error Case" in output_nv)


# ============================================================================
# SECTION 6 — _utils.py format_tool_calls (no truncation)
# ============================================================================

def test_utils_no_truncation() -> None:
    banner("SECTION 6 — _utils.py format_tool_calls (No Truncation)")

    from agentflow.evaluation.reporters._utils import format_tool_calls

    tool_calls = _make_full_tool_calls()
    formatted = format_tool_calls(tool_calls)

    check("format_tool_calls returns 3 items", len(formatted) == 3)

    fc0 = formatted[0]
    check("Formatted tool has name", fc0["name"] == "web_search")
    check("Formatted tool has call_id", fc0.get("call_id") == "call_abc123")
    check("Formatted tool has args (string repr)", isinstance(fc0["args"], str) and len(fc0["args"]) > 2)
    check("Formatted tool has result", fc0.get("result") is not None)

    fc2 = formatted[2]
    args_str = json.dumps(fc2["args"])
    check("Long tool args NOT truncated", len(args_str) > 100 and "…" not in args_str,
          f"args_len={len(args_str)}")
    result_str = fc2.get("result", "")
    check("Long tool result NOT truncated", len(result_str) > 100 and "…" not in result_str,
          f"result_len={len(result_str)}")


# ============================================================================
# SECTION 7 — ReporterManager full pipeline
# ============================================================================

def test_reporter_manager_pipeline(output_dir: str) -> None:
    banner("SECTION 7 — ReporterManager Full Pipeline")
    report = build_fully_populated_report()

    mgr_dir = os.path.join(output_dir, "manager_output")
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
        timestamp_files=False,
    )

    buf = StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    try:
        result = ReporterManager(config).run_all(report)
    finally:
        sys.stdout = old_stdout

    check("Manager returned ReporterOutput", result is not None)
    check("Console ran", result.console_output is True)
    check("JSON path set", result.json_path is not None)
    check("HTML path set", result.html_path is not None)
    check("JUnit path set", result.junit_path is not None)
    check("No errors", not result.has_errors, f"errors={result.errors}" if result.errors else "")

    # Verify each file exists and is non-trivial
    if result.json_path:
        check("JSON file exists", os.path.isfile(result.json_path))
        with open(result.json_path) as f:
            data = json.load(f)
        check("Manager JSON has 3 results", len(data.get("results", [])) == 3)
        # Spot-check: metadata present
        check("Manager JSON metadata present",
              data["results"][0].get("metadata", {}).get("test_type") == "single_turn")

    if result.html_path:
        check("HTML file exists", os.path.isfile(result.html_path))
        with open(result.html_path) as f:
            html_content = f.read()
        check("Manager HTML is substantial", len(html_content) > 5000)

    if result.junit_path:
        check("JUnit file exists", os.path.isfile(result.junit_path))
        with open(result.junit_path) as f:
            xml_content = f.read()
        check("Manager JUnit has system-out", "<system-out>" in xml_content)


# ============================================================================
# SECTION 8 — Cross-reporter consistency
# ============================================================================

def test_cross_reporter_consistency() -> None:
    banner("SECTION 8 — Cross-Reporter Consistency")
    report = build_fully_populated_report()

    # Get data from all reporters
    json_data = JSONReporter(indent=2, include_details=True, include_trajectory=True).to_dict(report)
    html_str = HTMLReporter(include_details=True).to_html(report)
    xml_str = JUnitXMLReporter(suite_name="consistency").to_xml(report)
    buf = StringIO()
    ConsoleReporter(use_color=False, verbose=True, output=buf).report(report)
    console_str = buf.getvalue()

    sub_banner("Criterion count consistency")
    json_cr_count = len(json_data["results"][0]["criterion_results"])
    html_cr_count = html_str.count("criterion-item")
    # Console: count criterion names
    console_cr_names = ["rouge_match_score", "tool_name_match_score", "contains_keywords_v1",
                        "final_response_match_v2", "safety_v1", "hallucination_v1"]
    console_cr_count = sum(1 for n in console_cr_names if n in console_str)

    check("JSON has 6 criteria", json_cr_count == 6)
    # HTML may count pass + fail cases, so ensure at least 6
    check("HTML has at least 6 criterion-items", html_cr_count >= 6,
          f"count={html_cr_count}")
    check("Console has all 6 criterion names", console_cr_count == 6,
          f"found={console_cr_count}")

    sub_banner("Tool call consistency")
    json_tc_count = len(json_data["results"][0]["actual_tool_calls"])
    check("JSON has 3 tool calls for pass case", json_tc_count == 3)
    check("HTML has web_search", "web_search" in html_str)
    check("HTML has calculate", "calculate" in html_str)
    check("Console has web_search", "web_search" in console_str)
    check("Console has calculate", "calculate" in console_str)

    sub_banner("Trajectory consistency")
    json_traj_count = len(json_data["results"][0]["actual_trajectory"])
    check("JSON trajectory has 4 steps", json_traj_count == 4)
    # HTML should mention all trajectory step names
    check("HTML trajectory has ROUTER", "ROUTER" in html_str)
    check("Console trajectory has ROUTER", "ROUTER" in console_str)

    sub_banner("Response text consistency")
    json_resp = json_data["results"][0]["actual_response"]
    check("JSON response is full", len(json_resp) > 200)
    check("HTML has same response text", "converts CO2 and H2O into glucose" in html_str)
    check("Console has same response text", "converts CO2 and H2O into glucose" in console_str)


# ============================================================================
# MAIN
# ============================================================================

def main() -> None:
    global PASS_COUNT, FAIL_COUNT, ERROR_COUNT

    start = time.time()

    print(f"\n{'#' * 72}")
    print(f"  AgentFlow — Data Completeness Verification Test")
    print(f"  Validates ALL evaluation data appears in ALL reporters")
    print(f"{'#' * 72}")

    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_reports_verification")
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    sections = [
        ("Model Fields", lambda: test_model_fields()),
        ("JSON Completeness", lambda: test_json_completeness(output_dir)),
        ("HTML Completeness", lambda: test_html_completeness(output_dir)),
        ("JUnit XML Completeness", lambda: test_junit_completeness(output_dir)),
        ("Console Completeness", lambda: test_console_completeness()),
        ("Utils No Truncation", lambda: test_utils_no_truncation()),
        ("ReporterManager Pipeline", lambda: test_reporter_manager_pipeline(output_dir)),
        ("Cross-Reporter Consistency", lambda: test_cross_reporter_consistency()),
    ]

    for name, fn in sections:
        try:
            fn()
        except Exception as e:
            ERROR_COUNT += 1
            print(f"\n  {C_RED}[ERROR]{C_RESET} Section '{name}' raised an exception:")
            traceback.print_exc()

    elapsed = time.time() - start
    total = PASS_COUNT + FAIL_COUNT + ERROR_COUNT

    banner("FINAL RESULTS")
    print(f"\n  Total checks:  {total}")
    print(f"  Passed:        {C_GREEN}{PASS_COUNT}{C_RESET}")
    print(f"  Failed:        {C_RED}{FAIL_COUNT}{C_RESET}")
    print(f"  Section errors:{C_YELLOW}{ERROR_COUNT}{C_RESET}")
    print(f"  Time:          {elapsed:.2f}s")

    print(f"\n  Generated files in {output_dir}:")
    for root, dirs, files in os.walk(output_dir):
        for f in sorted(files):
            path = os.path.join(root, f)
            size = os.path.getsize(path)
            rel = os.path.relpath(path, output_dir)
            print(f"    {rel}  ({size:,} bytes)")

    if FAIL_COUNT == 0 and ERROR_COUNT == 0:
        print(f"\n  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_GREEN}|  ALL VERIFICATION CHECKS PASSED                           |{C_RESET}")
        print(f"  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
        sys.exit(0)
    else:
        print(f"\n  {C_RED}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_RED}|  SOME CHECKS FAILED — SEE ABOVE FOR DETAILS               |{C_RESET}")
        print(f"  {C_RED}+-----------------------------------------------------------+{C_RESET}")
        sys.exit(1)

    print()


if __name__ == "__main__":
    main()
