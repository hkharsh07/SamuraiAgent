"""
Enhanced database transaction layer with connection pooling, retry logic, and locking.

This module extends the basic transaction management with:
- Connection pooling for concurrent executor instances
- Automatic retry logic for transient DB connection failures
- Pessimistic locking for row-level locks
- Query builder utilities for common patterns
"""

import sqlite3
import threading
import time
import queue
from datetime import datetime, timedelta
from typing import Optional, Any, Callable, List, Dict, Generator
from contextlib import contextmanager
from dataclasses import dataclass
import logging

from .schema import DatabaseConnection, DEFAULT_DB_PATH


logger = logging.getLogger(__name__)


@dataclass
class RetryConfig:
    """Configuration for retry behavior on transient failures."""
    max_retries: int = 3
    initial_delay_ms: int = 100
    backoff_multiplier: float = 2.0
    max_delay_ms: int = 5000
    
    def get_delay_ms(self, attempt: int) -> int:
        """Calculate delay for given attempt number using exponential backoff."""
        delay = self.initial_delay_ms * (self.backoff_multiplier ** attempt)
        return min(int(delay), self.max_delay_ms)


class ConnectionPool:
    """
    Thread-safe connection pool for managing concurrent database connections.
    
    SQLite has restrictions on connection sharing across threads, so this pool
    creates new connections per request rather than reusing. However, it limits
    concurrent connections and manages them safely.
    """
    
    def __init__(self, db_path: str = DEFAULT_DB_PATH, pool_size: int = 5):
        """
        Initialize connection pool.
        
        Args:
            db_path: Path to SQLite database
            pool_size: Maximum number of concurrent connections (default: 5)
        """
        self.db_path = db_path
        self.pool_size = pool_size
        self._db_connection = DatabaseConnection(db_path)
        self._semaphore = threading.Semaphore(pool_size)
        self._lock = threading.Lock()
        self._active_connections = 0
        self._total_created = 0
    
    @contextmanager
    def get_connection(self, timeout_sec: float = 5.0) -> Generator[sqlite3.Connection, None, None]:
        """
        Get a new database connection, respecting pool size limits.
        
        Due to SQLite's thread-safety model, each thread gets a new connection.
        The semaphore limits concurrent connections.
        
        Args:
            timeout_sec: Maximum time to wait for available slot
            
        Yields:
            sqlite3.Connection from the database
            
        Raises:
            TimeoutError: If no connection slot available within timeout
        """
        # Acquire semaphore slot
        acquired = self._semaphore.acquire(timeout=timeout_sec)
        if not acquired:
            logger.error(f"Connection pool exhausted: {self._active_connections}/{self.pool_size} active")
            raise TimeoutError(f"No database connection slot available within {timeout_sec}s")
        
        conn = None
        try:
            # Create new connection for this thread
            conn = self._db_connection.get_connection()
            with self._lock:
                self._active_connections += 1
                self._total_created += 1
            
            yield conn
            
        finally:
            if conn is not None:
                try:
                    conn.rollback()  # Clean up any pending transaction
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
                
                with self._lock:
                    self._active_connections = max(0, self._active_connections - 1)
            
            # Release semaphore slot
            self._semaphore.release()
    
    def close_all(self) -> None:
        """No-op for compatibility. Connections are closed after each use."""
        pass
    
    def get_stats(self) -> Dict[str, int]:
        """Get pool statistics for monitoring."""
        with self._lock:
            return {
                "pool_size": self.pool_size,
                "active_connections": self._active_connections,
                "semaphore_available": self._semaphore._value,
                "total_created": self._total_created,
            }


class LockManager:
    """
    Manages pessimistic row-level locking for safe concurrent access.
    
    Implements a lock registry to track which records are locked and by whom,
    enabling safe serialization of concurrent subtask execution.
    """
    
    def __init__(self):
        """Initialize lock manager."""
        self._locks: Dict[tuple, threading.Lock] = {}
        self._lock_table = threading.Lock()
        self._lock_timestamps: Dict[tuple, float] = {}
        self._lock_timeout_sec = 30.0
    
    def acquire_lock(self, table: str, record_id: str, 
                    timeout_sec: float = 5.0) -> bool:
        """
        Acquire an exclusive lock on a record.
        
        Args:
            table: Table name
            record_id: Record ID
            timeout_sec: Time to wait for lock acquisition
            
        Returns:
            True if lock acquired, False if timeout
        """
        lock_key = (table, record_id)
        
        # Get or create lock for this record
        with self._lock_table:
            if lock_key not in self._locks:
                self._locks[lock_key] = threading.Lock()
            lock = self._locks[lock_key]
        
        # Try to acquire the lock
        acquired = lock.acquire(timeout=timeout_sec)
        
        if acquired:
            with self._lock_table:
                self._lock_timestamps[lock_key] = time.time()
            logger.debug(f"Lock acquired: {table}.{record_id}")
        else:
            logger.warning(f"Lock timeout: {table}.{record_id} after {timeout_sec}s")
        
        return acquired
    
    def release_lock(self, table: str, record_id: str) -> None:
        """
        Release a previously acquired lock.
        
        Args:
            table: Table name
            record_id: Record ID
        """
        lock_key = (table, record_id)
        
        with self._lock_table:
            if lock_key in self._locks:
                lock = self._locks[lock_key]
                lock.release()
                self._lock_timestamps.pop(lock_key, None)
                logger.debug(f"Lock released: {table}.{record_id}")
    
    @contextmanager
    def locked(self, table: str, record_id: str, timeout_sec: float = 5.0):
        """
        Context manager for acquiring and releasing locks.
        
        Args:
            table: Table name
            record_id: Record ID
            timeout_sec: Lock acquisition timeout
            
        Yields:
            True if lock was acquired
            
        Raises:
            TimeoutError: If lock cannot be acquired within timeout
        """
        if not self.acquire_lock(table, record_id, timeout_sec):
            raise TimeoutError(f"Could not acquire lock on {table}.{record_id}")
        
        try:
            yield True
        finally:
            self.release_lock(table, record_id)
    
    def get_lock_status(self) -> Dict[str, Any]:
        """Get current lock status for monitoring."""
        with self._lock_table:
            return {
                "active_locks": len(self._lock_timestamps),
                "locked_records": [f"{k[0]}.{k[1]}" for k in self._lock_timestamps.keys()],
            }


class QueryBuilder:
    """
    Utility for building common query patterns used in the agent.
    
    Reduces boilerplate and ensures consistent parameterization across queries.
    """
    
    @staticmethod
    def select_tasks(filters: Optional[Dict[str, Any]] = None) -> tuple[str, tuple]:
        """
        Build a SELECT query for tasks with optional filters.
        
        Args:
            filters: Dict with optional keys: status, priority_level, user_id, created_after
            
        Returns:
            Tuple of (query_string, params_tuple)
        """
        query = "SELECT * FROM tasks WHERE 1=1"
        params = []
        
        if filters:
            if "status" in filters:
                query += " AND status = ?"
                params.append(filters["status"])
            if "priority_level" in filters:
                query += " AND priority_level = ?"
                params.append(filters["priority_level"])
            if "user_id" in filters:
                query += " AND user_id = ?"
                params.append(filters["user_id"])
            if "created_after" in filters:
                query += " AND created_at >= ?"
                params.append(filters["created_after"])
        
        query += " ORDER BY priority_level DESC, created_at ASC"
        return query, tuple(params)
    
    @staticmethod
    def select_ready_subtasks(task_id: Optional[str] = None) -> tuple[str, tuple]:
        """
        Build a SELECT query for subtasks ready to execute.
        
        Ready means: status='ready' and all dependencies are satisfied.
        
        Args:
            task_id: Optional task_id to filter by
            
        Returns:
            Tuple of (query_string, params_tuple)
        """
        query = """
            SELECT s.* FROM subtasks s
            LEFT JOIN subtask_dependencies sd ON s.id = sd.subtask_id
            WHERE s.status = 'ready'
            AND (
                SELECT COUNT(*) FROM subtask_dependencies
                WHERE subtask_id = s.id
                AND depends_on_subtask_id NOT IN (
                    SELECT id FROM subtasks WHERE status = 'succeeded'
                )
            ) = 0
        """
        params = []
        
        if task_id:
            query += " AND s.task_id = ?"
            params.append(task_id)
        
        query += " ORDER BY s.created_at ASC LIMIT 1"
        return query, tuple(params)
    
    @staticmethod
    def update_subtask_status(subtask_id: str, new_status: str, 
                             error_message: Optional[str] = None,
                             error_category: Optional[str] = None) -> tuple[str, tuple]:
        """
        Build an UPDATE query for subtask status with error info.
        
        Args:
            subtask_id: Subtask ID
            new_status: New status value
            error_message: Optional error message
            error_category: Optional error category
            
        Returns:
            Tuple of (query_string, params_tuple)
        """
        updates = ["status = ?"]
        params = [new_status]
        
        if new_status == "running":
            updates.append("started_at = ?")
            params.append(datetime.now().timestamp())
        elif new_status in ("succeeded", "failed"):
            updates.append("completed_at = ?")
            params.append(datetime.now().timestamp())
        
        if error_message:
            updates.append("error_message = ?")
            params.append(error_message)
        
        if error_category:
            updates.append("error_category = ?")
            params.append(error_category)
        
        query = f"UPDATE subtasks SET {', '.join(updates)} WHERE id = ?"
        params.append(subtask_id)
        
        return query, tuple(params)
    
    @staticmethod
    def increment_retry_count(subtask_id: str) -> tuple[str, tuple]:
        """
        Build an UPDATE query to increment retry count.
        
        Args:
            subtask_id: Subtask ID
            
        Returns:
            Tuple of (query_string, params_tuple)
        """
        query = "UPDATE subtasks SET retry_count = retry_count + 1 WHERE id = ?"
        return query, (subtask_id,)
    
    @staticmethod
    def select_execution_logs(task_id: str, 
                             log_level: Optional[str] = None) -> tuple[str, tuple]:
        """
        Build a SELECT query for execution logs.
        
        Args:
            task_id: Task ID
            log_level: Optional log level filter (DEBUG, INFO, WARN, ERROR)
            
        Returns:
            Tuple of (query_string, params_tuple)
        """
        query = "SELECT * FROM execution_logs WHERE task_id = ?"
        params = [task_id]
        
        if log_level:
            query += " AND log_level = ?"
            params.append(log_level)
        
        query += " ORDER BY timestamp ASC"
        return query, tuple(params)


class EnhancedTransactionManager:
    """
    Enhanced transaction manager with connection pooling, retry logic, and locking.
    
    This manager provides:
    - Connection pooling for safe concurrent access
    - Automatic retry for transient database failures
    - Pessimistic row-level locking
    - Query builder utilities
    """
    
    def __init__(self, db_path: str = DEFAULT_DB_PATH, pool_size: int = 5,
                 retry_config: Optional[RetryConfig] = None):
        """
        Initialize enhanced transaction manager.
        
        Args:
            db_path: Path to SQLite database
            pool_size: Size of connection pool (default: 5)
            retry_config: Retry configuration (uses defaults if None)
        """
        self.db_path = db_path
        self.pool = ConnectionPool(db_path, pool_size)
        self.lock_manager = LockManager()
        self.retry_config = retry_config or RetryConfig()
        self.query_builder = QueryBuilder()
    
    def execute_atomic(self, operation: Callable, *args, **kwargs) -> Any:
        """
        Execute an operation atomically with automatic retry on transient failures.
        
        Args:
            operation: Callable that performs database operations. Receives
                      cursor as first argument.
            *args: Additional positional arguments to pass to operation
            **kwargs: Keyword arguments to pass to operation
            
        Returns:
            Return value from the operation callable
            
        Raises:
            Exception: If operation fails after all retries
        """
        last_error = None
        
        for attempt in range(self.retry_config.max_retries + 1):
            try:
                with self.pool.get_connection() as conn:
                    try:
                        cursor = conn.cursor()
                        result = operation(cursor, *args, **kwargs)
                        conn.commit()
                        return result
                    except Exception as e:
                        conn.rollback()
                        raise
            
            except sqlite3.OperationalError as e:
                # Transient error - might retry
                last_error = e
                if "database is locked" in str(e) or "disk I/O error" in str(e):
                    if attempt < self.retry_config.max_retries:
                        delay_ms = self.retry_config.get_delay_ms(attempt)
                        logger.warning(f"Transient DB error (attempt {attempt + 1}), "
                                     f"retrying in {delay_ms}ms: {e}")
                        time.sleep(delay_ms / 1000.0)
                        continue
                # Not retryable or exhausted retries
                raise
            
            except Exception as e:
                # Non-transient error - fail immediately
                raise
        
        # Should not reach here, but just in case
        raise last_error or Exception("Operation failed after all retries")
    
    def read_query(self, query: str, params: tuple = None) -> list:
        """
        Execute a read query with automatic retry.
        
        Args:
            query: SQL SELECT query
            params: Query parameters (default: empty tuple)
            
        Returns:
            List of sqlite3.Row objects
        """
        if params is None:
            params = ()
        
        def read_op(cursor):
            cursor.execute(query, params)
            return cursor.fetchall()
        
        return self.execute_atomic(read_op)
    
    def read_one(self, query: str, params: tuple = None) -> Optional[Any]:
        """
        Execute a read query and return first result with automatic retry.
        
        Args:
            query: SQL SELECT query
            params: Query parameters (default: empty tuple)
            
        Returns:
            First sqlite3.Row or None if no results
        """
        if params is None:
            params = ()
        
        def read_op(cursor):
            cursor.execute(query, params)
            return cursor.fetchone()
        
        return self.execute_atomic(read_op)
    
    def execute_with_lock(self, table: str, record_id: str,
                         operation: Callable, *args, **kwargs) -> Any:
        """
        Execute an operation while holding a lock on a specific record.
        
        This ensures exclusive access to a record during the operation,
        preventing concurrent modifications.
        
        Args:
            table: Table name
            record_id: Record ID to lock
            operation: Callable that performs database operations
            *args: Additional arguments to operation
            **kwargs: Keyword arguments to operation
            
        Returns:
            Return value from the operation
            
        Raises:
            TimeoutError: If lock cannot be acquired
        """
        with self.lock_manager.locked(table, record_id):
            return self.execute_atomic(operation, *args, **kwargs)
    
    def write_execution_log(self, task_id: str, log_level: str, component: str,
                           action_type: str, message: str,
                           subtask_id: Optional[str] = None,
                           action_details: Optional[str] = None,
                           stack_trace: Optional[str] = None) -> None:
        """
        Write an execution log entry.
        
        Args:
            task_id: Task ID
            log_level: Log level (DEBUG, INFO, WARN, ERROR)
            component: Component name (Executor, DesktopInterface, etc.)
            action_type: Type of action
            message: Log message
            subtask_id: Optional subtask ID
            action_details: Optional action details JSON
            stack_trace: Optional stack trace
        """
        import uuid
        
        def log_op(cursor):
            log_id = str(uuid.uuid4())
            cursor.execute("""
                INSERT INTO execution_logs
                (id, task_id, subtask_id, timestamp, log_level, component,
                 action_type, action_details, message, stack_trace)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (log_id, task_id, subtask_id, datetime.now().timestamp(),
                  log_level, component, action_type, action_details, message, stack_trace))
        
        self.execute_atomic(log_op)
    
    def get_pool_stats(self) -> Dict[str, Any]:
        """Get connection pool and lock statistics."""
        return {
            "connection_pool": self.pool.get_stats(),
            "locks": self.lock_manager.get_lock_status(),
        }
    
    def close(self) -> None:
        """Close all connections in the pool."""
        self.pool.close_all()


# Convenience module-level instance
_enhanced_transaction_manager: Optional[EnhancedTransactionManager] = None


def get_enhanced_transaction_manager(pool_size: int = 5) -> EnhancedTransactionManager:
    """
    Get or create the enhanced transaction manager instance.
    
    Args:
        pool_size: Size of connection pool for new instance
        
    Returns:
        EnhancedTransactionManager instance
    """
    global _enhanced_transaction_manager
    if _enhanced_transaction_manager is None:
        _enhanced_transaction_manager = EnhancedTransactionManager(pool_size=pool_size)
    return _enhanced_transaction_manager
