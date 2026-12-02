"""
Pytest Configuration and Shared Fixtures

This module provides shared configuration and fixtures for all test suites.
"""

import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def project_root():
    """Return the project root directory."""
    return Path(__file__).parent.parent


@pytest.fixture(scope="session")
def src_path(project_root):
    """Return the src directory path."""
    return project_root / "src"


@pytest.fixture(autouse=True)
def add_src_to_path(src_path):
    """Automatically add src directory to Python path for all tests."""
    src_path_str = str(src_path)
    if src_path_str not in sys.path:
        sys.path.insert(0, src_path_str)
    yield
    if src_path_str in sys.path:
        sys.path.remove(src_path_str)


@pytest.fixture
def temp_db_path(tmp_path):
    """Provide a temporary SQLite database path for testing."""
    return tmp_path / "test_db.sqlite"


@pytest.fixture
def sample_task_description():
    """Provide a sample natural language task description for testing."""
    return "Open a web browser, navigate to example.com, and save the homepage as PDF"


@pytest.fixture
def sample_complex_task_description():
    """Provide a complex multi-step task for decomposition testing."""
    return (
        "Create a new folder called 'Reports', "
        "write a summary file with today's date, "
        "then zip the folder and send it via email"
    )
