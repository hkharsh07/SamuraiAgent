"""
ExecutionPlanner component for Desktop Automation Agent.

Decomposes accepted tasks into atomic subtasks with dependency DAGs,
validates that subtask sequences achieve task goals, and writes results
to the database.
"""

import json
import logging
import uuid
import sqlite3
from typing import Dict, List, Set, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime

from src.database.schema import DatabaseConnection, TransactionManager
from src.database.state import promote_ready_subtasks
from src.models.enums import SubtaskStatus, TaskStatus
from .decomposer import TaskDecomposer, SubtaskDefinition
from .dag_validator import DAGValidator


logger = logging.getLogger(__name__)


@dataclass
class Subtask:
    """Representation of a subtask."""
    id: str
    task_id: str
    action: str
    parameters: Dict
    status: str = SubtaskStatus.PENDING.value
    retry_count: int = 0
    max_retries: int = 3
    created_at: float = None
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.now().timestamp()


@dataclass
class SubtaskDependency:
    """Representation of a dependency between subtasks."""
    subtask_id: str
    depends_on_subtask_id: str
    dependency_type: str = 'sequential'  # 'sequential', 'conditional', 'resource_lock'


@dataclass
class DecompositionResult:
    """Result of task decomposition."""
    task_id: str
    subtasks: List[Subtask]
    dependencies: List[SubtaskDependency]
    validation_passed: bool
    error_messages: List[str]
    topo_sort_order: List[str]  # Subtask IDs in execution order


class ExecutionPlanner:
    """
    ExecutionPlanner decomposes tasks into subtasks with dependency DAGs.
    
    Responsibilities:
    - Query tasks table for pending/scheduled tasks
    - Decompose tasks into atomic subtasks
    - Analyze dependencies and build DAG
    - Validate that subtasks achieve task goal
    - Write subtasks and dependencies to database
    - Enforce scheduling and prioritization logic
    """
    
    def __init__(self, db_connection: DatabaseConnection):
        """
        Initialize ExecutionPlanner.
        
        Args:
            db_connection: DatabaseConnection for database operations
        """
        self.db_connection = db_connection
        self.transaction_manager = TransactionManager(db_connection)
        self.decomposer = TaskDecomposer()
        self.dag_validator = DAGValidator()
    
    def decompose_task(self, task_id: str) -> DecompositionResult:
        """
        Decompose a task into atomic subtasks with dependencies.
        
        This is the main entry point for task decomposition. It:
        1. Fetches the task from the database
        2. Decomposes it using the decomposition strategy
        3. Validates the resulting DAG
        4. Writes subtasks and dependencies to the database
        5. Updates task status to 'queued'
        
        Args:
            task_id: Task ID to decompose
            
        Returns:
            DecompositionResult with subtasks, dependencies, and validation status
        """
        # Fetch task from database
        task = self._fetch_task(task_id)
        if not task:
            return DecompositionResult(
                task_id=task_id,
                subtasks=[],
                dependencies=[],
                validation_passed=False,
                error_messages=[f"Task {task_id} not found in database"],
                topo_sort_order=[]
            )
        
        # Parse task representation
        try:
            parsed_representation = json.loads(task['parsed_representation'])
        except json.JSONDecodeError:
            parsed_representation = {}
        
        # Decompose task into subtasks
        subtask_defs, decompose_valid = self.decomposer.decompose_task(
            task['original_description'],
            parsed_representation
        )
        
        if not decompose_valid:
            # Mark task as decomposition_failed
            self._update_task_status(task_id, 'decomposition_failed')
            return DecompositionResult(
                task_id=task_id,
                subtasks=[],
                dependencies=[],
                validation_passed=False,
                error_messages=["Task decomposition failed"],
                topo_sort_order=[]
            )
        
        # Convert SubtaskDefinition to Subtask objects
        subtasks = []
        subtask_id_map = {}  # Map from index to generated ID
        
        for i, subtask_def in enumerate(subtask_defs):
            subtask_id = f"{task_id}_subtask_{i}_{uuid.uuid4().hex[:8]}"
            subtask_id_map[i] = subtask_id
            
            subtasks.append(Subtask(
                id=subtask_id,
                task_id=task_id,
                action=subtask_def.action,
                parameters=subtask_def.parameters
            ))
        
        # Build dependency DAG
        dependencies, dep_dict = self._build_dependency_dag(
            subtasks, subtask_defs, subtask_id_map
        )
        
        # Validate DAG
        subtask_ids = {s.id for s in subtasks}
        dag_valid, dag_errors = self.dag_validator.validate_dag(subtask_ids, dep_dict)
        
        if not dag_valid:
            self._update_task_status(task_id, 'decomposition_failed')
            return DecompositionResult(
                task_id=task_id,
                subtasks=subtasks,
                dependencies=dependencies,
                validation_passed=False,
                error_messages=dag_errors,
                topo_sort_order=[]
            )
        
        # Perform topological sort
        try:
            topo_sort_order = self.dag_validator.topological_sort(subtask_ids, dep_dict)
        except ValueError as e:
            self._update_task_status(task_id, 'decomposition_failed')
            return DecompositionResult(
                task_id=task_id,
                subtasks=subtasks,
                dependencies=dependencies,
                validation_passed=False,
                error_messages=[str(e)],
                topo_sort_order=[]
            )
        
        # Validate that subtask sequence achieves task goal
        goal_achievement_valid = self._validate_goal_achievement(
            subtasks, parsed_representation
        )
        
        if not goal_achievement_valid:
            self._update_task_status(task_id, 'decomposition_failed')
            return DecompositionResult(
                task_id=task_id,
                subtasks=subtasks,
                dependencies=dependencies,
                validation_passed=False,
                error_messages=["Subtask sequence does not achieve task goal"],
                topo_sort_order=topo_sort_order
            )
        
        # Write subtasks and dependencies to database
        try:
            self._write_subtasks_to_db(subtasks, dependencies)
        except Exception as e:
            self._update_task_status(task_id, 'decomposition_failed')
            return DecompositionResult(
                task_id=task_id,
                subtasks=subtasks,
                dependencies=dependencies,
                validation_passed=False,
                error_messages=[f"Database write failed: {str(e)}"],
                topo_sort_order=topo_sort_order
            )
        
        # Update task status to 'queued'
        self._update_task_status(task_id, 'queued')
        
        return DecompositionResult(
            task_id=task_id,
            subtasks=subtasks,
            dependencies=dependencies,
            validation_passed=True,
            error_messages=[],
            topo_sort_order=topo_sort_order
        )
    
    def _fetch_task(self, task_id: str) -> Optional[Dict]:
        """
        Fetch task record from database.
        
        Args:
            task_id: Task ID to fetch
            
        Returns:
            Task record or None if not found
        """
        try:
            result = self.transaction_manager.read_one(
                "SELECT * FROM tasks WHERE id = ?",
                (task_id,)
            )
            return dict(result) if result else None
        except Exception:
            logger.exception("Error fetching task %s", task_id)
            return None
    
    def _build_dependency_dag(
        self,
        subtasks: List[Subtask],
        subtask_defs: List[SubtaskDefinition],
        subtask_id_map: Dict[int, str]
    ) -> Tuple[List[SubtaskDependency], Dict[str, List[str]]]:
        """
        Build dependency DAG from subtask definitions.
        
        Args:
            subtasks: List of Subtask objects
            subtask_defs: List of SubtaskDefinition objects
            subtask_id_map: Mapping from index to generated subtask ID
            
        Returns:
            Tuple of (SubtaskDependency list, dependency dict)
            - SubtaskDependency list: List of dependencies
            - dependency dict: Dict mapping subtask_id -> list of depends_on_subtask_ids
        """
        dependencies = []
        dep_dict = {s.id: [] for s in subtasks}
        
        for i, subtask_def in enumerate(subtask_defs):
            subtask_id = subtask_id_map[i]
            
            # Add dependencies from SubtaskDefinition
            for prereq_index_str in subtask_def.prerequisite_subtask_ids:
                # Handle both string indices and actual IDs
                try:
                    # Try to parse as index (e.g., "subtask_0")
                    if prereq_index_str.startswith('subtask_'):
                        prereq_index = int(prereq_index_str.split('_')[1])
                    else:
                        prereq_index = int(prereq_index_str)
                    
                    if prereq_index in subtask_id_map:
                        depends_on_id = subtask_id_map[prereq_index]
                        dependencies.append(SubtaskDependency(
                            subtask_id=subtask_id,
                            depends_on_subtask_id=depends_on_id,
                            dependency_type='sequential'
                        ))
                        dep_dict[subtask_id].append(depends_on_id)
                except (ValueError, IndexError):
                    # Skip invalid references
                    pass
        
        return dependencies, dep_dict
    
    def _validate_goal_achievement(self, subtasks: List[Subtask], 
                                   parsed_representation: Dict) -> bool:
        """
        Validate that subtask sequence can achieve task goal.
        
        This is a simple validation that checks:
        - Task has at least one subtask
        - Subtasks cover the required action types for the task goals
        
        Args:
            subtasks: List of subtasks
            parsed_representation: Parsed task representation
            
        Returns:
            True if goal achievement is possible, False otherwise
        """
        if not subtasks:
            return False
        
        # Check if task has explicit goals and required actions
        goals = parsed_representation.get('goals', [])
        required_actions = parsed_representation.get('required_actions', [])
        
        if not required_actions:
            # No explicit required actions, so any subtasks are acceptable
            return True
        
        # Check that we have subtasks for each required action
        action_types = {s.action for s in subtasks}
        missing = [
            action for action in required_actions
            if action not in action_types and action != 'wait'
        ]
        
        if missing:
            logger.warning(
                "Subtask sequence is missing required actions: %s", missing
            )
            return False
        
        return True
    
    def _write_subtasks_to_db(self, subtasks: List[Subtask], 
                              dependencies: List[SubtaskDependency]) -> None:
        """
        Write subtasks and dependencies to database atomically.
        
        Args:
            subtasks: List of Subtask objects to write
            dependencies: List of SubtaskDependency objects to write
            
        Raises:
            Exception: If database write fails
        """
        def write_operation(cursor: sqlite3.Cursor):
            # Write subtasks
            for subtask in subtasks:
                cursor.execute(
                    """INSERT INTO subtasks 
                       (id, task_id, action, parameters, status, retry_count, 
                        max_retries, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        subtask.id,
                        subtask.task_id,
                        subtask.action,
                        json.dumps(subtask.parameters),
                        subtask.status,
                        subtask.retry_count,
                        subtask.max_retries,
                        subtask.created_at
                    )
                )
            
            # Write dependencies
            for dep in dependencies:
                cursor.execute(
                    """INSERT INTO subtask_dependencies 
                       (subtask_id, depends_on_subtask_id, dependency_type)
                       VALUES (?, ?, ?)""",
                    (dep.subtask_id, dep.depends_on_subtask_id, dep.dependency_type)
                )
            
            # Promote the first wave of executable subtasks.  Subtasks with
            # unmet dependencies stay pending until their dependencies
            # succeed.
            for task_id in {subtask.task_id for subtask in subtasks}:
                promote_ready_subtasks(cursor, task_id)

            # Keep the returned objects consistent with the database.
            blocked_ids = {dep.subtask_id for dep in dependencies}
            for subtask in subtasks:
                if subtask.id not in blocked_ids:
                    subtask.status = SubtaskStatus.READY.value
        
        self.transaction_manager.execute_atomic(write_operation)
    
    def _update_task_status(self, task_id: str, status: str) -> None:
        """
        Update task status in database.
        
        Args:
            task_id: Task ID to update
            status: New status value
        """
        try:
            def update_operation(cursor: sqlite3.Cursor):
                cursor.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (status, task_id)
                )
            
            self.transaction_manager.execute_atomic(update_operation)
        except Exception:
            logger.exception("Error updating task status for %s", task_id)
    
    def compute_execution_plan(self) -> Optional[Dict]:
        """
        Compute the next execution plan for ready subtasks.
        
        This method:
        1. Queries for pending tasks in 'decomposing' status
        2. Decomposes each task
        3. Returns an execution plan with ordered subtasks ready for execution
        
        Returns:
            ExecutionPlan dict with:
            - next_subtasks: List of Subtask IDs ready to execute
            - task_id: Associated task ID
            - or None if no tasks to process
        """
        # Query for pending tasks to decompose.  Priority must be ranked
        # explicitly: alphabetical DESC would put "Normal" above "Critical".
        try:
            pending_tasks = self.transaction_manager.read_query(
                """
                SELECT * FROM tasks
                WHERE status = ?
                ORDER BY
                    CASE priority_level
                        WHEN 'Critical' THEN 4
                        WHEN 'High' THEN 3
                        WHEN 'Normal' THEN 2
                        WHEN 'Low' THEN 1
                        ELSE 0
                    END DESC,
                    created_at ASC
                LIMIT 1
                """,
                (TaskStatus.ACCEPTED.value,),
            )
        except Exception:
            logger.exception("Error querying pending tasks")
            return None
        
        if not pending_tasks:
            return None
        
        task = dict(pending_tasks[0])
        task_id = task['id']
        
        # Update task status to 'decomposing'
        self._update_task_status(task_id, 'decomposing')
        
        # Decompose task
        result = self.decompose_task(task_id)
        
        if not result.validation_passed:
            return None
        
        # Get subtasks with no dependencies (can execute immediately)
        ready_subtasks = self._get_initial_ready_subtasks(result)
        
        return {
            'task_id': task_id,
            'next_subtasks': ready_subtasks,
            'total_subtasks': len(result.subtasks),
            'topo_sort_order': result.topo_sort_order
        }
    
    def _get_initial_ready_subtasks(self, decomposition_result: DecompositionResult) -> List[str]:
        """
        Get subtasks with no dependencies (ready to execute immediately).
        
        Args:
            decomposition_result: DecompositionResult from decompose_task
            
        Returns:
            List of subtask IDs that have no dependencies
        """
        # Find subtasks with no dependencies
        deps_by_subtask = {}
        for dep in decomposition_result.dependencies:
            if dep.subtask_id not in deps_by_subtask:
                deps_by_subtask[dep.subtask_id] = []
            deps_by_subtask[dep.subtask_id].append(dep.depends_on_subtask_id)
        
        # Subtasks with no entries in dependencies dict are ready
        ready = [s.id for s in decomposition_result.subtasks 
                if s.id not in deps_by_subtask]
        
        return ready
