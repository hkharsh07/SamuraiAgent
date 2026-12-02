"""
Execution Context Data Structure and Management

This module defines the ExecutionContext dataclass for preserving and restoring
task execution state. Implements state serialization/deserialization, version
tracking, and support for nested contexts (global, task, subtask levels).

Key Features:
- JSON serialization for database storage
- Deep copy verification for pause/resume (byte-equivalent restoration)
- Version tracking for debugging state mismatches
- Nested context scoping (global, task-level, subtask-level)
- Support for all variable types (primitives, lists, dicts, custom objects)
"""

import json
import copy
import hashlib
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional
from datetime import datetime


@dataclass
class ContextSnapshot:
    """
    Captures a point-in-time snapshot of execution state.
    
    Attributes:
        timestamp: Unix timestamp when snapshot was captured
        variables: Dictionary of all variables in scope (primitives, lists, dicts, objects)
        state_data: General execution state information
        context_level: Scope level: 'global', 'task', or 'subtask'
        task_id: Associated task ID
        subtask_id: Associated subtask ID (if applicable)
    """
    timestamp: float
    variables: Dict[str, Any]
    state_data: Dict[str, Any]
    context_level: str
    task_id: str
    subtask_id: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert snapshot to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp,
            "variables": self.variables,
            "state_data": self.state_data,
            "context_level": self.context_level,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
        }
    
    @staticmethod
    def from_dict(data: Dict[str, Any]) -> 'ContextSnapshot':
        """Reconstruct snapshot from dictionary."""
        return ContextSnapshot(
            timestamp=data["timestamp"],
            variables=data["variables"],
            state_data=data["state_data"],
            context_level=data["context_level"],
            task_id=data["task_id"],
            subtask_id=data.get("subtask_id"),
        )


@dataclass
class ExecutionContext:
    """
    Represents the complete execution context for a task or subtask.
    
    Preserves all necessary state for pause/resume operations. Supports
    nested context scoping and version tracking for debugging.
    
    Attributes:
        id: Unique context identifier
        task_id: Associated task ID
        subtask_id: Associated subtask ID (if applicable)
        context_level: Scope: 'global' (across all tasks), 'task' (single task),
                      or 'subtask' (single subtask execution)
        variables: Dictionary of all variables in current scope
        state_snapshot: Complete state snapshot at this point
        parent_context: Reference to parent context for nested scoping
        version: Version number for this context (incremented on each update)
        created_at: Timestamp when context was created
        updated_at: Timestamp when context was last updated
        checksum: SHA256 hash of serialized state for integrity verification
        history: List of previous snapshots for debugging and version tracking
    """
    
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    subtask_id: Optional[str] = None
    context_level: str = "global"  # 'global', 'task', 'subtask'
    variables: Dict[str, Any] = field(default_factory=dict)
    state_snapshot: Dict[str, Any] = field(default_factory=dict)
    parent_context: Optional['ExecutionContext'] = field(default=None, repr=False)
    version: int = 1
    created_at: float = field(default_factory=datetime.now().timestamp)
    updated_at: float = field(default_factory=datetime.now().timestamp)
    checksum: str = ""
    history: List[ContextSnapshot] = field(default_factory=list)
    
    def __post_init__(self):
        """Initialize defaults after dataclass creation."""
        if not self.checksum:
            self.checksum = self._compute_checksum()
    
    def _compute_checksum(self) -> str:
        """
        Compute SHA256 checksum of serialized state for integrity verification.
        
        Returns:
            Hex digest of SHA256 hash
        """
        state_dict = {
            "variables": self.variables,
            "state_snapshot": self.state_snapshot,
            "version": self.version,
        }
        state_json = json.dumps(state_dict, sort_keys=True, default=str)
        return hashlib.sha256(state_json.encode()).hexdigest()
    
    def update_variables(self, **kwargs) -> None:
        """
        Update context variables and track version change.
        
        Args:
            **kwargs: Variable name/value pairs to update
        """
        # Record previous state in history before updating
        self._save_to_history()
        
        # Update variables
        self.variables.update(kwargs)
        
        # Increment version and update timestamp
        self.version += 1
        self.updated_at = datetime.now().timestamp()
        
        # Recompute checksum
        self.checksum = self._compute_checksum()
    
    def update_state(self, state_data: Dict[str, Any]) -> None:
        """
        Update execution state snapshot.
        
        Args:
            state_data: State dictionary to merge into current state
        """
        # Record previous state in history
        self._save_to_history()
        
        # Update state snapshot
        self.state_snapshot.update(state_data)
        
        # Increment version and update timestamp
        self.version += 1
        self.updated_at = datetime.now().timestamp()
        
        # Recompute checksum
        self.checksum = self._compute_checksum()
    
    def _save_to_history(self) -> None:
        """Save current state as a snapshot in history."""
        snapshot = ContextSnapshot(
            timestamp=datetime.now().timestamp(),
            variables=copy.deepcopy(self.variables),
            state_data=copy.deepcopy(self.state_snapshot),
            context_level=self.context_level,
            task_id=self.task_id,
            subtask_id=self.subtask_id,
        )
        self.history.append(snapshot)
    
    def create_nested_context(self, context_level: str, 
                            task_id: str = "",
                            subtask_id: Optional[str] = None) -> 'ExecutionContext':
        """
        Create a nested child context for task or subtask execution.
        
        Inherits variables from parent but maintains separate version tracking.
        
        Args:
            context_level: 'task' or 'subtask' for nested context
            task_id: Task ID for the nested context
            subtask_id: Subtask ID (for subtask-level contexts)
            
        Returns:
            New ExecutionContext with parent reference
        """
        child_context = ExecutionContext(
            id=str(uuid.uuid4()),
            task_id=task_id or self.task_id,
            subtask_id=subtask_id,
            context_level=context_level,
            variables=copy.deepcopy(self.variables),  # Inherit parent variables
            state_snapshot=copy.deepcopy(self.state_snapshot),  # Inherit parent state
            parent_context=self,
            version=1,
            created_at=datetime.now().timestamp(),
            updated_at=datetime.now().timestamp(),
        )
        return child_context
    
    def get_variable(self, name: str, default: Any = None) -> Any:
        """
        Get a variable value, with fallback to parent context if not found.
        
        Args:
            name: Variable name
            default: Default value if not found
            
        Returns:
            Variable value or default
        """
        if name in self.variables:
            return self.variables[name]
        elif self.parent_context:
            return self.parent_context.get_variable(name, default)
        else:
            return default
    
    def to_json_bytes(self) -> bytes:
        """
        Serialize context to JSON bytes for database storage.
        
        Returns:
            JSON-encoded bytes of serialized context
        """
        context_dict = {
            "id": self.id,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "context_level": self.context_level,
            "variables": self.variables,
            "state_snapshot": self.state_snapshot,
            "version": self.version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "checksum": self.checksum,
            "history": [snapshot.to_dict() for snapshot in self.history],
        }
        json_str = json.dumps(context_dict, default=str)
        return json_str.encode("utf-8")
    
    @staticmethod
    def from_json_bytes(data: bytes) -> 'ExecutionContext':
        """
        Deserialize context from JSON bytes.
        
        Args:
            data: JSON-encoded bytes
            
        Returns:
            ExecutionContext instance
        """
        json_str = data.decode("utf-8")
        context_dict = json.loads(json_str)
        
        # Reconstruct history snapshots
        history = [ContextSnapshot.from_dict(snap) for snap in context_dict.get("history", [])]
        
        # Create context instance
        context = ExecutionContext(
            id=context_dict["id"],
            task_id=context_dict["task_id"],
            subtask_id=context_dict.get("subtask_id"),
            context_level=context_dict["context_level"],
            variables=context_dict["variables"],
            state_snapshot=context_dict["state_snapshot"],
            version=context_dict["version"],
            created_at=context_dict["created_at"],
            updated_at=context_dict["updated_at"],
            checksum=context_dict["checksum"],
            history=history,
        )
        return context
    
    def to_dict(self) -> Dict[str, Any]:
        """
        Convert context to dictionary (excludes parent reference for serialization).
        
        Returns:
            Dictionary representation
        """
        return {
            "id": self.id,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "context_level": self.context_level,
            "variables": self.variables,
            "state_snapshot": self.state_snapshot,
            "version": self.version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "checksum": self.checksum,
            "history": [snapshot.to_dict() for snapshot in self.history],
        }
    
    @staticmethod
    def from_dict(data: Dict[str, Any]) -> 'ExecutionContext':
        """
        Reconstruct context from dictionary.
        
        Args:
            data: Dictionary representation
            
        Returns:
            ExecutionContext instance
        """
        history = [ContextSnapshot.from_dict(snap) for snap in data.get("history", [])]
        
        return ExecutionContext(
            id=data["id"],
            task_id=data["task_id"],
            subtask_id=data.get("subtask_id"),
            context_level=data["context_level"],
            variables=data["variables"],
            state_snapshot=data["state_snapshot"],
            version=data["version"],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            checksum=data["checksum"],
            history=history,
        )
    
    def deep_copy(self) -> 'ExecutionContext':
        """
        Create a deep copy of the context for pause/resume operations.
        
        The returned copy is completely independent and has the same checksum,
        ensuring byte-equivalent restoration.
        
        Returns:
            Independent copy of this context
        """
        return ExecutionContext(
            id=self.id,
            task_id=self.task_id,
            subtask_id=self.subtask_id,
            context_level=self.context_level,
            variables=copy.deepcopy(self.variables),
            state_snapshot=copy.deepcopy(self.state_snapshot),
            parent_context=None,  # Don't copy parent reference
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
            checksum=self.checksum,
            history=[
                ContextSnapshot(
                    timestamp=snap.timestamp,
                    variables=copy.deepcopy(snap.variables),
                    state_data=copy.deepcopy(snap.state_data),
                    context_level=snap.context_level,
                    task_id=snap.task_id,
                    subtask_id=snap.subtask_id,
                )
                for snap in self.history
            ],
        )
    
    def verify_byte_equivalence(self, other: 'ExecutionContext') -> bool:
        """
        Verify that two contexts are byte-equivalent for pause/resume validation.
        
        Compares the serialized JSON representation to ensure exact byte equivalence.
        
        Args:
            other: Context to compare with
            
        Returns:
            True if contexts serialize to identical bytes, False otherwise
        """
        return self.to_json_bytes() == other.to_json_bytes()
    
    def get_version_history(self) -> List[Dict[str, Any]]:
        """
        Get complete version history including all snapshots.
        
        Returns:
            List of version snapshots with metadata
        """
        return [
            {
                "snapshot_num": idx,
                "timestamp": snap.timestamp,
                "context_level": snap.context_level,
                "task_id": snap.task_id,
                "subtask_id": snap.subtask_id,
                "variable_keys": list(snap.variables.keys()),
                "state_keys": list(snap.state_data.keys()),
            }
            for idx, snap in enumerate(self.history)
        ]


class ContextPauseResume:
    """
    Handles pause and resume operations for task execution context.
    
    Provides utilities for capturing context at pause points and restoring
    it exactly when resuming.
    """
    
    @staticmethod
    def pause_context(context: ExecutionContext) -> bytes:
        """
        Pause task execution by capturing context to bytes.
        
        Args:
            context: ExecutionContext to pause
            
        Returns:
            JSON bytes representing the paused state
        """
        return context.to_json_bytes()
    
    @staticmethod
    def resume_context(paused_bytes: bytes) -> ExecutionContext:
        """
        Resume task execution from paused bytes.
        
        Args:
            paused_bytes: JSON bytes from pause_context()
            
        Returns:
            Restored ExecutionContext
        """
        return ExecutionContext.from_json_bytes(paused_bytes)
    
    @staticmethod
    def verify_pause_resume(context: ExecutionContext) -> bool:
        """
        Verify that pause/resume cycle produces byte-equivalent state.
        
        Used for testing pause/resume integrity.
        
        Args:
            context: Context to test
            
        Returns:
            True if pause-resume cycle is byte-equivalent
        """
        paused_bytes = ContextPauseResume.pause_context(context)
        resumed_context = ContextPauseResume.resume_context(paused_bytes)
        return context.verify_byte_equivalence(resumed_context)


class ContextManager:
    """
    Manages execution contexts with database persistence integration.
    
    Provides high-level operations for creating, updating, persisting,
    and retrieving execution contexts.
    """
    
    def __init__(self, db_transaction_manager=None):
        """
        Initialize context manager.
        
        Args:
            db_transaction_manager: Optional TransactionManager for database operations
        """
        self.db_manager = db_transaction_manager
        self.contexts: Dict[str, ExecutionContext] = {}  # In-memory cache
    
    def create_global_context(self) -> ExecutionContext:
        """
        Create a global execution context that spans all tasks.
        
        Returns:
            New global ExecutionContext
        """
        context = ExecutionContext(
            id=str(uuid.uuid4()),
            task_id="",
            subtask_id=None,
            context_level="global",
            variables={},
            state_snapshot={},
            version=1,
            created_at=datetime.now().timestamp(),
            updated_at=datetime.now().timestamp(),
        )
        self.contexts[context.id] = context
        return context
    
    def create_task_context(self, global_context: ExecutionContext, 
                           task_id: str) -> ExecutionContext:
        """
        Create a task-level context from global context.
        
        Args:
            global_context: Parent global context
            task_id: Task ID for this context
            
        Returns:
            New task-level ExecutionContext
        """
        context = global_context.create_nested_context(
            context_level="task",
            task_id=task_id,
        )
        self.contexts[context.id] = context
        return context
    
    def create_subtask_context(self, task_context: ExecutionContext, 
                              subtask_id: str) -> ExecutionContext:
        """
        Create a subtask-level context from task context.
        
        Args:
            task_context: Parent task context
            subtask_id: Subtask ID for this context
            
        Returns:
            New subtask-level ExecutionContext
        """
        context = task_context.create_nested_context(
            context_level="subtask",
            subtask_id=subtask_id,
        )
        self.contexts[context.id] = context
        return context
    
    def persist_context(self, context: ExecutionContext) -> None:
        """
        Persist context to database.
        
        Args:
            context: ExecutionContext to persist
            
        Raises:
            RuntimeError: If database manager is not configured
        """
        if not self.db_manager:
            raise RuntimeError("Database transaction manager not configured for persistence")
        
        context_json = context.to_json_bytes().decode("utf-8")
        
        def insert_or_update(cursor):
            # Check if context already exists
            cursor.execute(
                "SELECT id FROM execution_context WHERE id = ?",
                (context.id,)
            )
            exists = cursor.fetchone() is not None
            
            if exists:
                # Update existing context
                cursor.execute(
                    """UPDATE execution_context 
                       SET variables = ?, state_snapshot = ?, version = ?, 
                           updated_at = ?, context_level = ?
                       WHERE id = ?""",
                    (
                        json.dumps(context.variables),
                        json.dumps(context.state_snapshot),
                        context.version,
                        context.updated_at,
                        context.context_level,
                        context.id,
                    )
                )
            else:
                # Insert new context
                cursor.execute(
                    """INSERT INTO execution_context 
                       (id, task_id, subtask_id, variables, state_snapshot, 
                        context_level, created_at, updated_at, version)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        context.id,
                        context.task_id,
                        context.subtask_id,
                        json.dumps(context.variables),
                        json.dumps(context.state_snapshot),
                        context.context_level,
                        context.created_at,
                        context.updated_at,
                        context.version,
                    )
                )
        
        self.db_manager.execute_atomic(insert_or_update)
    
    def retrieve_context(self, context_id: str) -> Optional[ExecutionContext]:
        """
        Retrieve context from database or cache.
        
        Args:
            context_id: Context ID to retrieve
            
        Returns:
            ExecutionContext or None if not found
        """
        # Check cache first
        if context_id in self.contexts:
            return self.contexts[context_id]
        
        # Query database
        if not self.db_manager:
            return None
        
        result = self.db_manager.read_one(
            "SELECT * FROM execution_context WHERE id = ?",
            (context_id,)
        )
        
        if not result:
            return None
        
        # Reconstruct context from database record
        context = ExecutionContext(
            id=result["id"],
            task_id=result["task_id"],
            subtask_id=result["subtask_id"],
            context_level=result["context_level"],
            variables=json.loads(result["variables"]),
            state_snapshot=json.loads(result["state_snapshot"]),
            version=result["version"],
            created_at=result["created_at"],
            updated_at=result["updated_at"],
        )
        
        # Cache the context
        self.contexts[context_id] = context
        return context
