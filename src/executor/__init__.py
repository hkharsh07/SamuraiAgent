"""
Executor module for the Desktop Automation Agent.

The Executor orchestrates task execution by:
- Polling for ready-to-execute subtasks
- Acquiring atomic locks to prevent concurrent execution
- Invoking DesktopInterface with subtask parameters through ExecutionOrchestrator
- Capturing results and updating state atomically
"""

from .executor import Executor, ExecutionResult, SubtaskExecutionContext
from .orchestrator import ExecutionOrchestrator
from .error_handler import (
    ErrorHandler,
    ErrorCategory,
    RetryStrategy,
    get_error_handler,
)

__all__ = [
    "Executor",
    "ExecutionResult",
    "SubtaskExecutionContext",
    "ExecutionOrchestrator",
    "ErrorHandler",
    "ErrorCategory",
    "RetryStrategy",
    "get_error_handler",
]
