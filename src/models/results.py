"""Result and response data structures for Command Acceptance."""

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict, Any
import json


@dataclass
class TaskAcceptanceResult:
    """
    Result of accepting a task command.
    
    Attributes:
        task_id: Unique identifier assigned to the task (None if rejected/clarification_requested)
        status: One of 'accepted', 'clarification_requested', 'rejected'
        message: Human-readable confirmation or error message
        clarification_questions: List of questions if clarification is needed
        metadata: Additional response data
    """
    task_id: Optional[str] = None
    status: str = "accepted"  # 'accepted', 'clarification_requested', 'rejected'
    message: str = ""
    clarification_questions: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_json(self) -> str:
        """Serialize result to JSON."""
        return json.dumps(asdict(self), default=str)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskAcceptanceResult":
        """Create result from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ParsedTask:
    """
    Structured representation of a parsed task.
    
    Attributes:
        goals: List of primary goals/objectives
        parameters: Task-specific parameters
        prerequisites: List of prerequisites or conditions
        constraints: Execution constraints (time, resource, etc.)
        estimated_complexity: Estimated complexity (1-10 scale)
        requires_clarification: Whether task needs clarification
        ambiguities: List of ambiguous parts requiring clarification
    """
    goals: List[str] = field(default_factory=list)
    parameters: Dict[str, Any] = field(default_factory=dict)
    prerequisites: List[str] = field(default_factory=list)
    constraints: Dict[str, Any] = field(default_factory=dict)
    estimated_complexity: int = 1
    requires_clarification: bool = False
    ambiguities: List[str] = field(default_factory=list)
    
    def to_json(self) -> str:
        """Serialize to JSON."""
        return json.dumps(asdict(self), default=str)
    
    @classmethod
    def from_json(cls, json_str: str) -> "ParsedTask":
        """Deserialize from JSON."""
        data = json.loads(json_str)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ValidationError:
    """
    Represents a validation error with remediation suggestions.
    
    Attributes:
        error_type: Type of error (e.g., 'dangerous_operation', 'ambiguous', 'invalid_parameter')
        message: Human-readable error message
        blocked_operation: The specific operation that was blocked
        suggestion: Remediation suggestion or explanation
        override_key: Key for override if user wants to force acceptance
    """
    error_type: str
    message: str
    blocked_operation: Optional[str] = None
    suggestion: str = ""
    override_key: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)
