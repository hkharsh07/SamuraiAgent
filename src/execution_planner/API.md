# ExecutionPlanner API Reference

## Overview

The ExecutionPlanner component decomposes user tasks into atomic subtasks with dependency DAGs, validates execution feasibility, and persists results to the database.

---

## Main Class: ExecutionPlanner

### Constructor

```python
ExecutionPlanner(db_connection: DatabaseConnection) -> ExecutionPlanner
```

**Parameters**:
- `db_connection`: Database connection for task and subtask queries/writes

**Example**:
```python
from src.database.schema import initialize_database
from src.execution_planner.planner import ExecutionPlanner

db_conn = initialize_database()
planner = ExecutionPlanner(db_conn)
```

---

## Core Methods

### 1. decompose_task()

```python
def decompose_task(self, task_id: str) -> DecompositionResult
```

**Purpose**: Main entry point for task decomposition

**Parameters**:
- `task_id` (str): Unique identifier of task to decompose (from tasks table)

**Returns**: `DecompositionResult` object containing:
- `task_id`: Task being decomposed
- `subtasks`: List of Subtask objects
- `dependencies`: List of SubtaskDependency objects
- `validation_passed`: Boolean success status
- `error_messages`: List of error strings if validation failed
- `topo_sort_order`: Execution order (subtask IDs)

**Process**:
1. Fetches task from database
2. Parses task representation
3. Applies decomposition strategy (sequential/parallel/conditional)
4. Generates atomic subtasks
5. Builds dependency DAG
6. Validates DAG (no cycles, reachable goals)
7. Performs topological sort
8. Writes to database atomically
9. Updates task status to 'queued' (on success) or 'decomposition_failed' (on error)

**Example**:
```python
result = planner.decompose_task("task_12345")

if result.validation_passed:
    print(f"Generated {len(result.subtasks)} subtasks")
    print(f"Execution order: {result.topo_sort_order}")
    
    for subtask in result.subtasks:
        print(f"  ID: {subtask.id}")
        print(f"  Action: {subtask.action}")
        print(f"  Parameters: {subtask.parameters}")
else:
    print(f"Decomposition failed:")
    for error in result.error_messages:
        print(f"  - {error}")
```

---

### 2. compute_execution_plan()

```python
def compute_execution_plan(self) -> Optional[Dict]
```

**Purpose**: Compute next executable subtasks from queued tasks

**Parameters**: None

**Returns**: Dict with execution plan or None if no tasks pending:
```python
{
    'task_id': str,              # Associated task
    'next_subtasks': List[str],  # Subtask IDs ready for execution
    'total_subtasks': int,       # Total subtasks for this task
    'topo_sort_order': List[str] # Complete execution order
}
```

**Process**:
1. Queries for pending tasks with 'accepted' status
2. Updates task status to 'decomposing'
3. Calls decompose_task()
4. Identifies subtasks with satisfied dependencies
5. Returns execution plan

**Example**:
```python
plan = planner.compute_execution_plan()

if plan:
    print(f"Task: {plan['task_id']}")
    print(f"Ready subtasks: {plan['next_subtasks']}")
    print(f"Total: {plan['total_subtasks']}")
else:
    print("No pending tasks")
```

---

## Data Classes

### Subtask

```python
@dataclass
class Subtask:
    id: str                    # Unique subtask ID
    task_id: str              # Parent task ID
    action: str               # Action type: 'keyboard', 'mouse', 'file_op', 'app_launch', 'wait'
    parameters: Dict          # Action-specific parameters
    status: str = 'pending'   # Current status
    retry_count: int = 0      # Number of retry attempts
    max_retries: int = 3      # Maximum retry limit
    created_at: float = None  # Timestamp of creation
```

**Action Types**:
- `keyboard`: Text input, key press, shortcuts
- `mouse`: Mouse movement, clicks, drag-and-drop
- `file_op`: File/directory operations
- `app_launch`: Application launch
- `app_close`: Application termination
- `wait`: Delay/pause

**Example Parameters**:
```python
# Keyboard action
{'text': 'hello world', 'speed_ms': 50}

# Mouse action
{'action': 'click', 'x': 100, 'y': 200, 'button': 'left'}

# File operation
{'operation': 'create', 'path': '/home/user/test.txt'}

# Application launch
{'app_name': 'Notepad', 'args': ['file.txt']}

# Wait action
{'duration_ms': 2000}
```

---

### SubtaskDependency

```python
@dataclass
class SubtaskDependency:
    subtask_id: str               # Dependent subtask
    depends_on_subtask_id: str   # Required subtask
    dependency_type: str = 'sequential'  # Type of dependency
```

**Dependency Types**:
- `sequential`: One must complete before the other starts
- `conditional`: Depends on specific conditions
- `resource_lock`: Resource exclusivity required

---

### DecompositionResult

```python
@dataclass
class DecompositionResult:
    task_id: str
    subtasks: List[Subtask]
    dependencies: List[SubtaskDependency]
    validation_passed: bool
    error_messages: List[str]
    topo_sort_order: List[str]  # Execution order
```

---

## Helper Components

### DAGValidator

Validates and analyzes dependency DAGs

```python
from src.execution_planner.dag_validator import DAGValidator

validator = DAGValidator()
```

**Key Methods**:

#### validate_dag()
```python
def validate_dag(self, subtask_ids: Set[str], 
                dependencies: Dict[str, List[str]]) -> Tuple[bool, List[str]]
```
- Checks for cycles, self-loops, missing references
- Returns (is_valid, error_messages)

#### topological_sort()
```python
def topological_sort(self, subtask_ids: Set[str], 
                    dependencies: Dict[str, List[str]]) -> List[str]
```
- Returns subtasks in execution order
- Raises ValueError if cycles detected

#### get_subtasks_with_satisfied_dependencies()
```python
def get_subtasks_with_satisfied_dependencies(
    self, completed_subtask_ids: Set[str],
    subtask_ids: Set[str],
    dependencies: Dict[str, List[str]]
) -> Set[str]
```
- Returns subtasks ready to execute
- All dependencies must be in completed set

---

### TaskDecomposer

Decomposes tasks using strategy-based approach with advanced features:
- Recursive task breakdown (multi-level decomposition)
- Resource dependency analysis (file paths, applications)
- Multiple dependency strategies (sequential, parallel, conditional)
- Goal achievement validation
- Circular dependency prevention

```python
from src.execution_planner.decomposer import TaskDecomposer, DependencyType

decomposer = TaskDecomposer()

# Basic decomposition
subtasks, is_valid = decomposer.decompose_task(
    task_description="Open Notepad, type hello, press enter, then close",
    parsed_representation={
        'goals': ['open notepad', 'type hello', 'press enter', 'close notepad'],
        'dependencies': 'sequential'
    }
)

if is_valid:
    for s in subtasks:
        print(f"Action: {s.action}")
        print(f"Parameters: {s.parameters}")
        print(f"Dependencies: {s.prerequisite_subtask_ids}")
        print(f"Resource deps: {s.resource_dependencies}")
        print(f"Resource conflicts: {s.resource_conflicts}")
```

**Key Features**:

#### Recursive Decomposition
- Automatically breaks down complex goals into simpler subtasks
- Maximum recursion depth prevents infinite decomposition
- Detects compound goals with conjunctions (and, then, also)

#### Resource Dependency Analysis
- Identifies file paths and applications accessed by each subtask
- Detects resource conflicts (concurrent access restrictions)
- Establishes implicit dependencies (write before read)

**Example**:
```python
# File write creates implicit dependency for subsequent reads
subtasks = [
    SubtaskDefinition(action='file_op', 
                      parameters={'operation': 'write', 'path': 'data.txt'}),
    SubtaskDefinition(action='file_op',
                      parameters={'operation': 'read', 'path': 'data.txt'})
]
decomposer._analyze_resource_dependencies(subtasks)
# Second subtask now depends on first due to resource analysis
```

#### Supported Strategies
- **Sequential** (default): Later tasks depend on earlier ones - each subtask waits for previous completion
- **Parallel**: All tasks independent - can execute concurrently
- **Conditional**: Custom dependency logic - execute only if conditions met

---

## Enhanced Data Model

### SubtaskDefinition

```python
@dataclass
class SubtaskDefinition:
    action: str                              # Action type
    parameters: Dict                         # Action parameters
    prerequisite_subtask_ids: List[str] = []  # Dependencies
    resource_dependencies: Set[str] = {}     # Resources needed
    resource_conflicts: Set[str] = {}        # Resource exclusivity
    estimated_complexity: int = 1            # Complexity 1-10
    is_atomic: bool = True                   # Cannot decompose further
    description: str = ""                    # Human-readable description
```

### DependencyType Enum

```python
class DependencyType(str, Enum):
    SEQUENTIAL = "sequential"       # B must wait for A
    PARALLEL = "parallel"           # Can execute concurrently
    CONDITIONAL = "conditional"     # B only if A succeeds
    RESOURCE_LOCK = "resource_lock" # Resource exclusivity
```

---

## Advanced Decomposer Methods

---

## Database Schema Integration

ExecutionPlanner interacts with these tables:

### Read From
- `tasks`: Fetches task records
  - Columns: id, original_description, parsed_representation, status

### Write To
- `subtasks`: Stores generated subtasks
  - Columns: id, task_id, action, parameters, status, retry_count, max_retries, created_at
  
- `subtask_dependencies`: Stores dependency edges
  - Columns: subtask_id, depends_on_subtask_id, dependency_type

### Update
- `tasks`: Updates status and timestamp
  - New status: 'queued' (success) or 'decomposition_failed' (error)

---

## Error Handling

All errors are captured in `DecompositionResult.error_messages`

**Common Errors**:

| Error | Cause | Resolution |
|-------|-------|-----------|
| "Task not found" | Invalid task_id | Verify task exists in database |
| "Circular dependency detected" | DAG has cycle | Review task decomposition logic |
| "Subtask sequence does not achieve task goal" | Validation failed | Check parsed_representation and goals |
| "Database write failed" | Transaction error | Check database connectivity |
| "Task decomposition failed" | Decomposer returned invalid result | Review task description clarity |

---

## Example Workflows

### Complete Task Decomposition

```python
# Initialize
db_conn = initialize_database()
planner = ExecutionPlanner(db_conn)

# Decompose single task
task_id = "task_001"
result = planner.decompose_task(task_id)

if result.validation_passed:
    print(f"✓ Decomposed into {len(result.subtasks)} subtasks")
    
    # Print subtasks
    for subtask in result.subtasks:
        print(f"\n{subtask.id}:")
        print(f"  Action: {subtask.action}")
        print(f"  Parameters: {subtask.parameters}")
    
    # Print dependencies
    for dep in result.dependencies:
        print(f"\n{dep.subtask_id} depends on {dep.depends_on_subtask_id}")
    
    # Print execution order
    print(f"\nExecution order: {result.topo_sort_order}")
else:
    print("✗ Decomposition failed:")
    for error in result.error_messages:
        print(f"  - {error}")
```

### Continuous Execution Planning

```python
# Process all pending tasks
while True:
    plan = planner.compute_execution_plan()
    
    if not plan:
        print("No pending tasks")
        break
    
    print(f"Processing task {plan['task_id']}")
    print(f"Ready for execution: {plan['next_subtasks']}")
    
    # Hand off to Executor
    # (covered in Executor component)
```

---

## Performance Considerations

1. **Database Queries**: Minimize round-trips by reading complete task records
2. **DAG Validation**: O(V + E) complexity; acceptable for typical task sizes
3. **Topological Sort**: O(V + E) using Kahn's algorithm
4. **Memory**: Subtask and dependency lists stored in memory during decomposition

---

## Thread Safety

- ExecutionPlanner is **thread-safe** for read operations
- Database transactions ensure atomicity for writes
- Multiple planner instances can run concurrently

---

## Advanced Decomposer Methods

### Goal Inference

```python
def _infer_goals(self, task_description: str) -> List[str]
```
Automatically identifies individual goals within task description by splitting on:
- Punctuation (periods, commas, semicolons)
- Conjunctions (and, then, also, subsequently)

**Example**:
```python
goals = decomposer._infer_goals("Type hello. Press enter. Wait 2 seconds.")
# Returns: ['type hello', 'press enter', 'wait 2 seconds']
```

### Resource Dependency Analysis

```python
def _analyze_resource_dependencies(self, subtasks: List[SubtaskDefinition]) -> None
```
Analyzes subtasks to identify:
- Resources (files, applications)
- Resource conflicts
- Implicit dependencies (write-then-read patterns)

**Modifies subtasks in-place**:
- Populates `resource_dependencies` set
- Populates `resource_conflicts` set
- Adds implicit `prerequisite_subtask_ids` where needed

### Dependency Strategy Inference

```python
def _infer_dependency_strategy(self, task_description: str) -> str
```
Automatically determines execution pattern:
- Returns `'sequential'` for sequential tasks
- Returns `'parallel'` for concurrent execution
- Returns `'conditional'` for branching logic

**Keywords detected**:
```python
# Parallel indicators
'simultaneously', 'at the same time', 'concurrently', 'together'

# Conditional indicators
' if ', 'unless', 'otherwise', ' else '
```

### Goal Achievement Validation

```python
def _validate_goal_achievement(self, subtasks: List[SubtaskDefinition], 
                              goals: List[str]) -> bool
```
Validates that decomposed subtasks achieve all original goals:
- Maps each goal to required action type
- Verifies subtask exists for each required action
- Uses word-boundary matching to avoid false positives

**Returns**: `True` if all goals achievable, `False` otherwise

---

## Action Detection

The decomposer recognizes these action types and patterns:

### Keyboard Actions
- **Keywords**: type, press, send, shortcut, ctrl, alt, shift
- **Parameters**: 
  - `text`: String to type
  - `keys`: List of modifier keys for shortcuts
- **Examples**:
  - "Type hello world" → `{'text': 'hello world'}`
  - "Press Ctrl+C" → `{'keys': ['ctrl', 'c']}`

### Mouse Actions
- **Keywords**: click, move, drag, double, right-click
- **Variants**: double-click, right-click, drag-and-drop
- **Parameters**:
  - `action`: Type of action (click, double_click, drag_and_drop, move)
  - `button`: Mouse button (left, right, middle)
- **Examples**:
  - "Double click file" → `{'action': 'double_click'}`
  - "Drag to folder" → `{'action': 'drag_and_drop'}`

### File Operations
- **Keywords**: create, delete, rename, copy, move, read, write, file, directory
- **Sub-types**:
  - `create`: create, new, write, make, generate
  - `delete`: delete, remove, erase, destroy
  - `copy`: copy, duplicate, backup
  - `move`: move, cut, rename, transfer
  - `read`: read, open, view, show, display
- **Parameters**:
  - `operation`: Type of file operation
  - `path`: File or directory path
- **Examples**:
  - "Create file test.txt" → `{'operation': 'create', 'path': 'test.txt'}`
  - "Remove old.dat" → `{'operation': 'delete', 'path': 'old.dat'}`

### Application Operations
- **Launch keywords**: open, launch, start, run, application, app, program
- **Close keywords**: close, quit, exit, terminate, kill
- **Parameters**:
  - `app_name`: Application name
  - `args`: Optional command-line arguments
  - `force`: Force termination (for close)
- **Examples**:
  - "Open Notepad" → `{'app_name': 'notepad'}`
  - "Launch Chrome" → `{'app_name': 'chrome'}`

### Wait/Delay Actions
- **Keywords**: wait, pause, delay, sleep, hold
- **Duration formats**:
  - "wait 5 seconds" → `{'duration_ms': 5000}`
  - "wait 500ms" → `{'duration_ms': 500}`
  - "wait 2 minutes" → `{'duration_ms': 120000}`
- **Parameters**:
  - `duration_ms`: Duration in milliseconds (default: 1000)

---

## Integration Points

1. **CommandAcceptor** (upstream): Provides 'accepted' tasks in database
2. **Executor** (downstream): Consumes subtasks in 'queued' status
3. **Monitor** (observability): Tracks state changes
4. **QueryService** (reporting): Queries decomposition history

