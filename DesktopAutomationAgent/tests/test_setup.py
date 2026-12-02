"""
Test: Project Setup Verification

Verifies that the project structure is correctly initialized and all
necessary imports are available.
"""

import sys
from pathlib import Path


def test_project_structure_exists(project_root):
    """Test that all required directories exist."""
    required_dirs = [
        "src",
        "tests",
        "tests/property_tests",
        "tests/integration_tests",
    ]
    
    for dir_name in required_dirs:
        dir_path = project_root / dir_name
        assert dir_path.exists(), f"Missing directory: {dir_name}"
        assert dir_path.is_dir(), f"Not a directory: {dir_name}"


def test_project_files_exist(project_root):
    """Test that required configuration files exist."""
    required_files = [
        "pyproject.toml",
        "requirements.txt",
        "README.md",
        ".gitignore",
    ]
    
    for file_name in required_files:
        file_path = project_root / file_name
        assert file_path.exists(), f"Missing file: {file_name}"
        assert file_path.is_file(), f"Not a file: {file_name}"


def test_package_init_files_exist(project_root):
    """Test that __init__.py files exist to make packages importable."""
    required_init_files = [
        "src/__init__.py",
        "tests/__init__.py",
        "tests/property_tests/__init__.py",
        "tests/integration_tests/__init__.py",
    ]
    
    for init_file in required_init_files:
        file_path = project_root / init_file
        assert file_path.exists(), f"Missing __init__.py: {init_file}"


def test_python_path_configured(src_path):
    """Test that src directory is in Python path."""
    src_path_str = str(src_path)
    assert src_path_str in sys.path, "src directory not in Python path"


def test_imports_available():
    """Test that all required dependencies are installed."""
    # Core dependencies
    import dataclasses_json  # noqa: F401
    import psutil  # noqa: F401
    
    # Testing dependencies
    import pytest  # noqa: F401
    import hypothesis  # noqa: F401
    
    # All imports successful


def test_desktop_automation_agent_package_importable():
    """Test that the desktop_automation_agent package can be imported."""
    # This should work because we're in development install mode
    from src import __version__, __author__
    
    assert __version__ == "0.1.0"
    assert "Desktop Automation Agent Team" in __author__


def test_pytest_configuration(project_root):
    """Test that pytest.ini or pyproject.toml is correctly configured."""
    pyproject_path = project_root / "pyproject.toml"
    assert pyproject_path.exists()
    
    # Read pyproject.toml and verify pytest configuration
    content = pyproject_path.read_text()
    assert "[tool.pytest.ini_options]" in content
    assert "testpaths" in content


def test_sample_fixtures_available(sample_task_description, sample_complex_task_description):
    """Test that sample fixtures are available from conftest."""
    assert isinstance(sample_task_description, str)
    assert len(sample_task_description) > 0
    assert "example.com" in sample_task_description
    
    assert isinstance(sample_complex_task_description, str)
    assert len(sample_complex_task_description) > 0
    assert "zip" in sample_complex_task_description or "folder" in sample_complex_task_description
