"""
Demo: TrajectoryCollector on a 3-node graph.

Graph:
    PLANNER  ──(has tool calls)──► TOOL ──► PLANNER  (loop until done)
                                              │
                                  (tool results in ctx)
                                              ▼
                                           ANALYST ──► END

Nodes:
    PLANNER  - LLM that decides what to research and calls tools
    TOOL     - ToolNode that executes the actual tool functions
    ANALYST  - separate LLM that synthesizes all gathered data

Tools:
    get_weather(location)       - returns weather string
    get_local_time(city)        - returns time string
    get_attractions(city)       - returns top attractions string

Run:
    python demo_trajectory.py
"""

import asyncio
from dotenv import load_dotenv

load_dotenv()

from litellm import acompletion

from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
from agentflow.checkpointer import InMemoryCheckpointer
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
    data = {
        "paris": "Partly cloudy, 18°C, light wind from west",
        "tokyo": "Clear sky, 24°C, humid",
        "new york": "Sunny, 22°C, low humidity",
    }
    return data.get(location.lower(), f"Mild weather in {location}, 20°C")


def get_local_time(city: str, tool_call_id: str | None = None) -> str:
    """Get the current local time for a city."""
    data = {
        "paris": "14:35 (UTC+2)",
        "tokyo": "21:35 (UTC+9)",
        "new york": "08:35 (UTC-4)",
    }
    return data.get(city.lower(), f"Local time in {city}: 12:00 (UTC+0)")


def get_attractions(city: str, tool_call_id: str | None = None) -> str:
    """Get top tourist attractions for a city."""
    data = {
        "paris": "Eiffel Tower (closes 23:45), Louvre Museum (closes 18:00), Notre-Dame Cathedral",
        "tokyo": "Senso-ji Temple (open 24h), Shibuya Crossing, Tokyo Skytree (closes 22:30)",
        "new york": "Statue of Liberty (closes 17:00), Central Park (open 24h), Times Square",
    }
    return data.get(city.lower(), f"Top attractions in {city}: City Center, Local Museum, Main Park")


# ---------------------------------------------------------------------------
# 3-node graph
# ---------------------------------------------------------------------------

def build_3node_graph(collector: TrajectoryCollector):
    tool_node = ToolNode([get_weather, get_local_time, get_attractions])

    # Node 1: PLANNER — decides what info to gather and calls tools
    async def planner(state: AgentState):
        messages = convert_messages(
            system_prompts=[{
                "role": "system",
                "content": (
                    "You are a travel research assistant. "
                    "Use the available tools to gather weather, local time, and attractions "
                    "for any cities mentioned. Call ALL relevant tools before finishing."
                ),
            }],
            state=state,
        )
        if state.context and state.context[-1].role == "tool":
            # Tool results just came in — check if we need more tools or are done
            response = await acompletion(model="gemini/gemini-2.5-flash", messages=messages)
        else:
            tools = await tool_node.all_tools()
            response = await acompletion(
                model="gemini/gemini-2.5-flash", messages=messages, tools=tools
            )
        return ModelResponseConverter(response, converter="litellm")

    # Node 2: TOOL — ToolNode (standard, executes whatever tools were called)
    # tool_node is used directly

    # Node 3: ANALYST — synthesizes all gathered data into a travel brief
    async def analyst(state: AgentState):
        messages = convert_messages(
            system_prompts=[{
                "role": "system",
                "content": (
                    "You are a travel analyst. You have been given research data. "
                    "Write a concise travel brief (3-5 sentences) covering: "
                    "current weather, best time to visit today, and top attractions with closing times."
                ),
            }],
            state=state,
        )
        response = await acompletion(model="gemini/gemini-2.5-flash", messages=messages)
        return ModelResponseConverter(response, converter="litellm")

    # Routing: PLANNER → TOOL → PLANNER (loop) → ANALYST → END
    def route_planner(state: AgentState) -> str:
        if not state.context:
            return "TOOL"
        last = state.context[-1]
        # Has pending tool calls → go to TOOL
        if hasattr(last, "tools_calls") and last.tools_calls and last.role == "assistant":
            return "TOOL"
        # Tool results just landed → loop back to PLANNER to check if done
        if last.role == "tool":
            return "PLANNER"
        # No tool calls, no tool results → research complete, hand off to ANALYST
        return "ANALYST"

    graph = StateGraph()
    graph.add_node("PLANNER", planner)
    graph.add_node("TOOL", tool_node)
    graph.add_node("ANALYST", analyst)
    graph.add_conditional_edges(
        "PLANNER", route_planner,
        {"TOOL": "TOOL", "PLANNER": "PLANNER", "ANALYST": "ANALYST"}
    )
    graph.add_edge("TOOL", "PLANNER")   # after tools run → back to PLANNER
    graph.add_edge("ANALYST", END)
    graph.set_entry_point("PLANNER")

    _, callback_mgr = make_trajectory_callback(collector, config={"thread_id": "demo-3node"})
    return graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=callback_mgr,
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    print("Building 3-node graph: PLANNER → TOOL → ANALYST")
    print("Tools: get_weather, get_local_time, get_attractions\n")

    collector = TrajectoryCollector(capture_all_events=True)
    app = build_3node_graph(collector)

    query = "I'm visiting Paris tomorrow. What's the weather, what time is it there, and what are the top attractions?"
    print(f"Query: {query!r}\n")

    inp = {"messages": [Message.text_message(query)]}
    result = await app.ainvoke(inp, config={"thread_id": "demo-3node", "recursion_limit": 15})

    # -----------------------------------------------------------------------
    # Print full trajectory
    # -----------------------------------------------------------------------
    sep = "=" * 65

    print(f"\n{sep}")
    print("  TRAJECTORY COLLECTOR — EXECUTION FLOW")
    print(sep)

    print(f"\n  Collector summary: {collector}")

    # Node visits
    print(f"\n  NODE VISITS ({len(collector.node_visits)}):")
    if collector.node_visits:
        for i, node in enumerate(collector.node_visits, 1):
            print(f"    [{i}] {node}")
    else:
        print("    (none — only fires for Agent class, not raw acompletion)")

    # Tool calls
    print(f"\n  TOOL CALLS ({len(collector.tool_calls)}):")
    for i, tc in enumerate(collector.tool_calls, 1):
        print(f"    [{i}] {tc.name}({tc.args})")
        print(f"         → {tc.result!r}")

    # Ordered trajectory
    print(f"\n  TRAJECTORY STEPS ({len(collector.trajectory)}):")
    for i, step in enumerate(collector.trajectory, 1):
        kind = step.step_type.value.upper()
        print(f"    [{i}] {kind:<6}  {step.name}  args={step.args or {}}")

    # Events captured (if capture_all_events=True)
    print(f"\n  ALL EVENTS CAPTURED ({len(collector.events)}):")
    for ev in collector.events:
        print(f"    event={ev.event:<20} type={ev.event_type:<10} node={ev.node_name!r}")

    # Duration
    print(f"\n  Duration: {collector.duration:.2f}s")

    # Final response
    print(f"\n  FINAL RESPONSE (ANALYST):")
    final_msgs = result.get("messages", [])
    for msg in reversed(final_msgs):
        text = msg.text() if hasattr(msg, "text") else ""
        if text and getattr(msg, "role", "") == "assistant":
            print(f"    {text[:500]}")
            break

    print(f"\n{sep}\n")


if __name__ == "__main__":
    asyncio.run(main())
