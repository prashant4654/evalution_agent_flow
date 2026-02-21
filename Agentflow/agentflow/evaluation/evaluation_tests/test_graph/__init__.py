"""
Shared weather agent graph for evaluation test suites (test4–test9).

Provides ``build_weather_graph()`` which returns a ``(StateGraph, ToolNode)``
pair, and ``create_app_and_collector()`` which compiles the graph with a
fresh :class:`TrajectoryCollector`.

Uses two deterministic tools:
    - ``get_weather(location)``  → "The weather in {location} is sunny"
    - ``get_forecast(location, days)``  → "{days}-day forecast for {location}: …"

Both tools are backed by the ``gemini/gemini-2.5-flash`` model via :mod:`litellm`.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()


def build_weather_graph():
    """Build a weather agent StateGraph with two tools.

    Returns:
        tuple[StateGraph, ToolNode]: The uncompiled graph and its ToolNode.
    """
    from litellm import acompletion

    from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
    from agentflow.graph import StateGraph, ToolNode
    from agentflow.state import AgentState
    from agentflow.utils.constants import END
    from agentflow.utils.converter import convert_messages

    # ── Tools ────────────────────────────────────────────────────────
    def get_weather(
        location: str,
        tool_call_id: str | None = None,
        state: AgentState | None = None,
    ) -> str:
        """Return the current weather for *location*."""
        return f"The weather in {location} is sunny"

    def get_forecast(
        location: str,
        days: int = 3,
        tool_call_id: str | None = None,
        state: AgentState | None = None,
    ) -> str:
        """Return a multi-day forecast for *location*."""
        return f"{days}-day forecast for {location}: sunny, cloudy, sunny"

    tool_node = ToolNode([get_weather, get_forecast])

    # ── Main agent node ──────────────────────────────────────────────
    async def main_agent(state: AgentState):
        system_prompts = [
            {
                "role": "system",
                "content": (
                    "You are a helpful weather assistant. "
                    "Use get_weather for current conditions and "
                    "get_forecast for multi-day forecasts."
                ),
                "cache_control": {"type": "ephemeral", "ttl": "3600s"},
            },
            {"role": "user", "content": "Today Date is 2024-06-15"},
        ]
        messages = convert_messages(system_prompts=system_prompts, state=state)

        if state.context and state.context[-1].role == "tool":
            response = await acompletion(
                model="gemini/gemini-2.5-flash", messages=messages
            )
        else:
            tools = await tool_node.all_tools()
            response = await acompletion(
                model="gemini/gemini-2.5-flash", messages=messages, tools=tools
            )

        return ModelResponseConverter(response, converter="litellm")

    # ── Routing ──────────────────────────────────────────────────────
    def should_use_tools(state: AgentState) -> str:
        if not state.context:
            return "TOOL"
        last = state.context[-1]
        if (
            hasattr(last, "tools_calls")
            and last.tools_calls
            and last.role == "assistant"
        ):
            return "TOOL"
        if last.role == "tool":
            return "MAIN"
        return END

    # ── Graph wiring ─────────────────────────────────────────────────
    graph = StateGraph()
    graph.add_node("MAIN", main_agent)
    graph.add_node("TOOL", tool_node)
    graph.add_conditional_edges("MAIN", should_use_tools, {"TOOL": "TOOL", END: END})
    graph.add_edge("TOOL", "MAIN")
    graph.set_entry_point("MAIN")

    return graph, tool_node


def create_app_and_collector():
    """Compile the weather graph with a fresh TrajectoryCollector.

    Returns:
        tuple[CompiledGraph, TrajectoryCollector]: Ready-to-invoke app and
        the wired collector.
    """
    from agentflow.checkpointer import InMemoryCheckpointer
    from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback

    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)

    graph, _ = build_weather_graph()
    app = graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=callback_mgr,
    )
    return app, collector
