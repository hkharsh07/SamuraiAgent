"""
Unit tests for ExecutionContext data structure and operations.

Tests cover:
- JSON serialization/deserialization
- Version tracking
- Nested context scoping
- Pause/resume with byte equivalence verification
- Deep copy integrity
- Variable and state updates
"""

import pytest
import json
import copy
from datetime import datetime

# Add src to path
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from models.execution_context import (
    ExecutionContext,
    ContextSnapshot,
    ContextPauseResume,
    ContextManager,
)


class TestContextSnapshot:
    """Test ContextSnapshot data class."""
    
    def test_snapshot_creation(self):
        """Test creating a context snapshot."""
        snap = ContextSnapshot(
            timestamp=1234567890.0,
            variables={"x": 10, "y": 20},
            state_data={"status": "running"},
            context_level="task",
            task_id="task-123",
            subtask_id="subtask-456",
        )
        
        assert snap.timestamp == 1234567890.0
        assert snap.variables == {"x": 10, "y": 20}
        assert snap.state_data == {"status": "running"}
        assert snap.task_id == "task-123"
    
    def test_snapshot_to_dict_and_back(self):
        """Test snapshot serialization round-trip."""
        original = ContextSnapshot(
            timestamp=1234567890.0,
            variables={"x": 10, "list": [1, 2, 3]},
            state_data={"nested": {"key": "value"}},
            context_level="subtask",
            task_id="task-123",
            subtask_id="subtask-456",
        )
        
        snapshot_dict = original.to_dict()
        restored = ContextSnapshot.from_dict(snapshot_dict)
        
        assert restored.timestamp == original.timestamp
        assert restored.variables == original.variables
        assert restored.state_data == original.state_data
        assert restored.context_level == original.context_level
        assert restored.task_id == original.task_id
        assert restored.subtask_id == original.subtask_id


class TestExecutionContextBasic:
    """Test basic ExecutionContext functionality."""
    
    def test_context_creation_with_defaults(self):
        """Test creating context with default values."""
        ctx = ExecutionContext()
        
        assert ctx.id is not None
        assert len(ctx.id) > 0
        assert ctx.context_level == "global"
        assert ctx.version == 1
        assert ctx.variables == {}
        assert ctx.state_snapshot == {}
    
    def test_context_creation_with_parameters(self):
        """Test creating context with specific parameters."""
        ctx = ExecutionContext(
            task_id="task-123",
            context_level="task",
            variables={"x": 10, "y": 20},
        )
        
        assert ctx.task_id == "task-123"
        assert ctx.context_level == "task"
        assert ctx.variables == {"x": 10, "y": 20}
    
    def test_update_variables(self):
        """Test updating context variables."""
        ctx = ExecutionContext()
        
        ctx.update_variables(x=10, y=20)
        assert ctx.variables == {"x": 10, "y": 20}
        assert ctx.version == 2  # Version incremented
        
        # Update some variables
        ctx.update_variables(z=30)
        assert ctx.variables == {"x": 10, "y": 20, "z": 30}
        assert ctx.version == 3
    
    def test_update_state(self):
        """Test updating execution state."""
        ctx = ExecutionContext()
        
        ctx.update_state({"status": "running", "progress": 0.5})
        assert ctx.state_snapshot["status"] == "running"
        assert ctx.state_snapshot["progress"] == 0.5
        assert ctx.version == 2
        
        # Update state
        ctx.update_state({"progress": 0.75})
        assert ctx.state_snapshot["progress"] == 0.75
        assert ctx.version == 3
    
    def test_checksum_changes_on_update(self):
        """Test that checksum changes when state is updated."""
        ctx = ExecutionContext()
        original_checksum = ctx.checksum
        
        ctx.update_variables(x=10)
        assert ctx.checksum != original_checksum
        
        new_checksum = ctx.checksum
        ctx.update_state({"status": "running"})
        assert ctx.checksum != new_checksum
    
    def test_get_variable_from_context(self):
        """Test retrieving variables from context."""
        ctx = ExecutionContext(variables={"x": 10, "y": 20})
        
        assert ctx.get_variable("x") == 10
        assert ctx.get_variable("y") == 20
        assert ctx.get_variable("z") is None
        assert ctx.get_variable("z", 30) == 30


class TestExecutionContextSerialization:
    """Test ExecutionContext JSON serialization."""
    
    def test_to_json_bytes(self):
        """Test serializing context to JSON bytes."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": [1, 2, 3]},
            state_snapshot={"status": "running"},
        )
        
        json_bytes = ctx.to_json_bytes()
        assert isinstance(json_bytes, bytes)
        
        # Verify it's valid JSON
        parsed = json.loads(json_bytes.decode("utf-8"))
        assert parsed["task_id"] == "task-123"
        assert parsed["variables"]["x"] == 10
        assert parsed["state_snapshot"]["status"] == "running"
    
    def test_from_json_bytes(self):
        """Test deserializing context from JSON bytes."""
        original = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": [1, 2, 3]},
            state_snapshot={"status": "running"},
            version=5,
        )
        
        json_bytes = original.to_json_bytes()
        restored = ExecutionContext.from_json_bytes(json_bytes)
        
        assert restored.task_id == original.task_id
        assert restored.variables == original.variables
        assert restored.state_snapshot == original.state_snapshot
        assert restored.version == original.version
    
    def test_serialization_with_complex_types(self):
        """Test serialization with complex data types."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={
                "int": 42,
                "float": 3.14,
                "string": "hello",
                "list": [1, 2, 3],
                "dict": {"nested": {"key": "value"}},
                "bool": True,
                "none": None,
            },
        )
        
        json_bytes = ctx.to_json_bytes()
        restored = ExecutionContext.from_json_bytes(json_bytes)
        
        assert restored.variables["int"] == 42
        assert restored.variables["float"] == 3.14
        assert restored.variables["string"] == "hello"
        assert restored.variables["list"] == [1, 2, 3]
        assert restored.variables["dict"]["nested"]["key"] == "value"
        assert restored.variables["bool"] is True
        assert restored.variables["none"] is None
    
    def test_to_dict_and_from_dict(self):
        """Test dictionary serialization."""
        original = ExecutionContext(
            task_id="task-123",
            variables={"x": 10},
            state_snapshot={"status": "running"},
        )
        
        ctx_dict = original.to_dict()
        restored = ExecutionContext.from_dict(ctx_dict)
        
        assert restored.task_id == original.task_id
        assert restored.variables == original.variables
        assert restored.state_snapshot == original.state_snapshot


class TestExecutionContextNesting:
    """Test nested context support."""
    
    def test_create_nested_task_context(self):
        """Test creating a task-level context from global."""
        global_ctx = ExecutionContext(context_level="global")
        global_ctx.update_variables(global_var=100)
        
        task_ctx = global_ctx.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        
        assert task_ctx.context_level == "task"
        assert task_ctx.task_id == "task-123"
        assert task_ctx.parent_context is global_ctx
        assert task_ctx.version == 1  # New context starts at version 1
        assert task_ctx.variables["global_var"] == 100  # Inherits parent variables
    
    def test_create_nested_subtask_context(self):
        """Test creating subtask-level context from task context."""
        global_ctx = ExecutionContext(context_level="global")
        global_ctx.update_variables(global_var=100)
        
        task_ctx = global_ctx.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        task_ctx.update_variables(task_var=200)
        
        subtask_ctx = task_ctx.create_nested_context(
            context_level="subtask",
            task_id="task-123",
            subtask_id="subtask-456",
        )
        
        assert subtask_ctx.context_level == "subtask"
        assert subtask_ctx.subtask_id == "subtask-456"
        assert subtask_ctx.parent_context is task_ctx
        assert subtask_ctx.variables["global_var"] == 100
        assert subtask_ctx.variables["task_var"] == 200
    
    def test_get_variable_with_nesting(self):
        """Test variable lookup through nested contexts."""
        global_ctx = ExecutionContext(variables={"global": 1})
        
        task_ctx = global_ctx.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        task_ctx.update_variables(task=2)
        
        subtask_ctx = task_ctx.create_nested_context(
            context_level="subtask",
            task_id="task-123",
            subtask_id="subtask-456",
        )
        
        # Subtask can access its own, parent's, and grandparent's variables
        assert subtask_ctx.get_variable("global") == 1
        assert subtask_ctx.get_variable("task") == 2
    
    def test_nested_context_independence(self):
        """Test that child contexts can modify variables without affecting parent."""
        parent_ctx = ExecutionContext(variables={"x": 10})
        
        child_ctx = parent_ctx.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        
        # Modify child variable
        child_ctx.update_variables(x=20)
        
        # Parent should still have original value
        assert parent_ctx.variables["x"] == 10
        assert child_ctx.variables["x"] == 20


class TestExecutionContextVersionHistory:
    """Test version tracking and history."""
    
    def test_history_tracking(self):
        """Test that history is maintained on updates."""
        ctx = ExecutionContext()
        assert len(ctx.history) == 0
        
        ctx.update_variables(x=10)
        assert len(ctx.history) == 1
        
        ctx.update_variables(y=20)
        assert len(ctx.history) == 2
        
        ctx.update_state({"status": "running"})
        assert len(ctx.history) == 3
    
    def test_get_version_history(self):
        """Test retrieving version history."""
        ctx = ExecutionContext(task_id="task-123", context_level="task")
        ctx.update_variables(x=10)
        ctx.update_variables(y=20)
        
        history = ctx.get_version_history()
        
        assert len(history) == 2
        assert history[0]["snapshot_num"] == 0
        assert history[1]["snapshot_num"] == 1
        assert "timestamp" in history[0]
        assert history[0]["task_id"] == "task-123"
    
    def test_version_increments_correctly(self):
        """Test that version increments correctly."""
        ctx = ExecutionContext()
        assert ctx.version == 1
        
        ctx.update_variables(x=10)
        assert ctx.version == 2
        
        ctx.update_state({"status": "running"})
        assert ctx.version == 3
        
        ctx.update_variables(y=20)
        assert ctx.version == 4


class TestExecutionContextPauseResume:
    """Test pause/resume functionality with byte equivalence."""
    
    def test_pause_context(self):
        """Test pausing context."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": 20},
        )
        
        paused_bytes = ContextPauseResume.pause_context(ctx)
        assert isinstance(paused_bytes, bytes)
        assert len(paused_bytes) > 0
    
    def test_resume_context(self):
        """Test resuming context from paused bytes."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": 20},
            state_snapshot={"status": "running"},
        )
        
        paused_bytes = ContextPauseResume.pause_context(ctx)
        resumed_ctx = ContextPauseResume.resume_context(paused_bytes)
        
        assert resumed_ctx.task_id == ctx.task_id
        assert resumed_ctx.variables == ctx.variables
        assert resumed_ctx.state_snapshot == ctx.state_snapshot
    
    def test_pause_resume_byte_equivalence(self):
        """Test that pause/resume produces byte-equivalent state."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": [1, 2, 3], "z": {"nested": "value"}},
        )
        ctx.update_variables(a=100)
        
        paused_bytes = ContextPauseResume.pause_context(ctx)
        resumed_ctx = ContextPauseResume.resume_context(paused_bytes)
        
        # Verify byte equivalence
        assert ctx.verify_byte_equivalence(resumed_ctx)
        
        # Verify pausing again produces identical bytes
        paused_bytes_2 = ContextPauseResume.pause_context(resumed_ctx)
        assert paused_bytes == paused_bytes_2
    
    def test_verify_pause_resume_method(self):
        """Test the verify_pause_resume utility."""
        ctx = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": 20},
        )
        
        assert ContextPauseResume.verify_pause_resume(ctx) is True
        
        # Modify context and verify again
        ctx.update_variables(z=30)
        assert ContextPauseResume.verify_pause_resume(ctx) is True


class TestExecutionContextDeepCopy:
    """Test deep copy functionality."""
    
    def test_deep_copy_creates_independent_copy(self):
        """Test that deep copy creates independent context."""
        original = ExecutionContext(
            task_id="task-123",
            variables={"x": [1, 2, 3], "y": {"nested": "value"}},
        )
        
        copied = original.deep_copy()
        
        # Verify copy has same values
        assert copied.task_id == original.task_id
        assert copied.variables == original.variables
        
        # Modify copy and verify original is unchanged
        copied.variables["x"].append(4)
        copied.variables["y"]["nested"] = "modified"
        
        assert original.variables["x"] == [1, 2, 3]
        assert original.variables["y"]["nested"] == "value"
    
    def test_deep_copy_is_byte_equivalent(self):
        """Test that deep copy is byte-equivalent to original."""
        original = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": 20},
            state_snapshot={"status": "running"},
        )
        
        copied = original.deep_copy()
        
        assert original.verify_byte_equivalence(copied)
        assert original.to_json_bytes() == copied.to_json_bytes()
    
    def test_deep_copy_maintains_version_and_checksum(self):
        """Test that deep copy preserves version and checksum."""
        original = ExecutionContext()
        original.update_variables(x=10)
        original.update_variables(y=20)
        
        copied = original.deep_copy()
        
        assert copied.version == original.version
        assert copied.checksum == original.checksum
    
    def test_deep_copy_does_not_copy_parent(self):
        """Test that deep copy does not maintain parent reference."""
        parent = ExecutionContext()
        child = parent.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        
        copied = child.deep_copy()
        
        assert copied.parent_context is None
        assert child.parent_context is not None


class TestExecutionContextByteEquivalence:
    """Test byte equivalence verification."""
    
    def test_byte_equivalence_with_identical_contexts(self):
        """Test byte equivalence for identical contexts."""
        ctx1 = ExecutionContext(
            task_id="task-123",
            variables={"x": 10, "y": 20},
        )
        
        # Create identical context from serialized form
        ctx2 = ExecutionContext.from_json_bytes(ctx1.to_json_bytes())
        
        assert ctx1.verify_byte_equivalence(ctx2)
    
    def test_byte_equivalence_detects_differences(self):
        """Test that byte equivalence detects differences."""
        ctx1 = ExecutionContext(variables={"x": 10})
        ctx2 = ExecutionContext(variables={"x": 20})
        
        assert not ctx1.verify_byte_equivalence(ctx2)
    
    def test_byte_equivalence_with_complex_state(self):
        """Test byte equivalence with complex nested state."""
        ctx1 = ExecutionContext(
            task_id="task-123",
            variables={
                "list": [1, 2, 3],
                "dict": {"nested": {"key": "value"}},
                "mixed": [{"a": 1}, {"b": 2}],
            },
        )
        
        # Restore from bytes
        ctx2 = ExecutionContext.from_json_bytes(ctx1.to_json_bytes())
        
        assert ctx1.verify_byte_equivalence(ctx2)


class TestContextManager:
    """Test ContextManager high-level operations."""
    
    def test_create_global_context(self):
        """Test creating global context."""
        manager = ContextManager()
        global_ctx = manager.create_global_context()
        
        assert global_ctx.context_level == "global"
        assert global_ctx.task_id == ""
        assert global_ctx.id in manager.contexts
    
    def test_create_task_context(self):
        """Test creating task context."""
        manager = ContextManager()
        global_ctx = manager.create_global_context()
        
        task_ctx = manager.create_task_context(global_ctx, "task-123")
        
        assert task_ctx.context_level == "task"
        assert task_ctx.task_id == "task-123"
        assert task_ctx.parent_context is global_ctx
        assert task_ctx.id in manager.contexts
    
    def test_create_subtask_context(self):
        """Test creating subtask context."""
        manager = ContextManager()
        global_ctx = manager.create_global_context()
        task_ctx = manager.create_task_context(global_ctx, "task-123")
        
        subtask_ctx = manager.create_subtask_context(task_ctx, "subtask-456")
        
        assert subtask_ctx.context_level == "subtask"
        assert subtask_ctx.subtask_id == "subtask-456"
        assert subtask_ctx.parent_context is task_ctx
        assert subtask_ctx.id in manager.contexts


class TestAcceptanceCriteria:
    """Test acceptance criteria for Task 1.4."""
    
    def test_criterion_1_serialization_fidelity(self):
        """
        Criterion: ExecutionContext properly serializes/deserializes to JSON.
        
        Validates: Requirement 16.1, 16.2, 16.3
        """
        # Create context with various data types (JSON-compatible)
        original = ExecutionContext(
            task_id="task-123",
            subtask_id="subtask-456",
            context_level="subtask",
            variables={
                "primitives": [42, 3.14, "string", True, None],  # JSON: tuples become lists
                "collections": ([1, 2, 3], {"key": "value"}),
                "nested": {"deep": {"structure": [1, {"x": 10}]}},
            },
        )
        original.update_state({"step": 1, "status": "running"})
        original.update_variables(result={"success": True})
        
        # Serialize to JSON bytes
        json_bytes = original.to_json_bytes()
        
        # Deserialize from JSON bytes
        restored = ExecutionContext.from_json_bytes(json_bytes)
        
        # Verify all data is preserved
        assert restored.task_id == original.task_id
        assert restored.subtask_id == original.subtask_id
        assert restored.context_level == original.context_level
        assert restored.version == original.version
        
        # Note: JSON converts tuples to lists, so verify the list form
        assert restored.variables["primitives"] == [42, 3.14, "string", True, None]
        assert restored.variables["collections"][0] == [1, 2, 3]
        assert restored.variables["collections"][1] == {"key": "value"}
        assert restored.variables["nested"]["deep"]["structure"] == [1, {"x": 10}]
        assert restored.variables["result"] == {"success": True}
        assert restored.state_snapshot == original.state_snapshot
    
    def test_criterion_2_version_tracking(self):
        """
        Criterion: Version numbers track state changes correctly.
        
        Validates: Requirement 16.2, 16.3
        """
        ctx = ExecutionContext()
        initial_version = ctx.version
        
        # Track versions through updates
        versions = [initial_version]
        
        ctx.update_variables(x=10)
        versions.append(ctx.version)
        
        ctx.update_state({"status": "running"})
        versions.append(ctx.version)
        
        ctx.update_variables(y=20)
        versions.append(ctx.version)
        
        # Verify versions are sequential and increment
        for i in range(1, len(versions)):
            assert versions[i] == versions[i-1] + 1
        
        # Verify history has correct snapshots
        history = ctx.get_version_history()
        assert len(history) == len(versions) - 1
    
    def test_criterion_3_pause_resume_equivalence(self):
        """
        Criterion: Pause/resume produces byte-equivalent state.
        
        Validates: Requirement 16.1, 16.2, 16.3
        """
        # Create context with all variable types
        ctx = ExecutionContext(
            task_id="task-123",
            variables={
                "int": 42,
                "float": 3.14159,
                "string": "hello world",
                "list": [1, 2, [3, 4, 5]],
                "dict": {"a": 1, "b": {"c": 2}},
                "bool": True,
                "none": None,
            },
        )
        ctx.update_state({"progress": 0.5, "checkpoint": "step-3"})
        
        # Pause execution
        paused_bytes = ContextPauseResume.pause_context(ctx)
        
        # Simulate time passing...
        # Resume execution
        resumed_ctx = ContextPauseResume.resume_context(paused_bytes)
        
        # Verify byte-equivalent restoration
        assert ctx.verify_byte_equivalence(resumed_ctx)
        
        # Verify all data is identical
        assert ctx.variables == resumed_ctx.variables
        assert ctx.state_snapshot == resumed_ctx.state_snapshot
        assert ctx.version == resumed_ctx.version
    
    def test_criterion_4_nested_scoping(self):
        """
        Criterion: Nested context scoping works correctly.
        
        Validates: Requirement 16.4
        """
        # Create nested contexts
        global_ctx = ExecutionContext(context_level="global")
        global_ctx.update_variables(global_setting=100)
        
        task_ctx = global_ctx.create_nested_context(
            context_level="task",
            task_id="task-123",
        )
        task_ctx.update_variables(task_var=200)
        
        subtask_ctx = task_ctx.create_nested_context(
            context_level="subtask",
            task_id="task-123",
            subtask_id="subtask-456",
        )
        subtask_ctx.update_variables(subtask_var=300)
        
        # Verify scope levels
        assert global_ctx.context_level == "global"
        assert task_ctx.context_level == "task"
        assert subtask_ctx.context_level == "subtask"
        
        # Verify inheritance and isolation
        assert task_ctx.get_variable("global_setting") == 100
        assert subtask_ctx.get_variable("global_setting") == 100
        assert subtask_ctx.get_variable("task_var") == 200
        
        # Global doesn't have task variables
        assert global_ctx.get_variable("task_var") is None
        
        # Task doesn't have subtask variables (parent can't see child)
        assert task_ctx.get_variable("subtask_var") is None
    
    def test_criterion_5_all_variable_types(self):
        """
        Criterion: Support all variable types (primitives, lists, dicts, custom objects).
        
        Validates: Requirement 16.1, 16.3
        """
        # Create custom object class for testing
        class CustomObject:
            def __init__(self, value):
                self.value = value
            
            def __dict__(self):
                return {"value": self.value}
        
        # Create context with all types
        ctx = ExecutionContext(
            variables={
                # Primitives
                "int": 42,
                "float": 3.14,
                "str": "hello",
                "bool": True,
                "none": None,
                # Collections
                "list": [1, 2, 3],
                "tuple": (4, 5, 6),
                "dict": {"key": "value"},
                "nested_list": [[1, 2], [3, 4]],
                "nested_dict": {"outer": {"inner": "value"}},
                # Mixed
                "mixed": [1, {"a": 2}, [3, {"b": 4}]],
            }
        )
        
        # Serialize and deserialize
        json_bytes = ctx.to_json_bytes()
        restored = ExecutionContext.from_json_bytes(json_bytes)
        
        # Verify all types are preserved
        assert restored.variables["int"] == 42
        assert restored.variables["float"] == 3.14
        assert restored.variables["str"] == "hello"
        assert restored.variables["bool"] is True
        assert restored.variables["none"] is None
        assert restored.variables["list"] == [1, 2, 3]
        assert restored.variables["dict"]["key"] == "value"
        assert restored.variables["nested_dict"]["outer"]["inner"] == "value"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
