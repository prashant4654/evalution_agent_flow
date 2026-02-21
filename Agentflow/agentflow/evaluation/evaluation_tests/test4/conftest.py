"""
Shared fixtures for test4 — single-turn evaluation tests.

Uses the shared test_graph package so the graph is defined once.
Follows the compile-once session-scoped pattern (InjectQ singleton safety).
"""

import pytest

from agentflow.evaluation.evaluation_tests.test_graph import create_app_and_collector


@pytest.fixture(scope="session")
def trajectory_app():
    """Compile the weather graph once per session. Returns (app, collector)."""
    return create_app_and_collector()


@pytest.fixture(scope="session")
def weather_app(trajectory_app):
    app, _ = trajectory_app
    return app


@pytest.fixture(scope="session")
def weather_collector(trajectory_app):
    _, collector = trajectory_app
    return collector


@pytest.fixture
def trajectory_run(trajectory_app):
    """Per-test: resets the collector and returns (app, collector)."""
    app, collector = trajectory_app
    collector.reset()
    return app, collector


@pytest.fixture
def run_config(request):
    """Unique thread_id per test."""
    return {
        "thread_id": f"test4-{request.node.name}",
        "recursion_limit": 10,
    }
