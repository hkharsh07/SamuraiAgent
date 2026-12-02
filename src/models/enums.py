"""Canonical status and priority values used across the agent.

Keeping these values in one place prevents the database schema, the command
acceptor and the planner from drifting apart.  All enums inherit from ``str``
so their members can be used anywhere a plain string is expected.
"""

from enum import Enum


class TaskStatus(str, Enum):
    """Statuses stored in the ``tasks.status`` column."""

    ACCEPTED = "accepted"
    DECOMPOSING = "decomposing"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DECOMPOSITION_FAILED = "decomposition_failed"


class SubtaskStatus(str, Enum):
    """Statuses stored in the ``subtasks.status`` column."""

    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class Priority(str, Enum):
    """Priority levels accepted by ``tasks.priority_level``."""

    CRITICAL = "Critical"
    HIGH = "High"
    NORMAL = "Normal"
    LOW = "Low"

    @classmethod
    def normalize(cls, value: object) -> "Priority":
        """Return the canonical priority for ``value``.

        The NLP parser intentionally emits lowercase values such as ``high``
        while the database requires the capitalised form.  Accept both (and a
        few common synonyms) and fall back to ``Normal`` for anything
        unknown rather than failing an otherwise valid task.
        """

        if isinstance(value, cls):
            return value

        text = str(value or "").strip().lower()
        aliases = {
            "critical": cls.CRITICAL,
            "urgent": cls.HIGH,
            "high": cls.HIGH,
            "normal": cls.NORMAL,
            "medium": cls.NORMAL,
            "low": cls.LOW,
        }
        return aliases.get(text, cls.NORMAL)


class AcceptanceStatus(str, Enum):
    """Statuses returned to the caller by ``CommandAcceptor``.

    These are response statuses, not persisted task statuses.
    """

    ACCEPTED = "accepted"
    CLARIFICATION_REQUESTED = "clarification_requested"
    REJECTED = "rejected"
