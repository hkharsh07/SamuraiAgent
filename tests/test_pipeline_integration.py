"""End-to-end tests for the command -> plan -> execute pipeline.

Unlike the older unit tests, these use a real temporary SQLite database and
a recording desktop backend.  They verify the integration points that were
previously broken: persistence, priority normalisation, subtask promotion,
dependency ordering and final task status.
"""

import os
import tempfile

import pytest

from src.command_acceptor.acceptor import CommandAcceptor
from src.database.schema import (
    DatabaseConnection,
    DatabaseInitializer,
    TransactionManager,
)
from src.execution_planner.planner import ExecutionPlanner
from src.executor.executor import Executor


class RecordingDesktop:
    """Desktop backend that records calls instead of touching the OS."""

    def __init__(self):
        self.calls = []

    def type_text(self, text, interval_ms=50):
        self.calls.append(("type_text", text))
        return {"success": True, "data": {"text": text}}

    def send_key(self, key, duration_ms=100):
        self.calls.append(("send_key", key))
        return {"success": True, "data": {"key": key}}

    def send_keys(self, keys, interval_ms=50):
        self.calls.append(("send_keys", list(keys)))
        return {"success": True, "data": {"keys": list(keys)}}

    def send_shortcut(self, modifiers, key):
        self.calls.append(("send_shortcut", list(modifiers), key))
        return {"success": True}

    def __getattr__(self, name):
        def _success(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return {"success": True, "data": {}}

        return _success


@pytest.fixture
def pipeline():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = os.path.join(temp_dir, "pipeline.db")
        db_connection = DatabaseConnection(db_path)
        DatabaseInitializer(db_connection).initialize_schema()
        tx_manager = TransactionManager(db_connection)
        acceptor = CommandAcceptor("test_user", tx_manager)
        yield db_connection, tx_manager, acceptor


def _subtasks(tx_manager):
    return [
        dict(row)
        for row in tx_manager.read_query(
            "SELECT id, action, parameters, status FROM subtasks ORDER BY created_at"
        )
    ]


def test_single_command_end_to_end(pipeline):
    db_connection, tx_manager, acceptor = pipeline

    accepted = acceptor.accept_command("type hello world")
    assert accepted.status == "accepted"
    assert accepted.task_id is not None

    stored = acceptor.get_task_status(accepted.task_id)
    assert stored is not None
    assert stored["status"] == "accepted"
    assert stored["priority_level"] == "Normal"

    plan = ExecutionPlanner(db_connection).decompose_task(accepted.task_id)
    assert plan.validation_passed, plan.error_messages
    assert len(plan.subtasks) == 1

    task_row = tx_manager.read_one(
        "SELECT status FROM tasks WHERE id = ?", (accepted.task_id,)
    )
    assert task_row["status"] == "queued"

    subtasks = _subtasks(tx_manager)
    assert [row["status"] for row in subtasks] == ["ready"]

    desktop = RecordingDesktop()
    executor = Executor(
        db_connection=db_connection,
        desktop_interface=desktop,
        polling_interval_seconds=0.01,
    )

    ready = executor._query_ready_subtasks()
    assert len(ready) == 1

    result = executor.execute_subtask(ready[0]["id"], accepted.task_id)
    assert result.status == "succeeded"
    assert result.error_message is None
    assert desktop.calls == [("type_text", "hello world")]

    assert _subtasks(tx_manager)[0]["status"] == "succeeded"
    task_row = tx_manager.read_one(
        "SELECT status, completion_time FROM tasks WHERE id = ?",
        (accepted.task_id,),
    )
    assert task_row["status"] == "completed"
    assert task_row["completion_time"] is not None


def test_dependent_subtasks_promote_in_order(pipeline):
    db_connection, tx_manager, acceptor = pipeline

    accepted = acceptor.accept_command("type hello then press enter")
    assert accepted.status == "accepted"

    plan = ExecutionPlanner(db_connection).decompose_task(accepted.task_id)
    assert plan.validation_passed, plan.error_messages
    assert len(plan.subtasks) == 2
    assert len(plan.dependencies) == 1

    states = {row["parameters"]: row["status"] for row in _subtasks(tx_manager)}
    assert states['{"text": "hello"}'] == "ready"
    assert states['{"key": "enter"}'] == "pending"

    desktop = RecordingDesktop()
    executor = Executor(
        db_connection=db_connection,
        desktop_interface=desktop,
        polling_interval_seconds=0.01,
    )

    first_ready = executor._query_ready_subtasks()
    assert len(first_ready) == 1
    first_result = executor.execute_subtask(first_ready[0]["id"], accepted.task_id)
    assert first_result.status == "succeeded"

    second_ready = executor._query_ready_subtasks()
    assert len(second_ready) == 1
    second_result = executor.execute_subtask(second_ready[0]["id"], accepted.task_id)
    assert second_result.status == "succeeded"

    assert executor._query_ready_subtasks() == []
    assert desktop.calls == [("type_text", "hello"), ("send_key", "enter")]

    task_row = tx_manager.read_one(
        "SELECT status FROM tasks WHERE id = ?", (accepted.task_id,)
    )
    assert task_row["status"] == "completed"


def test_storage_failure_is_reported_as_rejected(pipeline):
    _, _, acceptor = pipeline

    def broken_store(*args, **kwargs):
        raise RuntimeError("database unavailable")

    acceptor._store_task = broken_store

    result = acceptor.accept_command("type hello")

    assert result.status == "rejected"
    assert result.task_id is None
    assert "database unavailable" in result.message


class FailingDesktop(RecordingDesktop):
    """Recording desktop whose file creation always fails."""

    def create_file(self, path, content="", encoding="utf-8"):
        self.calls.append(("create_file", path))
        return {"success": False, "error_message": "permission denied"}


def test_desktop_operation_failure_marks_task_failed(pipeline):
    db_connection, tx_manager, acceptor = pipeline

    accepted = acceptor.accept_command(
        "create file report.txt then launch notepad"
    )
    assert accepted.status == "accepted"

    plan = ExecutionPlanner(db_connection).decompose_task(accepted.task_id)
    assert plan.validation_passed, plan.error_messages
    assert len(plan.subtasks) == 2
    assert len(plan.dependencies) == 1

    executor = Executor(
        db_connection=db_connection,
        desktop_interface=FailingDesktop(),
        polling_interval_seconds=0.01,
    )

    ready = executor._query_ready_subtasks()
    assert len(ready) == 1
    result = executor.execute_subtask(ready[0]["id"], accepted.task_id)

    # A failed OperationResult must not be recorded as a success.
    assert result.status == "failed"
    assert result.error_category == "permanent"
    assert "permission denied" in result.error_message

    statuses = [row["status"] for row in _subtasks(tx_manager)]
    assert statuses == ["failed", "skipped"]

    task_row = tx_manager.read_one(
        "SELECT status FROM tasks WHERE id = ?", (accepted.task_id,)
    )
    assert task_row["status"] == "failed"


@pytest.mark.parametrize(
    "command,expected_action",
    [
        ("open notepad", "app_launch"),
        ("create file report.txt", "file_op"),
        ("type hello", "keyboard"),
    ],
)
def test_clear_commands_are_accepted_and_planned(
    pipeline, command, expected_action
):
    """Concrete targets must not be misread as ambiguous.

    "open notepad" and "create file report.txt" used to be sent to
    clarification because the parser only checked the verb, and the planner
    used to create duplicate subtasks when a goal matched several keyword
    categories.
    """

    db_connection, _, acceptor = pipeline

    accepted = acceptor.accept_command(command)
    assert accepted.status == "accepted", accepted.message

    plan = ExecutionPlanner(db_connection).decompose_task(accepted.task_id)
    assert plan.validation_passed, plan.error_messages
    assert [subtask.action for subtask in plan.subtasks] == [expected_action]


def test_clarification_is_not_persisted_until_answered(pipeline):
    _, tx_manager, acceptor = pipeline

    clarification = acceptor.accept_command("delete a file")
    assert clarification.status == "clarification_requested"
    assert clarification.task_id is not None

    # A clarification request is not an accepted task yet.
    assert tx_manager.read_one(
        "SELECT id FROM tasks WHERE id = ?", (clarification.task_id,)
    ) is None

    answer = {
        clarification.clarification_questions[0]: "C:\\Users\\test\\notes.txt"
    }
    accepted = acceptor.submit_clarification(clarification.task_id, answer)

    assert accepted.status == "accepted"
    stored = acceptor.get_task_status(clarification.task_id)
    assert stored is not None
    assert stored["status"] == "accepted"
