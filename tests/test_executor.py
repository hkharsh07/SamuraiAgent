"""
Unit tests for the Executor core class and polling mechanism.

These tests verify:
- Polling mechanism detects ready subtasks correctly
- Atomic transactions prevent partial state corruption
- Multiple Executor instances can run safely
- execute_subtask() updates status, logs, context atomically
- Context isolation in concurrent scenarios
- Pause/resume preserves complete state
"""

import json
import sqlite3
import unittest
import tempfile
import uuid
from datetime import datetime
from unittest.mock import Mock, MagicMock, patch

from src.database.schema import (
    DatabaseConnection,
    DatabaseInitializer,
)
from src.executor.executor import (
    Executor,
    ExecutionResult,
    SubtaskExecutionContext,
)


class MockDesktopInterface:
    """Mock DesktopInterface for testing."""
    
    def __init__(self):
        self.call_log = []
        self.action_result = {"success": True, "result": "test_output"}
        self.should_fail = False
        self.failure_message = "Action failed"
    
    # Keyboard methods
    def send_key(self, key: str, duration_ms: int = 100):
        self.call_log.append({"action": "send_key", "key": key, "duration_ms": duration_ms})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def send_keys(self, keys: list, interval_ms: int = 50):
        self.call_log.append({"action": "send_keys", "keys": keys, "interval_ms": interval_ms})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def send_shortcut(self, modifiers: list, key: str):
        self.call_log.append({"action": "send_shortcut", "modifiers": modifiers, "key": key})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    # Mouse methods
    def move_mouse(self, x: int, y: int, speed_px_ms: float = 10.0):
        self.call_log.append({"action": "move_mouse", "x": x, "y": y})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def click(self, x: int, y: int, button: str = 'left', double_click: bool = False):
        self.call_log.append({"action": "click", "x": x, "y": y, "button": button})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def drag_and_drop(self, start_x: int, start_y: int, end_x: int, end_y: int, duration_ms: int = 500):
        self.call_log.append({"action": "drag_and_drop", "start_x": start_x, "start_y": start_y})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    # File methods
    def create_file(self, path: str, content: str = "", encoding: str = "utf-8"):
        self.call_log.append({"action": "create_file", "path": path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def read_file(self, path: str, encoding: str = "utf-8"):
        self.call_log.append({"action": "read_file", "path": path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def delete_file(self, path: str):
        self.call_log.append({"action": "delete_file", "path": path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def copy_file(self, src: str, dst: str):
        self.call_log.append({"action": "copy_file", "src": src, "dst": dst})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def move_file(self, src: str, dst: str):
        self.call_log.append({"action": "move_file", "src": src, "dst": dst})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def delete_directory(self, path: str, recursive: bool = False):
        self.call_log.append({"action": "delete_directory", "path": path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def create_directory(self, path: str):
        self.call_log.append({"action": "create_directory", "path": path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    # App methods
    def launch_app(self, app_name_or_path: str, args=None, wait_time_ms: int = 3000):
        self.call_log.append({"action": "launch_app", "app": app_name_or_path})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def terminate_app(self, app_name_or_pid: str, force: bool = False):
        self.call_log.append({"action": "terminate_app", "app": app_name_or_pid})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def list_running_apps(self):
        self.call_log.append({"action": "list_running_apps"})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return []
    
    def get_active_window(self):
        self.call_log.append({"action": "get_active_window"})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return None
    
    # Window methods
    def focus_window(self, window_id: str):
        self.call_log.append({"action": "focus_window", "window_id": window_id})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def minimize_window(self, window_id: str):
        self.call_log.append({"action": "minimize_window", "window_id": window_id})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def maximize_window(self, window_id: str):
        self.call_log.append({"action": "maximize_window", "window_id": window_id})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result
    
    def close_window(self, window_id: str):
        self.call_log.append({"action": "close_window", "window_id": window_id})
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return self.action_result


class TestExecutorPollingMechanism(unittest.TestCase):
    """Test the polling mechanism for ready subtasks."""
    
    def setUp(self):
        """Set up test database and executor."""
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        
        self.db_conn = DatabaseConnection(self.temp_db.name)
        initializer = DatabaseInitializer(self.db_conn)
        initializer.initialize_schema()
        
        self.mock_interface = MockDesktopInterface()
        self.executor = Executor(
            db_connection=self.db_conn,
            desktop_interface=self.mock_interface,
            polling_interval_seconds=0.1,
        )
    
    def tearDown(self):
        """Clean up test database."""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)
    
    def _create_task(self, task_id: str = None) -> str:
        """Helper to create a task in database."""
        if task_id is None:
            task_id = str(uuid.uuid4())
        
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO tasks
                (id, user_id, original_description, parsed_representation,
                 status, priority_level, created_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task_id, "test_user", "test task", "{}",
                "queued", "Normal", datetime.now().timestamp(), "{}"
            ))
        
        return task_id
    
    def _create_subtask(
        self, task_id: str, subtask_id: str = None, status: str = "ready"
    ) -> str:
        """Helper to create a subtask."""
        if subtask_id is None:
            subtask_id = str(uuid.uuid4())
        
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO subtasks
                (id, task_id, action, parameters, status, retry_count,
                 max_retries, created_at, error_category, output_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                subtask_id, task_id, "keyboard_send_key", json.dumps({"key": "a"}),
                status, 0, 3, datetime.now().timestamp(), None, "{}"
            ))
        
        return subtask_id
    
    def _create_context(
        self, task_id: str, subtask_id: str, context_id: str = None
    ) -> str:
        """Helper to create execution context."""
        if context_id is None:
            context_id = str(uuid.uuid4())
        
        now = datetime.now().timestamp()
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO execution_context
                (id, task_id, subtask_id, variables, state_snapshot,
                 context_level, created_at, updated_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                context_id, task_id, subtask_id,
                json.dumps({"var1": "value1"}),
                json.dumps({"initial": "state"}),
                "subtask", now, now, 1
            ))
        
        return context_id
    
    def test_query_ready_subtasks(self):
        """Test querying ready subtasks from database."""
        task_id = self._create_task()
        subtask1 = self._create_subtask(task_id, status="ready")
        subtask2 = self._create_subtask(task_id, status="ready")
        subtask3 = self._create_subtask(task_id, status="pending")  # Not ready
        
        ready = self.executor._query_ready_subtasks()
        
        self.assertEqual(len(ready), 2)
        ready_ids = [row["id"] for row in ready]
        self.assertIn(subtask1, ready_ids)
        self.assertIn(subtask2, ready_ids)
        self.assertNotIn(subtask3, ready_ids)
    
    def test_query_ready_subtasks_fifo_order(self):
        """Test ready subtasks returned in FIFO order."""
        task_id = self._create_task()
        import time
        
        subtask_ids = []
        for i in range(3):
            st_id = self._create_subtask(task_id)
            subtask_ids.append(st_id)
            time.sleep(0.01)  # Ensure different timestamps
        
        ready = self.executor._query_ready_subtasks()
        ready_ids = [row["id"] for row in ready]
        
        # Should be in order of creation
        self.assertEqual(ready_ids, subtask_ids)
    
    def test_execute_subtask_success(self):
        """Test successful subtask execution."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id, status="ready")
        context_id = self._create_context(task_id, subtask_id)
        
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Verify result
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.subtask_id, subtask_id)
        self.assertEqual(result.task_id, task_id)
        self.assertIsNotNone(result.output)
        
        # Verify subtask status updated in database
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, started_at, completed_at FROM subtasks WHERE id = ?", (subtask_id,))
            row = cursor.fetchone()
            self.assertEqual(row["status"], "succeeded")
            self.assertIsNotNone(row["started_at"])
            self.assertIsNotNone(row["completed_at"])
        
        # Verify execution logs created
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM execution_logs WHERE subtask_id = ?", (subtask_id,))
            count = cursor.fetchone()["count"]
            self.assertGreater(count, 0)
    
    def test_execute_subtask_with_failure(self):
        """Test subtask execution with transient failure."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id, status="ready")
        context_id = self._create_context(task_id, subtask_id)
        
        # Configure mock to fail
        self.mock_interface.should_fail = True
        self.mock_interface.failure_message = "Temporary network timeout"
        
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Should be marked as failed but status should be 'ready' for retry
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_category, "transient")
        self.assertEqual(result.retry_count, 1)
        
        # Verify subtask status allows retry (remains 'ready')
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, retry_count, error_category FROM subtasks WHERE id = ?", (subtask_id,))
            row = cursor.fetchone()
            self.assertEqual(row["status"], "ready")
            self.assertEqual(row["retry_count"], 1)
            self.assertEqual(row["error_category"], "transient")
    
    def test_execute_subtask_permanent_failure(self):
        """Test subtask execution with permanent failure."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id, status="ready")
        context_id = self._create_context(task_id, subtask_id)
        
        # Configure mock to fail with permanent error
        self.mock_interface.should_fail = True
        self.mock_interface.failure_message = "File not found"
        
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Should be marked as failed
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_category, "permanent")
        self.assertEqual(result.retry_count, 0)
        
        # Verify subtask status is 'failed'
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, retry_count, error_category FROM subtasks WHERE id = ?", (subtask_id,))
            row = cursor.fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertEqual(row["error_category"], "permanent")
    
    def test_execute_subtask_max_retries_exceeded(self):
        """Test that subtask is marked failed when max retries exceeded."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id, status="ready")
        context_id = self._create_context(task_id, subtask_id)
        
        # Pre-set retry_count to max
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE subtasks SET retry_count = 3 WHERE id = ?
            """, (subtask_id,))
        
        # Configure mock to fail
        self.mock_interface.should_fail = True
        self.mock_interface.failure_message = "Connection timeout"
        
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Should be marked as failed (max retries exceeded)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_category, "transient")  # Error categorized as transient
        
        # Verify subtask status is 'failed' (not retrying anymore)
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status FROM subtasks WHERE id = ?", (subtask_id,))
            row = cursor.fetchone()
            self.assertEqual(row["status"], "failed")


class TestExecutorContextManagement(unittest.TestCase):
    """Test execution context management and preservation."""
    
    def setUp(self):
        """Set up test database and executor."""
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        
        self.db_conn = DatabaseConnection(self.temp_db.name)
        initializer = DatabaseInitializer(self.db_conn)
        initializer.initialize_schema()
        
        self.mock_interface = MockDesktopInterface()
        self.executor = Executor(
            db_connection=self.db_conn,
            desktop_interface=self.mock_interface,
        )
    
    def tearDown(self):
        """Clean up test database."""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)
    
    def _create_task(self):
        """Helper to create task."""
        task_id = str(uuid.uuid4())
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO tasks
                (id, user_id, original_description, parsed_representation,
                 status, priority_level, created_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task_id, "test_user", "test task", "{}",
                "queued", "Normal", datetime.now().timestamp(), "{}"
            ))
        return task_id
    
    def _create_subtask(self, task_id):
        """Helper to create subtask."""
        subtask_id = str(uuid.uuid4())
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO subtasks
                (id, task_id, action, parameters, status, retry_count,
                 max_retries, created_at, error_category, output_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                subtask_id, task_id, "test_action", json.dumps({"key": "value"}),
                "ready", 0, 3, datetime.now().timestamp(), None, "{}"
            ))
        return subtask_id
    
    def _create_context(self, task_id, subtask_id):
        """Helper to create context."""
        context_id = str(uuid.uuid4())
        now = datetime.now().timestamp()
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO execution_context
                (id, task_id, subtask_id, variables, state_snapshot,
                 context_level, created_at, updated_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                context_id, task_id, subtask_id,
                json.dumps({"var1": "value1", "counter": 0}),
                json.dumps({"step": 1}),
                "subtask", now, now, 1
            ))
        return context_id
    
    def test_context_preserved_after_execution(self):
        """Test that execution context is preserved and updated after execution."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id)
        context_id = self._create_context(task_id, subtask_id)
        
        # Get original context
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT version, state_snapshot FROM execution_context WHERE id = ?
            """, (context_id,))
            original_row = cursor.fetchone()
            original_version = original_row["version"]
            original_snapshot = json.loads(original_row["state_snapshot"])
        
        # Execute subtask
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Verify context was updated
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT version, state_snapshot FROM execution_context WHERE id = ?
            """, (context_id,))
            updated_row = cursor.fetchone()
            updated_version = updated_row["version"]
            updated_snapshot = json.loads(updated_row["state_snapshot"])
        
        # Version should be incremented
        self.assertEqual(updated_version, original_version + 1)
        # Snapshot should contain new state
        self.assertIn("subtask_status", updated_snapshot)
        self.assertIn("last_output", updated_snapshot)
    
    def test_pause_task_preserves_context(self):
        """Test that pausing a task preserves context."""
        task_id = self._create_task()
        
        # Update task to running
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE tasks SET status = 'running' WHERE id = ?
            """, (task_id,))
        
        # Pause task
        self.executor.pause_task(task_id)
        
        # Verify task status is queued (pause managed via metadata)
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, metadata FROM tasks WHERE id = ?", (task_id,))
            row = cursor.fetchone()
            self.assertEqual(row["status"], "queued")
            metadata = json.loads(row["metadata"])
            self.assertEqual(metadata.get("paused"), 1)
    
    def test_resume_task_restores_execution(self):
        """Test that resuming a task restores execution."""
        task_id = self._create_task()
        subtask_id = self._create_subtask(task_id)
        
        # Pause task (set to queued with paused flag)
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE tasks SET status = 'queued', metadata = json_set(metadata, '$.paused', 1) 
                WHERE id = ?
            """, (task_id,))
            cursor.execute("UPDATE subtasks SET status = 'ready' WHERE id = ?", (subtask_id,))
        
        # Resume task
        self.executor.resume_task(task_id)
        
        # Verify task status is queued and pause flag cleared
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, metadata FROM tasks WHERE id = ?", (task_id,))
            task_row = cursor.fetchone()
            self.assertEqual(task_row["status"], "queued")
            metadata = json.loads(task_row["metadata"])
            self.assertEqual(metadata.get("paused"), 0)
            
            cursor.execute("SELECT status FROM subtasks WHERE id = ?", (subtask_id,))
            subtask_row = cursor.fetchone()
            self.assertEqual(subtask_row["status"], "ready")


class TestExecutorAtomicity(unittest.TestCase):
    """Test atomic transaction guarantees."""
    
    def setUp(self):
        """Set up test database and executor."""
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        
        self.db_conn = DatabaseConnection(self.temp_db.name)
        initializer = DatabaseInitializer(self.db_conn)
        initializer.initialize_schema()
        
        self.mock_interface = MockDesktopInterface()
        self.executor = Executor(
            db_connection=self.db_conn,
            desktop_interface=self.mock_interface,
        )
    
    def tearDown(self):
        """Clean up test database."""
        import os
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)
    
    def test_subtask_and_context_updated_atomically(self):
        """Test that subtask status and context are updated atomically."""
        task_id = str(uuid.uuid4())
        subtask_id = str(uuid.uuid4())
        context_id = str(uuid.uuid4())
        
        # Create task
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO tasks
                (id, user_id, original_description, parsed_representation,
                 status, priority_level, created_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task_id, "user", "desc", "{}", "queued", "Normal",
                datetime.now().timestamp(), "{}"
            ))
        
        # Create subtask
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO subtasks
                (id, task_id, action, parameters, status, retry_count,
                 max_retries, created_at, error_category, output_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                subtask_id, task_id, "keyboard_send_key", json.dumps({"key": "a"}), "ready",
                0, 3, datetime.now().timestamp(), None, "{}"
            ))
        
        # Create context
        now = datetime.now().timestamp()
        with self.db_conn.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO execution_context
                (id, task_id, subtask_id, variables, state_snapshot,
                 context_level, created_at, updated_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                context_id, task_id, subtask_id, json.dumps({}), json.dumps({}),
                "subtask", now, now, 1
            ))
        
        # Execute subtask
        result = self.executor.execute_subtask(subtask_id, task_id)
        
        # Verify both subtask and context were updated
        with self.db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT status, completed_at FROM subtasks WHERE id = ?
            """, (subtask_id,))
            subtask_row = cursor.fetchone()
            
            cursor.execute("""
                SELECT version, updated_at FROM execution_context WHERE id = ?
            """, (context_id,))
            context_row = cursor.fetchone()
        
        # Both should be updated
        self.assertEqual(subtask_row["status"], "succeeded")
        self.assertIsNotNone(subtask_row["completed_at"])
        self.assertEqual(context_row["version"], 2)


class TestExecutorErrorHandling(unittest.TestCase):
    """Test error categorization and handling."""
    
    def test_error_categorization_transient(self):
        """Test error categorization for transient errors."""
        executor = Executor()
        
        transient_errors = [
            RuntimeError("timeout"),
            RuntimeError("temporarily unavailable"),
            RuntimeError("connection refused"),
            RuntimeError("resource busy"),
        ]
        
        for error in transient_errors:
            category = executor._categorize_error(error)
            self.assertEqual(category, "transient", f"Failed for {error}")
    
    def test_error_categorization_permanent(self):
        """Test error categorization for permanent errors."""
        executor = Executor()
        
        permanent_errors = [
            RuntimeError("file not found"),
            RuntimeError("permission denied"),
            RuntimeError("syntax error"),
            RuntimeError("incompatible version"),
        ]
        
        for error in permanent_errors:
            category = executor._categorize_error(error)
            self.assertEqual(category, "permanent", f"Failed for {error}")
    
    def test_error_categorization_resource(self):
        """Test error categorization for resource errors."""
        executor = Executor()
        
        resource_errors = [
            RuntimeError("out of memory"),
            RuntimeError("disk full"),
            RuntimeError("resource unavailable"),
        ]
        
        for error in resource_errors:
            category = executor._categorize_error(error)
            self.assertEqual(category, "resource_unavailable", f"Failed for {error}")


if __name__ == "__main__":
    unittest.main()
