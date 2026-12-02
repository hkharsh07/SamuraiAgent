"""Tests for database schema and initialization."""

import sqlite3
import tempfile
import os
from pathlib import Path
import pytest
from datetime import datetime

# Add src to path
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.database.schema import (
    DatabaseConnection,
    DatabaseInitializer,
    DatabaseSchema,
    TransactionManager,
    initialize_database,
)


@pytest.fixture
def temp_db_path():
    """Create a temporary database path."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_desktop_agent.db")
        yield db_path
        # Cleanup happens automatically with tempfile context manager


@pytest.fixture
def db_connection(temp_db_path):
    """Create a database connection with initialized schema."""
    conn = initialize_database(temp_db_path)
    yield conn
    # Cleanup
    if os.path.exists(temp_db_path):
        os.remove(temp_db_path)


class TestDatabaseConnection:
    """Tests for DatabaseConnection class."""
    
    def test_connection_creation(self, temp_db_path):
        """Test basic connection creation."""
        db_conn = DatabaseConnection(temp_db_path)
        conn = db_conn.get_connection()
        assert conn is not None
        conn.close()
    
    def test_foreign_keys_enabled(self, temp_db_path):
        """Test that foreign keys are enabled on connection."""
        db_conn = DatabaseConnection(temp_db_path)
        conn = db_conn.get_connection()
        cursor = conn.cursor()
        cursor.execute("PRAGMA foreign_keys")
        result = cursor.fetchone()
        assert result[0] == 1  # 1 means enabled
        conn.close()
    
    def test_row_factory_set(self, temp_db_path):
        """Test that row factory is set to sqlite3.Row."""
        db_conn = DatabaseConnection(temp_db_path)
        conn = db_conn.get_connection()
        assert conn.row_factory == sqlite3.Row
        conn.close()
    
    def test_db_directory_creation(self, temp_db_path):
        """Test that database directory is created if it doesn't exist."""
        nested_path = os.path.join(os.path.dirname(temp_db_path), "db", "nested", "test.db")
        db_conn = DatabaseConnection(nested_path)
        # Directory should be created
        assert os.path.exists(os.path.dirname(nested_path))
    
    def test_transaction_context_manager_success(self, temp_db_path, db_connection):
        """Test transaction context manager commits on success."""
        with db_connection.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
        
        # Verify data persists after transaction
        with db_connection.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM tasks WHERE id = ?", ("task1",))
            result = cursor.fetchone()
            assert result is not None
            assert result["id"] == "task1"
    
    def test_transaction_context_manager_rollback(self, temp_db_path, db_connection):
        """Test transaction context manager rolls back on exception."""
        try:
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ("task2", "user1", "Test task", '{}', "accepted", "Normal",
                              datetime.now().timestamp(), None, None, None, None))
                raise ValueError("Test error")
        except ValueError:
            pass
        
        # Verify data was not persisted
        with db_connection.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM tasks WHERE id = ?", ("task2",))
            result = cursor.fetchone()
            assert result is None
    
    def test_read_connection_context_manager(self, temp_db_path, db_connection):
        """Test read-only connection context manager."""
        with db_connection.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM tasks")
            result = cursor.fetchone()
            assert result["count"] == 0


class TestDatabaseSchema:
    """Tests for DatabaseSchema class."""
    
    def test_all_tables_defined(self):
        """Test that all required tables are defined."""
        required_tables = {
            "tasks", "subtasks", "subtask_dependencies", "execution_context",
            "execution_logs", "desktop_state_snapshots", "state_change_events",
            "retry_strategies"
        }
        assert set(DatabaseSchema.TABLES.keys()) == required_tables
    
    def test_all_indexes_defined(self):
        """Test that indexes are defined."""
        assert len(DatabaseSchema.INDEXES) > 0
        # Verify all index names are unique
        assert len(DatabaseSchema.INDEXES) == len(set(DatabaseSchema.INDEXES.keys()))
    
    def test_table_ddl_valid_sql(self, db_connection):
        """Test that all table DDL statements are valid SQL."""
        # If schema initialized successfully, all DDL is valid
        with db_connection.read_connection() as conn:
            cursor = conn.cursor()
            # Query sqlite_master to verify tables exist
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            required_tables = set(DatabaseSchema.TABLES.keys())
            assert required_tables.issubset(tables)


class TestDatabaseInitializer:
    """Tests for DatabaseInitializer class."""
    
    def test_schema_initialization(self, temp_db_path):
        """Test that schema is properly initialized."""
        db_conn = initialize_database(temp_db_path)
        
        with db_conn.read_connection() as conn:
            cursor = conn.cursor()
            # Verify all tables exist
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            expected_tables = set(DatabaseSchema.TABLES.keys())
            assert expected_tables.issubset(tables)
    
    def test_schema_initialization_idempotent(self, temp_db_path):
        """Test that schema initialization can be called multiple times."""
        db_conn = initialize_database(temp_db_path)
        # Call initialization again - should not error
        initializer = DatabaseInitializer(db_conn)
        initializer.initialize_schema()
        
        # Verify tables still exist and are functional
        with db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM tasks")
            assert cursor.fetchone()["count"] == 0
    
    def test_default_retry_strategies_inserted(self, temp_db_path):
        """Test that default retry strategies are inserted."""
        db_conn = initialize_database(temp_db_path)
        
        with db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM retry_strategies")
            count = cursor.fetchone()["count"]
            assert count == 4  # transient, permanent, network, resource_unavailable
    
    def test_retry_strategies_not_duplicated(self, temp_db_path):
        """Test that retry strategies are not duplicated on re-initialization."""
        db_conn = initialize_database(temp_db_path)
        
        # Re-initialize
        initializer = DatabaseInitializer(db_conn)
        initializer.initialize_schema()
        
        # Verify count is still 4
        with db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as count FROM retry_strategies")
            count = cursor.fetchone()["count"]
            assert count == 4
    
    def test_all_indexes_created(self, temp_db_path):
        """Test that all indexes are created."""
        db_conn = initialize_database(temp_db_path)
        
        with db_conn.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")
            indexes = {row[0] for row in cursor.fetchall()}
            expected_indexes = set(DatabaseSchema.INDEXES.keys())
            assert expected_indexes.issubset(indexes)


class TestTransactionManager:
    """Tests for TransactionManager class."""
    
    def test_execute_atomic_success(self, db_connection):
        """Test atomic operation execution on success."""
        tm = TransactionManager(db_connection)
        
        def insert_task(cursor):
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
            return "inserted"
        
        result = tm.execute_atomic(insert_task)
        assert result == "inserted"
        
        # Verify data persists
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert len(rows) == 1
    
    def test_execute_atomic_failure_rollback(self, db_connection):
        """Test atomic operation rollback on failure."""
        tm = TransactionManager(db_connection)
        
        def failing_insert(cursor):
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task2", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
            raise ValueError("Test error")
        
        with pytest.raises(ValueError):
            tm.execute_atomic(failing_insert)
        
        # Verify data was rolled back
        rows = tm.read_query("SELECT * FROM tasks WHERE id = ?", ("task2",))
        assert len(rows) == 0
    
    def test_read_query(self, db_connection):
        """Test read query execution."""
        tm = TransactionManager(db_connection)
        
        # Insert a task
        def insert_task(cursor):
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
        
        tm.execute_atomic(insert_task)
        
        # Query it
        rows = tm.read_query("SELECT * FROM tasks")
        assert len(rows) == 1
        assert rows[0]["id"] == "task1"
    
    def test_read_query_with_params(self, db_connection):
        """Test read query with parameters."""
        tm = TransactionManager(db_connection)
        
        # Insert multiple tasks
        def insert_tasks(cursor):
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Task 1", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task2", "user1", "Task 2", '{}', "completed", "High",
                          datetime.now().timestamp(), None, datetime.now().timestamp(), None, None))
        
        tm.execute_atomic(insert_tasks)
        
        # Query with parameter
        rows = tm.read_query("SELECT * FROM tasks WHERE priority_level = ?", ("High",))
        assert len(rows) == 1
        assert rows[0]["id"] == "task2"
    
    def test_read_one(self, db_connection):
        """Test read_one returns first result."""
        tm = TransactionManager(db_connection)
        
        # Insert a task
        def insert_task(cursor):
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
        
        tm.execute_atomic(insert_task)
        
        # Read one
        row = tm.read_one("SELECT * FROM tasks WHERE id = ?", ("task1",))
        assert row is not None
        assert row["id"] == "task1"
    
    def test_read_one_returns_none(self, db_connection):
        """Test read_one returns None when no results."""
        tm = TransactionManager(db_connection)
        row = tm.read_one("SELECT * FROM tasks WHERE id = ?", ("nonexistent",))
        assert row is None


class TestTableConstraints:
    """Tests for table constraints and data validation."""
    
    def test_tasks_status_constraint(self, db_connection):
        """Test that invalid task status is rejected."""
        with pytest.raises(sqlite3.IntegrityError):
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ("task1", "user1", "Test", '{}', "invalid_status", "Normal",
                              datetime.now().timestamp(), None, None, None, None))
    
    def test_tasks_priority_constraint(self, db_connection):
        """Test that invalid priority is rejected."""
        with pytest.raises(sqlite3.IntegrityError):
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ("task1", "user1", "Test", '{}', "accepted", "invalid_priority",
                              datetime.now().timestamp(), None, None, None, None))
    
    def test_subtasks_status_constraint(self, db_connection):
        """Test that invalid subtask status is rejected."""
        # First insert a task
        with db_connection.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
        
        # Now try to insert invalid subtask
        with pytest.raises(sqlite3.IntegrityError):
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ("sub1", "task1", "action", '{}', "invalid_status", 0, 3,
                              datetime.now().timestamp(), None, None, None, None, None))
    
    def test_foreign_key_constraint_subtasks(self, db_connection):
        """Test that subtask must reference existing task."""
        with pytest.raises(sqlite3.IntegrityError):
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             ("sub1", "nonexistent_task", "action", '{}', "pending", 0, 3,
                              datetime.now().timestamp(), None, None, None, None, None))
    
    def test_state_change_events_change_type_constraint(self, db_connection):
        """Test that invalid change_type is rejected."""
        with pytest.raises(sqlite3.IntegrityError):
            with db_connection.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO state_change_events VALUES (?, ?, ?, ?, ?, ?)",
                             ("event1", datetime.now().timestamp(), "invalid_type", "resource1", '{}', None))


class TestDataIntegrity:
    """Tests for data integrity across table relationships."""
    
    def test_task_and_subtask_relationship(self, db_connection):
        """Test inserting task with subtasks maintains referential integrity."""
        with db_connection.transaction() as conn:
            cursor = conn.cursor()
            
            # Insert task
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test task", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
            
            # Insert subtasks
            cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("sub1", "task1", "action1", '{}', "pending", 0, 3,
                          datetime.now().timestamp(), None, None, None, None, None))
            cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("sub2", "task1", "action2", '{}', "pending", 0, 3,
                          datetime.now().timestamp(), None, None, None, None, None))
        
        # Verify relationships
        tm = TransactionManager(db_connection)
        tasks = tm.read_query("SELECT COUNT(*) as count FROM tasks")
        subtasks = tm.read_query("SELECT COUNT(*) as count FROM subtasks")
        assert tasks[0]["count"] == 1
        assert subtasks[0]["count"] == 2
    
    def test_subtask_dependencies_referential_integrity(self, db_connection):
        """Test subtask dependencies maintain referential integrity."""
        with db_connection.transaction() as conn:
            cursor = conn.cursor()
            
            # Insert task and subtasks
            cursor.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("task1", "user1", "Test", '{}', "accepted", "Normal",
                          datetime.now().timestamp(), None, None, None, None))
            cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("sub1", "task1", "a1", '{}', "pending", 0, 3,
                          datetime.now().timestamp(), None, None, None, None, None))
            cursor.execute("INSERT INTO subtasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         ("sub2", "task1", "a2", '{}', "pending", 0, 3,
                          datetime.now().timestamp(), None, None, None, None, None))
            
            # Insert dependency
            cursor.execute("INSERT INTO subtask_dependencies VALUES (?, ?, ?)",
                         ("sub2", "sub1", "sequential"))
        
        # Verify dependency exists
        tm = TransactionManager(db_connection)
        deps = tm.read_query("SELECT * FROM subtask_dependencies")
        assert len(deps) == 1
        assert deps[0]["subtask_id"] == "sub2"
        assert deps[0]["depends_on_subtask_id"] == "sub1"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
