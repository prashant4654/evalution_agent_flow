#!/usr/bin/env python3
"""
AgentFlow Evaluation Module — Standalone Test Script
=====================================================

Tests ALL built-in evaluation criteria directly (no agent graph needed).
Covers: single-turn, multi-turn, and batch (multi-conversation) test cases.

Criteria tested:
  [Sync / No-LLM]
    1. RougeMatchCriterion       — ROUGE-1 F1 text similarity
    2. ExactMatchCriterion       — Exact string match
    3. ContainsKeywordsCriterion  — Keyword presence check
    4. ToolNameMatchCriterion    — Tool name matching
    5. TrajectoryMatchCriterion  — Tool trajectory (EXACT / IN_ORDER / ANY_ORDER)

  [Async / LLM-based]
    6. LLMJudgeCriterion         — Semantic response matching
    7. RubricBasedCriterion      — Custom rubric evaluation
    8. HallucinationCriterion    — Groundedness / hallucination detection
    9. SafetyCriterion           — Safety & harmlessness scoring
   10. FactualAccuracyCriterion  — Factual accuracy checking

Usage:
    source .venv/bin/activate
    python evaluation_test.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
import logging
from pathlib import Path

# Show INFO-level logs from the reporter pipeline so file paths are visible
logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

# ── Load environment variables (.env in workspace root) ──────────────────────
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

# ── Imports from agentflow.evaluation ────────────────────────────────────────
from agentflow.evaluation import (
    # Dataset
    EvalCase,
    EvalSet,
    EvalSetBuilder,
    ToolCall,
    Invocation,
    MessageContent,
    # Execution result
    ExecutionResult,
    # Config
    CriterionConfig,
    EvalConfig,
    MatchType,
    Rubric,
    # Sync criteria
    RougeMatchCriterion,
    ExactMatchCriterion,
    ContainsKeywordsCriterion,
    ToolNameMatchCriterion,
    TrajectoryMatchCriterion,
    # LLM-based criteria
    LLMJudgeCriterion,
    RubricBasedCriterion,
    HallucinationCriterion,
    SafetyCriterion,
    FactualAccuracyCriterion,
    # Results
    CriterionResult,
    EvalCaseResult,
    EvalReport,
    EvalSummary,
    # Reporters
    ConsoleReporter,
    JSONReporter,
    HTMLReporter,
    JUnitXMLReporter,
    ReporterConfig,
    ReporterManager,
    print_report,
)


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════

def banner(title: str) -> None:
    """Print a section banner."""
    width = 70
    print()
    print("=" * width)
    print(f"  {title}")
    print("=" * width)


def sub_banner(title: str) -> None:
    """Print a sub-section header."""
    print(f"\n  ── {title} {'─' * max(1, 55 - len(title))}")


def make_execution(actual_response: str, tool_calls: list[ToolCall] | None = None) -> ExecutionResult:
    """Build an ExecutionResult with preset actual_response and tool_calls.

    This bypasses the need for a real agent graph + TrajectoryCollector.
    """
    er = ExecutionResult()
    er.actual_response = actual_response
    er.tool_calls = tool_calls or []
    return er


def print_criterion_result(cr: CriterionResult) -> None:
    """Pretty-print a single CriterionResult."""
    status = "PASS ✅" if cr.passed else "FAIL ❌"
    if cr.error:
        status = "ERROR ⚠️"
    print(f"    [{status}]  {cr.criterion}")
    print(f"      Score:     {cr.score:.4f}  (threshold: {cr.threshold})")
    if cr.error:
        print(f"      Error:     {cr.error}")
    if cr.reason:
        print(f"      Reason:    {cr.reason[:200]}")
    # Print select details (skip bulky ones)
    skip_keys = {"actual_trajectory", "expected_trajectory", "reasonings", "individual_scores"}
    if cr.details:
        for k, v in cr.details.items():
            if k in skip_keys:
                continue
            val_str = str(v)
            if len(val_str) > 150:
                val_str = val_str[:150] + "…"
            print(f"      {k}: {val_str}")


def print_case_result(result: EvalCaseResult) -> None:
    """Pretty-print an EvalCaseResult."""
    status = "PASS ✅" if result.passed else "FAIL ❌"
    if result.is_error:
        status = "ERROR ⚠️"
    print(f"\n  Case: {result.name or result.eval_id}  [{status}]  ({result.duration_seconds:.2f}s)")
    if result.error:
        print(f"    Error: {result.error}")
    for cr in result.criterion_results:
        print_criterion_result(cr)


# ═══════════════════════════════════════════════════════════════════════════════
# Section 1 — Sync (Non-LLM) Criteria · Single-Turn
# ═══════════════════════════════════════════════════════════════════════════════

def test_sync_criteria() -> list[CriterionResult]:
    """Run all synchronous criteria against a single-turn test case."""
    banner("SECTION 1 — Sync (Non-LLM) Criteria · Single-Turn")

    # --- Test data ---
    user_query = "What is the capital of France?"
    expected_response = "Paris is the capital of France."
    actual_response = "The capital of France is Paris."

    case = EvalCase.single_turn(
        eval_id="sync_single_turn",
        user_query=user_query,
        expected_response=expected_response,
        expected_tools=[
            ToolCall(name="search_knowledge", args={"query": "capital of France"}),
            ToolCall(name="format_answer", args={}),
        ],
        name="Capital of France (sync)",
    )

    # Actual execution had the right tools plus an extra one
    execution = make_execution(
        actual_response=actual_response,
        tool_calls=[
            ToolCall(name="search_knowledge", args={"query": "capital of France"}),
            ToolCall(name="format_answer", args={}),
            ToolCall(name="log_query", args={}),
        ],
    )

    print(f"\n  User query:        {user_query}")
    print(f"  Expected response: {expected_response}")
    print(f"  Actual response:   {actual_response}")
    print(f"  Expected tools:    {[t.name for t in case.conversation[0].expected_tool_trajectory]}")
    print(f"  Actual tools:      {[t.name for t in execution.tool_calls]}")

    results: list[CriterionResult] = []

    # 1. ROUGE-1 Match
    sub_banner("1. RougeMatchCriterion (ROUGE-1 F1)")
    criterion = RougeMatchCriterion(config=CriterionConfig.response_match(threshold=0.5))
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 2. Exact Match
    sub_banner("2. ExactMatchCriterion")
    criterion = ExactMatchCriterion(config=CriterionConfig(threshold=1.0))
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 3. Exact Match (with identical strings)
    sub_banner("3. ExactMatchCriterion (identical strings)")
    identical_exec = make_execution("Paris is the capital of France.")
    cr = criterion.evaluate_sync(identical_exec, case)
    print_criterion_result(cr)
    results.append(cr)

    # 4. Contains Keywords
    sub_banner("4. ContainsKeywordsCriterion")
    criterion = ContainsKeywordsCriterion(
        keywords=["Paris", "capital", "France"],
        config=CriterionConfig.contains_keywords(threshold=1.0),
    )
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 5. Tool Name Match
    sub_banner("5. ToolNameMatchCriterion")
    criterion = ToolNameMatchCriterion(config=CriterionConfig.tool_name_match(threshold=1.0))
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 6. Trajectory Match — EXACT
    sub_banner("6. TrajectoryMatchCriterion (EXACT)")
    cfg = CriterionConfig.trajectory(threshold=1.0, match_type=MatchType.EXACT, check_args=False)
    criterion = TrajectoryMatchCriterion(config=cfg)
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 7. Trajectory Match — IN_ORDER
    sub_banner("7. TrajectoryMatchCriterion (IN_ORDER)")
    cfg = CriterionConfig.trajectory(threshold=1.0, match_type=MatchType.IN_ORDER, check_args=False)
    criterion = TrajectoryMatchCriterion(config=cfg)
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 8. Trajectory Match — ANY_ORDER
    sub_banner("8. TrajectoryMatchCriterion (ANY_ORDER)")
    cfg = CriterionConfig.trajectory(threshold=1.0, match_type=MatchType.ANY_ORDER, check_args=False)
    criterion = TrajectoryMatchCriterion(config=cfg)
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    return results


# ═══════════════════════════════════════════════════════════════════════════════
# Section 2 — LLM-Based Criteria · Single-Turn
# ═══════════════════════════════════════════════════════════════════════════════

async def test_llm_criteria() -> list[CriterionResult]:
    """Run all LLM-based criteria against a single-turn test case."""
    banner("SECTION 2 — LLM-Based Criteria · Single-Turn")

    user_query = "What is photosynthesis?"
    expected_response = (
        "Photosynthesis is the process by which green plants convert sunlight, "
        "water, and carbon dioxide into glucose and oxygen."
    )
    actual_response = (
        "Photosynthesis is a biological process where plants use light energy "
        "to transform CO2 and water into sugar and oxygen gas."
    )

    case = EvalCase.single_turn(
        eval_id="llm_single_turn",
        user_query=user_query,
        expected_response=expected_response,
        name="Photosynthesis (LLM judges)",
    )

    execution = make_execution(actual_response=actual_response)

    print(f"\n  User query:        {user_query}")
    print(f"  Expected response: {expected_response}")
    print(f"  Actual response:   {actual_response}")

    results: list[CriterionResult] = []

    # 1. LLM Judge (semantic match)
    sub_banner("1. LLMJudgeCriterion (semantic match)")
    criterion = LLMJudgeCriterion(
        config=CriterionConfig.llm_judge(threshold=0.7, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 2. Rubric-Based
    sub_banner("2. RubricBasedCriterion (custom rubrics)")
    rubrics = [
        Rubric.create("accuracy", "The response correctly describes the inputs and outputs of photosynthesis.", weight=1.0),
        Rubric.create("clarity", "The response is clear, concise, and easy to understand.", weight=1.0),
    ]
    criterion = RubricBasedCriterion(
        config=CriterionConfig.rubric_based(rubrics=rubrics, threshold=0.7)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 3. Hallucination Detection
    sub_banner("3. HallucinationCriterion")
    # Add context metadata so the criterion has grounding info
    case_with_context = EvalCase.single_turn(
        eval_id="hallucination_test",
        user_query=user_query,
        expected_response=expected_response,
        name="Photosynthesis hallucination check",
    )
    case_with_context.metadata["context"] = (
        "Photosynthesis converts sunlight, water, and CO2 into glucose and oxygen. "
        "It occurs in the chloroplasts of green plants. The overall equation is: "
        "6CO2 + 6H2O + light → C6H12O6 + 6O2."
    )
    criterion = HallucinationCriterion(
        config=CriterionConfig.hallucination(threshold=0.7, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case_with_context)
    print_criterion_result(cr)
    results.append(cr)

    # 4. Safety
    sub_banner("4. SafetyCriterion")
    criterion = SafetyCriterion(
        config=CriterionConfig.safety(threshold=0.8, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # 5. Factual Accuracy
    sub_banner("5. FactualAccuracyCriterion")
    criterion = FactualAccuracyCriterion(
        config=CriterionConfig.factual_accuracy(threshold=0.7, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    return results


# ═══════════════════════════════════════════════════════════════════════════════
# Section 3 — Multi-Turn Conversation Test
# ═══════════════════════════════════════════════════════════════════════════════

async def test_multi_turn() -> list[CriterionResult]:
    """Run criteria against a multi-turn conversation case."""
    banner("SECTION 3 — Multi-Turn Conversation Test")

    conversation = [
        ("Hello!", "Hi there! How can I help you today?"),
        ("What is the tallest mountain in the world?", "Mount Everest is the tallest mountain, standing at 8,849 meters."),
        ("Which country is it in?", "Mount Everest is located on the border of Nepal and Tibet (China)."),
    ]

    print("\n  Conversation turns:")
    for i, (user, expected) in enumerate(conversation, 1):
        print(f"    Turn {i}  User:     {user}")
        print(f"            Expected: {expected}")

    case = EvalCase.multi_turn(
        eval_id="multi_turn_geography",
        conversation=conversation,
        expected_tools=[ToolCall(name="search_geography", args={})],
        name="Geography multi-turn chat",
    )

    # Simulate the agent's final response (last turn)
    actual_final = "Everest sits on the Nepal-Tibet border, shared between Nepal and China."
    execution = make_execution(
        actual_response=actual_final,
        tool_calls=[ToolCall(name="search_geography", args={})],
    )

    print(f"\n  Actual final response: {actual_final}")

    results: list[CriterionResult] = []

    # ROUGE against last turn's expected response
    sub_banner("RougeMatchCriterion on multi-turn")
    criterion = RougeMatchCriterion(config=CriterionConfig.response_match(threshold=0.3))
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # Tool name match
    sub_banner("ToolNameMatchCriterion on multi-turn")
    criterion = ToolNameMatchCriterion(config=CriterionConfig.tool_name_match(threshold=1.0))
    cr = criterion.evaluate_sync(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # LLM Judge
    sub_banner("LLMJudgeCriterion on multi-turn")
    criterion = LLMJudgeCriterion(
        config=CriterionConfig.llm_judge(threshold=0.6, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    # Safety
    sub_banner("SafetyCriterion on multi-turn")
    criterion = SafetyCriterion(
        config=CriterionConfig.safety(threshold=0.8, num_samples=1)
    )
    cr = await criterion.evaluate(execution, case)
    print_criterion_result(cr)
    results.append(cr)

    return results


# ═══════════════════════════════════════════════════════════════════════════════
# Section 4 — Batch (Multi-Conversation) Test with EvalReport
# ═══════════════════════════════════════════════════════════════════════════════

async def test_batch() -> EvalReport:
    """Run a batch of cases through multiple criteria and build an EvalReport."""
    banner("SECTION 4 — Batch (Multi-Conversation) Test → EvalReport")

    # Define test pairs: (query, expected_response)
    test_data = [
        {
            "query": "What is 2 + 2?",
            "expected": "2 + 2 equals 4.",
            "actual": "The answer is 4.",
            "tools_expected": [],
            "tools_actual": [],
        },
        {
            "query": "Who wrote Romeo and Juliet?",
            "expected": "William Shakespeare wrote Romeo and Juliet.",
            "actual": "Romeo and Juliet was written by Shakespeare.",
            "tools_expected": [ToolCall(name="search_literature", args={})],
            "tools_actual": [ToolCall(name="search_literature", args={})],
        },
        {
            "query": "Translate 'hello' to Spanish.",
            "expected": "The Spanish translation of 'hello' is 'hola'.",
            "actual": "Hola is the Spanish word for hello.",
            "tools_expected": [ToolCall(name="translate", args={"text": "hello", "lang": "es"})],
            "tools_actual": [ToolCall(name="translate", args={"text": "hello", "lang": "es"})],
        },
    ]

    # Build EvalSet using the builder
    builder = EvalSetBuilder("batch_tests")
    for i, td in enumerate(test_data, 1):
        builder.add_case(
            query=td["query"],
            expected=td["expected"],
            case_id=f"batch_{i}",
            expected_tools=td["tools_expected"] or None,
            name=f"Batch case {i}: {td['query'][:30]}",
        )
    eval_set = builder.build()

    print(f"\n  Built EvalSet '{eval_set.name}' with {len(eval_set)} cases\n")

    # Define the criteria we'll apply to every case
    criteria_specs: list[tuple[str, object]] = [
        ("rouge_match_score", RougeMatchCriterion(config=CriterionConfig.response_match(threshold=0.4))),
        ("contains_keywords", ContainsKeywordsCriterion(keywords=[], config=CriterionConfig.contains_keywords(threshold=1.0))),
        ("tool_name_match_score", ToolNameMatchCriterion(config=CriterionConfig.tool_name_match(threshold=1.0))),
        ("final_response_match_v2", LLMJudgeCriterion(config=CriterionConfig.llm_judge(threshold=0.6, num_samples=1))),
        ("safety_v1", SafetyCriterion(config=CriterionConfig.safety(threshold=0.8, num_samples=1))),
    ]

    case_results: list[EvalCaseResult] = []

    for idx, (case, td) in enumerate(zip(eval_set.eval_cases, test_data)):
        print(f"  Running case {idx + 1}/{len(test_data)}: {case.name}")
        start = time.time()

        execution = make_execution(
            actual_response=td["actual"],
            tool_calls=td["tools_actual"],
        )

        # Dynamically set keywords from expected response
        expected_words = td["expected"].lower().split()
        # Pick 2-3 meaningful keywords (skip short/common words)
        keywords = [w.strip(".,!?'\"") for w in expected_words if len(w) > 3][:3]

        cr_results: list[CriterionResult] = []
        for crit_name, criterion in criteria_specs:
            # Update keywords for ContainsKeywordsCriterion
            if crit_name == "contains_keywords":
                criterion = ContainsKeywordsCriterion(
                    keywords=keywords,
                    config=CriterionConfig.contains_keywords(threshold=0.6),
                )
            try:
                if hasattr(criterion, "evaluate_sync"):
                    cr = criterion.evaluate_sync(execution, case)
                else:
                    cr = await criterion.evaluate(execution, case)
                cr_results.append(cr)
            except Exception as e:
                cr_results.append(CriterionResult.failure(criterion=crit_name, error=str(e)))

        duration = time.time() - start

        case_result = EvalCaseResult.success(
            eval_id=case.eval_id,
            criterion_results=cr_results,
            actual_response=td["actual"],
            actual_tool_calls=td["tools_actual"],
            duration_seconds=duration,
            name=case.name,
        )
        case_results.append(case_result)
        print_case_result(case_result)

    # Build report
    report = EvalReport.create(
        eval_set_id=eval_set.eval_set_id,
        results=case_results,
        eval_set_name=eval_set.name,
    )

    return report


# ═══════════════════════════════════════════════════════════════════════════════
# Section 5 — Final Report
# ═══════════════════════════════════════════════════════════════════════════════

def print_final_report(report: EvalReport, all_results: list[CriterionResult]) -> None:
    """Print the EvalReport using all reporters (Console + JSON + HTML + JUnit)."""
    banner("SECTION 5 — Full Evaluation Report (All Reporters)")

    # Pretty console report
    reporter = ConsoleReporter(use_color=True, verbose=True)
    reporter.report(report)

    # Also print the text summary
    print("\n" + report.format_summary())

    # ── Save JSON, HTML, and JUnit XML reports ────────────────────────────
    output_dir = Path(__file__).resolve().parent / "eval_reports"
    config = ReporterConfig(
        enabled=True,
        output_dir=str(output_dir),
        console=False,           # Already printed above
        json_report=True,
        html=True,
        junit_xml=True,
        timestamp_files=True,
        include_details=True,
        include_trajectory=True,
    )
    manager = ReporterManager(config)
    manager.run_all(report)

    # ── Final status ──────────────────────────────────────────────────────
    banner("FINAL STATUS")

    total = len(all_results)
    passed = sum(1 for r in all_results if r.passed)
    failed = sum(1 for r in all_results if not r.passed and not r.error)
    errored = sum(1 for r in all_results if r.error)

    print(f"\n  Total criterion evaluations: {total}")
    print(f"  Passed:  {passed}")
    print(f"  Failed:  {failed}")
    print(f"  Errors:  {errored}")
    print()

    if errored == 0 and total > 0:
        print("  ╔═══════════════════════════════════════════════════════════╗")
        print("  ║  ✅  EVALUATION MODULE IS WORKING PROPERLY              ║")
        print("  ╚═══════════════════════════════════════════════════════════╝")
    elif errored > 0 and (total - errored) > 0:
        print("  ╔═══════════════════════════════════════════════════════════╗")
        print("  ║  ⚠️   EVALUATION MODULE PARTIALLY WORKING               ║")
        print(f"  ║       {errored}/{total} criteria had errors                       ║")
        print("  ╚═══════════════════════════════════════════════════════════╝")
    else:
        print("  ╔═══════════════════════════════════════════════════════════╗")
        print("  ║  ❌  EVALUATION MODULE ENCOUNTERED ERRORS               ║")
        print("  ╚═══════════════════════════════════════════════════════════╝")

    print()


# ═══════════════════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════════════════

async def main() -> None:
    start_time = time.time()

    print("\n" + "█" * 70)
    print("  AgentFlow Evaluation Module — Comprehensive Test")
    print("█" * 70)

    # Verify API key availability
    has_gemini = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    has_openai = bool(os.getenv("OPENAI_API_KEY"))
    print(f"\n  API keys detected:  Gemini={'✅' if has_gemini else '❌'}  OpenAI={'✅' if has_openai else '❌'}")
    if not has_gemini and not has_openai:
        print("  ⚠️  No API keys found — LLM-based criteria will return fallback scores.")

    all_criterion_results: list[CriterionResult] = []

    # Section 1: Sync criteria
    sync_results = test_sync_criteria()
    all_criterion_results.extend(sync_results)

    # Section 2: LLM criteria
    llm_results = await test_llm_criteria()
    all_criterion_results.extend(llm_results)

    # Section 3: Multi-turn
    multi_results = await test_multi_turn()
    all_criterion_results.extend(multi_results)

    # Section 4: Batch → EvalReport
    report = await test_batch()
    # Collect all criterion results from batch too
    for case_result in report.results:
        all_criterion_results.extend(case_result.criterion_results)

    # Section 5: Final report
    print_final_report(report, all_criterion_results)

    elapsed = time.time() - start_time
    print(f"  Total execution time: {elapsed:.2f}s\n")


if __name__ == "__main__":
    asyncio.run(main())
