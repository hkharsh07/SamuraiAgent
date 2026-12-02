# Desktop Automation Agent - Database Schema Documentation

## Overview

The database schema implements the **Persistence-as-Boundary Architecture** for the Desktop Automation Agent. All execution state flows through a central SQLite database, enabling crash recovery, safe concurrent execution, and complete auditability.

## Database Initialization

### Quick Start

```python
from src.database import initialize_database

# Initialize with default path (.kiro/db/desktop_agent.db)
db = initialize_database()

# Or specify custom path
db = initialize_database("/path/to/custom.db")
```

The `initialize_database()` function:
1. Creates the `.kiro/db/` directory if needed
2. Creates all 8 tables with proper constraints
3. Creates 9 indexes for query optimization
4. Inserts default retry strategy configurations
5. Is idempotent (safe to call multiple times)

## Tables

### 1. tasks
Stores user-submitted task objectives.

**Columns:**
- `id` (TEXT PRIMARY KEY): Unique task identifier
- `user_id` (TEXT NOT NULL): User who submitted the task
- `original_description` (TEXT NOT NULL): Natural language task description
- `parsed_representation` (TEXT NOT NULL): JSON structured representation
- `status` (TEXT NOT NULL): Task status (accepted, decomposing, queued, running, completed, failed, decomposition_failed)
- `priority_level` (TEXT NOT NULL): Priority (Critical, High, Normal, Low)
- `created_at` (REAL NOT NULL): Unix timestamp of creation
- `scheduled_time` (REAL): Optional scheduled execution time
- `completion_time` (REAL): Time task completed
- `result_summary` (TEXT): Summary of execution result
- `metadata` (TEXT): Additional task metadata as JSON

**Constraints:**
- status must be one of the valid values
- priority_level must be one of the valid values

### 2. subtasks
Atomic actions decomposed from tasks.

**Columns:**
- `id` (TEXT PRIMARY KEY): Unique subtask identifier
- `task_id` (TEXT NOT NULL, FK): References parent task
- `action` (TEXT NOT NULL): Action type (keyboard, mouse, file_op, app_launch, etc.)
- `parameters` (TEXT NOT NULL): JSON action parameters
- `status` (TEXT NOT NULL): Execution status (pending, ready, running, succeeded, failed, skipped)
- `retry_count` (INTEGER DEFAULT 0): Number of retry attempts
- `max_retries` (INTEGER DEFAULT 3): Maximum allowed retries
- `created_at` (REAL NOT NULL): Unix timestamp of creation
- `started_at` (REAL): Time execution started
- `completed_at` (REAL): Time execution completed
- `error_message` (TEXT): Error message if failed
- `error_category` (TEXT): Error type (transient, permanent, resource_unavailable)
- `output_data` (TEXT): Result data as JSON

**Constraints:**
- Foreign key to tasks table
- status must be one of the valid values
- error_category must be one of the valid values or NULL

### 3. subtask_dependencies
Represents the DAG (Directed Acyclic Graph) of subtask dependencies.

**Columns:**
- `subtask_id` (TEXT NOT NULL, FK): Dependent subtask
- `depends_on_subtask_id` (TEXT NOT NULL, FK): Prerequisite subtask
- `dependency_type` (TEXT NOT NULL): Type of dependency (sequential, conditional, resource_lock)

**Constraints:**
- Primary key: (subtask_id, depends_on_subtask_id)
- Foreign keys to subtasks table
- No circular dependencies enforced by application logic
- dependency_type must be one of the valid values

**Key Invariant:**
Executing subtasks in dependency order (topological sort) guarantees task goal achievement.

### 4. execution_context
Preserved execution state for pause/resume functionality.

**Columns:**
- `id` (TEXT PRIMARY KEY): Context identifier
- `task_id` (TEXT NOT NULL, FK): References task
- `subtask_id` (TEXT NOT NULL, FK): References subtask
- `variables` (TEXT NOT NULL): JSON task/subtask variables
- `state_snapshot` (TEXT NOT NULL): Complete execution state as JSON
- `context_level` (TEXT NOT NULL): Scope (global, task, subtask)
- `created_at` (REAL NOT NULL): Creation timestamp
- `updated_at` (REAL NOT NULL): Last update timestamp
- `version` (INTEGER NOT NULL): Version for debugging/conflict detection

**Constraints:**
- Foreign keys to tasks and subtasks tables
- context_level must be one of the valid values

**Key Invariant:**
Context is updated atomically with each subtask status change. Resume state is byte-equivalent to paused state.

### 5. execution_logs
Detailed log of all actions taken during execution.

**Columns:**
- `id` (TEXT PRIMARY KEY): Log entry identifier
- `task_id` (TEXT NOT NULL, FK): References task
- `subtask_id` (TEXT, FK): References subtask (NULL for task-level logs)
- `timestamp` (REAL NOT NULL): Unix timestamp
- `log_level` (TEXT NOT NULL): Log level (DEBUG, INFO, WARN, ERROR)
- `component` (TEXT NOT NULL): Source component (Executor, DesktopInterface, Monitor, etc.)
- `action_type` (TEXT NOT NULL): Type of action performed
- `action_details` (TEXT): JSON details of action/result
- `message` (TEXT NOT NULL): Human-readable log message
- `stack_trace` (TEXT): Stack trace if error occurred

**Constraints:**
- Foreign keys to tasks and subtasks tables
- log_level must be one of the valid values

**Key Invariant:**
All actions logged BEFORE status update. Logs are immutable after insertion.

### 6. desktop_state_snapshots
Periodic snapshots of desktop state for change detection.

**Columns:**
- `id` (TEXT PRIMARY KEY): Snapshot identifier
- `timestamp` (REAL NOT NULL): Unix timestamp of snapshot
- `running_apps` (TEXT NOT NULL): JSON list of running applications
- `file_system_state` (TEXT NOT NULL): JSON file tree and recent changes
- `system_resources` (TEXT NOT NULL): JSON with CPU, memory, disk usage
- `watched_directory_id` (TEXT): Optional watched directory identifier
- `snapshot_hash` (TEXT): Hash for efficient delta detection

**Key Invariant:**
Baseline snapshots detect deltas. Change events record granular modifications.

### 7. state_change_events
Granular state change events detected by Monitor.

**Columns:**
- `id` (TEXT PRIMARY KEY): Event identifier
- `timestamp` (REAL NOT NULL): Unix timestamp
- `change_type` (TEXT NOT NULL): Type of change (app_launched, app_closed, file_created, file_modified, file_deleted, resource_alert)
- `resource_id` (TEXT NOT NULL): App name, file path, or resource type
- `details` (TEXT NOT NULL): JSON event details
- `related_task_id` (TEXT, FK): Optional link to related task

**Constraints:**
- change_type must be one of the valid values
- Foreign key to tasks table

### 8. retry_strategies
Configuration for error recovery retry strategies.

**Columns:**
- `failure_category` (TEXT PRIMARY KEY): Error category (transient, permanent, network, resource_unavailable)
- `max_retries` (INTEGER NOT NULL): Maximum retry attempts
- `initial_delay_ms` (INTEGER NOT NULL): Initial retry delay in milliseconds
- `backoff_multiplier` (REAL NOT NULL): Exponential backoff multiplier
- `max_delay_ms` (INTEGER NOT NULL): Maximum delay cap in milliseconds

**Default Strategies:**
| Category | Max Retries | Initial Delay | Multiplier | Max Delay |
|----------|-------------|---------------|-----------|-----------|
| transient | 5 | 500ms | 2.0 | 30000ms |
| permanent | 0 | 0ms | 1.0 | 0ms |
| network | 3 | 1000ms | 1.5 | 60000ms |
| resource_unavailable | 3 | 1000ms | 2.0 | 30000ms |

**Retry Formula:**
```
delay_n = min(initial_delay_ms × (backoff_multiplier ^ attempt_count), max_delay_ms)
```

## Indexes

The following indexes optimize common queries:

| Index Name | Table | Columns | Purpose |
|-----------|-------|---------|---------|
| idx_tasks_status | tasks | status | Filter tasks by status |
| idx_tasks_created_at | tasks | created_at | Time-range queries |
| idx_tasks_priority | tasks | priority_level | Priority-based ordering |
| idx_subtasks_task_id | subtasks | task_id | Find subtasks for a task |
| idx_subtasks_status | subtasks | status | Filter subtasks by status |
| idx_execution_logs_task_id | execution_logs | task_id | Retrieve task logs |
| idx_execution_logs_timestamp | execution_logs | timestamp | Time-range log queries |
| idx_state_changes_timestamp | state_change_events | timestamp | Recent state changes |
| idx_state_changes_change_type | state_change_events | change_type | Filter by event type |

## API Reference

### DatabaseConnection

Manages SQLite connections with transaction support.

```python
from src.database import DatabaseConnection

# Create connection
db_conn = DatabaseConnection("/path/to/db.db")

# Get raw connection
conn = db_conn.get_connection()

# Use transaction context manager
with db_conn.transaction() as conn:
    cursor = conn.cursor()
    cursor.execute("INSERT INTO tasks ...")
    # Auto-commits on success, rolls back on exception

# Use read-only connection
with db_conn.read_connection() as conn:
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tasks")
```

### TransactionManager

Provides high-level transaction operations.

```python
from src.database import TransactionManager, get_default_connection

tm = TransactionManager(get_default_connection())

# Execute atomic operation
def insert_task(cursor):
    cursor.execute("INSERT INTO tasks ...")
    return "inserted"

result = tm.execute_atomic(insert_task)

# Read queries
rows = tm.read_query("SELECT * FROM tasks WHERE status = ?", ("accepted",))
row = tm.read_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
```

## Key Invariants

1. **Task Completeness**: Every task has exactly one entry in tasks table; completed tasks have completion_time set
2. **Subtask DAG Validity**: No circular dependencies in subtask_dependencies; all referenced subtasks exist
3. **Context Freshness**: Execution context updated atomically with each subtask status change
4. **Log Completeness**: Every action logged before status update; logs are immutable
5. **State Change Audit**: State snapshots capture full state; change events record granular deltas
6. **Retry Limits**: retry_count ≤ max_retries; exceeded retries mark subtask permanently failed
7. **Foreign Key Integrity**: All foreign key constraints enforced; referential integrity maintained

## Crash Recovery

The database-centric design ensures automatic crash recovery:

1. On system failure, in-progress work is preserved in the database
2. On restart, components resume from database state as if uninterrupted
3. Atomic transactions prevent partial updates
4. Execution logs provide complete audit trail of what was done

## Concurrency

Safe concurrent execution is guaranteed by:

1. SQLite's built-in transaction serialization
2. Foreign key constraints preventing data corruption
3. Atomic status updates prevent race conditions
4. Multiple Executor instances can safely share database
5. Lock contention is minimal (short, fast transactions)

## Migration and Maintenance

### Backup

```bash
cp .kiro/db/desktop_agent.db .kiro/db/desktop_agent.db.backup
```

### Inspection

```bash
sqlite3 .kiro/db/desktop_agent.db ".schema"
sqlite3 .kiro/db/desktop_agent.db ".tables"
```

### Development vs. Production

- **Development**: SQLite (local file-based)
- **Production**: Migrate to PostgreSQL with connection pooling for better concurrency

## Schema Versioning

Current version: **1.0** (stable)

Future upgrades will maintain backward compatibility and include migration scripts.
