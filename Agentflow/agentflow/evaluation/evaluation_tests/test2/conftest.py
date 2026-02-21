"""
Shared fixtures for weather agent bulk evaluation (test2).
"""

import pytest
from dotenv import load_dotenv

load_dotenv()


@pytest.fixture(scope="session")
def trajectory_app():
    """
    Builds and compiles the weather agent graph with a TrajectoryCollector wired in.
    Single compile point for the entire session — avoids InjectQ caching issues.
    Returns (compiled_app, collector).
    """
    from litellm import acompletion

    from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
    from agentflow.checkpointer import InMemoryCheckpointer
    from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback
    from agentflow.graph import StateGraph, ToolNode
    from agentflow.state import AgentState
    from agentflow.utils.constants import END
    from agentflow.utils.converter import convert_messages

    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)
    checkpointer = InMemoryCheckpointer()

    def get_weather(
        location: str,
        tool_call_id: str | None = None,
        state: AgentState | None = None,
    ) -> str:
        return f"The weather in {location} is sunny"

    tool_node = ToolNode([get_weather])

    async def main_agent(state: AgentState):
        prompts = """
            You are a helpful assistant.
            Your task is to assist the user in finding information and answering questions.
        """
        messages = convert_messages(
            system_prompts=[
                {
                    "role": "system",
                    "content": prompts,
                    "cache_control": {"type": "ephemeral", "ttl": "3600s"},
                },
                {"role": "user", "content": "Today Date is 2024-06-15"},
            ],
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

    graph = StateGraph()
    graph.add_node("MAIN", main_agent)
    graph.add_node("TOOL", tool_node)
    graph.add_conditional_edges("MAIN", should_use_tools, {"TOOL": "TOOL", END: END})
    graph.add_edge("TOOL", "MAIN")
    graph.set_entry_point("MAIN")

    app = graph.compile(checkpointer=checkpointer, callback_manager=callback_mgr)
    return app, collector


@pytest.fixture(scope="session")
def weather_app(trajectory_app):
    """Returns the compiled app from trajectory_app."""
    app, _ = trajectory_app
    return app


@pytest.fixture(scope="session")
def weather_collector(trajectory_app):
    """Returns the TrajectoryCollector from trajectory_app."""
    _, collector = trajectory_app
    return collector
