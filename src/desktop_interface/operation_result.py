"""Operation result data structures for DesktopInterface operations."""

from dataclasses import dataclass, field, asdict
from typing import Optional, Dict, Any, List
import json


@dataclass
class OperationResult:
    """
    Result of a desktop operation (keyboard, mouse, file, application).
    
    Attributes:
        success: Whether the operation succeeded
        error_code: Error code if operation failed (e.g., 'FILE_NOT_FOUND', 'PERMISSION_DENIED')
        error_message: Human-readable error message
        context: Additional context information about the operation
        timestamp: Timestamp when operation was executed
        operation_type: Type of operation (e.g., 'keyboard_input', 'mouse_click', 'file_read')
    """
    success: bool = True
    error_code: Optional[str] = None
    error_message: str = ""
    context: Dict[str, Any] = field(default_factory=dict)
    timestamp: Optional[float] = None
    operation_type: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return asdict(self)
    
    def to_json(self) -> str:
        """Serialize result to JSON."""
        return json.dumps(self.to_dict(), default=str)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OperationResult":
        """Create result from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def success_result(cls, operation_type: str, context: Dict[str, Any] = None) -> "OperationResult":
        """Create a successful operation result."""
        import time
        return cls(
            success=True,
            operation_type=operation_type,
            context=context or {},
            timestamp=time.time()
        )
    
    @classmethod
    def error_result(cls, error_code: str, error_message: str, 
                    operation_type: str, context: Dict[str, Any] = None) -> "OperationResult":
        """Create a failed operation result."""
        import time
        return cls(
            success=False,
            error_code=error_code,
            error_message=error_message,
            operation_type=operation_type,
            context=context or {},
            timestamp=time.time()
        )


@dataclass
class FileReadResult(OperationResult):
    """Result of a file read operation."""
    content: str = ""
    file_size: int = 0
    encoding: str = "utf-8"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        d = asdict(self)
        return d
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FileReadResult":
        """Create result from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class AppLaunchResult(OperationResult):
    """Result of an application launch operation."""
    pid: Optional[int] = None
    app_name: str = ""
    initialization_time_ms: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppLaunchResult":
        """Create result from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class WindowInfo:
    """Information about a window."""
    window_id: str
    title: str
    app_name: str
    process_id: int
    is_active: bool
    position: Dict[str, int] = field(default_factory=dict)  # x, y, width, height
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WindowInfo":
        """Create from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class AppInfo:
    """Information about a running application."""
    app_name: str
    process_id: int
    executable_path: str
    memory_usage_mb: float = 0.0
    cpu_percent: float = 0.0
    status: str = "running"  # 'running', 'suspended', 'zombie'
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppInfo":
        """Create from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
