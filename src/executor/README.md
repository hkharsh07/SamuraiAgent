# Executor Module - Quick Start Guide

## Overview

The Executor module provides the core execution engine for the Desktop Automation Agent. It continuously polls for ready-to-execute subtasks, executes them atomically, and manages retry logic and error handling.

## Installation

The Executor requires:
- SQLite3 (included with Python)
- The database schema initialized via `src.database.schema.initialize_database()`

```python
from src.database.schema import initialize_database
from src.executor import Executor

# Initialize database once
db_conn = initialize_database()

# Create executor instance
executor = Executor(db_connection=db_conn, desktop_interface=my_interface)
```

## Basic Usage

### Single Subtask Execution

Execute a single subtask directly:

```python
from src.executor import Executor
from src.database.schema import get_default_connection

executor = Executor(db_connection=get_default_connection())

# Execute a subtask
result = executor.execute_subtask(subtask_id="task-123", task_id="parent-456")

print(f"Status: {result.status}")           # 'succeeded', 'failed', or 'retrying'
print(f"Output: {result.output}")           # Result data from action
print(f"Logs: {result.logs}")               # List of log messages
print(f"Error: {result.error_message}")     # Error description if failed
print(f"Retries: {result.retry_count}")     # Number of retries attempted
```

### Continuous Polling (Production Use)

Run the polling loop in a background thread or process:

```python
from src.executor import Executor
from src.desktop_interface import MyDesktopInterface
from src.database.schema import get_default_connection
import threading

# Set up
executor = Executor(
    db_connection=get_default_connection(),
    desktop_interface=MyDesktopInterface(),
    polling_interval_seconds=1.0  # Poll every 1 second
)

# Run in background thread
polling_thread = threading.Thread(target=executor.start_polling, daemon=True)
polling_thread.start()

# Main application code continues...

# When shutting down
executor.stop_polling()
polling_thread.join(timeout=5)
```

## API Reference

### Executor Class

#### `__init__`

```python
Executor(
    db_connection: Optional[DatabaseConnection] = None,
    desktop_interface: Optional[Any] = None,
    polling_interval_seconds: float = 1.0,
    subtask_lock_timeout_ms: int = 5000,
)
```

- `db_connection`: Database connection (uses default if None)
- `desktop_interface`: Instance implementing execute_action(action, parameters)
- `polling_interval_seconds`: Delay between polls (default 1s)
- `subtask_lock_timeout_ms`: Lock timeout for DB operations (default 5s)

#### `start_polling()`

Starts the main polling loop. Runs indefinitely until `stop_polling()` called.

```python
executor.start_polling()  # Blocking call
```

#### `stop_polling()`

Gracefully stops the polling loop.

```python
executor.stop_polling()  # Can be called from another thread
```

#### `execute_subtask(subtask_id, task_id)`

Executes a single subtask atomically.

```python
result = executor.execute_subtask(
    subtask_id="subtask-123",
    task_id="task-456"
)

# Returns ExecutionResult with:
# - status: 'succeeded', 'failed', 'retrying'
# - output: Result data (or None)
# - logs: List of log messages
# - error_message: Error description (or None)
# - error_category: 'transient', 'permanent', 'resource_unavailable'
# - retry_count: Number of retries
# - max_retries: Maximum allowed retries
```

#### `pause_task(task_id)`

Pauses a task and preserves its execution context.

```python
executor.pause_task("task-456")
# Task marked as queued with pause flag
# All running subtasks reverted to 'ready' status
```

#### `resume_task(task_id)`

Resumes a paused task from its preserved context.

```python
executor.resume_task("task-456")
# Pause flag cleared
# Subtasks ready for continued execution
```

### ExecutionResult Class

```python
@dataclass
class ExecutionResult:
    status: str                                 # 'succeeded', 'failed', 'retrying'
    subtask_id: str                            # ID of executed subtask
    task_id: str                               # ID of parent task
    output: Optional[Dict[str, Any]] = None    # Result data
    logs: List[str] = []                       # Execution log messages
    error_message: Optional[str] = None        # Error description
    error_category: Optional[str] = None       # 'transient', 'permanent', etc.
    context_after: Optional[Dict[str, Any]] = None  # Updated context
    retry_count: int = 0                       # Retries attempted
    max_retries: int = 0                       # Max retries allowed
```

### SubtaskExecutionContext Class

```python
@dataclass
class SubtaskExecutionContext:
    id: str                              # Context ID
    task_id: str                         # Parent task ID
    subtask_id: str                      # Subtask ID
    variables: Dict[str, Any]            # Context variables
    state_snapshot: Dict[str, Any]       # Current state
    context_level: str                   # 'global', 'task', 'subtask'
    created_at: float                    # Creation timestamp
    updated_at: float                    # Last update timestamp
    version: int = 1                     # Version for tracking
```

## Error Handling

### Transient Errors

Automatically retried with exponential backoff:
- Connection timeouts
- Resource temporarily locked
- Temporary unavailability

```python
# Example: Network timeout
# Executor automatically retries with backoff: 500ms, 1s, 2s, 4s, 8s
```

### Permanent Errors

Fail immediately without retry:
- File not found
- Permission denied
- Invalid syntax

```python
# Example: File not found
# Executor marks as failed immediately
```

### Custom Error Categorization

Errors are categorized by pattern matching:

```python
error_msg = "Connection timeout"
category = executor._categorize_error(RuntimeError(error_msg))
# Returns: "transient"
```

## Database Integration

### Subtask Table

```sql
SELECT * FROM subtasks WHERE status = 'ready';
-- Executor polls this table
-- Orders by created_at for FIFO scheduling
```

### Execution Logs

```sql
SELECT * FROM execution_logs WHERE task_id = ? ORDER BY timestamp;
-- View all actions taken for a task
```

### Execution Context

```sql
SELECT * FROM execution_context WHERE subtask_id = ? ORDER BY version DESC;
-- Retrieve context history and version tracking
```

### Retry Strategies

```sql
SELECT * FROM retry_strategies WHERE failure_category = ?;
-- Executor queries these for backoff configuration
```

## Examples

### Example 1: Execute a Keyboard Action

```python
from src.executor import Executor
from src.database.schema import initialize_database

# Set up
db_conn = initialize_database()
executor = Executor(db_connection=db_conn, desktop_interface=my_desktop_interface)

# Create a task and subtask in database
task_id = "type-hello-world"
subtask_id = "keyboard-input-1"

# Database setup (typically done by ExecutionPlanner):
with db_conn.transaction() as conn:
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO tasks (id, user_id, original_description, parsed_representation,
                          status, priority_level, created_at, metadata)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (task_id, "user1", "Type hello world", "{}", "queued", "Normal", 
          datetime.now().timestamp(), "{}"))
    
    cursor.execute("""
        INSERT INTO subtasks (id, task_id, action, parameters, status,
                             retry_count, max_retries, created_at, output_data)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (subtask_id, task_id, "keyboard", '{"keys": ["h","e","l","l","o"]}',
          "ready", 0, 3, datetime.now().timestamp(), "{}"))

# Execute the subtask
result = executor.execute_subtask(subtask_id, task_id)

print(f"Execution: {result.status}")
print(f"Output: {result.output}")
print(f"Logs: {result.logs}")
```

### Example 2: Poll for Multiple Subtasks

```python
from src.executor import Executor
from src.database.schema import get_default_connection
import threading
import time

executor = Executor(db_connection=get_default_connection())

# Run polling in background
thread = threading.Thread(target=executor.start_polling, daemon=True)
thread.start()

# Let it run for a while
time.sleep(30)

# Stop gracefully
executor.stop_polling()
thread.join(timeout=5)
```

### Example 3: Pause and Resume

```python
# During task execution
executor.pause_task("task-456")
print("Task paused - context preserved")

# Later, resume the task
executor.resume_task("task-456")
print("Task resumed from context")
```

## Performance Tuning

### Polling Interval

Adjust based on expected subtask creation rate:

```python
# High throughput (many subtasks)
executor = Executor(polling_interval_seconds=0.1)  # Poll every 100ms

# Low throughput (few subtasks)
executor = Executor(polling_interval_seconds=5.0)  # Poll every 5 seconds
```

### Database Connection Pool

For PostgreSQL (production):

```python
from sqlalchemy import create_engine, pool

engine = create_engine(
    'postgresql://user:pass@localhost/dbname',
    poolclass=pool.QueuePool,
    pool_size=10,
    max_overflow=20
)
```

### Multiple Executor Instances

Run multiple Executor instances for concurrency:

```python
import threading

executors = []
for i in range(4):  # 4 concurrent executors
    executor = Executor(desktop_interface=my_interface)
    thread = threading.Thread(target=executor.start_polling, daemon=True)
    thread.start()
    executors.append(executor)

# All 4 executors poll simultaneously
# Database prevents race conditions
```

## Troubleshooting

### Issue: Subtasks Not Executing

**Cause**: Status not set to 'ready'

```python
# Check subtask status
SELECT status, error_message FROM subtasks WHERE id = ?;

# Should be 'ready' for polling to pick it up
```

**Solution**: Ensure ExecutionPlanner sets status='ready' when dependencies met

### Issue: High Retry Count

**Cause**: Transient errors occurring repeatedly

```python
# Check error logs
SELECT error_category, error_message, timestamp 
FROM execution_logs 
WHERE subtask_id = ? 
ORDER BY timestamp DESC 
LIMIT 20;
```

**Solution**: Check for network/resource issues, adjust retry strategy

### Issue: Executor Not Starting

**Cause**: Database not initialized

```python
# Always initialize first
from src.database.schema import initialize_database
db_conn = initialize_database()
```

**Solution**: Call `initialize_database()` before creating Executor

## Testing

Run unit tests:

```bash
pytest tests/test_executor.py -v
```

Run specific test:

```bash
pytest tests/test_executor.py::TestExecutorPollingMechanism::test_execute_subtask_success -v
```

## Contributing

When modifying Executor:

1. Update tests in `tests/test_executor.py`
2. Run full test suite to ensure no regressions
3. Update documentation in this file if API changes
4. Consider performance impact on high-load scenarios

