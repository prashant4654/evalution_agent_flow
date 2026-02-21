"""Examples demonstrating QuickEval and EvalPresets - simplified evaluation."""

import asyncio

from agentflow.evaluation import EvalPresets, EvalSetBuilder, QuickEval
from agentflow.evaluation.collectors import TrajectoryCollector, make_trajectory_callback
from agentflow.graph import StateGraph
from agentflow.testing import TestAgent
from agentflow.utils.constants import END


def create_test_graph():
    """Create a simple test graph with a TrajectoryCollector wired in.

    Returns:
        Tuple of (compiled_graph, collector) — both are needed for QuickEval.
    """
    collector = TrajectoryCollector(capture_all_events=True)
    _, callback_mgr = make_trajectory_callback(collector)

    agent = TestAgent(
        model="test-model",
        responses=[
            "Hi there! How can I help?",
            "The weather is sunny and 72°F",
            "You're welcome!",
        ],
    )

    graph = StateGraph()
    graph.add_node("MAIN", agent)
    graph.set_entry_point("MAIN")
    graph.add_edge("MAIN", END)

    compiled = graph.compile(callback_manager=callback_mgr)
    return compiled, collector


async def example_quick_check():
    """Example: Quick single check."""
    print("=" * 60)
    print("Example 1: Quick Check (One-Liner)")
    print("=" * 60)

    graph, collector = create_test_graph()

    report = await QuickEval.check(
        graph=graph,
        collector=collector,
        query="Hello",
        expected_response_contains="help",
        verbose=False,
        print_results=False,
    )

    print(f"Quick check passed!")
    print(f"  Pass rate: {report.summary.pass_rate * 100:.1f}%\n")


async def example_presets():
    """Example: Using evaluation presets."""
    print("=" * 60)
    print("Example 2: Using Presets")
    print("=" * 60)

    config1 = EvalPresets.response_quality(threshold=0.7)
    print(f"Response quality preset created")
    print(f"  Criteria: {list(config1.criteria.keys())}")

    config2 = EvalPresets.tool_usage(strict=True)
    print(f"Tool usage preset created")
    print(f"  Criteria: {list(config2.criteria.keys())}")

    config3 = EvalPresets.combine(
        EvalPresets.response_quality(),
        EvalPresets.tool_usage(strict=False),
    )
    print(f"Combined preset created")
    print(f"  Criteria: {list(config3.criteria.keys())}\n")


async def example_builder():
    """Example: Fluent eval set builder."""
    print("=" * 60)
    print("Example 3: EvalSetBuilder (Fluent API)")
    print("=" * 60)

    eval_set = (
        EvalSetBuilder("my_tests")
        .add_case(
            query="Hello",
            expected="Hi there",
        )
        .add_case(
            query="How are you?",
            expected="I'm doing great",
        )
        .add_tool_test(
            query="Weather in NYC?",
            tool_name="get_weather",
            tool_args={"city": "NYC"},
        )
        .build()
    )

    print(f"Eval set created with {len(eval_set.eval_cases)} cases")
    print(f"  Cases: {[c.eval_id for c in eval_set.eval_cases]}\n")


async def example_batch():
    """Example: Batch evaluation from pairs."""
    print("=" * 60)
    print("Example 4: Batch Evaluation")
    print("=" * 60)

    graph, collector = create_test_graph()

    report = await QuickEval.batch(
        graph=graph,
        collector=collector,
        test_pairs=[
            ("Hello", "Hi"),
            ("How are you?", "great"),
            ("Thank you", "welcome"),
        ],
        threshold=0.5,
        verbose=False,
        print_results=False,
    )

    print(f"Batch evaluation completed")
    print(f"  Total cases: {report.summary.total_cases}")
    print(f"  Passed: {report.summary.passed_cases}")
    print(f"  Pass rate: {report.summary.pass_rate * 100:.1f}%\n")


async def example_quick_builder():
    """Example: Quick builder from pairs."""
    print("=" * 60)
    print("Example 5: Quick Builder")
    print("=" * 60)

    eval_set = EvalSetBuilder.quick(
        ("Hello", "Hi"),
        ("Weather?", "Sunny"),
        ("Thanks", "Welcome"),
    )

    print(f"Quick eval set created")
    print(f"  Cases: {len(eval_set.eval_cases)}\n")


async def example_custom_preset():
    """Example: Custom preset configuration."""
    print("=" * 60)
    print("Example 6: Custom Preset")
    print("=" * 60)

    config = EvalPresets.custom(
        response_threshold=0.8,
        tool_threshold=0.9,
        llm_judge_threshold=0.75,
    )

    print(f"Custom preset created")
    print(f"  Response threshold: 0.8")
    print(f"  Tool threshold: 0.9")
    print(f"  LLM judge threshold: 0.75\n")


async def main():
    """Run all examples."""
    print("\nQuickEval & EvalPresets Examples\n")
    print("Demonstrating simplified evaluation with less boilerplate\n")

    await example_quick_check()
    await example_presets()
    await example_builder()
    await example_batch()
    await example_quick_builder()
    await example_custom_preset()

    print("=" * 60)
    print("All examples completed successfully!")
    print("=" * 60)

    print("\nKey Takeaways:")
    print("  QuickEval.check()  - One-liner for quick tests")
    print("  EvalPresets        - Ready-to-use configurations")
    print("  EvalSetBuilder     - Fluent API for test creation")


if __name__ == "__main__":
    asyncio.run(main())
