"""
Shared fixtures for weather agent evaluation tests.
"""

import pytest
from dotenv import load_dotenv

load_dotenv()


def _build_weather_graph():
    """Build the weather agent graph (shared between fixtures)."""
    from litellm import acompletion

    from agentflow.adapters.llm.model_response_converter import ModelResponseConverter
    from agentflow.graph import StateGraph, ToolNode
    from agentflow.state import AgentState
    from agentflow.utils.constants import END
    from agentflow.utils.converter import convert_messages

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

    return graph, tool_node


@pytest.fixture(scope="session")
def trajectory_app():
    """
    The single compiled instance of the weather agent graph for the entire session.

    Compiled ONCE with a TrajectoryCollector wired in via callback_manager.
    All other fixtures reuse this compiled app — this is critical to avoid the
    InjectQ DI singleton issue where Inject[CallbackManager] caches the resolved
    value on first use. A second compile() call cannot override it.

    Returns (compiled_app, collector).
    """
    from agentflow.checkpointer import InMemoryCheckpointer
    from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback

    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)

    graph, _ = _build_weather_graph()
    app = graph.compile(
        checkpointer=InMemoryCheckpointer(),
        callback_manager=callback_mgr,
    )
    return app, collector


@pytest.fixture(scope="session")
def weather_app(trajectory_app):
    """
    Returns the same compiled app as trajectory_app.

    Weather tests use AgentEvaluator with TrajectoryCollector and never
    inspect the collector, so sharing the compiled app is safe. This avoids a
    second compile() call which would break the InjectQ CallbackManager binding.
    """
    app, _ = trajectory_app
    return app


@pytest.fixture(scope="session")
def weather_collector(trajectory_app):
    """Returns the TrajectoryCollector from trajectory_app."""
    _, collector = trajectory_app
    return collector


@pytest.fixture
def trajectory_run(trajectory_app):
    """
    Per-test fixture: resets the collector and returns (app, collector).
    """
    app, collector = trajectory_app
    collector.reset()
    return app, collector


@pytest.fixture(scope="session")
def collector_evaluator_app(trajectory_app):
    """
    AgentEvaluator backed by the shared TrajectoryCollector.

    Reuses the same compiled app and collector from trajectory_app — no second
    compile() call. AgentEvaluator resets the collector before each evaluate_case().
    """
    from agentflow.evaluation.evaluator import AgentEvaluator

    app, collector = trajectory_app
    return AgentEvaluator(app, collector=collector), collector


@pytest.fixture
def run_config(request):
    """
    Unique thread_id per test so state never leaks between tests.
    Uses the test node name to make thread IDs readable in logs.
    """
    return {
        "thread_id": f"test-{request.node.name}",
        "recursion_limit": 10,
    }
