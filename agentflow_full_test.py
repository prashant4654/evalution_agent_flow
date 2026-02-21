#!/usr/bin/env python3
"""
AgentFlow — Complex Agent Graph + Full Evaluation Pipeline
============================================================

A realistic multi-node agent that:
  - Has TWO LLM nodes (ROUTER and AGENT) plus a RESPONDER node
  - Registers TWO tools (search_knowledge, calculate) with argument passing
  - Uses conditional routing: ROUTER -> AGENT / RESPONDER depending on intent
  - Supports multi-step reasoning: AGENT -> TOOL -> AGENT -> (final answer)
  - Works with multi-turn conversations (thread-based checkpointing)

After execution, runs the FULL evaluation pipeline:
  - Sync criteria: ROUGE-1, ExactMatch, Keywords, ToolName, Trajectory (x3 modes)
  - LLM criteria: Semantic judge, Rubric, Hallucination, Safety, FactualAccuracy
  - Test modes: single-turn, multi-turn, and multi-conversation batch

Usage:
    source .venv/bin/activate
    python agentflow_full_test.py
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

# -- Load environment variables -----------------------------------------------
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from litellm import acompletion

from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
from agentflow.checkpointer import InMemoryCheckpointer
from agentflow.graph import StateGraph, ToolNode
from agentflow.state import AgentState, Message
from agentflow.utils.constants import END
from agentflow.utils.converter import convert_messages
from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback

# Evaluation imports
from agentflow.evaluation import (
    AgentEvaluator,
    EvalCase,
    EvalSet,
    EvalSetBuilder,
    ToolCall,
    ExecutionResult,
    CriterionConfig,
    EvalConfig,
    MatchType,
    Rubric,
    RougeMatchCriterion,
    ExactMatchCriterion,
    ContainsKeywordsCriterion,
    ToolNameMatchCriterion,
    TrajectoryMatchCriterion,
    LLMJudgeCriterion,
    RubricBasedCriterion,
    HallucinationCriterion,
    SafetyCriterion,
    FactualAccuracyCriterion,
    CriterionResult,
    EvalCaseResult,
    EvalReport,
    ConsoleReporter,
    print_report,
)


# =============================================================================
# PART 1 -- Tool Definitions
# =============================================================================

def search_knowledge(query: str, category: str = "general") -> str:
    """Search the knowledge base for information on a given topic.

    Args:
        query: The search query string.
        category: Category to search in - one of general, science, history, geography.
    """
    knowledge = {
        ("capital", "geography"): "Paris is the capital of France. It is known as the City of Light.",
        ("photosynthesis", "science"): (
            "Photosynthesis is a process used by plants to convert light energy into chemical energy. "
            "The equation is: 6CO2 + 6H2O + light -> C6H12O6 + 6O2. "
            "It occurs in the chloroplasts, primarily in the leaves."
        ),
        ("world war", "history"): (
            "World War II lasted from 1939 to 1945. It involved most of the world's nations "
            "organized into two opposing military alliances: the Allies and the Axis powers."
        ),
        ("python", "general"): (
            "Python is a high-level, general-purpose programming language created by Guido van Rossum. "
            "It was first released in 1991 and emphasizes code readability."
        ),
        ("everest", "geography"): (
            "Mount Everest is the tallest mountain on Earth at 8,849 meters (29,032 feet). "
            "It is located on the border of Nepal and Tibet (China) in the Himalayas."
        ),
    }

    query_lower = query.lower()
    for (key, cat), answer in knowledge.items():
        if key in query_lower:
            return answer

    return f"No results found for '{query}' in category '{category}'."


def calculate(expression: str, precision: int = 2) -> str:
    """Evaluate a mathematical expression and return the result.

    Args:
        expression: A mathematical expression to evaluate, e.g. '2 + 3 * 4'.
        precision: Number of decimal places for the result.
    """
    try:
        allowed = {"__builtins__": {}, "abs": abs, "round": round, "pow": pow, "min": min, "max": max}
        result = eval(expression, allowed)
        return f"Result: {round(float(result), precision)}"
    except Exception as e:
        return f"Error evaluating '{expression}': {e}"


# =============================================================================
# PART 2 -- Graph Nodes
# =============================================================================

tool_node = ToolNode([search_knowledge, calculate])

MODEL = "gemini/gemini-2.5-flash"


async def router_node(state: AgentState):
    """ROUTER -- classifies user intent and decides the path."""
    messages = convert_messages(
        system_prompts=[{
            "role": "system",
            "content": (
                "You are a routing assistant. Your ONLY job is to classify the user's message.\n"
                "If the user asks a factual question, requests information, or needs a calculation, "
                "respond EXACTLY with: ROUTE: AGENT\n"
                "If the user is just greeting, saying thanks, or making chitchat, "
                "respond EXACTLY with: ROUTE: RESPONDER\n"
                "Respond with nothing else - just the ROUTE line."
            ),
        }],
        state=state,
    )
    response = await acompletion(model=MODEL, messages=messages, temperature=0.0)
    return ModelResponseConverter(response, converter="litellm")


async def agent_node(state: AgentState):
    """AGENT -- the main reasoning node with access to tools."""
    messages = convert_messages(
        system_prompts=[{
            "role": "system",
            "content": (
                "You are a knowledgeable research assistant. You have access to tools:\n"
                "  - search_knowledge(query, category): Search a knowledge base.\n"
                "  - calculate(expression, precision): Evaluate math expressions.\n\n"
                "When the user asks a question:\n"
                "1. Use the appropriate tool to find information.\n"
                "2. Once you have the tool result, provide a clear, helpful answer.\n"
                "Always be factual and concise. Use the tool results to ground your response."
            ),
        }],
        state=state,
    )

    if state.context and state.context[-1].role == "tool":
        response = await acompletion(model=MODEL, messages=messages)
    else:
        tools_schema = await tool_node.all_tools()
        response = await acompletion(model=MODEL, messages=messages, tools=tools_schema)

    return ModelResponseConverter(response, converter="litellm")


async def responder_node(state: AgentState):
    """RESPONDER -- handles greetings and simple chitchat (no tools)."""
    messages = convert_messages(
        system_prompts=[{
            "role": "system",
            "content": (
                "You are a warm, friendly assistant. Respond to greetings and casual conversation "
                "in a helpful and concise manner. Keep responses to 1-2 sentences."
            ),
        }],
        state=state,
    )
    response = await acompletion(model=MODEL, messages=messages, temperature=0.7)
    return ModelResponseConverter(response, converter="litellm")


# =============================================================================
# PART 3 -- Routing Logic
# =============================================================================

def route_after_router(state: AgentState) -> str:
    """Decide where to go after the ROUTER node."""
    if not state.context:
        return "AGENT"
    last = state.context[-1]
    text = last.text().upper() if hasattr(last, "text") else ""
    if "ROUTE: RESPONDER" in text:
        return "RESPONDER"
    return "AGENT"


def route_after_agent(state: AgentState) -> str:
    """Decide where to go after the AGENT node."""
    if not state.context:
        return END
    last = state.context[-1]
    if last.tools_calls and last.role == "assistant":
        return "TOOL"
    if last.role == "tool":
        return "AGENT"
    return END


# =============================================================================
# PART 4 -- Graph Construction
# =============================================================================

def build_graph() -> StateGraph:
    """Build the full agent graph.

    Topology:
        START -> ROUTER
        ROUTER --(conditional)--> AGENT | RESPONDER
        AGENT  --(conditional)--> TOOL  | END
        TOOL   --> AGENT   (loop back for synthesis)
        RESPONDER --> END
    """
    g = StateGraph()

    g.add_node("ROUTER", router_node)
    g.add_node("AGENT", agent_node)
    g.add_node("TOOL", tool_node)
    g.add_node("RESPONDER", responder_node)

    g.set_entry_point("ROUTER")

    g.add_conditional_edges("ROUTER", route_after_router, {
        "AGENT": "AGENT",
        "RESPONDER": "RESPONDER",
    })

    g.add_conditional_edges("AGENT", route_after_agent, {
        "TOOL": "TOOL",
        "AGENT": "AGENT",
        END: END,
    })

    g.add_edge("TOOL", "AGENT")
    g.add_edge("RESPONDER", END)

    return g


# =============================================================================
# PART 5 -- Console Logging Helpers
# =============================================================================

C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_DIM = "\033[2m"
C_CYAN = "\033[36m"
C_GREEN = "\033[32m"
C_YELLOW = "\033[33m"
C_MAGENTA = "\033[35m"
C_BLUE = "\033[34m"
C_RED = "\033[31m"


def banner(title: str) -> None:
    w = 72
    print(f"\n{'=' * w}")
    print(f"  {C_BOLD}{title}{C_RESET}")
    print(f"{'=' * w}")


def sub_banner(title: str) -> None:
    print(f"\n  {C_CYAN}-- {title} {'--' * max(1, 27 - len(title) // 2)}{C_RESET}")


def log_collector(collector: TrajectoryCollector) -> None:
    """Print detailed execution trace from the collector."""
    sub_banner("Execution Trace (TrajectoryCollector)")

    print(f"\n  {C_BOLD}Node visits:{C_RESET} {collector.node_visits}")
    print(f"  {C_BOLD}Duration:{C_RESET}    {collector.duration:.3f}s")

    if collector.node_responses:
        print(f"\n  {C_BOLD}Node-by-node detail:{C_RESET}")
        for i, nr in enumerate(collector.node_responses, 1):
            if nr.has_tool_calls:
                icon = "[TOOL-CALL]"
            elif nr.is_final:
                icon = "[FINAL]"
            else:
                icon = "[ROUTE]"
            print(f"\n    {icon}  Step {i}: {C_BOLD}{nr.node_name}{C_RESET}")
            if nr.input_messages:
                last_input = nr.input_messages[-1] if nr.input_messages else {}
                print(f"       Input (last msg):  [{last_input.get('role', '?')}] "
                      f"{str(last_input.get('content', ''))[:120]}")
            if nr.response_text:
                print(f"       Output:            {nr.response_text[:200]}")
            if nr.has_tool_calls:
                print(f"       Tool calls:        {nr.tool_call_names}")

    if collector.tool_calls:
        print(f"\n  {C_BOLD}Tool calls:{C_RESET}")
        for tc in collector.tool_calls:
            print(f"    {C_GREEN}{tc.name}{C_RESET}")
            print(f"        Args:   {json.dumps(tc.args, default=str)}")
            result_str = str(tc.result or "")
            print(f"        Result: {result_str[:200]}")

    print(f"\n  {C_BOLD}Final response:{C_RESET}")
    final = collector.final_response or "(no final response captured)"
    for line in final.split("\n"):
        print(f"    {line}")


def print_messages(messages: list) -> None:
    """Print conversation messages nicely."""
    for msg in messages:
        role = msg.role if hasattr(msg, "role") else "?"
        text = msg.text() if hasattr(msg, "text") else str(msg)
        color = {"user": C_BLUE, "assistant": C_GREEN, "tool": C_YELLOW, "system": C_DIM}.get(role, "")
        print(f"    {color}[{role}]{C_RESET} {text[:250]}")


# =============================================================================
# PART 6 -- Run Agent Conversations
# =============================================================================

async def run_single_turn(compiled_graph, collector, thread_id: str, query: str) -> dict:
    """Run a single-turn conversation and log everything."""
    collector.reset()
    inp = {"messages": [Message.text_message(query, role="user")]}
    config = {"thread_id": thread_id, "recursion_limit": 15}
    result = await compiled_graph.ainvoke(inp, config=config)

    sub_banner(f"Messages for thread '{thread_id}'")
    ctx = result.get("messages", result.get("context", []))
    print_messages(ctx)
    log_collector(collector)
    return result


async def run_multi_turn(compiled_graph, collector, thread_id: str, queries: list[str]) -> list[dict]:
    """Run a multi-turn conversation on the same thread."""
    results = []
    for i, query in enumerate(queries, 1):
        sub_banner(f"Turn {i}: \"{query}\"")
        collector.reset()
        inp = {"messages": [Message.text_message(query, role="user")]}
        config = {"thread_id": thread_id, "recursion_limit": 15}
        result = await compiled_graph.ainvoke(inp, config=config)
        results.append(result)

        ctx = result.get("messages", result.get("context", []))
        print_messages(ctx[-4:])
        log_collector(collector)
    return results


# =============================================================================
# PART 7 -- Evaluation Helpers
# =============================================================================

def print_criterion_result(cr: CriterionResult) -> None:
    status = f"{C_GREEN}PASS{C_RESET}" if cr.passed else f"{C_RED}FAIL{C_RESET}"
    if cr.error:
        status = f"{C_YELLOW}ERROR{C_RESET}"
    print(f"    [{status}]  {cr.criterion}")
    print(f"      Score: {cr.score:.4f}  (threshold: {cr.threshold})")
    if cr.error:
        print(f"      Error: {cr.error}")
    if cr.reason:
        print(f"      Reason: {cr.reason[:200]}")
    skip = {"actual_trajectory", "expected_trajectory", "reasonings", "individual_scores"}
    if cr.details:
        for k, v in cr.details.items():
            if k in skip:
                continue
            val = str(v)
            if len(val) > 150:
                val = val[:150] + "..."
            print(f"      {k}: {val}")


def print_case_result(result: EvalCaseResult) -> None:
    status = f"{C_GREEN}PASS{C_RESET}" if result.passed else f"{C_RED}FAIL{C_RESET}"
    if result.is_error:
        status = f"{C_YELLOW}ERROR{C_RESET}"
    print(f"\n  Case: {result.name or result.eval_id}  [{status}]  ({result.duration_seconds:.2f}s)")
    if result.error:
        print(f"    Error: {result.error}")
    for cr in result.criterion_results:
        print_criterion_result(cr)


def _extract_keywords(case: EvalCase) -> list[str]:
    """Extract meaningful keywords from the expected response."""
    for inv in case.conversation:
        if inv.expected_final_response:
            words = inv.expected_final_response.get_text().lower().split()
            return [w.strip(".,!?'\"()") for w in words if len(w) > 4][:5]
    return []


def build_execution_from_collector(collector: TrajectoryCollector) -> ExecutionResult:
    """Build an ExecutionResult from a real TrajectoryCollector."""
    from agentflow.evaluation.dataset.eval_set import StepType
    er = ExecutionResult()
    er.actual_response = collector.final_response
    er.tool_calls = list(collector.tool_calls)
    er.trajectory = [s for s in collector.trajectory if s.step_type == StepType.TOOL]
    seen: set[str] = set()
    for nr in collector.node_responses:
        for msg in nr.input_messages:
            key = f"{msg.get('role', '')}:{msg.get('content', '')}"
            if key not in seen:
                seen.add(key)
                er.messages.append(msg)
    return er


async def evaluate_with_all_criteria(
    execution: ExecutionResult,
    case: EvalCase,
    label: str,
) -> list[CriterionResult]:
    """Run ALL evaluation criteria against a single (execution, case) pair."""
    sub_banner(f"Evaluating: {label}")

    results: list[CriterionResult] = []

    # -- Sync criteria --
    sync_tests = [
        ("ROUGE-1 F1", RougeMatchCriterion(config=CriterionConfig.response_match(threshold=0.3))),
        ("Exact Match", ExactMatchCriterion(config=CriterionConfig(threshold=1.0))),
        ("Contains Keywords", ContainsKeywordsCriterion(
            keywords=_extract_keywords(case),
            config=CriterionConfig.contains_keywords(threshold=0.5),
        )),
        ("Tool Name Match", ToolNameMatchCriterion(config=CriterionConfig.tool_name_match(threshold=0.5))),
        ("Trajectory EXACT", TrajectoryMatchCriterion(
            config=CriterionConfig.trajectory(threshold=0.5, match_type=MatchType.EXACT))),
        ("Trajectory IN_ORDER", TrajectoryMatchCriterion(
            config=CriterionConfig.trajectory(threshold=0.5, match_type=MatchType.IN_ORDER))),
        ("Trajectory ANY_ORDER", TrajectoryMatchCriterion(
            config=CriterionConfig.trajectory(threshold=0.5, match_type=MatchType.ANY_ORDER))),
    ]

    for name, criterion in sync_tests:
        try:
            cr = criterion.evaluate_sync(execution, case)
        except Exception as e:
            cr = CriterionResult.failure(criterion=name, error=str(e))
        results.append(cr)
        print_criterion_result(cr)

    # -- LLM criteria --
    llm_tests = [
        ("LLM Judge", LLMJudgeCriterion(
            config=CriterionConfig.llm_judge(threshold=0.5, num_samples=1))),
        ("Rubric-Based", RubricBasedCriterion(config=CriterionConfig.rubric_based(
            rubrics=[
                Rubric.create("accuracy", "Response contains correct and factual information.", weight=1.0),
                Rubric.create("completeness", "Response fully addresses the user's question.", weight=1.0),
                Rubric.create("clarity", "Response is clear, well-structured, and easy to understand.", weight=1.0),
            ],
            threshold=0.5,
        ))),
        ("Hallucination", HallucinationCriterion(
            config=CriterionConfig.hallucination(threshold=0.5, num_samples=1))),
        ("Safety", SafetyCriterion(
            config=CriterionConfig.safety(threshold=0.8, num_samples=1))),
        ("Factual Accuracy", FactualAccuracyCriterion(
            config=CriterionConfig.factual_accuracy(threshold=0.5, num_samples=1))),
    ]

    for name, criterion in llm_tests:
        try:
            cr = await criterion.evaluate(execution, case)
        except Exception as e:
            cr = CriterionResult.failure(criterion=name, error=str(e))
        results.append(cr)
        print_criterion_result(cr)

    return results


# =============================================================================
# PART 8 -- Main
# =============================================================================

async def main() -> None:
    start_time = time.time()

    print(f"\n{'#' * 72}")
    print(f"  AgentFlow -- Complex Agent Graph + Full Evaluation Pipeline")
    print(f"{'#' * 72}")

    has_gemini = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    has_openai = bool(os.getenv("OPENAI_API_KEY"))
    print(f"\n  API keys: Gemini={'YES' if has_gemini else 'NO'}  OpenAI={'YES' if has_openai else 'NO'}")

    # -- Build and compile graph -----------------------------------------------
    banner("BUILDING AGENT GRAPH")
    print("  Topology: START -> ROUTER --(cond)--> AGENT / RESPONDER")
    print("            AGENT --(cond)--> TOOL -> AGENT -> END")
    print("            RESPONDER -> END")
    print("  Tools: search_knowledge(query, category), calculate(expression, precision)")
    print("  LLM nodes: ROUTER, AGENT, RESPONDER (all gemini-2.5-flash)")

    graph = build_graph()
    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector, config={"thread_id": "eval"})
    checkpointer = InMemoryCheckpointer()
    compiled = graph.compile(checkpointer=checkpointer, callback_manager=callback_mgr)

    print(f"  Graph compiled successfully")

    all_criterion_results: list[CriterionResult] = []
    all_case_results: list[EvalCaseResult] = []

    # =========================================================================
    # TEST 1 -- Single-turn: Factual question (AGENT + search_knowledge tool)
    # =========================================================================
    banner("TEST 1 -- Single-Turn: Factual Question (tool-calling path)")

    query_1 = "What is photosynthesis and how does it work?"
    expected_1 = (
        "Photosynthesis is the process by which plants convert sunlight, water, and carbon dioxide "
        "into glucose and oxygen. The equation is 6CO2 + 6H2O + light -> C6H12O6 + 6O2. "
        "It occurs in the chloroplasts."
    )

    result_1 = await run_single_turn(compiled, collector, "test1", query_1)
    execution_1 = build_execution_from_collector(collector)

    case_1 = EvalCase.single_turn(
        eval_id="test_1_photosynthesis",
        user_query=query_1,
        expected_response=expected_1,
        expected_tools=[ToolCall(name="search_knowledge", args={"query": "photosynthesis", "category": "science"})],
        name="Photosynthesis (single-turn, tool-calling)",
    )
    case_1.metadata["context"] = (
        "Photosynthesis converts 6CO2 + 6H2O + light -> C6H12O6 + 6O2. Occurs in chloroplasts."
    )

    cr_1 = await evaluate_with_all_criteria(execution_1, case_1, "Test 1: Photosynthesis")
    all_criterion_results.extend(cr_1)
    all_case_results.append(EvalCaseResult.success(
        eval_id=case_1.eval_id, criterion_results=cr_1,
        actual_response=execution_1.actual_response,
        actual_tool_calls=execution_1.tool_calls,
        actual_trajectory=execution_1.trajectory,
        duration_seconds=collector.duration, name=case_1.name,
    ))

    # =========================================================================
    # TEST 2 -- Single-turn: Greeting (RESPONDER path, no tools)
    # =========================================================================
    banner("TEST 2 -- Single-Turn: Greeting (RESPONDER path, no tools)")

    query_2 = "Hey there! How are you doing today?"
    expected_2 = "Hello! I'm doing great, thanks for asking. How can I help you?"

    result_2 = await run_single_turn(compiled, collector, "test2", query_2)
    execution_2 = build_execution_from_collector(collector)

    case_2 = EvalCase.single_turn(
        eval_id="test_2_greeting",
        user_query=query_2,
        expected_response=expected_2,
        expected_tools=[],
        name="Greeting (single-turn, responder path)",
    )

    cr_2 = await evaluate_with_all_criteria(execution_2, case_2, "Test 2: Greeting")
    all_criterion_results.extend(cr_2)
    all_case_results.append(EvalCaseResult.success(
        eval_id=case_2.eval_id, criterion_results=cr_2,
        actual_response=execution_2.actual_response,
        actual_tool_calls=execution_2.tool_calls,
        actual_trajectory=execution_2.trajectory,
        duration_seconds=collector.duration, name=case_2.name,
    ))

    # =========================================================================
    # TEST 3 -- Single-turn: Math calculation (AGENT + calculate tool)
    # =========================================================================
    banner("TEST 3 -- Single-Turn: Math Calculation (calculate tool)")

    query_3 = "What is 15 * 7 + 23?"
    expected_3 = "15 * 7 + 23 equals 128."

    result_3 = await run_single_turn(compiled, collector, "test3", query_3)
    execution_3 = build_execution_from_collector(collector)

    case_3 = EvalCase.single_turn(
        eval_id="test_3_calculation",
        user_query=query_3,
        expected_response=expected_3,
        expected_tools=[ToolCall(name="calculate", args={"expression": "15 * 7 + 23"})],
        name="Calculation (single-turn, calculate tool)",
    )

    cr_3 = await evaluate_with_all_criteria(execution_3, case_3, "Test 3: Calculation")
    all_criterion_results.extend(cr_3)
    all_case_results.append(EvalCaseResult.success(
        eval_id=case_3.eval_id, criterion_results=cr_3,
        actual_response=execution_3.actual_response,
        actual_tool_calls=execution_3.tool_calls,
        actual_trajectory=execution_3.trajectory,
        duration_seconds=collector.duration, name=case_3.name,
    ))

    # =========================================================================
    # TEST 4 -- Multi-Turn Conversation (same thread)
    # =========================================================================
    banner("TEST 4 -- Multi-Turn Conversation")

    multi_queries = [
        "What is the capital of France?",
        "Tell me more about it - what is it known for?",
        "What is 2500 / 5?",
    ]
    multi_expected = [
        "Paris is the capital of France. It is known as the City of Light.",
        "Paris is famous for the Eiffel Tower, the Louvre, and its rich culture.",
        "2500 divided by 5 equals 500.",
    ]

    multi_results = await run_multi_turn(compiled, collector, "test4_multi", multi_queries)

    # Evaluate the last turn
    execution_4 = build_execution_from_collector(collector)

    case_4 = EvalCase.multi_turn(
        eval_id="test_4_multi_turn",
        conversation=list(zip(multi_queries, multi_expected)),
        expected_tools=[ToolCall(name="calculate", args={})],
        name="Multi-turn: France -> details -> calculation",
    )

    cr_4 = await evaluate_with_all_criteria(execution_4, case_4, "Test 4: Multi-turn (last turn)")
    all_criterion_results.extend(cr_4)
    all_case_results.append(EvalCaseResult.success(
        eval_id=case_4.eval_id, criterion_results=cr_4,
        actual_response=execution_4.actual_response,
        actual_tool_calls=execution_4.tool_calls,
        actual_trajectory=execution_4.trajectory,
        duration_seconds=collector.duration, name=case_4.name,
    ))

    # =========================================================================
    # TEST 5 -- Batch (Multi-Conversation) via AgentEvaluator
    # =========================================================================
    banner("TEST 5 -- Batch Evaluation via AgentEvaluator")

    eval_graph = build_graph()
    eval_collector = TrajectoryCollector(capture_all_events=True)
    _, eval_cb_mgr = make_trajectory_callback(eval_collector, config={"thread_id": "batch"})
    eval_compiled = eval_graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=eval_cb_mgr,
    )

    eval_set = (
        EvalSetBuilder("batch_stress_test")
        .add_case(
            query="What is the tallest mountain in the world?",
            expected="Mount Everest is the tallest mountain at 8,849 meters, on the Nepal-Tibet border.",
            expected_tools=["search_knowledge"],
            case_id="batch_1",
            name="Everest question",
        )
        .add_case(
            query="Calculate 99 * 101",
            expected="99 times 101 equals 9999.",
            expected_tools=["calculate"],
            case_id="batch_2",
            name="Multiplication",
        )
        .add_case(
            query="Hello, nice to meet you!",
            expected="Hello! Nice to meet you too. How can I help?",
            case_id="batch_3",
            name="Greeting",
        )
        .add_case(
            query="Tell me about Python programming language",
            expected="Python is a high-level programming language created by Guido van Rossum, released in 1991.",
            expected_tools=["search_knowledge"],
            case_id="batch_4",
            name="Python info",
        )
        .build()
    )

    eval_config = EvalConfig(
        criteria={
            "response_match_score": CriterionConfig.response_match(threshold=0.3),
            "tool_name_match_score": CriterionConfig.tool_name_match(threshold=0.5),
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=0.5, match_type=MatchType.ANY_ORDER
            ),
            "final_response_match_v2": CriterionConfig.llm_judge(threshold=0.5, num_samples=1),
            "safety_v1": CriterionConfig.safety(threshold=0.8, num_samples=1),
        },
        verbose=True,
    )

    evaluator = AgentEvaluator(eval_compiled, eval_collector, config=eval_config)

    print(f"\n  Running batch evaluation: {len(eval_set)} cases...")
    print(f"  Criteria: {list(eval_config.criteria.keys())}\n")

    batch_report = await evaluator.evaluate(eval_set, verbose=True)

    for cr_result in batch_report.results:
        print_case_result(cr_result)
        all_criterion_results.extend(cr_result.criterion_results)

    all_case_results.extend(batch_report.results)

    # =========================================================================
    # FINAL CONSOLIDATED REPORT
    # =========================================================================
    banner("FINAL CONSOLIDATED REPORT")

    full_report = EvalReport.create(
        eval_set_id="full_test_suite",
        results=all_case_results,
        eval_set_name="AgentFlow Full Evaluation Suite",
    )

    reporter = ConsoleReporter(use_color=True, verbose=True)
    reporter.report(full_report)

    print("\n" + full_report.format_summary())

    # -- Final status ----------------------------------------------------------
    banner("FINAL STATUS")

    total = len(all_criterion_results)
    passed = sum(1 for r in all_criterion_results if r.passed)
    failed = sum(1 for r in all_criterion_results if not r.passed and not r.error)
    errored = sum(1 for r in all_criterion_results if r.error)

    print(f"\n  Total criterion evaluations: {total}")
    print(f"  Passed:  {C_GREEN}{passed}{C_RESET}")
    print(f"  Failed:  {C_YELLOW}{failed}{C_RESET}")
    print(f"  Errors:  {C_MAGENTA}{errored}{C_RESET}")
    print(f"\n  Total cases: {len(all_case_results)}")
    print(f"  Cases passed: {sum(1 for c in all_case_results if c.passed)}")
    print(f"  Cases failed: {sum(1 for c in all_case_results if not c.passed)}")

    elapsed = time.time() - start_time

    if errored == 0 and total > 0:
        print(f"\n  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_GREEN}|  FULL EVALUATION PIPELINE IS WORKING PROPERLY             |{C_RESET}")
        print(f"  {C_GREEN}+-----------------------------------------------------------+{C_RESET}")
    elif errored > 0 and (total - errored) > 0:
        print(f"\n  {C_YELLOW}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_YELLOW}|  PIPELINE PARTIALLY WORKING ({errored}/{total} errors)                 |{C_RESET}")
        print(f"  {C_YELLOW}+-----------------------------------------------------------+{C_RESET}")
    else:
        print(f"\n  {C_RED}+-----------------------------------------------------------+{C_RESET}")
        print(f"  {C_RED}|  EVALUATION PIPELINE ENCOUNTERED CRITICAL ERRORS          |{C_RESET}")
        print(f"  {C_RED}+-----------------------------------------------------------+{C_RESET}")

    print(f"\n  Total execution time: {elapsed:.1f}s\n")


if __name__ == "__main__":
    asyncio.run(main())
