# Desktop Automation Agent

An autonomous agent that accepts natural language task descriptions and executes them across desktop and integrated systems.

## Architecture

The Desktop Automation Agent employs a **Persistence-as-Boundary Architecture** where a central database serves as the single source of truth for all execution state. The system consists of six primary components:

1. **CommandAcceptor**: Validates and parses user natural language commands
2. **ExecutionPlanner**: Decomposes tasks into executable subtasks with dependency DAGs
3. **Executor**: Fetches subtasks and executes them via DesktopInterface
4. **DesktopInterface**: Provides low-level desktop control (keyboard, mouse, files, applications)
5. **Monitor**: Continuously observes desktop state and detects changes
6. **QueryService**: Answers queries about task history and execution logs

## Project Structure

```
DesktopAutomationAgent/
├── src/                              # Source code
│   ├── __init__.py
│   ├── database/                     # Database layer
│   │   ├── schema.py                 # Table definitions
│   │   └── transaction_manager.py    # Transaction handling
│   ├── models/                       # Data models
│   │   ├── execution_context.py
│   │   └── operation_result.py
│   ├── command_acceptor/             # CommandAcceptor component
│   │   ├── acceptor.py
│   │   ├── nlp_parser.py
│   │   └── safety_validator.py
│   ├── execution_planner/            # ExecutionPlanner component
│   │   ├── planner.py
│   │   ├── decomposer.py
│   │   ├── execution_plan.py
│   │   ├── scheduler.py
│   │   └── prioritizer.py
│   ├── executor/                     # Executor component
│   │   ├── executor.py
│   │   ├── error_handler.py
│   │   └── logger.py
│   ├── desktop_interface/            # DesktopInterface component
│   │   ├── desktop_interface.py
│   │   ├── plugin_system.py
│   │   ├── windows/
│   │   │   ├── keyboard.py
│   │   │   ├── mouse.py
│   │   │   ├── files.py
│   │   │   └── applications.py
│   │   ├── macos/
│   │   └── linux/
│   ├── monitor/                      # Monitor component
│   │   ├── monitor.py
│   │   ├── state_poller.py
│   │   ├── event_recorder.py
│   │   └── notifier.py
│   ├── query_service/                # QueryService component
│   │   ├── query_service.py
│   │   ├── pattern_analyzer.py
│   │   └── notifier.py
│   ├── learning/                     # Learning engine (Phase 5)
│   │   ├── pattern_engine.py
│   │   ├── decomposition_learner.py
│   │   ├── failure_predictor.py
│   │   └── optimizer.py
│   └── main.py                       # Main orchestration loop
├── tests/                            # Test suites
│   ├── __init__.py
│   ├── conftest.py                   # Pytest configuration and fixtures
│   ├── property_tests/               # Property-based tests
│   │   ├── __init__.py
│   │   ├── test_command_acceptance.py
│   │   ├── test_decomposition.py
│   │   ├── test_state_monitoring.py
│   │   ├── test_retry_logic.py
│   │   ├── test_scheduling_priority.py
│   │   ├── test_platform_routing.py
│   │   ├── test_query_accuracy.py
│   │   ├── test_context_preservation.py
│   │   └── test_concurrent_execution.py
│   └── integration_tests/            # Integration tests
│       ├── __init__.py
│       ├── test_keyboard_operations.py
│       ├── test_mouse_operations.py
│       ├── test_file_operations.py
│       ├── test_application_management.py
│       ├── test_e2e_workflows.py
│       └── test_system_integration.py
├── pyproject.toml                    # Project metadata and dependencies
├── requirements.txt                  # Alternative requirements file
└── README.md                         # This file
```

## Setup and Installation

### Prerequisites

- Python 3.8 or higher
- pip or conda package manager

### Installation

1. **Clone the repository** (if applicable)

2. **Install in development mode**:

```bash
cd DesktopAutomationAgent
pip install -e ".[dev]"
```

Or using requirements.txt:

```bash
pip install -r requirements.txt
```

### Verify Installation

```bash
# Run a quick import test
python -c "import sys; print(f'Python {sys.version}'); import pytest; print('pytest installed'); import hypothesis; print('hypothesis installed')"

# Verify package structure
ls -R src/
```

## Development

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src

# Run only property-based tests
pytest tests/property_tests/ -v

# Run only integration tests
pytest tests/integration_tests/ -v

# Run specific test
pytest tests/property_tests/test_command_acceptance.py -v
```

### Code Quality Tools

```bash
# Format code with black
black src/ tests/

# Sort imports with isort
isort src/ tests/

# Check types with mypy
mypy src/

# Lint with flake8
flake8 src/ tests/
```

## Database Schema

The system uses SQLite for development. Key tables include:

- `tasks`: User-submitted objectives
- `subtasks`: Atomic actions decomposed from tasks
- `subtask_dependencies`: DAG structure
- `execution_context`: Preserved state for pause/resume
- `execution_logs`: Detailed action records
- `desktop_state_snapshots`: Periodic desktop observations
- `state_change_events`: Granular state changes
- `retry_strategies`: Retry configuration

Schema is defined in `src/database/schema.py`.

## Implementation Phases

1. **Phase 1: Project Setup and Database Foundation** (Current)
   - Initialize project structure ✓
   - Design and implement database schema (1.2)
   - Implement transaction layer (1.3)
   - Implement execution context (1.4)

2. **Phase 2: CommandAcceptor, ExecutionPlanner, Executor, DesktopInterface**
   - CommandAcceptor: Natural language parsing and safety validation
   - ExecutionPlanner: Task decomposition and DAG generation
   - Executor: Subtask execution and error handling
   - DesktopInterface: Platform-specific operations

3. **Phase 3: Monitor and QueryService**
   - Monitor: Desktop state observation and change detection
   - QueryService: Task history queries and learning

4. **Phase 4: Multi-Platform Integration**
   - Platform plugin system
   - macOS and Linux support
   - Cloud API integrations

5. **Phase 5: Learning and Optimization**
   - Pattern analysis engine
   - Decomposition strategy learning
   - Optimization recommendations

## Configuration

Configuration files can be placed in a `.config/` directory or specified via environment variables.

### Example Environment Variables

```bash
AGENT_LOG_LEVEL=INFO
AGENT_DB_PATH=/path/to/database.db
AGENT_POLLING_INTERVAL=2  # seconds
AGENT_CONCURRENCY_LIMIT=4
```

## Testing Strategy

The project uses two complementary testing approaches:

1. **Property-Based Testing**: Uses Hypothesis to validate correctness properties with 100+ iterations
2. **Integration Testing**: Platform-specific operations and end-to-end workflows

See the design document for detailed property specifications.

## Architecture Principles

- **State Centralization**: All state flows through the central database; components remain stateless
- **Atomicity**: All operations are atomic via database transactions
- **Crash Recovery**: Any component restart resumes from database state
- **Concurrent Execution**: Safe via database serialization
- **Loose Coupling**: Components coordinate exclusively through database schema

## License

MIT License

## Contributing

See CONTRIBUTING.md for development guidelines.

## Support

For issues, questions, or contributions, please open an issue or submit a pull request.
