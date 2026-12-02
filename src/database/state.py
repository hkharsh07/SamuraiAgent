"""Subtask promotion and task status transitions.

The planner creates every subtask as ``pending``.  A subtask may only move to
``ready`` once all of its dependencies have succeeded.  These helpers keep
that rule in one place so both the planner (initial promotion) and the
executor (promotion after each success) behave identically.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from src.models.enums import SubtaskStatus, TaskStatus


def promote_ready_subtasks(cursor: sqlite3.Cursor, task_id: str) -> int:
    """Mark pending subtasks as ready when all dependencies have succeeded.

    Returns the number of subtasks that were promoted.
    """

    cursor.execute(
        """
        UPDATE subtasks
        SET status = ?
        WHERE task_id = ?
          AND status = ?
          AND NOT EXISTS (
              SELECT 1
              FROM subtask_dependencies d
              JOIN subtasks dependency ON dependency.id = d.depends_on_subtask_id
              WHERE d.subtask_id = subtasks.id
                AND dependency.status != ?
          )
        """,
        (
            SubtaskStatus.READY.value,
            task_id,
            SubtaskStatus.PENDING.value,
            SubtaskStatus.SUCCEEDED.value,
        ),
    )
    return cursor.rowcount


def skip_remaining_subtasks(cursor: sqlite3.Cursor, task_id: str) -> int:
    """Mark pending/ready subtasks as skipped after a terminal failure."""

    now = datetime.now().timestamp()
    cursor.execute(
        """
        UPDATE subtasks
        SET status = ?, completed_at = ?
        WHERE task_id = ?
          AND status IN (?, ?)
        """,
        (
            SubtaskStatus.SKIPPED.value,
            now,
            task_id,
            SubtaskStatus.PENDING.value,
            SubtaskStatus.READY.value,
        ),
    )
    return cursor.rowcount


def mark_task_running(cursor: sqlite3.Cursor, task_id: str) -> None:
    """Move a queued/accepted task into the running state."""

    cursor.execute(
        "UPDATE tasks SET status = ? WHERE id = ? AND status IN (?, ?)",
        (
            TaskStatus.RUNNING.value,
            task_id,
            TaskStatus.ACCEPTED.value,
            TaskStatus.QUEUED.value,
        ),
    )


def refresh_task_status(cursor: sqlite3.Cursor, task_id: str) -> Optional[str]:
    """Recompute and persist the parent task status from its subtasks.

    Returns the new status, or ``None`` when the task has no subtasks.
    """

    cursor.execute(
        "SELECT status, COUNT(*) AS count FROM subtasks WHERE task_id = ? GROUP BY status",
        (task_id,),
    )
    counts = {row["status"]: row["count"] for row in cursor.fetchall()}
    if not counts:
        return None

    total = sum(counts.values())
    succeeded = counts.get(SubtaskStatus.SUCCEEDED.value, 0)
    failed = counts.get(SubtaskStatus.FAILED.value, 0)
    skipped = counts.get(SubtaskStatus.SKIPPED.value, 0)
    running = counts.get(SubtaskStatus.RUNNING.value, 0)

    if failed or skipped:
        new_status = TaskStatus.FAILED.value
    elif succeeded == total:
        new_status = TaskStatus.COMPLETED.value
    elif running or succeeded:
        new_status = TaskStatus.RUNNING.value
    else:
        new_status = TaskStatus.QUEUED.value

    if new_status in {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value}:
        cursor.execute(
            """
            UPDATE tasks
            SET status = ?, completion_time = ?, result_summary = ?
            WHERE id = ?
            """,
            (
                new_status,
                datetime.now().timestamp(),
                f"{succeeded}/{total} subtasks succeeded",
                task_id,
            ),
        )
    else:
        cursor.execute(
            "UPDATE tasks SET status = ? WHERE id = ?",
            (new_status, task_id),
        )

    return new_status
