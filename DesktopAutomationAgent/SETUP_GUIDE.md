# Setup Guide: Desktop Automation Agent

## Overview

This guide covers the complete setup process for the Desktop Automation Agent project, including environment configuration, dependency installation, and verification.

## Prerequisites

- **Python 3.8+** (tested with Python 3.13)
- **pip** (Python package installer)
- **Git** (for version control)

## Installation Steps

### Step 1: Navigate to Project Directory

```bash
cd DesktopAutomationAgent
```

### Step 2: Install Dependencies

#### Option A: Development Installation (Recommended)

This installs the package in editable mode with all development and testing dependencies:

```bash
pip install -e ".[dev]"
```

#### Option B: Test Installation

For test environment only (without linting and formatting tools):

```bash
pip install -e ".[test]"
```

#### Option C: Using requirements.txt

```bash
pip install -r requirements.txt
```

### Step 3: Verify Installation

```bash
# Check Python version
python --version

# Verify core dependencies
python -c "import dataclasses_json, psutil; print('✓ Core dependencies OK')"

# Verify testing dependencies
python -c "import pytest, hypothesis; print('✓ Testing dependencies OK')"

# Run setup verification tests
pytest tests/test_setup.py -v
```

## Project Structure

```
DesktopAutomationAgent/
├── src/                              # Source code (main package)
│   ├── __init__.py                   # Package initializer
│   ├── database/                     # Database layer (Phase 1.2)
│   ├── models/                       # Data models (Phase 1.4)
│   ├── command_acceptor/             # Component (Phase 2)
│   ├── execution_planner/            # Component (Phase 2)
│   ├── executor/                     # Component (Phase 2)
│   ├── desktop_interface/            # Component (Phase 2)
│   ├── monitor/                      # Component (Phase 3)
│   ├── query_service/                # Component (Phase 3)
│   ├── learning/                     # Learning engine (Phase 5)
│   └── main.py                       # Main orchestration loop
├── tests/                            # Test suites
│   ├── __init__.py                   # Package initializer
│   ├── conftest.py                   # Pytest configuration
│   ├── test_setup.py                 # Setup verification tests
│   ├── property_tests/               # Property-based tests
│   │   └── __init__.py
│   └── integration_tests/            # Integration tests
│       └── __init__.py
├── pyproject.toml                    # Project metadata and build config
├── requirements.txt                  # Pip requirements file
├── README.md                         # Project overview
├── SETUP_GUIDE.md                    # This file
└── .gitignore                        # Git ignore file
```

## Python Path Configuration

The project automatically configures the Python path via pytest fixtures in `conftest.py`. This ensures:

1. **`src/` directory is added to `sys.path`** for all tests
2. **Imports work correctly** in test files
3. **Module discovery is consistent** across test runners

### How It Works

The `conftest.py` file provides an autouse fixture that:

```python
@pytest.fixture(autouse=True)
def add_src_to_path(src_path):
    """Automatically add src directory to Python path for all tests."""
    src_path_str = str(src_path)
    if src_path_str not in sys.path:
        sys.path.insert(0, src_path_str)
    yield
    if src_path_str in sys.path:
        sys.path.remove(src_path_str)
```

This ensures that whenever tests run, the `src` directory is in the Python path.

### Manual Python Path Setup (If Needed)

If you need to set up the Python path manually in non-pytest contexts:

```python
import sys
from pathlib import Path

# Add src directory to Python path
src_path = Path(__file__).parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

# Now imports will work
from database.schema import create_database
from command_acceptor.acceptor import CommandAcceptor
```

## Package Imports

### From Within Tests

```python
# Automatic via conftest.py fixtures
from database.schema import create_database
from command_acceptor.acceptor import CommandAcceptor
```

### From Main Application Code

```python
# Absolute imports from src
from src.database.schema import create_database
from src.command_acceptor.acceptor import CommandAcceptor

# Or relative imports (within src package)
from .database.schema import create_database
from .command_acceptor.acceptor import CommandAcceptor
```

### From Scripts Outside the Project

```python
import sys
from pathlib import Path

# Add project src to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root / "DesktopAutomationAgent" / "src"))

# Now import
from database.schema import create_database
```

## Running Tests

### All Tests

```bash
pytest
```

### Tests with Coverage

```bash
pytest --cov=src --cov-report=html
```

### Property-Based Tests Only

```bash
pytest tests/property_tests/ -v
```

### Integration Tests Only

```bash
pytest tests/integration_tests/ -v
```

### Specific Test File

```bash
pytest tests/test_setup.py -v
```

### Specific Test Function

```bash
pytest tests/test_setup.py::test_project_structure_exists -v
```

## Troubleshooting

### Issue: `ModuleNotFoundError: No module named 'src'`

**Solution**: Ensure you're running pytest from the project root:

```bash
cd DesktopAutomationAgent
pytest tests/
```

### Issue: `ImportError` in conftest.py

**Solution**: Verify pytest is reading `pyproject.toml`:

```bash
pytest --version
pytest --co -q  # Test collection
```

### Issue: Dependencies not found after installation

**Solution**: Verify installation completed successfully:

```bash
pip list | grep -E "pytest|hypothesis|dataclasses-json|psutil"
```

Or reinstall in editable mode:

```bash
pip install -e ".[dev]" --force-reinstall
```

### Issue: Python version mismatch

**Solution**: Check Python version and create virtual environment if needed:

```bash
python --version  # Should be 3.8+
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -e ".[dev]"
```

## Development Workflow

### 1. Create a Feature Branch

```bash
git checkout -b feature/implement-task-1-1
```

### 2. Install Development Dependencies

```bash
pip install -e ".[dev]"
```

### 3. Implement Feature

```bash
# Edit src/ files
# Create corresponding test files in tests/
```

### 4. Run Tests

```bash
pytest tests/ -v --cov=src
```

### 5. Format and Lint

```bash
black src/ tests/
isort src/ tests/
flake8 src/ tests/
mypy src/
```

### 6. Commit and Push

```bash
git add .
git commit -m "feat: implement task 1.1"
git push origin feature/implement-task-1-1
```

## Next Steps

With the project structure and dependencies installed, you're ready to:

1. **Implement Task 1.2**: Design and implement database schema
2. **Run property tests** as features are implemented
3. **Write integration tests** for platform-specific operations

For detailed implementation guidance, see the `design.md` and `requirements.md` documents.

## Configuration

### Environment Variables

The system can be configured via environment variables:

```bash
export AGENT_LOG_LEVEL=DEBUG
export AGENT_DB_PATH=./agent.db
export AGENT_POLLING_INTERVAL=2
export AGENT_CONCURRENCY_LIMIT=4
```

### Configuration File

Alternatively, create a `.config/settings.json`:

```json
{
  "log_level": "INFO",
  "db_path": "./agent.db",
  "polling_interval": 2,
  "concurrency_limit": 4
}
```

## Resources

- **Python Packaging**: https://packaging.python.org/
- **Pytest Documentation**: https://docs.pytest.org/
- **Hypothesis Documentation**: https://hypothesis.readthedocs.io/
- **dataclasses-json**: https://github.com/lidatong/dataclasses-json
- **psutil Documentation**: https://psutil.readthedocs.io/

## Support

For issues or questions:

1. Check this troubleshooting section
2. Review the README.md
3. Check design.md and requirements.md for implementation details
4. Open an issue with detailed error messages and reproduction steps
