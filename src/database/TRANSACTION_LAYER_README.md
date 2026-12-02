# Database Transaction Layer Documentation

## Overview

The enhanced transaction layer in `transaction_manager.py` provides a robust, production-ready database interface for the Desktop Automation Agent with support for:

- **Connection Pooling**: Manages concurrent database connections safely respecting pool limits
- **Automatic Retry Logic**: Recovers from transient database failures with exponential backoff
- **Pessimistic Locking**: Provides row-level locks for safe concurrent record access
- **Query Builders**: Utilities for constructing common query patterns with proper parameterization
- **Comprehensive Monitoring**: Pool statistics and lock status tracking

## Components

### 1. ConnectionPool

**Purpose**: Thread-safe management of concurrent database connections.

**Key Features**:
- Semaphore-based concurrency limiting (default: 5 concurrent connections)
- Per-thread connection model (SQLite thread-safety requirement)
- Automatic connection cleanup and rollback after each use
- Timeout support to prevent indefinite blocking

**Usage**:
```python
pool = ConnectionPool(db_path, pool_size=5)

with pool.get_connection() as conn:
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tasks")
    rows = cursor.fetchall()
```

**Thread Safety**: Connections are created fresh per-thread due to SQLite's thread limitations. The semaphore ensures no more than `pool_size` concurrent connections.

### 2. LockManager

**Purpose**: Implements pessimistic row-level locking for safe concurrent access.

**Key Features**:
- Thread-safe lock acquisition and release
- Exclusive locks prevent concurrent modifications
- Timeout support for lock acquisition
- Lock status tracking and monitoring

**Usage**:
```python
lock_manager = LockManager()

# Manual acquire/release
if lock_manager.acquire_lock("subtasks", "sub1", timeout_sec=5.0):
    try:
        # Critical section - record is locked
        update_subtask("sub1")
    finally:
        lock_manager.release_lock("subtasks", "sub1")

# Context manager (recommended)
with lock_manager.locked("subtasks", "sub1", timeout_sec=5.0):
    # Record is locked here
    update_subtask("sub1")
```

**Lock Semantics**:
- Locks are per (table, record_id) pair
- Locks are reentrant within the same thread
- Timeout raises `TimeoutError`

### 3. QueryBuilder

**Purpose**: Provides utilities for constructing common query patterns.

**Key Methods**:

#### `select_tasks(filters)`
Build filtered SELECT queries for tasks:
```python
query, params = QueryBuilder.select_tasks({
    "status": "running",
    "priority_level": "High"
})
# Returns: query with WHERE clauses and tuple of parameters
```

#### `select_ready_subtasks(task_id)`
Find subtasks ready to execute (dependencies satisfied):
```python
query, params = QueryBuilder.select_ready_subtasks(task_id="task1")
# Returns subtasks with all dependencies completed
```

#### `update_subtask_status(subtask_id, new_status, error_message, error_category)`
Build UPDATE query with automatic timestamp management:
```python
query, params = QueryBuilder.update_subtask_status(
    "sub1", "failed",
    error_message="File not found",
    error_category="permanent"
)
# Automatically sets started_at, completed_at, updated_at as needed
```

#### `increment_retry_count(subtask_id)`
Increment retry counter for failed subtasks:
```python
query, params = QueryBuilder.increment_retry_count("sub1")
```

#### `select_execution_logs(task_id, log_level)`
Query execution logs with optional filtering:
```python
query, params = QueryBuilder.select_execution_logs(
    "task1", 
    log_level="ERROR"  # Optional
)
```

### 4. RetryConfig

**Purpose**: Configures exponential backoff retry behavior.

**Properties**:
- `max_retries`: Maximum retry attempts (default: 3)
- `initial_delay_ms`: Initial delay in milliseconds (default: 100)
- `backoff_multiplier`: Exponential multiplier (default: 2.0)
- `max_delay_ms`: Maximum delay cap (default: 5000)

**Exponential Backoff Formula**:
```
delay_n = min(initial_delay_ms × (backoff_multiplier ^ attempt), max_delay_ms)
```

**Example**: With defaults:
- Attempt 1: 100ms delay
- Attempt 2: 200ms delay
- Attempt 3: 400ms delay
- Attempt 4: 800ms delay (capped at 5000ms)

### 5. EnhancedTransactionManager

**Purpose**: Unified interface combining connection pooling, retry logic, and locking.

**Core Methods**:

#### `execute_atomic(operation, *args, **kwargs)`
Execute operation with automatic retry on transient failures:
```python
def insert_task(cursor, task_id, user_id):
    cursor.execute(
        "INSERT INTO tasks VALUES (?, ?, ...)",
        (task_id, user_id, ...)
    )
    return task_id

result = tm.execute_atomic(insert_task, "task1", "user1")
```

**Retry Behavior**:
- Transient errors (locked DB, disk I/O): Retry with backoff
- Permanent errors (constraint violations, missing tables): Fail immediately
- Connection timeout: Fail immediately

#### `read_query(query, params)`
Execute read query with automatic retry:
```python
rows = tm.read_query(
    "SELECT * FROM tasks WHERE status = ?",
    ("completed",)
)
```

#### `read_one(query, params)`
Execute read query returning first result:
```python
task = tm.read_one(
    "SELECT * FROM tasks WHERE id = ?",
    ("task1",)
)
```

#### `execute_with_lock(table, record_id, operation, *args, **kwargs)`
Execute operation while holding exclusive lock:
```python
def update_subtask(cursor):
    cursor.execute(
        "UPDATE subtasks SET status = ? WHERE id = ?",
        ("running", "sub1")
    )

tm.execute_with_lock("subtasks", "sub1", update_subtask)
```

This ensures no other thread can modify the same record during the operation.

#### `write_execution_log(task_id, log_level, component, action_type, message, ...)`
Atomic log entry insertion:
```python
tm.write_execution_log(
    task_id="task1",
    log_level="INFO",
    component="Executor",
    action_type="subtask_start",
    message="Starting subtask execution",
    subtask_id="sub1"
)
```

#### `get_pool_stats()`
Retrieve connection pool and lock statistics:
```python
stats = tm.get_pool_stats()
# Returns:
# {
#   "connection_pool": {
#     "pool_size": 5,
#     "active_connections": 2,
#     "semaphore_available": 3,
#     "total_created": 10
#   },
#   "locks": {
#     "active_locks": 1,
#     "locked_records": ["subtasks.sub1"]
#   }
# }
```

## Concurrency Model

### Safe Concurrent Execution

The transaction layer is designed for safe concurrent execution from multiple Executor threads:

1. **Connection Pooling**: Each thread gets its own connection from the pool (respecting limits)
2. **Pessimistic Locking**: Exclusive locks prevent concurrent modifications
3. **Atomic Transactions**: All-or-nothing semantics for multi-statement operations
4. **Automatic Rollback**: Transaction state cleaned up between uses

### Typical Executor Pattern

```python
def executor_worker(tm, subtask_id):
    """Execute a single subtask atomically."""
    
    def exec_operation(cursor):
        # Fetch subtask
        cursor.execute(
            "SELECT * FROM subtasks WHERE id = ?",
            (subtask_id,)
        )
        subtask = cursor.fetchone()
        
        # Update status to running
        cursor.execute(
            "UPDATE subtasks SET status = ? WHERE id = ?",
            ("running", subtask_id)
        )
        
        return subtask
    
    try:
        # Execute with lock to prevent concurrent modifications
        subtask = tm.execute_with_lock(
            "subtasks", subtask_id,
            exec_operation
        )
        
        # Perform action (e.g., keyboard input)
        result = perform_action(subtask)
        
        # Update with result
        def update_result(cursor):
            status = "succeeded" if result.success else "failed"
            cursor.execute(
                "UPDATE subtasks SET status = ?, output_data = ? WHERE id = ?",
                (status, json.dumps(result.data), subtask_id)
            )
        
        tm.execute_with_lock("subtasks", subtask_id, update_result)
        
    except Exception as e:
        # Log error and update status
        tm.write_execution_log(
            task_id=subtask["task_id"],
            log_level="ERROR",
            component="Executor",
            action_type="subtask_error",
            message=str(e),
            subtask_id=subtask_id
        )
```

## Error Handling

### Transient vs Permanent Errors

**Transient Errors** (will retry):
- `database is locked` - Another transaction holds lock
- `disk I/O error` - Temporary file system issue
- Connection timeout

**Permanent Errors** (fail immediately):
- `FOREIGN KEY constraint failed` - Missing referenced record
- `UNIQUE constraint failed` - Duplicate value
- `no such table` - Schema error
- Constraint violations

### Retry Strategy

The manager uses exponential backoff for transient errors:

```python
for attempt in range(max_retries + 1):
    try:
        return execute_operation()
    except OperationalError as e:
        if is_transient(e) and attempt < max_retries:
            delay = get_exponential_backoff_delay(attempt)
            time.sleep(delay)
            continue
        raise
```

## Testing

The transaction layer includes comprehensive test coverage:

### Test Categories

1. **Connection Pool Tests** (6 tests)
   - Pool creation and configuration
   - Connection acquisition and release
   - Concurrent access patterns
   - Timeout handling

2. **Lock Manager Tests** (7 tests)
   - Lock acquisition and release
   - Exclusive locking semantics
   - Context manager behavior
   - Lock status tracking

3. **Query Builder Tests** (8 tests)
   - Query generation for common patterns
   - Parameter handling
   - Filter combinations
   - Status update patterns

4. **Transaction Manager Tests** (7 tests)
   - Atomic operations
   - Rollback on failure
   - Read queries
   - Execution logging

5. **Concurrent Access Tests** (5 tests)
   - Multiple threads reading
   - Multiple threads writing with locking
   - Simulated subtask execution
   - Automatic retry on transient failures
   - All-or-nothing transaction semantics

### Running Tests

```bash
# Run all transaction manager tests
pytest tests/test_transaction_manager.py -v

# Run specific test class
pytest tests/test_transaction_manager.py::TestConnectionPool -v

# Run with coverage
pytest tests/test_transaction_manager.py --cov=src/database/transaction_manager
```

## Performance Considerations

### Connection Pool Sizing

Default pool size is 5 concurrent connections, tunable at initialization:

```python
# Increase pool for higher concurrency
tm = EnhancedTransactionManager(pool_size=10)
```

**Guidelines**:
- CPU-bound tasks: pool_size = CPU cores
- I/O-bound tasks: pool_size = 2-3× CPU cores
- Typical agent: pool_size = 5-10

### Lock Contention

Pessimistic locks can cause contention under high concurrency:

**Strategies**:
1. Keep critical sections small
2. Lock only when modifying state
3. Use `execute_with_lock` only for updates
4. Read queries don't need locks

### Monitoring

Use `get_pool_stats()` to monitor performance:

```python
stats = tm.get_pool_stats()

# Alert if pool exhausted
if stats["connection_pool"]["active_connections"] > 0.8 * stats["connection_pool"]["pool_size"]:
    logger.warning("Connection pool near capacity")

# Alert if many locks
if stats["locks"]["active_locks"] > 10:
    logger.warning("High lock contention")
```

## Integration with Desktop Automation Agent

### In CommandAcceptor

```python
from src.database.transaction_manager import get_enhanced_transaction_manager

tm = get_enhanced_transaction_manager()

def accept_command(user_input: str) -> TaskAcceptanceResult:
    task_id = str(uuid.uuid4())
    
    def insert_task(cursor):
        cursor.execute(
            "INSERT INTO tasks VALUES (?, ?, ...)",
            (task_id, user_id, user_input, ...)
        )
    
    tm.execute_atomic(insert_task)
    return TaskAcceptanceResult(task_id=task_id, status="accepted")
```

### In ExecutionPlanner

```python
tm = get_enhanced_transaction_manager()

def decompose_task(task_id: str):
    pending_tasks = tm.read_query(
        "SELECT * FROM tasks WHERE status = ?",
        ("accepted",)
    )
    
    for task in pending_tasks:
        # Decompose and write subtasks
        ...
```

### In Executor

```python
tm = get_enhanced_transaction_manager()

def execute_subtask(subtask_id: str):
    # Execute with exclusive lock
    def exec_op(cursor):
        cursor.execute(
            "UPDATE subtasks SET status = ? WHERE id = ?",
            ("running", subtask_id)
        )
    
    tm.execute_with_lock("subtasks", subtask_id, exec_op)
    
    # Perform action...
    
    # Update result
    def finish_op(cursor):
        cursor.execute(
            "UPDATE subtasks SET status = ? WHERE id = ?",
            ("succeeded", subtask_id)
        )
    
    tm.execute_with_lock("subtasks", subtask_id, finish_op)
```

## Troubleshooting

### Connection Pool Exhaustion

**Symptom**: `TimeoutError: No database connection slot available`

**Causes**:
- Too many concurrent threads
- Threads not releasing connections
- Deadlock in operation

**Solutions**:
1. Increase pool size: `EnhancedTransactionManager(pool_size=20)`
2. Check for long-running operations
3. Use timeouts: `with pool.get_connection(timeout_sec=10)`

### Lock Timeouts

**Symptom**: `TimeoutError: Could not acquire lock on table.record`

**Causes**:
- High lock contention
- Deadlock situation
- Lock held too long

**Solutions**:
1. Reduce critical section size
2. Increase lock timeout: `execute_with_lock(..., timeout_sec=10)`
3. Use non-blocking reads for read-only operations

### Transaction Rollback

**Symptom**: Changes disappeared after operation

**Causes**:
- Exception during transaction
- Automatic rollback on error
- Connection was reset

**Solutions**:
1. Wrap operation in try-except
2. Catch specific exceptions
3. Check logs for error messages

## Future Enhancements

1. **Connection Pooling**: Consider upgrading to PostgreSQL with native pooling
2. **Distributed Locking**: For multi-machine deployment
3. **Query Optimization**: Add query cache for repeated queries
4. **Performance Metrics**: Built-in timing and statistics collection
5. **Deadlock Detection**: Automatic detection and recovery
