"""
Comprehensive tests for enhanced transaction manager with connection pooling,
retry logic, and concurrent access patterns.
"""

import sqlite3
import tempfile
import os
import pytest
import threading
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.database.transaction_manager import (
    EnhancedTransactionManager,
    ConnectionPool,
    LockManager,
    RetryConfig,
    QueryBuilder,
)
from src.database.schema import initialize_database, DatabaseConnection


@pytest.fixture
def temp_db_path():
    """Create a temporary database path."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_enhanced_agent.db")
        yield db_path


@pytest.fixture
def db_with_schema(temp_db_path):
    """Initialize database with schema."""
    db_conn = initialize_database(temp_db_path)
    yield temp_db_path
    db_conn.close() if hasattr(db_conn, 'close') else None


@pytest.fixture
def tm(db_with_schema):
    """Create enhanced transaction manager."""
    manager = EnhancedTransactionManager(db_with_schema, pool_size=5)
    yield manager
    manager.close()


class TestConnectionPool:
    """Tests for connection pooling."""
    
    def test_pool_creation(self, temp_db_path):
        """Test connection pool initialization."""
        pool = ConnectionPool(temp_db_path, pool_size=5)
        assert pool.pool_size == 5
        pool.close_all()
    
    def test_pool_get_connection(self, temp_db_path):
        """Test getting connection from pool."""
        pool = ConnectionPool(temp_db_path, pool_size=2)
        
        with pool.get_connection() as conn:
            assert conn is not None
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            result = cursor.fetchone()
            assert result[0] == 1
        
        pool.close_all()
    
    def test_pool_connection_sequential_reuse(self, temp_db_path):
        """Test that semaphore allows sequential reuse."""
        pool = ConnectionPool(temp_db_path, pool_size=1)
        
        # Get first connection
        with pool.get_connection() as conn1:
            assert conn1 is not None
        
        # Get second connection - should work after first is released
        with pool.get_connection() as conn2:
            assert conn2 is not None
        
        pool.close_all()
    
    def test_pool_concurrent_access(self, temp_db_path):
        """Test multiple threads accessing pool concurrently."""
        pool = ConnectionPool(temp_db_path, pool_size=3)
        results = []
        errors = []
        
        def thread_work(thread_id):
            try:
                with pool.get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT ?", (thread_id,))
                    result = cursor.fetchone()
                    results.append((thread_id, result[0]))
            except Exception as e:
                errors.append((thread_id, str(e)))
        
        # Create 5 threads accessing pool of size 3
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(thread_work, i) for i in range(5)]
            for future in as_completed(futures):
                future.result()
        
        assert len(errors) == 0, f"Errors: {errors}"
        assert len(results) == 5
        pool.close_all()
    
    def test_pool_timeout_on_exhaustion(self, temp_db_path):
        """Test timeout when pool is exhausted."""
        pool = ConnectionPool(temp_db_path, pool_size=1)
        
        # Hold one connection
        with pool.get_connection() as conn1:
            # Try to get another - should timeout
            with pytest.raises(TimeoutError):
                with pool.get_connection(timeout_sec=0.1) as conn2:
                    pass
        
        pool.close_all()
    
    def test_pool_stats(self, temp_db_path):
        """Test pool statistics tracking."""
        pool = ConnectionPool(temp_db_path, pool_size=3)
        
        stats = pool.get_stats()
        assert stats["pool_size"] == 3
        assert stats["active_connections"] == 0
        assert stats["total_created"] == 0
        
        with pool.get_connection():
            stats = pool.get_stats()
            assert stats["active_connections"] == 1
        
        stats = pool.get_stats()
        assert stats["active_connections"] == 0
        
        pool.close_all()


class TestLockManager:
    """Tests for pessimistic locking."""
    
    def test_lock_acquisition(self):
        """Test acquiring a lock."""
        lm = LockManager()
        acquired = lm.acquire_lock("subtasks", "sub1", timeout_sec=1.0)
        assert acquired
        lm.release_lock("subtasks", "sub1")
    
    def test_lock_exclusive(self):
        """Test that locks are exclusive."""
        lm = LockManager()
        
        acquired1 = lm.acquire_lock("subtasks", "sub1", timeout_sec=0.1)
        assert acquired1
        
        # Try to acquire same lock - should timeout
        acquired2 = lm.acquire_lock("subtasks", "sub1", timeout_sec=0.1)
        assert not acquired2
        
        lm.release_lock("subtasks", "sub1")
    
    def test_lock_context_manager(self):
        """Test lock context manager."""
        lm = LockManager()
        
        with lm.locked("subtasks", "sub1", timeout_sec=1.0):
            # Lock is held here
            pass
        
        # Lock should be released
        acquired = lm.acquire_lock("subtasks", "sub1", timeout_sec=0.1)
        assert acquired
        lm.release_lock("subtasks", "sub1")
    
    def test_lock_context_manager_on_error(self):
        """Test lock is released even on error."""
        lm = LockManager()
        
        try:
            with lm.locked("subtasks", "sub1", timeout_sec=1.0):
                raise ValueError("Test error")
        except ValueError:
            pass
        
        # Lock should still be released
        acquired = lm.acquire_lock("subtasks", "sub1", timeout_sec=0.1)
        assert acquired
        lm.release_lock("subtasks", "sub1")
    
    def test_lock_timeout_error(self):
        """Test timeout raises error in context manager."""
        lm = LockManager()
        
        lm.acquire_lock("subtasks", "sub1", timeout_sec=1.0)
        
        with pytest.raises(TimeoutError):
            with lm.locked("subtasks", "sub1", timeout_sec=0.1):
                pass
        
        lm.release_lock("subtasks", "sub1")
    
    def test_lock_different_records_independent(self):
        """Test locks on different records are independent."""
        lm = LockManager()
        
        acquired1 = lm.acquire_lock("subtasks", "sub1", timeout_sec=1.0)
        assert acquired1
        
        # Should be able to lock different record
        acquired2 = lm.acquire_lock("subtasks", "sub2", timeout_sec=1.0)
        assert acquired2
        
        lm.release_lock("subtasks", "sub1")
        lm.release_lock("subtasks", "sub2")
    
    def test_lock_status(self):
        """Test lock status tracking."""
        lm = LockManager()
        
        status = lm.get_lock_status()
        assert status["active_locks"] == 0
        
        lm.acquire_lock("subtasks", "sub1", timeout_sec=1.0)
        status = lm.get_lock_status()
        assert status["active_locks"] == 1
        assert "subtasks.sub1" in status["locked_records"]
        
        lm.release_lock("subtasks", "sub1")


class TestQueryBuilder:
    """Tests for query building utilities."""
    
    def test_select_tasks_no_filters(self):
        """Test SELECT tasks with no filters."""
        query, params = QueryBuilder.select_tasks()
        assert "SELECT * FROM tasks" in query
        assert "priority_level DESC" in query
        assert len(params) == 0
    
    def test_select_tasks_with_status_filter(self):
        """Test SELECT tasks with status filter."""
        query, params = QueryBuilder.select_tasks({"status": "completed"})
        assert "status = ?" in query
        assert params == ("completed",)
    
    def test_select_tasks_with_multiple_filters(self):
        """Test SELECT tasks with multiple filters."""
        filters = {
            "status": "running",
            "priority_level": "High",
            "user_id": "user123"
        }
        query, params = QueryBuilder.select_tasks(filters)
        assert "status = ?" in query
        assert "priority_level = ?" in query
        assert "user_id = ?" in query
        assert len(params) == 3
    
    def test_update_subtask_status_basic(self):
        """Test UPDATE subtask status."""
        query, params = QueryBuilder.update_subtask_status("sub1", "succeeded")
        assert "UPDATE subtasks" in query
        assert "status = ?" in query
        assert params[0] == "succeeded"
        assert params[-1] == "sub1"  # Last param is subtask_id
    
    def test_update_subtask_status_with_error(self):
        """Test UPDATE subtask status with error info."""
        query, params = QueryBuilder.update_subtask_status(
            "sub1", "failed",
            error_message="File not found",
            error_category="permanent"
        )
        assert "error_message = ?" in query
        assert "error_category = ?" in query
        assert "File not found" in params
        assert "permanent" in params
    
    def test_increment_retry_count(self):
        """Test UPDATE to increment retry count."""
        query, params = QueryBuilder.increment_retry_count("sub1")
        assert "retry_count = retry_count + 1" in query
        assert params == ("sub1",)
    
    def test_select_execution_logs(self):
        """Test SELECT execution logs."""
        query, params = QueryBuilder.select_execution_logs("task1")
        assert "SELECT * FROM execution_logs" in query
        assert "task_id = ?" in query
        assert params == ("task1",)
    
    def test_select_execution_logs_with_level(self):
        """Test SELECT execution logs with level filter."""
        query, params = QueryBuilder.select_execution_logs("task1", "ERROR")
        assert "log_level = ?" in query
        assert "ERROR" in params


class TestEnhancedTransactionManager:
    """Tests for enhanced transaction manager."""
    
    def test_execute_atomic_success(self, tm):
        """Test atomic operation execution on success."""
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
            return "inserted"
        
        result = tm.execute_atomic(insert_task)
        assert result == "inserted"
        
        # Verify data persists
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert len(rows) == 1
    
    def test_execute_atomic_failure_rollback(self, tm):
        """Test atomic operation rollback on failure."""
        def failing_insert(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task2", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
            raise ValueError("Test error")
        
        with pytest.raises(ValueError):
            tm.execute_atomic(failing_insert)
        
        # Verify data was rolled back
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task2",))
        assert len(rows) == 0
    
    def test_read_query(self, tm):
        """Test read query execution."""
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_atomic(insert_task)
        
        rows = tm.read_query("SELECT * FROM tasks")
        assert len(rows) >= 1
        assert rows[0]["id"] == "task1"
    
    def test_read_one(self, tm):
        """Test read_one operation."""
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_atomic(insert_task)
        
        row = tm.read_one("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert row is not None
        assert row["id"] == "task1"
    
    def test_execute_with_lock(self, tm):
        """Test executing operation with lock."""
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_with_lock("tasks", "task1", insert_task)
        
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert len(rows) == 1
    
    def test_write_execution_log(self, tm):
        """Test writing execution log."""
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_atomic(insert_task)
        
        # Insert a subtask first
        def insert_subtask(cursor):
            cursor.execute(
                "INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("sub1", "task1", "action", '{}', "ready", 0, 3,
                 datetime.now().timestamp(), None, None, None, None, None)
            )
        
        tm.execute_atomic(insert_subtask)
        
        tm.write_execution_log(
            "task1", "INFO", "Executor", "subtask_start",
            "Starting subtask execution",
            subtask_id="sub1"
        )
        
        logs = tm.read_query("SELECT * FROM execution_logs WHERE task_id = ?", ("task1",))
        assert len(logs) >= 1
        assert logs[0]["log_level"] == "INFO"
    
    def test_get_pool_stats(self, tm):
        """Test getting pool statistics."""
        stats = tm.get_pool_stats()
        assert "connection_pool" in stats
        assert "locks" in stats
        assert stats["connection_pool"]["pool_size"] == 5


class TestConcurrentAccess:
    """Tests for concurrent access patterns."""
    
    def test_concurrent_reads(self, tm):
        """Test multiple threads reading concurrently."""
        # Insert test data
        def insert_tasks(cursor):
            for i in range(5):
                cursor.execute(
                    "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"task{i}", "user1", f"Task {i}", '{}', "accepted", "Normal",
                     datetime.now().timestamp(), None, None, None, None)
                )
        
        tm.execute_atomic(insert_tasks)
        
        results = []
        errors = []
        
        def thread_read(thread_id):
            try:
                rows = tm.read_query("SELECT COUNT(*) as count FROM tasks")
                results.append((thread_id, rows[0]["count"]))
            except Exception as e:
                errors.append((thread_id, str(e)))
        
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(thread_read, i) for i in range(5)]
            for future in as_completed(futures):
                future.result()
        
        assert len(errors) == 0
        assert len(results) == 5
        assert all(count >= 5 for _, count in results)
    
    def test_concurrent_writes_with_locking(self, tm):
        """Test concurrent writes with pessimistic locking."""
        # Insert initial task
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_atomic(insert_task)
        
        results = []
        errors = []
        
        def thread_update(thread_id):
            try:
                def update_op(cursor):
                    # Simulate some work
                    time.sleep(0.01)
                    cursor.execute(
                        "UPDATE tasks SET result_summary = ? WHERE id = ?",
                        (f"result_{thread_id}", "task1")
                    )
                    return thread_id
                
                result = tm.execute_with_lock("tasks", "task1", update_op)
                results.append(result)
            except Exception as e:
                errors.append((thread_id, str(e)))
        
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(thread_update, i) for i in range(3)]
            for future in as_completed(futures):
                future.result()
        
        assert len(errors) == 0
        assert len(results) == 3
        
        # Verify final state - one of the results should be set
        row = tm.read_one("SELECT result_summary FROM tasks WHERE id = ?", ("task1",))
        assert row["result_summary"] is not None
    
    def test_concurrent_subtask_execution_simulation(self, tm):
        """Test simulated concurrent subtask execution."""
        # Insert task and subtasks
        def setup_tasks(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "running", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
            
            for i in range(5):
                cursor.execute(
                    "INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (f"sub{i}", "task1", f"action{i}", '{}', "ready", 0, 3,
                     datetime.now().timestamp(), None, None, None, None, None)
                )
        
        tm.execute_atomic(setup_tasks)
        
        executed = []
        errors = []
        
        def execute_subtask(subtask_id):
            try:
                def exec_op(cursor):
                    # Lock and update subtask
                    cursor.execute(
                        "UPDATE subtasks SET status = ? WHERE id = ?",
                        ("running", subtask_id)
                    )
                    time.sleep(0.01)  # Simulate work
                    cursor.execute(
                        "UPDATE subtasks SET status = ? WHERE id = ?",
                        ("succeeded", subtask_id)
                    )
                    return subtask_id
                
                result = tm.execute_with_lock("subtasks", subtask_id, exec_op)
                executed.append(result)
            except Exception as e:
                errors.append((subtask_id, str(e)))
        
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(execute_subtask, f"sub{i}") for i in range(5)]
            for future in as_completed(futures):
                future.result()
        
        assert len(errors) == 0
        assert len(executed) == 5
        
        # Verify all subtasks succeeded
        rows = tm.read_query("SELECT status FROM subtasks WHERE task_id = ?", ("task1",))
        statuses = [row["status"] for row in rows]
        assert all(s == "succeeded" for s in statuses)
    
    def test_retry_on_transient_failure(self, tm):
        """Test automatic retry on transient connection failures."""
        attempt_count = {"count": 0}
        
        def operation_with_retry(cursor):
            attempt_count["count"] += 1
            if attempt_count["count"] < 2:
                # Simulate transient error by rolling back transaction
                raise sqlite3.OperationalError("database is locked")
            
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
            return "success"
        
        # This should retry and succeed
        result = tm.execute_atomic(operation_with_retry)
        assert result == "success"
        assert attempt_count["count"] == 2
        
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert len(rows) == 1
    
    def test_atomic_transactions_all_or_nothing(self, tm):
        """Test atomic transactions follow all-or-nothing semantics."""
        def multi_insert_with_failure(cursor):
            # Insert first subtask
            cursor.execute(
                "INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("sub1", "task1", "action1", '{}', "ready", 0, 3,
                 datetime.now().timestamp(), None, None, None, None, None)
            )
            
            # Insert second subtask
            cursor.execute(
                "INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("sub2", "task1", "action2", '{}', "ready", 0, 3,
                 datetime.now().timestamp(), None, None, None, None, None)
            )
            
            # Fail - should rollback both inserts
            raise ValueError("Simulated failure")
        
        # Must have a task first for foreign key
        def insert_task(cursor):
            cursor.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("task1", "user1", "Test", '{}', "accepted", "Normal",
                 datetime.now().timestamp(), None, None, None, None)
            )
        
        tm.execute_atomic(insert_task)
        
        with pytest.raises(ValueError):
            tm.execute_atomic(multi_insert_with_failure)
        
        # Verify neither subtask was created
        rows = tm.read_query("SELECT * FROM subtasks WHERE task_id = ?", ("task1",))
        assert len(rows) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
