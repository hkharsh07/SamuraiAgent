"""CommandAcceptor: Main entry point for task acceptance and validation."""

import logging
import uuid
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
import sqlite3

from src.database.schema import TransactionManager, get_transaction_manager
from src.command_acceptor.nlp_parser import NLPParser
from src.command_acceptor.safety_validator import SafetyValidator
from src.models.enums import AcceptanceStatus, Priority, TaskStatus
from src.models.results import TaskAcceptanceResult, ParsedTask, ValidationError


logger = logging.getLogger(__name__)


class CommandAcceptor:
    """
    Accepts natural language task commands from users and stores them safely.
    
    The CommandAcceptor is responsible for:
    1. Parsing natural language input into structured task representation
    2. Validating safety rules (whitelist/blacklist)
    3. Requesting clarification for ambiguous tasks
    4. Storing accepted tasks in the database with unique IDs
    5. Returning confirmation with task ID to the user
    
    All operations are atomic via database transactions.
    
    Requirements Met:
    - REQ-1.1: Accept natural language task descriptions
    - REQ-1.2: Parse into structured representation
    - REQ-1.3: Request clarification for ambiguous tasks
    - REQ-1.4: Store tasks with unique identifier and timestamp
    - REQ-1.5: Confirm receipt and provide task identifier
    - REQ-18: Safety validation with whitelist/blacklist
    """
    
    def __init__(self, user_id: str = "default_user", db_transaction_manager: Optional[TransactionManager] = None):
        """
        Initialize CommandAcceptor.
        
        Args:
            user_id: ID of the user submitting commands (for multi-user scenarios)
            db_transaction_manager: Transaction manager for database operations (uses default if None)
        """
        self.user_id = user_id
        self.db_manager = db_transaction_manager or get_transaction_manager()
        self.nlp_parser = NLPParser()
        self.safety_validator = SafetyValidator()
        
        # Cache of clarification requests
        self.pending_clarifications: Dict[str, Dict[str, Any]] = {}
    
    def accept_command(self, user_input: str, override_key: Optional[str] = None) -> TaskAcceptanceResult:
        """
        Accept a natural language command from the user.
        
        This is the main entry point for task submission. The method:
        1. Parses the natural language input
        2. Validates against safety rules
        3. Checks for ambiguities
        4. Stores to database if valid
        5. Returns confirmation with task ID
        
        Args:
            user_input: Natural language task description
            override_key: Optional safety override key (for dangerous operations)
            
        Returns:
            TaskAcceptanceResult with task_id and status:
            - 'accepted': Task was accepted and stored
            - 'clarification_requested': Task needs clarification before proceeding
            - 'rejected': Task failed validation (dangerous, syntax error, etc.)
        """
        try:
            # Step 1: Parse natural language into structured representation
            parsed_task = self.nlp_parser.parse(user_input)
            
            # Step 2: Validate against safety rules
            is_safe, validation_error = self.safety_validator.validate(parsed_task, override_key)
            if not is_safe and validation_error:
                if validation_error.error_type == 'dangerous_operation':
                    rejection_message = (
                        f'Blocked dangerous operation: {validation_error.message}'
                    )
                else:
                    rejection_message = f'Task rejected: {validation_error.message}'
                
                return TaskAcceptanceResult(
                    task_id=None,
                    status=AcceptanceStatus.REJECTED.value,
                    message=rejection_message,
                    metadata={
                        'error_type': validation_error.error_type,
                        'blocked_operation': validation_error.blocked_operation,
                        'suggestion': validation_error.suggestion,
                        'override_key': validation_error.override_key
                    }
                )
            
            # Step 3: Check for ambiguities requiring clarification
            if parsed_task.requires_clarification:
                # Generate clarification task
                task_id = self._generate_task_id()
                
                # Keep the parsed task in memory until the user answers.  It
                # is inserted into the tasks table only after it becomes a
                # valid, accepted task (see submit_clarification).
                self.pending_clarifications[task_id] = {
                    'parsed_task': parsed_task,
                    'user_input': user_input,
                    'timestamp': datetime.now().timestamp()
                }
                
                return TaskAcceptanceResult(
                    task_id=task_id,
                    status=AcceptanceStatus.CLARIFICATION_REQUESTED.value,
                    message='Task description is ambiguous. Please provide clarification.',
                    clarification_questions=parsed_task.ambiguities,
                    metadata={
                        'task_id': task_id,
                        'estimated_complexity': parsed_task.estimated_complexity
                    }
                )
            
            # Step 4: Store accepted task to database
            task_id = self._generate_task_id()
            self._store_task(task_id, user_input, parsed_task, TaskStatus.ACCEPTED.value)
            logger.info("Accepted task %s: %s", task_id, user_input[:120])
            
            # Step 5: Return confirmation with task ID
            return TaskAcceptanceResult(
                task_id=task_id,
                status=AcceptanceStatus.ACCEPTED.value,
                message=f'Task accepted successfully. Task ID: {task_id}',
                metadata={
                    'goals': parsed_task.goals,
                    'estimated_complexity': parsed_task.estimated_complexity,
                    'num_goals': len(parsed_task.goals)
                }
            )
            
        except Exception as e:
            logger.exception("Failed to accept command")
            return TaskAcceptanceResult(
                task_id=None,
                status=AcceptanceStatus.REJECTED.value,
                message=f'Error processing task: {str(e)}',
                metadata={'error': str(e)}
            )
    
    def submit_clarification(self, task_id: str, clarification_answers: Dict[str, str]) -> TaskAcceptanceResult:
        """
        Submit clarification answers for a pending task.
        
        Args:
            task_id: The task ID from the clarification_requested response
            clarification_answers: Dictionary mapping ambiguous phrases to user clarifications
            
        Returns:
            TaskAcceptanceResult with updated status
        """
        try:
            # Check if task ID exists in pending clarifications
            if task_id not in self.pending_clarifications:
                return TaskAcceptanceResult(
                    task_id=None,
                    status=AcceptanceStatus.REJECTED.value,
                    message=f'Task ID {task_id} not found in pending clarifications'
                )
            
            pending = self.pending_clarifications[task_id]
            original_input = pending['user_input']
            parsed_task = pending['parsed_task']
            
            # Update parsed task with clarification answers
            clarified_task = self._apply_clarifications(parsed_task, clarification_answers)
            
            # Re-validate with clarified information
            is_safe, validation_error = self.safety_validator.validate(clarified_task)
            if not is_safe and validation_error:
                return TaskAcceptanceResult(
                    task_id=None,
                    status=AcceptanceStatus.REJECTED.value,
                    message=validation_error.message,
                    metadata={
                        'error_type': validation_error.error_type,
                        'suggestion': validation_error.suggestion
                    }
                )
            
            # Check if clarification resolved all ambiguities
            if clarified_task.requires_clarification:
                # Still has ambiguities - request more clarification
                return TaskAcceptanceResult(
                    task_id=task_id,
                    status=AcceptanceStatus.CLARIFICATION_REQUESTED.value,
                    message='Additional clarification needed.',
                    clarification_questions=clarified_task.ambiguities,
                    metadata={'task_id': task_id}
                )
            
            # Persist the now-unambiguous task.
            self._update_task_with_clarification(
                task_id, original_input, clarified_task
            )
            
            # Remove from pending
            del self.pending_clarifications[task_id]
            logger.info("Accepted clarified task %s", task_id)
            
            return TaskAcceptanceResult(
                task_id=task_id,
                status=AcceptanceStatus.ACCEPTED.value,
                message=f'Task {task_id} accepted with clarifications.',
                metadata={
                    'goals': clarified_task.goals,
                    'estimated_complexity': clarified_task.estimated_complexity
                }
            )
            
        except Exception as e:
            logger.exception("Failed to process clarification")
            return TaskAcceptanceResult(
                task_id=None,
                status=AcceptanceStatus.REJECTED.value,
                message=f'Error processing clarification: {str(e)}',
                metadata={'error': str(e)}
            )
    
    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """
        Query the current status of a submitted task.
        
        Args:
            task_id: The task ID to query
            
        Returns:
            Dictionary with task status, parsed representation, and metadata
            Returns None if task not found
        """
        try:
            query = "SELECT * FROM tasks WHERE id = ?"
            result = self.db_manager.read_one(query, (task_id,))
            
            if not result:
                return None
            
            # Convert database row to dictionary
            task_dict = dict(result)
            
            # Parse JSON fields
            try:
                parsed_rep = json.loads(task_dict.get('parsed_representation', '{}'))
                task_dict['parsed_representation'] = parsed_rep
            except json.JSONDecodeError:
                task_dict['parsed_representation'] = {}
            
            try:
                metadata = json.loads(task_dict.get('metadata', '{}'))
                task_dict['metadata'] = metadata
            except json.JSONDecodeError:
                task_dict['metadata'] = {}
            
            return task_dict
            
        except Exception:
            logger.exception("Error querying task status for %s", task_id)
            return None
    
    def _generate_task_id(self) -> str:
        """
        Generate a unique task identifier.
        
        Returns:
            Unique task ID string
        """
        return f"task_{uuid.uuid4().hex[:12]}"
    
    def _store_task(self, task_id: str, user_input: str, parsed_task: ParsedTask, status: str) -> bool:
        """
        Store an accepted task to the database.

        Args:
            task_id: Unique task identifier
            user_input: Original user input
            parsed_task: Parsed task representation
            status: Persisted task status (see TaskStatus)

        Returns:
            True if successful.

        Raises:
            Exception: If the database write fails.  Callers must not report a
                task as accepted when this method raises.
        """
        timestamp = datetime.now().timestamp()
        parsed_json = parsed_task.to_json()
        priority = Priority.normalize(parsed_task.constraints.get('priority')).value

        if status not in {member.value for member in TaskStatus}:
            raise ValueError(f"Invalid persisted task status: {status}")

        def store_op(cursor: sqlite3.Cursor) -> bool:
            cursor.execute("""
                INSERT INTO tasks (
                    id, user_id, original_description, parsed_representation,
                    status, priority_level, created_at, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task_id,
                self.user_id,
                user_input,
                parsed_json,
                status,
                priority,
                timestamp,
                json.dumps({'parsed_goals': parsed_task.goals})
            ))
            return True

        self.db_manager.execute_atomic(store_op)
        return True

    def _update_task_with_clarification(
        self,
        task_id: str,
        user_input: str,
        clarified_task: ParsedTask,
    ) -> bool:
        """
        Persist a task after its ambiguities have been resolved.

        Clarification requests are not written to the tasks table until they
        become valid tasks, so this method inserts when necessary and updates
        an existing row otherwise.

        Args:
            task_id: Task ID from the clarification request
            user_input: Original natural-language command
            clarified_task: Parsed task with clarifications applied

        Returns:
            True if successful.

        Raises:
            Exception: If the database write fails.
        """
        existing = self.db_manager.read_one(
            "SELECT id FROM tasks WHERE id = ?", (task_id,)
        )
        if existing is None:
            return self._store_task(
                task_id, user_input, clarified_task, TaskStatus.ACCEPTED.value
            )

        timestamp = datetime.now().timestamp()
        parsed_json = clarified_task.to_json()

        def update_op(cursor: sqlite3.Cursor) -> bool:
            cursor.execute("""
                UPDATE tasks
                SET parsed_representation = ?, status = ?, metadata = ?
                WHERE id = ?
            """, (
                parsed_json,
                TaskStatus.ACCEPTED.value,
                json.dumps({
                    'parsed_goals': clarified_task.goals,
                    'clarified_at': timestamp,
                }),
                task_id
            ))
            return True

        self.db_manager.execute_atomic(update_op)
        return True
    
    def _apply_clarifications(self, parsed_task: ParsedTask, 
                            clarification_answers: Dict[str, str]) -> ParsedTask:
        """
        Apply clarification answers to a parsed task.
        
        Args:
            parsed_task: Original parsed task
            clarification_answers: User's answers to clarification questions
            
        Returns:
            Updated ParsedTask with clarifications applied
        """
        # Create a copy of the task
        updated_task = ParsedTask(
            goals=parsed_task.goals[:],
            parameters=parsed_task.parameters.copy(),
            prerequisites=parsed_task.prerequisites[:],
            constraints=parsed_task.constraints.copy(),
            estimated_complexity=parsed_task.estimated_complexity,
            requires_clarification=False,  # Assume clarification resolves ambiguities
            ambiguities=[]
        )
        
        # Apply clarifications to parameters
        for ambiguous_phrase, clarification in clarification_answers.items():
            # Update parameters based on clarifications
            if 'file' in ambiguous_phrase.lower():
                if 'file_paths' not in updated_task.parameters:
                    updated_task.parameters['file_paths'] = []
                if clarification not in updated_task.parameters['file_paths']:
                    updated_task.parameters['file_paths'].append(clarification)
            
            elif 'application' in ambiguous_phrase.lower():
                if 'applications' not in updated_task.parameters:
                    updated_task.parameters['applications'] = []
                if clarification not in updated_task.parameters['applications']:
                    updated_task.parameters['applications'].append(clarification)
            
            elif 'location' in ambiguous_phrase.lower():
                updated_task.parameters['location'] = clarification
            
            elif 'quantity' in ambiguous_phrase.lower():
                updated_task.parameters['quantity'] = clarification
            
            elif 'timing' in ambiguous_phrase.lower():
                updated_task.parameters['timing'] = clarification
        
        return updated_task


def create_command_acceptor(user_id: str = "default_user") -> CommandAcceptor:
    """
    Factory function to create a CommandAcceptor instance.
    
    Args:
        user_id: User ID for task ownership
        
    Returns:
        Initialized CommandAcceptor instance
    """
    return CommandAcceptor(user_id=user_id)
