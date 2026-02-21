"""
Shared fixtures for test7 — simulator-based evaluation tests.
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
