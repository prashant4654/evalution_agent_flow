"""
Trajectory Collector tests — 3-node graph.

Graph:
    PLANNER ──(tool calls)──► TOOL ──► PLANNER (loop)
                                         │
                             (no more tools)
                                         ▼
                                      ANALYST ──► END

Key invariants verified:
  - TOOL callbacks fire → tool_calls populated
  - AI callbacks fire for PLANNER + ANALYST → node_visits populated
    (invoke_node_handler.py:295 fires InvocationType.AI for every plain node function)
  - Trajectory has TOOL steps in order
  - reset() clears everything
  - to_dict() is JSON-serializable

Run:
    pytest test_trajectory_collector.py -v -p no:cov

Note: session-scoped graph avoids InjectQ singleton re-binding issue.
"""

import json
import pytest
from dotenv import load_dotenv

load_dotenv()

from litellm import acompletion

from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
from agentflow.checkpointer import InMemoryCheckpointer
from agentflow.evaluation.dataset.eval_set import StepType
from agentflow.graph import StateGraph, ToolNode
from agentflow.state import AgentState
from agentflow.state.message import Message
from agentflow.utils.constants import END
from agentflow.utils.converter import convert_messages
from trajectory_collector import TrajectoryCollector, make_trajectory_callback


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


def get_weather(location: str, tool_call_id: str | None = None) -> str:
    """Get current weather for a city."""
    return f"The weather in {location} is sunny and 22°C"


def get_local_time(city: str, tool_call_id: str | None = None) -> str:
    """Get current local time for a city."""
    return f"The local time in {city} is 15:30"


def get_attractions(city: str, tool_call_id: str | None = None) -> str:
    """Get top tourist attractions for a city."""
    return f"Top attractions in {city}: City Museum (closes 18:00), Central Park, Old Town"


# ---------------------------------------------------------------------------
# Session-scoped 3-node graph
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def session_app():
    """Build the 3-node graph ONCE for the entire test session.

    Avoids InjectQ singleton re-binding: compile() is called once, so the
    CallbackManager binding in the global DI container is stable.
    """
    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector, config={})

    tool_node = ToolNode([get_weather, get_local_time, get_attractions])

    # Node 1: PLANNER — gathers data via tools
    async def planner(state: AgentState):
        messages = convert_messages(
            system_prompts=[{
                "role": "system",
                "content": (
                    "You are a travel research assistant. "
                    "Use get_weather, get_local_time, and get_attractions tools "
                    "to gather information about any city mentioned."
                ),
            }],
            state=state,
        )
        if state.context and state.context[-1].role == "tool":
            response = await acompletion(model="gemini/gemini-2.5-flash", messages=messages)
        else:
            tools = await tool_node.all_tools()
            response = await acompletion(
                model="gemini/gemini-2.5-flash", messages=messages, tools=tools
            )
        return ModelResponseConverter(response, converter="litellm")

    # Node 2: TOOL — ToolNode (executes tool calls)
    # tool_node used directly

    # Node 3: ANALYST — synthesizes research into a brief
    async def analyst(state: AgentState):
        messages = convert_messages(
            system_prompts=[{
                "role": "system",
                "content": (
                    "You are a travel analyst. Using the research data provided, "
                    "write a concise 2-3 sentence travel summary."
                ),
            }],
            state=state,
        )
        response = await acompletion(model="gemini/gemini-2.5-flash", messages=messages)
        return ModelResponseConverter(response, converter="litellm")

    def route_planner(state: AgentState) -> str:
        if not state.context:
            return "TOOL"
        last = state.context[-1]
        if hasattr(last, "tools_calls") and last.tools_calls and last.role == "assistant":
            return "TOOL"
        if last.role == "tool":
            return "PLANNER"
        return "ANALYST"

    graph = StateGraph()
    graph.add_node("PLANNER", planner)
    graph.add_node("TOOL", tool_node)
    graph.add_node("ANALYST", analyst)
    graph.add_conditional_edges(
        "PLANNER", route_planner,
        {"TOOL": "TOOL", "PLANNER": "PLANNER", "ANALYST": "ANALYST"},
    )
    graph.add_edge("TOOL", "PLANNER")
    graph.add_edge("ANALYST", END)
    graph.set_entry_point("PLANNER")

    app = graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=callback_mgr,
    )
    return collector, app


@pytest.fixture
def app(session_app):
    """Reset the shared collector before each test."""
    collector, compiled = session_app
    collector.reset()
    return collector, compiled


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tool_calls_captured(app):
    """All called tools appear in collector.tool_calls with correct args."""
    collector, compiled = app

    inp = {"messages": [Message.text_message(
        "I'm visiting Paris tomorrow. What's the weather, local time, and top attractions?"
    )]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-1", "recursion_limit": 15})

    assert len(collector.tool_calls) > 0, f"Expected tool calls, got: {collector.tool_calls}"

    tool_names = collector.get_tool_names()
    print(f"\n  tool_names = {tool_names}")
    assert "get_weather" in tool_names, f"get_weather missing from {tool_names}"

    # Each tool call should have a location/city arg
    for tc in collector.tool_calls:
        assert len(tc.args) > 0, f"Tool {tc.name} has no args"
        assert tc.result is not None, f"Tool {tc.name} has no result"

    print(f"  tool_calls = {[(tc.name, tc.args, tc.result) for tc in collector.tool_calls]}")


@pytest.mark.asyncio
async def test_node_visits_captured(app):
    """PLANNER and ANALYST node visits are captured via InvocationType.AI callback.

    invoke_node_handler.py:295 fires InvocationType.AI for every plain node function,
    so node_visits is populated for both PLANNER and ANALYST.
    """
    collector, compiled = app

    inp = {"messages": [Message.text_message(
        "Tell me about Tokyo: weather, time, and what to visit."
    )]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-2", "recursion_limit": 15})

    print(f"\n  node_visits = {collector.node_visits}")
    assert len(collector.node_visits) > 0, "Expected node visits from PLANNER/ANALYST"

    # PLANNER runs at least once, ANALYST runs exactly once
    assert "PLANNER" in collector.node_visits, f"PLANNER missing: {collector.node_visits}"
    assert "ANALYST" in collector.node_visits, f"ANALYST missing: {collector.node_visits}"


@pytest.mark.asyncio
async def test_trajectory_order(app):
    """Trajectory has TOOL steps in correct order matching tool_calls."""
    collector, compiled = app

    inp = {"messages": [Message.text_message(
        "What's the weather and time in New York?"
    )]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-3", "recursion_limit": 15})

    tool_steps = [s for s in collector.trajectory if s.step_type == StepType.TOOL]
    print(f"\n  trajectory = {[(s.step_type.value, s.name) for s in collector.trajectory]}")
    assert len(tool_steps) > 0, "Expected TOOL steps in trajectory"

    # Tool step names should match tool_calls names (same order)
    step_names = [s.name for s in tool_steps]
    call_names = collector.get_tool_names()
    assert step_names == call_names, (
        f"Trajectory tool order {step_names} != tool_calls order {call_names}"
    )


@pytest.mark.asyncio
async def test_tool_result_populated(app):
    """ToolCall.result is populated with the actual tool return value."""
    collector, compiled = app

    inp = {"messages": [Message.text_message(
        "What's the weather in Paris?"
    )]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-4", "recursion_limit": 15})

    weather_calls = [tc for tc in collector.tool_calls if tc.name == "get_weather"]
    assert len(weather_calls) > 0

    tc = weather_calls[0]
    assert tc.result is not None
    print(f"\n  get_weather result = {tc.result!r}")
    # Result should contain weather data (our deterministic tool output)
    assert "22°C" in str(tc.result) or "weather" in str(tc.result).lower()


@pytest.mark.asyncio
async def test_collector_reset(app):
    """reset() clears tool_calls, node_visits, trajectory, events, and timing."""
    collector, compiled = app

    inp = {"messages": [Message.text_message("Weather in Tokyo?")]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-5", "recursion_limit": 15})

    # Pre-condition: something was collected
    assert len(collector.tool_calls) > 0

    collector.reset()

    assert collector.tool_calls == []
    assert collector.node_visits == []
    assert collector.trajectory == []
    assert collector.events == []
    assert collector.start_time is None
    print("\n  reset() cleared all state")


@pytest.mark.asyncio
async def test_to_dict_json_serializable(app):
    """to_dict() produces a JSON-serializable dict with all expected keys."""
    collector, compiled = app

    inp = {"messages": [Message.text_message("Attractions in New York?")]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-6", "recursion_limit": 15})

    d = collector.to_dict()
    serialized = json.dumps(d, default=str)  # must not raise

    assert "tool_calls" in d
    assert "node_visits" in d
    assert "trajectory" in d
    assert "duration_seconds" in d
    assert isinstance(d["tool_calls"], list)
    assert isinstance(d["node_visits"], list)
    print(f"\n  to_dict keys = {list(d.keys())}")
    print(f"  tool_calls count = {len(d['tool_calls'])}")
    print(f"  node_visits = {d['node_visits']}")


@pytest.mark.asyncio
async def test_duration_tracked(app):
    """duration reflects wall-clock time from first to last event after ainvoke()."""
    collector, compiled = app

    inp = {"messages": [Message.text_message("Weather in Paris?")]}
    await compiled.ainvoke(inp, config={"thread_id": "tc3-test-7", "recursion_limit": 15})

    assert collector.start_time is not None, "start_time should be set after ainvoke"
    assert collector.end_time is not None, "end_time should be set after ainvoke"
    assert collector.end_time >= collector.start_time, "end_time must not precede start_time"
    assert collector.duration > 0, f"Expected duration > 0, got {collector.duration}"
    print(f"\n  duration = {collector.duration:.3f}s")
    print(f"  start_time = {collector.start_time:.3f}, end_time = {collector.end_time:.3f}")
