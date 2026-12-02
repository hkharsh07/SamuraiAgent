"""
Data models for Desktop Automation Agent.

Exports:
- ExecutionContext: Main execution state context class
- ContextSnapshot: Point-in-time state snapshot
- ContextPauseResume: Pause/resume operations
- ContextManager: High-level context management
"""

from .execution_context import (
    ExecutionContext,
    ContextSnapshot,
    ContextPauseResume,
    ContextManager,
)

__all__ = [
    "ExecutionContext",
    "ContextSnapshot",
    "ContextPauseResume",
    "ContextManager",
]
