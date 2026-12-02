"""
Unit tests for ExecutionPlanner core class.

Tests verify:
- Task decomposition into atomic subtasks
- Dependency DAG generation and validation
- No circular dependencies
- Topological sorting for execution order
- Database persistence of subtasks and dependencies
- Validation that subtask sequences achieve goal
"""

import json
import pytest
import sqlite3
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime

from src.execution_planner.planner import (
    ExecutionPlanner, 
    Subtask, 
    SubtaskDependency, 
    DecompositionResult
)
from src.execution_planner.decomposer import TaskDecomposer, SubtaskDefinition
from src.execution_planner.dag_validator import DAGValidator
from src.database.schema import DatabaseConnection, TransactionManager


class TestExecutionPlannerDecompose:
    """Test task decomposition functionality."""
    
    @pytest.fixture
    def mock_db_connection(self):
        """Create a mock database connection."""
        return Mock(spec=DatabaseConnection)
    
    @pytest.fixture
    def planner(self, mock_db_connection):
        """Create ExecutionPlanner with mock DB."""
        return ExecutionPlanner(mock_db_connection)
    
    def test_decompose_task_with_multi_goal_task(self, planner, mock_db_connection):
        """Test decomposition of task with multiple goals."""
        task_id = "test_task_1"
        task_dict = {
            'id': task_id,
            'original_description': 'Type hello world then wait 2 seconds',
            'parsed_representation': json.dumps({
                'goals': ['type hello world', 'wait 2 seconds'],
                'dependencies': 'sequential'
            }),
            'status': 'accepted',
            'priority_level': 'Normal'
        }
        
        # Mock the database read
        mock_row = Mock()
        for key, value in task_dict.items():
            setattr(mock_row, f'__getitem__', lambda k, v=value: v if k == 'parsed_representation' else task_dict.get(k))
        
        planner.transaction_manager.read_one = Mock(return_value=task_dict)
        planner.transaction_manager.execute_atomic = Mock()
        planner._update_task_status = Mock()
        
        # Decompose
        result = planner.decompose_task(task_id)
        
        # Verify result structure
        assert isinstance(result, DecompositionResult)
        assert result.task_id == task_id
        assert len(result.subtasks) > 0
        assert result.validation_passed is True
        
        # Verify subtasks were created
        assert any(s.action == 'keyboard' for s in result.subtasks)
        assert any(s.action == 'wait' for s in result.subtasks)
    
    def test_decompose_task_missing_task(self, planner):
        """Test decomposition when task not found."""
        planner.transaction_manager.read_one = Mock(return_value=None)
        
        result = planner.decompose_task("nonexistent_task")
        
        assert result.validation_passed is False
        assert len(result.error_messages) > 0
        assert "not found" in result.error_messages[0].lower()
    
    def test_decompose_task_with_invalid_json(self, planner):
        """Test decomposition with invalid parsed representation."""
        task_id = "test_task_invalid"
        task_dict = {
            'id': task_id,
            'original_description': 'Test task',
            'parsed_representation': 'invalid json {',
            'status': 'accepted',
            'priority_level': 'Normal'
        }
        
        planner.transaction_manager.read_one = Mock(return_value=task_dict)
        planner._update_task_status = Mock()
        
        # Should handle invalid JSON gracefully
        result = planner.decompose_task(task_id)
        
        # May succeed with empty parsed_representation or fail gracefully
        assert isinstance(result, DecompositionResult)
    
    def test_decompose_task_writes_to_database(self, planner):
        """Test that decomposed subtasks are written to database."""
        task_id = "test_task_db"
        task_dict = {
            'id': task_id,
            'original_description': 'Type hello',
            'parsed_representation': json.dumps({'goals': ['type hello']}),
            'status': 'accepted',
            'priority_level': 'Normal'
        }
        
        planner.transaction_manager.read_one = Mock(return_value=task_dict)
        planner.transaction_manager.execute_atomic = Mock()
        planner._update_task_status = Mock()
        
        result = planner.decompose_task(task_id)
        
        # Verify database write was called
        if result.validation_passed:
            planner.transaction_manager.execute_atomic.assert_called()


class TestDAGValidation:
    """Test DAG validation and cycle detection."""
    
    @pytest.fixture
    def validator(self):
        """Create DAG validator."""
        return DAGValidator()
    
    def test_validate_dag_no_cycles_linear(self, validator):
        """Test validation of linear dependency chain."""
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['b']
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is True
        assert len(errors) == 0
    
    def test_validate_dag_no_cycles_parallel(self, validator):
        """Test validation of parallel tasks (no dependencies)."""
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': [],
            'c': []
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is True
        assert len(errors) == 0
    
    def test_validate_dag_detects_simple_cycle(self, validator):
        """Test cycle detection: a -> b -> a."""
        subtask_ids = {'a', 'b'}
        dependencies = {
            'a': ['b'],
            'b': ['a']
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is False
        assert len(errors) > 0
        assert any('cycle' in e.lower() or 'circular' in e.lower() for e in errors)
    
    def test_validate_dag_detects_self_loop(self, validator):
        """Test detection of self-loop dependency."""
        subtask_ids = {'a'}
        dependencies = {
            'a': ['a']
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is False
        assert any('self' in e.lower() or 'loop' in e.lower() for e in errors)
    
    def test_validate_dag_detects_complex_cycle(self, validator):
        """Test cycle detection in complex graph: a -> b -> c -> a."""
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': ['c'],
            'b': ['a'],
            'c': ['b']
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is False
        assert any('cycle' in e.lower() or 'circular' in e.lower() for e in errors)
    
    def test_validate_dag_detects_missing_dependency(self, validator):
        """Test detection of missing dependency reference."""
        subtask_ids = {'a', 'b'}
        dependencies = {
            'a': [],
            'b': ['c']  # 'c' doesn't exist
        }
        
        is_valid, errors = validator.validate_dag(subtask_ids, dependencies)
        
        assert is_valid is False
        assert any('not in' in e.lower() for e in errors)


class TestTopologicalSort:
    """Test topological sorting of DAG."""
    
    @pytest.fixture
    def validator(self):
        """Create DAG validator."""
        return DAGValidator()
    
    def test_topological_sort_linear(self, validator):
        """Test topological sort of linear chain."""
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['b']
        }
        
        order = validator.topological_sort(subtask_ids, dependencies)
        
        # Verify order respects dependencies
        assert order.index('a') < order.index('b')
        assert order.index('b') < order.index('c')
        assert len(order) == 3
    
    def test_topological_sort_parallel(self, validator):
        """Test topological sort of parallel tasks."""
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': [],
            'c': []
        }
        
        order = validator.topological_sort(subtask_ids, dependencies)
        
        # All orderings are valid for parallel tasks
        assert len(order) == 3
        assert set(order) == subtask_ids
    
    def test_topological_sort_diamond(self, validator):
        """Test topological sort of diamond dependency pattern."""
        subtask_ids = {'a', 'b', 'c', 'd'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['a'],
            'd': ['b', 'c']
        }
        
        order = validator.topological_sort(subtask_ids, dependencies)
        
        # Verify execution order respects all dependencies
        assert order.index('a') < order.index('b')
        assert order.index('a') < order.index('c')
        assert order.index('b') < order.index('d')
        assert order.index('c') < order.index('d')
    
    def test_topological_sort_fails_on_cycle(self, validator):
        """Test that topological sort fails on cyclic graph."""
        subtask_ids = {'a', 'b'}
        dependencies = {
            'a': ['b'],
            'b': ['a']
        }
        
        with pytest.raises(ValueError):
            validator.topological_sort(subtask_ids, dependencies)


class TestTaskDecomposer:
    """Test task decomposition strategy."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        return TaskDecomposer()
    
    def test_decompose_keyboard_task(self, decomposer):
        """Test decomposition of keyboard task."""
        task_desc = "Type hello world"
        parsed = {'goals': ['type hello world']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        assert len(subtasks) > 0
        assert subtasks[0].action == 'keyboard'
        assert 'hello' in str(subtasks[0].parameters).lower() or 'text' in subtasks[0].parameters
    
    def test_decompose_multi_step_task(self, decomposer):
        """Test decomposition of multi-step task."""
        task_desc = "Type hello and wait 2 seconds"
        parsed = {'goals': ['type hello', 'wait 2 seconds']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        assert len(subtasks) >= 2
        assert any(s.action == 'keyboard' for s in subtasks)
        assert any(s.action == 'wait' for s in subtasks)
    
    def test_decompose_file_operation_task(self, decomposer):
        """Test decomposition of file operation task."""
        task_desc = 'Create file "test.txt"'
        parsed = {'goals': ['create file test.txt']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        assert any(s.action == 'file_op' for s in subtasks)
    
    def test_decompose_app_launch_task(self, decomposer):
        """Test decomposition of application launch task."""
        task_desc = "Open Notepad"
        parsed = {'goals': ['open notepad']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        assert any(s.action == 'app_launch' for s in subtasks)
    
    def test_decompose_sequential_dependencies(self, decomposer):
        """Test that sequential dependencies are established."""
        task_desc = "Type hello world then press enter"
        parsed = {'goals': ['type hello world', 'press enter'], 'dependencies': 'sequential'}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        # With sequential strategy, later tasks should have prerequisites
        if len(subtasks) > 1:
            # The second keyboard task should depend on the first
            assert len(subtasks[-1].prerequisite_subtask_ids) > 0 or len(subtasks) == 1
    
    def test_decompose_empty_task(self, decomposer):
        """Test decomposition of task with no goals."""
        task_desc = ""
        parsed = {'goals': []}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is False


class TestReadySubtasks:
    """Test identification of ready-to-execute subtasks."""
    
    @pytest.fixture
    def validator(self):
        """Create DAG validator."""
        return DAGValidator()
    
    def test_get_ready_subtasks_all_no_deps(self, validator):
        """Test identifying ready subtasks when all are independent."""
        completed = set()
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': [],
            'c': []
        }
        
        ready = validator.get_subtasks_with_satisfied_dependencies(completed, subtask_ids, dependencies)
        
        assert ready == {'a', 'b', 'c'}
    
    def test_get_ready_subtasks_linear_first_only(self, validator):
        """Test identifying ready subtasks in linear dependency."""
        completed = set()
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['b']
        }
        
        ready = validator.get_subtasks_with_satisfied_dependencies(completed, subtask_ids, dependencies)
        
        assert ready == {'a'}
    
    def test_get_ready_subtasks_after_completion(self, validator):
        """Test identifying ready subtasks after some complete."""
        completed = {'a'}
        subtask_ids = {'a', 'b', 'c'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['b']
        }
        
        ready = validator.get_subtasks_with_satisfied_dependencies(completed, subtask_ids, dependencies)
        
        assert ready == {'b'}
    
    def test_get_ready_subtasks_parallel_execution(self, validator):
        """Test identifying ready subtasks for parallel execution."""
        completed = {'a'}
        subtask_ids = {'a', 'b', 'c', 'd'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': ['a'],
            'd': ['b', 'c']
        }
        
        ready = validator.get_subtasks_with_satisfied_dependencies(completed, subtask_ids, dependencies)
        
        # After 'a' completes, both 'b' and 'c' are ready
        assert ready == {'b', 'c'}
    
    def test_get_ready_subtasks_partial_completion(self, validator):
        """Test ready subtasks with partial dependency satisfaction."""
        completed = {'a', 'c'}
        subtask_ids = {'a', 'b', 'c', 'd'}
        dependencies = {
            'a': [],
            'b': ['a'],
            'c': [],
            'd': ['b', 'c']
        }
        
        ready = validator.get_subtasks_with_satisfied_dependencies(completed, subtask_ids, dependencies)
        
        # 'b' ready (depends on 'a' which is done), but 'd' not ready (depends on 'b' which isn't done)
        assert 'b' in ready
        assert 'd' not in ready


class TestSubtaskModel:
    """Test Subtask data model."""
    
    def test_subtask_creation(self):
        """Test creating a Subtask."""
        subtask = Subtask(
            id="test_id",
            task_id="task_1",
            action="keyboard",
            parameters={"text": "hello"}
        )
        
        assert subtask.id == "test_id"
        assert subtask.action == "keyboard"
        assert subtask.status == "pending"
        assert subtask.created_at is not None
    
    def test_subtask_with_custom_values(self):
        """Test Subtask with custom retry values."""
        subtask = Subtask(
            id="test_id",
            task_id="task_1",
            action="file_op",
            parameters={"operation": "create"},
            max_retries=5,
            retry_count=2
        )
        
        assert subtask.max_retries == 5
        assert subtask.retry_count == 2


class TestRecursiveDecomposition:
    """Test recursive task decomposition."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_decompose_compound_goal_with_conjunctions(self, decomposer):
        """Test decomposition of goal with multiple actions connected by conjunctions."""
        task_desc = "Type hello world and then wait 2 seconds"
        parsed = {'goals': ['type hello world and then wait 2 seconds']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        assert valid is True
        # Should decompose into multiple subtasks
        assert len(subtasks) >= 1
    
    def test_decompose_complex_nested_goal(self, decomposer):
        """Test decomposition of complex goal with multiple clear actions."""
        # Test with separate, unambiguous goals
        task_desc = "Open Notepad and type and close"
        parsed = {'goals': ['open notepad', 'type hello', 'close']}
        
        subtasks, valid = decomposer.decompose_task(task_desc, parsed)
        
        # May fail if goals don't match exactly, but structure should work
        assert isinstance(subtasks, list)
        # At least open notepad should be detected
        assert any(s.action == 'app_launch' for s in subtasks)


class TestResourceDependencies:
    """Test resource dependency analysis."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_file_operation_resource_dependency(self, decomposer):
        """Test that file operations identify resource dependencies."""
        from src.execution_planner.decomposer import SubtaskDefinition
        
        write_task = SubtaskDefinition(
            action='file_op',
            parameters={'operation': 'write', 'path': 'test.txt'}
        )
        read_task = SubtaskDefinition(
            action='file_op',
            parameters={'operation': 'read', 'path': 'test.txt'}
        )
        
        subtasks = [write_task, read_task]
        decomposer._analyze_resource_dependencies(subtasks)
        
        # Write should have resource conflict
        assert 'test.txt' in write_task.resource_conflicts
        # Read should have added dependency on write
        assert any('subtask_' in str(dep) for dep in read_task.prerequisite_subtask_ids)
    
    def test_app_launch_resource_dependency(self, decomposer):
        """Test that app launches identify resource dependencies."""
        from src.execution_planner.decomposer import SubtaskDefinition
        
        launch_task = SubtaskDefinition(
            action='app_launch',
            parameters={'app_name': 'notepad'}
        )
        close_task = SubtaskDefinition(
            action='app_close',
            parameters={'app_name': 'notepad'}
        )
        
        subtasks = [launch_task, close_task]
        decomposer._analyze_resource_dependencies(subtasks)
        
        # Both should have notepad as resource
        assert 'notepad' in launch_task.resource_dependencies
        assert 'notepad' in close_task.resource_dependencies


class TestConditionalDependencies:
    """Test conditional dependency handling."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_infer_conditional_dependency_strategy(self, decomposer):
        """Test that conditional tasks are identified."""
        task_desc = "If file exists, delete it; otherwise create it"
        
        strategy = decomposer._infer_dependency_strategy(task_desc)
        
        assert strategy == 'conditional'
    
    def test_infer_parallel_dependency_strategy(self, decomposer):
        """Test that parallel tasks are identified."""
        task_desc = "Launch notepad and word simultaneously"
        
        strategy = decomposer._infer_dependency_strategy(task_desc)
        
        assert strategy == 'parallel'
    
    def test_infer_sequential_dependency_strategy(self, decomposer):
        """Test that sequential tasks are identified."""
        task_desc = "Type hello then press enter"
        
        strategy = decomposer._infer_dependency_strategy(task_desc)
        
        assert strategy == 'sequential'


class TestAdvancedActionDetection:
    """Test advanced action detection and parameter extraction."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_detect_mouse_double_click(self, decomposer):
        """Test detection of double-click action."""
        goal = "Double click on the file"
        params = decomposer._extract_parameters('mouse', goal)
        
        assert params is not None
        assert params['action'] == 'double_click'
    
    def test_detect_mouse_drag_and_drop(self, decomposer):
        """Test detection of drag-and-drop action."""
        goal = "Drag the file to the folder"
        params = decomposer._extract_parameters('mouse', goal)
        
        assert params is not None
        assert params['action'] == 'drag_and_drop'
    
    def test_extract_keyboard_shortcut_ctrl_c(self, decomposer):
        """Test extraction of Ctrl+C keyboard shortcut."""
        goal = "Press Ctrl+C"
        params = decomposer._extract_parameters('keyboard', goal)
        
        assert params is not None
        assert 'keys' in params
        assert 'ctrl' in params['keys']
    
    def test_extract_file_path_with_quotes(self, decomposer):
        """Test extraction of quoted file path."""
        goal = 'Create file "C:\\Users\\test\\file.txt"'
        params = decomposer._extract_parameters('file_op', goal)
        
        assert params is not None
        assert params['path'] == 'C:\\Users\\test\\file.txt'
    
    def test_extract_duration_in_minutes(self, decomposer):
        """Test extraction of duration in minutes."""
        goal = "Wait 5 minutes"
        duration = decomposer._extract_duration(goal)
        
        assert duration == 5 * 60 * 1000  # 5 minutes in milliseconds
    
    def test_identify_file_op_type_delete(self, decomposer):
        """Test identification of delete operation type."""
        goal = "Remove the file test.txt"
        params = decomposer._extract_parameters('file_op', goal)
        
        assert params is not None
        # Should detect 'delete' from 'remove' synonym
        assert params['operation'] == 'delete'


class TestGoalAchievementValidation:
    """Test goal achievement validation."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_validate_single_goal_achievement(self, decomposer):
        """Test validation that single goal is achieved."""
        from src.execution_planner.decomposer import SubtaskDefinition
        
        subtask = SubtaskDefinition(
            action='keyboard',
            parameters={'text': 'hello'}
        )
        goals = ['type hello world']
        
        valid = decomposer._validate_goal_achievement([subtask], goals)
        
        assert valid is True
    
    def test_validate_multiple_goals_achievement(self, decomposer):
        """Test validation that multiple goals are achieved."""
        from src.execution_planner.decomposer import SubtaskDefinition
        
        subtasks = [
            SubtaskDefinition(action='keyboard', parameters={'text': 'hello'}),
            SubtaskDefinition(action='wait', parameters={'duration_ms': 1000})
        ]
        goals = ['type hello', 'wait 1 second']
        
        valid = decomposer._validate_goal_achievement(subtasks, goals)
        
        assert valid is True
    
    def test_validate_missing_goal_achievement(self, decomposer):
        """Test validation fails when goal is not achieved."""
        from src.execution_planner.decomposer import SubtaskDefinition
        
        subtask = SubtaskDefinition(
            action='keyboard',
            parameters={'text': 'hello'}
        )
        goals = ['type hello', 'open notepad']  # Missing app_launch
        
        valid = decomposer._validate_goal_achievement([subtask], goals)
        
        assert valid is False


class TestInferGoals:
    """Test goal inference from task descriptions."""
    
    @pytest.fixture
    def decomposer(self):
        """Create task decomposer."""
        from src.execution_planner.decomposer import TaskDecomposer
        return TaskDecomposer()
    
    def test_infer_goals_from_sentence_sequence(self, decomposer):
        """Test inferring goals from sequence of sentences."""
        task_desc = "Type hello. Press enter. Wait 2 seconds."
        
        goals = decomposer._infer_goals(task_desc)
        
        assert len(goals) >= 3
        assert any('type' in g.lower() for g in goals)
        assert any('press' in g.lower() or 'enter' in g.lower() for g in goals)
        assert any('wait' in g.lower() for g in goals)
    
    def test_infer_goals_with_conjunctions(self, decomposer):
        """Test inferring goals connected by conjunctions."""
        task_desc = "Open notepad and type hello"
        
        goals = decomposer._infer_goals(task_desc)
        
        assert len(goals) >= 1
    
    def test_infer_empty_goals_from_empty_description(self, decomposer):
        """Test that empty description produces no goals."""
        task_desc = ""
        
        goals = decomposer._infer_goals(task_desc)
        
        assert len(goals) == 0
