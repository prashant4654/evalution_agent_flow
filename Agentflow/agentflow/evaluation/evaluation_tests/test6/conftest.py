"""
Shared fixtures for test6 — batch evaluation tests.
"""

import pytest

from agentflow.evaluation.evaluation_tests.test_graph import create_app_and_collector


@pytest.fixture(scope="session")
def trajectory_app():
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
def run_config(request):
    return {
        "thread_id": f"test6-{request.node.name}",
        "recursion_limit": 10,
    }
