"""
Database schema and initialization for Desktop Automation Agent.

This module defines the complete SQLite schema for the Persistence-as-Boundary 
Architecture. All 8 tables are specified with proper column types, constraints,
and relationships. Database initialization creates tables on first run.
"""

import sqlite3
import os
from datetime import datetime
from pathlib import Path
from contextlib import contextmanager
from typing import Optional, Generator, Any


# Database file path
DEFAULT_DB_PATH = ".kiro/db/desktop_agent.db"


class DatabaseSchema:
    """Schema definition and DDL statements for Desktop Automation Agent."""
    
    # SQL CREATE TABLE statements
    TABLES = {
        "tasks": """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                original_description TEXT NOT NULL,
                parsed_representation TEXT NOT NULL,
                status TEXT NOT NULL,
                priority_level TEXT NOT NULL,
                created_at REAL NOT NULL,
                scheduled_time REAL,
                completion_time REAL,
                result_summary TEXT,
                metadata TEXT,
                CONSTRAINT valid_status CHECK (status IN ('accepted', 'decomposing', 'queued', 'running', 'completed', 'failed', 'decomposition_failed')),
                CONSTRAINT valid_priority CHECK (priority_level IN ('Critical', 'High', 'Normal', 'Low'))
            )
        """,
        "subtasks": """
            CREATE TABLE IF NOT EXISTS subtasks (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                action TEXT NOT NULL,
                parameters TEXT NOT NULL,
                status TEXT NOT NULL,
                retry_count INTEGER DEFAULT 0,
                max_retries INTEGER DEFAULT 3,
                created_at REAL NOT NULL,
                started_at REAL,
                completed_at REAL,
                error_message TEXT,
                error_category TEXT,
                output_data TEXT,
                FOREIGN KEY (task_id) REFERENCES tasks(id),
                CONSTRAINT valid_status CHECK (status IN ('pending', 'ready', 'running', 'succeeded', 'failed', 'skipped')),
                CONSTRAINT valid_error_category CHECK (error_category IS NULL OR error_category IN ('transient', 'permanent', 'resource_unavailable'))
            )
        """,
        "subtask_dependencies": """
            CREATE TABLE IF NOT EXISTS subtask_dependencies (
                subtask_id TEXT NOT NULL,
                depends_on_subtask_id TEXT NOT NULL,
                dependency_type TEXT NOT NULL,
                PRIMARY KEY (subtask_id, depends_on_subtask_id),
                FOREIGN KEY (subtask_id) REFERENCES subtasks(id),
                FOREIGN KEY (depends_on_subtask_id) REFERENCES subtasks(id),
                CONSTRAINT valid_dependency_type CHECK (dependency_type IN ('sequential', 'conditional', 'resource_lock'))
            )
        """,
        "execution_context": """
            CREATE TABLE IF NOT EXISTS execution_context (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                subtask_id TEXT NOT NULL,
                variables TEXT NOT NULL,
                state_snapshot TEXT NOT NULL,
                context_level TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                version INTEGER NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(id),
                FOREIGN KEY (subtask_id) REFERENCES subtasks(id),
                CONSTRAINT valid_context_level CHECK (context_level IN ('global', 'task', 'subtask'))
            )
        """,
        "execution_logs": """
            CREATE TABLE IF NOT EXISTS execution_logs (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                subtask_id TEXT,
                timestamp REAL NOT NULL,
                log_level TEXT NOT NULL,
                component TEXT NOT NULL,
                action_type TEXT NOT NULL,
                action_details TEXT,
                message TEXT NOT NULL,
                stack_trace TEXT,
                FOREIGN KEY (task_id) REFERENCES tasks(id),
                FOREIGN KEY (subtask_id) REFERENCES subtasks(id),
                CONSTRAINT valid_log_level CHECK (log_level IN ('DEBUG', 'INFO', 'WARN', 'ERROR'))
            )
        """,
        "desktop_state_snapshots": """
            CREATE TABLE IF NOT EXISTS desktop_state_snapshots (
                id TEXT PRIMARY KEY,
                timestamp REAL NOT NULL,
                running_apps TEXT NOT NULL,
                file_system_state TEXT NOT NULL,
                system_resources TEXT NOT NULL,
                watched_directory_id TEXT,
                snapshot_hash TEXT
            )
        """,
        "state_change_events": """
            CREATE TABLE IF NOT EXISTS state_change_events (
                id TEXT PRIMARY KEY,
                timestamp REAL NOT NULL,
                change_type TEXT NOT NULL,
                resource_id TEXT NOT NULL,
                details TEXT NOT NULL,
                related_task_id TEXT,
                FOREIGN KEY (related_task_id) REFERENCES tasks(id),
                CONSTRAINT valid_change_type CHECK (change_type IN ('app_launched', 'app_closed', 'file_created', 'file_modified', 'file_deleted', 'resource_alert'))
            )
        """,
        "retry_strategies": """
            CREATE TABLE IF NOT EXISTS retry_strategies (
                failure_category TEXT PRIMARY KEY,
                max_retries INTEGER NOT NULL,
                initial_delay_ms INTEGER NOT NULL,
                backoff_multiplier REAL NOT NULL,
                max_delay_ms INTEGER NOT NULL,
                CONSTRAINT valid_retry_category CHECK (failure_category IN ('transient', 'permanent', 'network', 'resource_unavailable'))
            )
        """,
    }
    
    # Indexes for query performance
    INDEXES = {
        "idx_tasks_status": "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)",
        "idx_tasks_created_at": "CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at)",
        "idx_tasks_priority": "CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks(priority_level)",
        "idx_subtasks_task_id": "CREATE INDEX IF NOT EXISTS idx_subtasks_task_id ON subtasks(task_id)",
        "idx_subtasks_status": "CREATE INDEX IF NOT EXISTS idx_subtasks_status ON subtasks(status)",
        "idx_execution_logs_task_id": "CREATE INDEX IF NOT EXISTS idx_execution_logs_task_id ON execution_logs(task_id)",
        "idx_execution_logs_timestamp": "CREATE INDEX IF NOT EXISTS idx_execution_logs_timestamp ON execution_logs(timestamp)",
        "idx_state_changes_timestamp": "CREATE INDEX IF NOT EXISTS idx_state_changes_timestamp ON state_change_events(timestamp)",
        "idx_state_changes_change_type": "CREATE INDEX IF NOT EXISTS idx_state_changes_change_type ON state_change_events(change_type)",
    }


class DatabaseConnection:
    """Manages SQLite database connections with transaction support."""
    
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        """
        Initialize database connection manager.
        
        Args:
            db_path: Path to SQLite database file. Defaults to .kiro/db/desktop_agent.db
        """
        self.db_path = db_path
        self._ensure_db_directory()
        
    def _ensure_db_directory(self) -> None:
        """Create database directory if it doesn't exist."""
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
    
    def get_connection(self) -> sqlite3.Connection:
        """
        Get a new database connection.
        
        Returns:
            sqlite3.Connection instance with row factory and foreign key support enabled
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        # Enable foreign key constraints
        conn.execute("PRAGMA foreign_keys = ON")
        return conn
    
    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """
        Context manager for atomic database transactions.
        
        Yields:
            sqlite3.Connection for the transaction
            
        Usage:
            with db_conn.transaction() as conn:
                cursor = conn.cursor()
                cursor.execute("INSERT INTO tasks ...")
                # Automatically commits on success, rolls back on exception
        """
        conn = self.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    @contextmanager
    def read_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """
        Context manager for read-only database access.
        
        Yields:
            sqlite3.Connection for reading
        """
        conn = self.get_connection()
        try:
            yield conn
        finally:
            conn.close()


class DatabaseInitializer:
    """Initializes the database schema on first run."""
    
    def __init__(self, db_connection: DatabaseConnection):
        """
        Initialize database initializer.
        
        Args:
            db_connection: DatabaseConnection instance
        """
        self.db_connection = db_connection
    
    def initialize_schema(self) -> None:
        """
        Create all database tables and indexes.
        
        This function is idempotent - it can be called multiple times without
        error, as all CREATE statements use "IF NOT EXISTS".
        """
        with self.db_connection.transaction() as conn:
            cursor = conn.cursor()
            
            # Create all tables
            for table_name, create_statement in DatabaseSchema.TABLES.items():
                cursor.execute(create_statement)
            
            # Create all indexes
            for index_name, create_index_statement in DatabaseSchema.INDEXES.items():
                cursor.execute(create_index_statement)
            
            # Insert default retry strategies if not already present
            self._initialize_retry_strategies(cursor)
    
    def _initialize_retry_strategies(self, cursor: sqlite3.Cursor) -> None:
        """
        Insert default retry strategy configurations if they don't exist.
        
        Args:
            cursor: sqlite3.Cursor for database operations
        """
        # Check if retry_strategies table has data
        cursor.execute("SELECT COUNT(*) as count FROM retry_strategies")
        count = cursor.fetchone()["count"]
        
        if count == 0:
            # Insert default retry strategies
            default_strategies = [
                ("transient", 5, 500, 2.0, 30000),
                ("permanent", 0, 0, 1.0, 0),
                ("network", 3, 1000, 1.5, 60000),
                ("resource_unavailable", 3, 1000, 2.0, 30000),
            ]
            
            cursor.executemany(
                """INSERT INTO retry_strategies 
                   (failure_category, max_retries, initial_delay_ms, backoff_multiplier, max_delay_ms)
                   VALUES (?, ?, ?, ?, ?)""",
                default_strategies
            )


class TransactionManager:
    """
    Manages atomic database transactions with error recovery.
    
    Provides utilities for serialized reads/writes, locking, and rollback.
    """
    
    def __init__(self, db_connection: DatabaseConnection):
        """
        Initialize transaction manager.
        
        Args:
            db_connection: DatabaseConnection instance
        """
        self.db_connection = db_connection
    
    def execute_atomic(self, operation: callable, *args, **kwargs) -> Any:
        """
        Execute a database operation atomically within a transaction.
        
        Args:
            operation: Callable that performs database operations. Receives
                      cursor as first argument.
            *args: Additional positional arguments to pass to operation
            **kwargs: Keyword arguments to pass to operation
            
        Returns:
            Return value from the operation callable
            
        Raises:
            Exception: If operation fails, transaction is rolled back
        """
        with self.db_connection.transaction() as conn:
            cursor = conn.cursor()
            return operation(cursor, *args, **kwargs)
    
    def read_query(self, query: str, params: tuple = None) -> list:
        """
        Execute a read query and return all results.
        
        Args:
            query: SQL SELECT query
            params: Query parameters (default: empty tuple)
            
        Returns:
            List of sqlite3.Row objects
        """
        if params is None:
            params = ()
        
        with self.db_connection.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return cursor.fetchall()
    
    def read_one(self, query: str, params: tuple = None) -> Optional[Any]:
        """
        Execute a read query and return first result.
        
        Args:
            query: SQL SELECT query
            params: Query parameters (default: empty tuple)
            
        Returns:
            First sqlite3.Row or None if no results
        """
        if params is None:
            params = ()
        
        with self.db_connection.read_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return cursor.fetchone()
    
    def lock_for_update(self, table: str, record_id: str, timeout_ms: int = 5000) -> bool:
        """
        Attempt to acquire an exclusive lock on a record for update.
        
        This is implemented using SQLite's locking mechanism within a transaction.
        The lock is held until the transaction completes.
        
        Args:
            table: Table name containing the record
            record_id: Record ID to lock
            timeout_ms: Lock timeout in milliseconds
            
        Returns:
            True if lock acquired, False if timeout
            
        Note:
            This is a simplified implementation. For true row-level locking,
            consider using a separate lock table or implementing optimistic locking.
        """
        try:
            with self.db_connection.transaction() as conn:
                cursor = conn.cursor()
                # Acquire lock by updating a timestamp field
                # This forces SQLite to acquire an exclusive lock
                cursor.execute(f"""UPDATE {table} SET updated_at = ? WHERE id = ?""",
                             (datetime.now().timestamp(), record_id))
                return True
        except sqlite3.OperationalError:
            return False


def initialize_database(db_path: str = DEFAULT_DB_PATH) -> DatabaseConnection:
    """
    Initialize the database with complete schema.
    
    This is the main entry point for database setup. It creates the database
    file, initializes all tables, indexes, and default data in a single operation.
    
    Args:
        db_path: Path to SQLite database file
        
    Returns:
        DatabaseConnection instance ready for use
        
    Example:
        >>> db_conn = initialize_database()
        >>> with db_conn.transaction() as conn:
        ...     cursor = conn.cursor()
        ...     cursor.execute("INSERT INTO tasks ...")
    """
    db_conn = DatabaseConnection(db_path)
    initializer = DatabaseInitializer(db_conn)
    initializer.initialize_schema()
    return db_conn


# Convenience module-level functions
_default_connection: Optional[DatabaseConnection] = None


def get_default_connection() -> DatabaseConnection:
    """
    Get or create the default database connection.
    
    Returns:
        DatabaseConnection using DEFAULT_DB_PATH
    """
    global _default_connection
    if _default_connection is None:
        _default_connection = initialize_database()
    return _default_connection


def get_transaction_manager() -> TransactionManager:
    """
    Get a transaction manager using the default connection.
    
    Returns:
        TransactionManager instance
    """
    return TransactionManager(get_default_connection())
