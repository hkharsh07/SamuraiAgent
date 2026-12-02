"""
Executor core class for Desktop Automation Agent.

The Executor implements the core polling and execution mechanism:
- Continuously polls the subtasks table for ready subtasks
- Fetches execution context atomically within DB transactions
- Locks subtasks to prevent concurrent execution
- Executes subtasks through DesktopInterface
- Atomically updates subtask status, logs, and context

Property 9 (Concurrent Task Isolation & Ordering):
- Independent tasks run in parallel up to concurrency limit
- Tasks with dependencies serialize in dependency order
- Each task context isolated from others
- Failure of one task doesn't corrupt others
"""

import time
import uuid
import json
import logging
import sqlite3
from datetime import datetime
from typing import Optional, Dict, List, Any, Callable
from dataclasses import dataclass, asdict, field
from pathlib import Path
from contextlib import contextmanager

from src.database.schema import (
    DatabaseConnection,
    TransactionManager,
    get_default_connection,
    get_transaction_manager,
)
from src.database.state import (
    mark_task_running,
    promote_ready_subtasks,
    refresh_task_status,
    skip_remaining_subtasks,
)
from src.executor.action_adapter import normalize_action
from src.executor.orchestrator import ExecutionOrchestrator
from src.models.enums import SubtaskStatus


# Configure logging
logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result of a subtask execution."""
    
    status: str  # 'success', 'failed', 'retrying'
    subtask_id: str
    task_id: str
    output: Optional[Dict[str, Any]] = None
    logs: List[str] = field(default_factory=list)
    error_message: Optional[str] = None
    error_category: Optional[str] = None
    context_after: Optional[Dict[str, Any]] = None
    retry_count: int = 0
    max_retries: int = 0


@dataclass
class SubtaskExecutionContext:
    """Captured execution context for a subtask."""
    
    id: str
    task_id: str
    subtask_id: str
    variables: Dict[str, Any]
    state_snapshot: Dict[str, Any]
    context_level: str  # 'global', 'task', 'subtask'
    created_at: float
    updated_at: float
    version: int = 1
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert context to dictionary for database storage."""
        return asdict(self)
    
    @staticmethod
    def from_row(row: sqlite3.Row) -> "SubtaskExecutionContext":
        """Create context from database row."""
        return SubtaskExecutionContext(
            id=row["id"],
            task_id=row["task_id"],
            subtask_id=row["subtask_id"],
            variables=json.loads(row["variables"]),
            state_snapshot=json.loads(row["state_snapshot"]),
            context_level=row["context_level"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            version=row["version"],
        )


class Executor:
    """
    Orchestrates task execution through polling and atomic state management.
    
    The Executor implements the execution loop:
    1. Poll subtasks table for status='ready' subtasks
    2. Fetch subtask and execution context in single transaction
    3. Acquire exclusive lock on subtask to prevent concurrent execution
    4. Execute subtask through DesktopInterface
    5. Atomically update subtask status, logs, and context
    
    Multiple Executor instances can run safely via DB serialization.
    """
    
    def __init__(
        self,
        db_connection: Optional[DatabaseConnection] = None,
        desktop_interface: Optional[Any] = None,
        polling_interval_seconds: float = 1.0,
        subtask_lock_timeout_ms: int = 5000,
    ):
        """
        Initialize Executor.
        
        Args:
            db_connection: Database connection (uses default if None)
            desktop_interface: DesktopInterface instance for executing actions
            polling_interval_seconds: Delay between subtask polls (default 1s)
            subtask_lock_timeout_ms: Lock timeout for subtask updates (default 5s)
        """
        self.db_conn = db_connection or get_default_connection()
        self.txn_mgr = TransactionManager(self.db_conn)
        self.desktop_interface = desktop_interface
        self.orchestrator = (
            ExecutionOrchestrator(desktop_interface)
            if desktop_interface
            else None
        )
        self.polling_interval_seconds = polling_interval_seconds
        self.subtask_lock_timeout_ms = subtask_lock_timeout_ms
        self.executor_id = str(uuid.uuid4())[:8]
        self._is_running = False
    
    def start_polling(self) -> None:
        """
        Start the main polling loop for ready subtasks.
        
        This method runs indefinitely, polling for ready subtasks and executing them.
        It can be run in a separate thread or process.
        
        Polling mechanism:
        - Query subtasks table for status='ready' subtasks
        - Execute in order of creation (FIFO within ready state)
        - On successful execution, update status to 'succeeded'
        - On failure, categorize and schedule retry if applicable
        - On permanent failure, mark as 'failed'
        """
        self._is_running = True
        logger.info(f"Executor {self.executor_id} starting polling loop...")
        
        while self._is_running:
            try:
                ready_subtasks = self._query_ready_subtasks()
                
                if ready_subtasks:
                    for subtask_row in ready_subtasks:
                        if not self._is_running:
                            break
                        
                        subtask_id = subtask_row["id"]
                        task_id = subtask_row["task_id"]
                        
                        try:
                            result = self.execute_subtask(subtask_id, task_id)
                            logger.info(
                                f"Subtask {subtask_id} execution completed: "
                                f"status={result.status}"
                            )
                        except Exception as exc:
                            logger.error(
                                f"Unexpected error executing subtask {subtask_id}: {exc}",
                                exc_info=True
                            )
                
                # Sleep before next poll
                time.sleep(self.polling_interval_seconds)
                
            except Exception as exc:
                logger.error(f"Polling loop error: {exc}", exc_info=True)
                time.sleep(self.polling_interval_seconds)
    
    def stop_polling(self) -> None:
        """Stop the polling loop gracefully."""
        logger.info(f"Executor {self.executor_id} stopping polling loop...")
        self._is_running = False
    
    def _query_ready_subtasks(self) -> List[sqlite3.Row]:
        """
        Query subtasks table for ready-to-execute subtasks.
        
        Returns:
            List of subtask rows with status='ready', ordered by created_at (FIFO)
        """
        query = """
            SELECT s.id, s.task_id, s.action, s.parameters, s.status,
                   s.retry_count, s.max_retries, s.created_at, s.started_at,
                   s.completed_at, s.error_message, s.error_category,
                   s.output_data
            FROM subtasks s
            WHERE s.status = 'ready'
              AND NOT EXISTS (
                  SELECT 1
                  FROM subtask_dependencies d
                  JOIN subtasks dependency ON dependency.id = d.depends_on_subtask_id
                  WHERE d.subtask_id = s.id
                    AND dependency.status != 'succeeded'
              )
            ORDER BY s.created_at ASC
            LIMIT 100
        """
        
        try:
            results = self.txn_mgr.read_query(query)
            return results
        except Exception as exc:
            logger.error(f"Error querying ready subtasks: {exc}")
            return []
    
    def execute_subtask(self, subtask_id: str, task_id: str) -> ExecutionResult:
        """
        Execute a single subtask atomically.
        
        This method implements the core execution flow:
        1. Fetch subtask and execution context in a transaction
        2. Lock the subtask to prevent concurrent execution
        3. Update status to 'running'
        4. Execute the subtask through DesktopInterface
        5. Atomically update status, logs, and context based on result
        
        On failure:
        - Categorize as transient or permanent
        - Increment retry_count
        - Update error_message and error_category
        - Schedule retry if applicable (status remains 'ready' for transient)
        - Mark as 'failed' for permanent failures
        
        Args:
            subtask_id: ID of subtask to execute
            task_id: ID of parent task
            
        Returns:
            ExecutionResult with status, output, logs, and context
        """
        logger.debug(f"Executing subtask {subtask_id}")
        
        # Define the atomic execution operation
        def execute_operation(cursor: sqlite3.Cursor) -> ExecutionResult:
            # Fetch subtask with lock
            cursor.execute("""
                SELECT id, task_id, action, parameters, status, retry_count, max_retries,
                       created_at, started_at, completed_at, error_message, error_category,
                       output_data
                FROM subtasks
                WHERE id = ?
            """, (subtask_id,))
            
            subtask_row = cursor.fetchone()
            if not subtask_row:
                return ExecutionResult(
                    status="failed",
                    subtask_id=subtask_id,
                    task_id=task_id,
                    error_message=f"Subtask {subtask_id} not found",
                    error_category="permanent",
                )
            
            if subtask_row["status"] != SubtaskStatus.READY.value:
                return ExecutionResult(
                    status="failed",
                    subtask_id=subtask_id,
                    task_id=task_id,
                    error_message=(
                        f"Subtask {subtask_id} is not ready "
                        f"(status={subtask_row['status']}); dependencies may be unmet"
                    ),
                    error_category="permanent",
                )
            
            # Fetch execution context
            cursor.execute("""
                SELECT id, task_id, subtask_id, variables, state_snapshot, context_level,
                       created_at, updated_at, version
                FROM execution_context
                WHERE subtask_id = ?
                ORDER BY updated_at DESC
                LIMIT 1
            """, (subtask_id,))
            
            context_row = cursor.fetchone()
            context = (
                SubtaskExecutionContext.from_row(context_row)
                if context_row
                else None
            )
            
            # Fetch retry strategy
            retry_strategy = self._fetch_retry_strategy(cursor, subtask_row)
            
            # Update subtask status to 'running' and record start time
            now = datetime.now().timestamp()
            cursor.execute("""
                UPDATE subtasks
                SET status = 'running', started_at = ?
                WHERE id = ?
            """, (now, subtask_id))
            mark_task_running(cursor, task_id)
            
            # Execute the subtask
            execution_logs = []
            error_message = None
            error_category = None
            output_data = None
            final_status = "succeeded"
            
            try:
                # Log execution start
                self._log_execution(
                    cursor, task_id, subtask_id, "action_start",
                    f"Starting execution of {subtask_row['action']}",
                    "INFO"
                )
                execution_logs.append(f"Execution started at {now}")
                
                # Invoke DesktopInterface with subtask parameters
                params = json.loads(subtask_row["parameters"])
                output_data = self._invoke_desktop_interface(
                    action=subtask_row["action"],
                    parameters=params,
                    context=context,
                    execution_logs=execution_logs,
                )
                
                # DesktopInterface reports failures as successful calls that
                # return success=False.  Treat those as real failures so the
                # retry/terminal-failure logic below is applied instead of
                # recording a false success.
                if isinstance(output_data, dict) and output_data.get("success") is False:
                    failure_message = (
                        output_data.get("error_message")
                        or output_data.get("error")
                        or output_data.get("message")
                        or f"{subtask_row['action']} failed"
                    )
                    raise RuntimeError(str(failure_message))
                
                # Log successful execution
                self._log_execution(
                    cursor, task_id, subtask_id, "action_success",
                    f"Successfully executed {subtask_row['action']}",
                    "INFO",
                    action_details={"output": output_data},
                )
                execution_logs.append("Execution completed successfully")
                final_status = "succeeded"
                
            except Exception as exc:
                error_message = str(exc)
                error_category = self._categorize_error(exc)
                final_status = "failed"
                
                # Log execution error
                self._log_execution(
                    cursor, task_id, subtask_id, "action_failed",
                    f"Execution failed: {error_message}",
                    "ERROR",
                    action_details={"error": error_message},
                    stack_trace=str(exc),
                )
                execution_logs.append(f"Execution failed: {error_message}")
                
                logger.warning(
                    f"Subtask {subtask_id} failed: {error_category} - {error_message}"
                )
            
            # Determine final status based on retry logic
            retry_count = subtask_row["retry_count"]
            # Use max_retries from subtask row first, fall back to retry_strategy or default
            max_retries_from_row = subtask_row["max_retries"] if subtask_row["max_retries"] else None
            max_retries = max_retries_from_row or (
                retry_strategy.get("max_retries", 3) if retry_strategy else 3
            )
            
            if final_status == "failed":
                if error_category == "transient" and retry_count < max_retries:
                    # Schedule retry: update retry_count, revert status to 'ready'
                    retry_count += 1
                    final_status_for_db = "ready"
                    execution_logs.append(
                        f"Scheduled for retry (attempt {retry_count}/{max_retries})"
                    )
                    logger.info(
                        f"Subtask {subtask_id} scheduled for retry "
                        f"(attempt {retry_count}/{max_retries})"
                    )
                else:
                    # Permanent failure or max retries exceeded
                    final_status_for_db = "failed"
                    execution_logs.append("Marked as permanently failed")
            else:
                final_status_for_db = final_status
            
            # Atomically update subtask status, logs, and context
            completion_time = datetime.now().timestamp()
            cursor.execute("""
                UPDATE subtasks
                SET status = ?, completed_at = ?, retry_count = ?,
                    error_message = ?, error_category = ?, output_data = ?
                WHERE id = ?
            """, (
                final_status_for_db, completion_time, retry_count,
                error_message, error_category, json.dumps(output_data or {}),
                subtask_id
            ))
            
            # Advance the DAG and keep the parent task status in sync.
            if final_status_for_db == SubtaskStatus.SUCCEEDED.value:
                promoted = promote_ready_subtasks(cursor, task_id)
                if promoted:
                    logger.info(
                        "Promoted %d dependent subtask(s) for task %s",
                        promoted, task_id,
                    )
                refresh_task_status(cursor, task_id)
            elif final_status_for_db == SubtaskStatus.FAILED.value:
                skipped = skip_remaining_subtasks(cursor, task_id)
                if skipped:
                    logger.warning(
                        "Task %s failed; skipped %d remaining subtask(s)",
                        task_id, skipped,
                    )
                refresh_task_status(cursor, task_id)
            elif final_status_for_db == SubtaskStatus.READY.value:
                # A transient failure was scheduled for retry; keep the task
                # in the queue rather than reporting it as failed.
                refresh_task_status(cursor, task_id)
            
            # Update execution context if it exists
            if context:
                context.version += 1
                context.updated_at = completion_time
                context.state_snapshot = {
                    "subtask_status": final_status_for_db,
                    "last_output": output_data,
                    "last_error": error_message,
                }
                
                cursor.execute("""
                    UPDATE execution_context
                    SET variables = ?, state_snapshot = ?, updated_at = ?, version = ?
                    WHERE id = ?
                """, (
                    json.dumps(context.variables),
                    json.dumps(context.state_snapshot),
                    context.updated_at,
                    context.version,
                    context.id,
                ))
                
                self._log_execution(
                    cursor, task_id, subtask_id, "context_update",
                    f"Updated execution context to version {context.version}",
                    "DEBUG",
                    action_details={"version": context.version},
                )
            
            # Return execution result
            return ExecutionResult(
                status=final_status,
                subtask_id=subtask_id,
                task_id=task_id,
                output=output_data,
                logs=execution_logs,
                error_message=error_message,
                error_category=error_category,
                context_after=asdict(context) if context else None,
                retry_count=retry_count,
                max_retries=max_retries,
            )
        
        # Execute atomically within transaction
        try:
            result = self.txn_mgr.execute_atomic(execute_operation)
            return result
        except Exception as exc:
            logger.error(f"Atomic execution failed for subtask {subtask_id}: {exc}")
            return ExecutionResult(
                status="failed",
                subtask_id=subtask_id,
                task_id=task_id,
                error_message=f"Atomic execution failed: {str(exc)}",
                error_category="permanent",
            )
    
    def _fetch_retry_strategy(
        self, cursor: sqlite3.Cursor, subtask_row: sqlite3.Row
    ) -> Optional[Dict[str, Any]]:
        """
        Fetch retry strategy configuration from database.
        
        Args:
            cursor: Database cursor
            subtask_row: Subtask row from database
            
        Returns:
            Dictionary with retry strategy or None if not found
        """
        error_category = subtask_row["error_category"] or "transient"
        
        cursor.execute("""
            SELECT failure_category, max_retries, initial_delay_ms,
                   backoff_multiplier, max_delay_ms
            FROM retry_strategies
            WHERE failure_category = ?
        """, (error_category,))
        
        row = cursor.fetchone()
        if row:
            return {
                "failure_category": row["failure_category"],
                "max_retries": row["max_retries"],
                "initial_delay_ms": row["initial_delay_ms"],
                "backoff_multiplier": row["backoff_multiplier"],
                "max_delay_ms": row["max_delay_ms"],
            }
        return None
    
    def _invoke_desktop_interface(
        self,
        action: str,
        parameters: Dict[str, Any],
        context: Optional[SubtaskExecutionContext],
        execution_logs: List[str],
    ) -> Dict[str, Any]:
        """
        Invoke DesktopInterface with subtask parameters through the orchestrator.
        
        Uses ExecutionOrchestrator to route the action to the appropriate
        DesktopInterface method based on action type.
        
        Args:
            action: Action type (e.g., 'keyboard_send_key', 'mouse_click')
            parameters: Action-specific parameters
            context: Execution context for variable substitution
            execution_logs: List to accumulate execution logs
            
        Returns:
            Result data from the action
            
        Raises:
            Exception: If action execution fails
        """
        if not self.orchestrator:
            raise RuntimeError(
                "ExecutionOrchestrator not configured. Cannot execute action."
            )
        
        # Substitute context variables in parameters
        resolved_params = self._resolve_context_variables(parameters, context)
        
        # Translate planner vocabulary ('keyboard', 'file_op', ...) into the
        # concrete actions understood by the orchestrator.
        canonical_action, canonical_params = normalize_action(action, resolved_params)
        
        execution_logs.append(
            f"Invoking {canonical_action} with params: {canonical_params}"
        )
        logger.debug(
            "Executing %s (from planner action %s) with params: %s",
            canonical_action, action, canonical_params,
        )
        
        # Dispatch to orchestrator for action routing
        result = self.orchestrator.route_action_to_interface(
            action=canonical_action,
            parameters=canonical_params,
        )
        
        execution_logs.append(f"Action result: {result}")
        return result
    
    def _resolve_context_variables(
        self,
        parameters: Dict[str, Any],
        context: Optional[SubtaskExecutionContext],
    ) -> Dict[str, Any]:
        """
        Resolve context variables in action parameters.
        
        Substitutes ${variable_name} patterns with values from execution context.
        
        Args:
            parameters: Action parameters potentially containing variable references
            context: Execution context with variable values
            
        Returns:
            Parameters with variables resolved
        """
        if not context:
            return parameters
        
        resolved = {}
        for key, value in parameters.items():
            if isinstance(value, str) and "${" in value:
                # Extract variable name from ${name} pattern
                var_name = value.strip("${}")
                if var_name in context.variables:
                    resolved[key] = context.variables[var_name]
                else:
                    resolved[key] = value
            else:
                resolved[key] = value
        
        return resolved
    
    def _categorize_error(self, exception: Exception) -> str:
        """
        Categorize error as transient or permanent.
        
        Args:
            exception: Exception that occurred during execution
            
        Returns:
            'transient', 'permanent', or 'resource_unavailable'
        """
        error_str = str(exception).lower()
        
        # Parameter/contract validation failures are not worth retrying.
        if isinstance(exception, (ValueError, TypeError, KeyError)):
            return "permanent"
        
        # Transient error patterns
        transient_patterns = [
            "timeout", "temporarily unavailable", "connection refused",
            "locked", "try again", "resource busy",
        ]
        
        if any(pattern in error_str for pattern in transient_patterns):
            return "transient"
        
        # Permanent error patterns
        permanent_patterns = [
            "not found", "permission denied", "invalid", "syntax error",
            "unsupported", "incompatible",
        ]
        
        if any(pattern in error_str for pattern in permanent_patterns):
            return "permanent"
        
        # Resource unavailability patterns
        resource_patterns = [
            "out of memory", "disk full", "resource unavailable",
        ]
        
        if any(pattern in error_str for pattern in resource_patterns):
            return "resource_unavailable"
        
        # Default to transient for unknown errors
        return "transient"
    
    def _log_execution(
        self,
        cursor: sqlite3.Cursor,
        task_id: str,
        subtask_id: str,
        action_type: str,
        message: str,
        log_level: str = "INFO",
        action_details: Optional[Dict[str, Any]] = None,
        stack_trace: Optional[str] = None,
    ) -> None:
        """
        Log an execution event to the execution_logs table.
        
        Args:
            cursor: Database cursor
            task_id: Parent task ID
            subtask_id: Subtask ID
            action_type: Type of action (e.g., 'action_start', 'action_success')
            message: Human-readable log message
            log_level: Log level (DEBUG, INFO, WARN, ERROR)
            action_details: Optional JSON details about the action
            stack_trace: Optional stack trace for errors
        """
        log_id = str(uuid.uuid4())
        now = datetime.now().timestamp()
        
        cursor.execute("""
            INSERT INTO execution_logs
            (id, task_id, subtask_id, timestamp, log_level, component, action_type,
             action_details, message, stack_trace)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            log_id, task_id, subtask_id, now, log_level, "Executor",
            action_type, json.dumps(action_details or {}), message, stack_trace,
        ))
    
    def pause_task(self, task_id: str) -> None:
        """
        Pause a task and preserve its execution context.
        
        Pause is implemented by marking all running subtasks back to 'ready' status
        with a pause flag in metadata. When resumed, they continue from the same point.
        
        Args:
            task_id: ID of task to pause
        """
        def pause_operation(cursor: sqlite3.Cursor) -> None:
            # Mark task as queued (pause state managed via metadata)
            cursor.execute("""
                UPDATE tasks
                SET status = 'queued', metadata = json_set(metadata, '$.paused', 1)
                WHERE id = ?
            """, (task_id,))
            
            # Revert running subtasks back to ready (they'll be resumed)
            cursor.execute("""
                UPDATE subtasks
                SET status = 'ready'
                WHERE task_id = ? AND status = 'running'
            """, (task_id,))
            
            logger.info(f"Task {task_id} paused with context preserved")
        
        try:
            self.txn_mgr.execute_atomic(pause_operation)
        except Exception as exc:
            logger.error(f"Error pausing task {task_id}: {exc}")
    
    def resume_task(self, task_id: str) -> None:
        """
        Resume a paused task from its preserved context.
        
        Args:
            task_id: ID of task to resume
        """
        def resume_operation(cursor: sqlite3.Cursor) -> None:
            # Clear pause flag and update task status to queued
            cursor.execute("""
                UPDATE tasks
                SET status = 'queued', metadata = json_set(metadata, '$.paused', 0)
                WHERE id = ?
            """, (task_id,))
            
            # All ready subtasks are ready to execute
            logger.info(f"Task {task_id} resumed from context")
        
        try:
            self.txn_mgr.execute_atomic(resume_operation)
        except Exception as exc:
            logger.error(f"Error resuming task {task_id}: {exc}")
