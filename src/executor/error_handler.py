"""
Error handling and retry strategy for Desktop Automation Agent Executor.

This module provides error categorization and exponential backoff retry logic:
- Categorizes failures as transient (can retry) or permanent (fail immediately)
- Queries retry_strategies table for backoff parameters
- Implements exponential backoff: delay_n = min(initial × multiplier^n, max_delay)
- Enforces max_retries limit per subtask
- Supports extensible error classification rules

Error Categories:
- TRANSIENT: Network timeout, resource temporarily unavailable, lock conflict, etc.
  → Automatically retried with exponential backoff
- PERMANENT: File not found, permission denied, syntax error, invalid parameter
  → Fails immediately with no retry
- RESOURCE: Memory exhausted, disk full, process limit exceeded
  → Limited retries with backoff (can be transient or permanent)
- UNKNOWN: Unclassified errors
  → Treated as transient for safety (attempt recovery)

Property 4 (Failure Categorization and Exponential Backoff):
- For any subtask execution failure, categorize as transient or permanent
- For transient failures, implement exponential backoff
- Enforce max_retries limit per subtask
"""

import logging
import sqlite3
from enum import Enum
from typing import Optional, Dict, Any, Callable, List, Tuple
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)


class ErrorCategory(Enum):
    """Classification of error types for retry strategy."""
    
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    RESOURCE = "resource_unavailable"
    UNKNOWN = "unknown"
    
    @classmethod
    def from_string(cls, value: str) -> "ErrorCategory":
        """Convert string to ErrorCategory enum."""
        try:
            return cls(value)
        except ValueError:
            return cls.UNKNOWN


@dataclass
class RetryStrategy:
    """Retry strategy configuration for an error category."""
    
    failure_category: str
    max_retries: int
    initial_delay_ms: int
    backoff_multiplier: float
    max_delay_ms: int
    
    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "RetryStrategy":
        """Create RetryStrategy from database row."""
        return cls(
            failure_category=row["failure_category"],
            max_retries=row["max_retries"],
            initial_delay_ms=row["initial_delay_ms"],
            backoff_multiplier=row["backoff_multiplier"],
            max_delay_ms=row["max_delay_ms"],
        )
    
    def calculate_delay_ms(self, retry_count: int) -> int:
        """
        Calculate exponential backoff delay for a given retry attempt.
        
        Formula: delay = min(initial_delay × multiplier^(retry_count-1), max_delay)
        
        Args:
            retry_count: Current retry attempt (1-indexed)
            
        Returns:
            Delay in milliseconds
        """
        if retry_count <= 0:
            return 0
        
        # Calculate: initial × multiplier^(attempt-1)
        delay = self.initial_delay_ms * (self.backoff_multiplier ** (retry_count - 1))
        
        # Cap at max_delay
        delay = min(delay, self.max_delay_ms)
        
        return int(delay)


class ErrorHandler:
    """
    Handles error categorization and retry strategy application.
    
    Responsibilities:
    - Categorize failures as transient, permanent, resource, or unknown
    - Query retry_strategies table for configuration
    - Calculate exponential backoff delays
    - Determine whether to retry or fail permanently
    - Log error context at failure point
    """
    
    # Error code patterns for classification
    TRANSIENT_PATTERNS = {
        "timeout": "Operation timed out",
        "connection_refused": "Connection refused",
        "temporarily_unavailable": "Resource temporarily unavailable",
        "lock_conflict": "Resource locked by another process",
        "db_busy": "Database busy",
        "resource_busy": "Resource temporarily busy",
        "try_again": "Try operation again",
        "eagain": "Resource temporarily unavailable (EAGAIN)",
        "ewouldblock": "Operation would block (EWOULDBLOCK)",
        "etimeout": "Connection timed out (ETIMEDOUT)",
        "econnrefused": "Connection refused (ECONNREFUSED)",
        "econnreset": "Connection reset by peer",
        "enotconn": "Socket not connected",
    }
    
    PERMANENT_PATTERNS = {
        "file_not_found": "File or directory not found",
        "not_found": "Resource not found",
        "permission_denied": "Permission denied",
        "access_denied": "Access denied",
        "invalid_parameter": "Invalid parameter",
        "invalid_argument": "Invalid argument",
        "syntax_error": "Syntax error in input",
        "parse_error": "Failed to parse input",
        "unsupported_operation": "Operation not supported",
        "unsupported": "Unsupported",
        "invalid_file": "Invalid file format",
        "incompatible": "Incompatible version or format",
        "enoent": "File not found (ENOENT)",
        "eacces": "Permission denied (EACCES)",
        "einval": "Invalid argument (EINVAL)",
        "enosys": "Function not implemented (ENOSYS)",
    }
    
    RESOURCE_PATTERNS = {
        "out_of_memory": "Out of memory",
        "oomkill": "Out of memory (kernel kill)",
        "nomem": "No memory available",
        "disk_full": "Disk full",
        "enospc": "No space left on device (ENOSPC)",
        "process_limit": "Process limit exceeded",
        "file_limit": "File descriptor limit exceeded",
        "emfile": "Too many open files (EMFILE)",
        "enfile": "File table overflow (ENFILE)",
        "eagain_resource": "Resource temporarily unavailable",
    }
    
    def __init__(self, cursor: Optional[sqlite3.Cursor] = None):
        """
        Initialize ErrorHandler.
        
        Args:
            cursor: Optional database cursor for querying retry strategies
        """
        self.cursor = cursor
        self._retry_strategy_cache: Dict[str, RetryStrategy] = {}
        self._load_retry_strategies()
    
    def _load_retry_strategies(self) -> None:
        """
        Pre-load retry strategies from database.
        
        Strategies are cached to avoid repeated database queries.
        Falls back to sensible defaults if database not available.
        """
        default_strategies = {
            "transient": RetryStrategy(
                failure_category="transient",
                max_retries=5,
                initial_delay_ms=100,
                backoff_multiplier=2.0,
                max_delay_ms=30000,
            ),
            "permanent": RetryStrategy(
                failure_category="permanent",
                max_retries=0,
                initial_delay_ms=0,
                backoff_multiplier=1.0,
                max_delay_ms=0,
            ),
            "resource_unavailable": RetryStrategy(
                failure_category="resource_unavailable",
                max_retries=3,
                initial_delay_ms=500,
                backoff_multiplier=1.5,
                max_delay_ms=5000,
            ),
            "network": RetryStrategy(
                failure_category="network",
                max_retries=3,
                initial_delay_ms=1000,
                backoff_multiplier=1.5,
                max_delay_ms=60000,
            ),
        }
        
        self._retry_strategy_cache = default_strategies.copy()
        
        if self.cursor:
            try:
                self.cursor.execute(
                    "SELECT * FROM retry_strategies"
                )
                rows = self.cursor.fetchall()
                
                for row in rows:
                    strategy = RetryStrategy.from_row(row)
                    self._retry_strategy_cache[strategy.failure_category] = strategy
                
                logger.debug(
                    f"Loaded {len(rows)} retry strategies from database"
                )
            except Exception as exc:
                logger.warning(
                    f"Failed to load retry strategies from database, using defaults: {exc}"
                )
    
    def categorize_error(
        self,
        error_code: str,
        error_message: str,
        exception_type: Optional[type] = None,
    ) -> ErrorCategory:
        """
        Categorize an error as transient or permanent.
        
        Categorization rules:
        1. Check exception type for class-based categorization (if provided)
        2. Check error_code against known error patterns
        3. Check error_message for keyword matches
        4. Default to TRANSIENT for unknown errors (safety)
        
        Args:
            error_code: Error code or identifier (e.g., "TIMEOUT", "ENOENT")
            error_message: Human-readable error message
            exception_type: Optional exception class for type-based categorization
            
        Returns:
            ErrorCategory classification
        """
        # Type-based categorization first (most accurate, if provided)
        if exception_type:
            category = self._categorize_by_exception_type(exception_type)
            if category != ErrorCategory.UNKNOWN:
                logger.debug(
                    f"Categorized as {category.value} by exception type: "
                    f"{exception_type.__name__}"
                )
                return category
        
        # Normalize inputs for pattern matching
        error_code_lower = error_code.lower() if error_code else ""
        error_msg_lower = error_message.lower() if error_message else ""
        combined = f"{error_code_lower} {error_msg_lower}"
        
        # Check permanent error patterns first (most specific)
        for pattern in self.PERMANENT_PATTERNS:
            if pattern in combined:
                logger.debug(
                    f"Categorized as PERMANENT: matched pattern '{pattern}' "
                    f"in '{error_code}' / '{error_message}'"
                )
                return ErrorCategory.PERMANENT
        
        # Check resource patterns
        for pattern in self.RESOURCE_PATTERNS:
            if pattern in combined:
                logger.debug(
                    f"Categorized as RESOURCE: matched pattern '{pattern}' "
                    f"in '{error_code}' / '{error_message}'"
                )
                return ErrorCategory.RESOURCE
        
        # Check transient patterns
        for pattern in self.TRANSIENT_PATTERNS:
            if pattern in combined:
                logger.debug(
                    f"Categorized as TRANSIENT: matched pattern '{pattern}' "
                    f"in '{error_code}' / '{error_message}'"
                )
                return ErrorCategory.TRANSIENT
        
        # Default to TRANSIENT for unknown errors (safety: attempt recovery)
        logger.warning(
            f"Unknown error, categorizing as TRANSIENT for retry: "
            f"code='{error_code}', message='{error_message}'"
        )
        return ErrorCategory.TRANSIENT
    
    def _categorize_by_exception_type(
        self,
        exception_type: type,
    ) -> ErrorCategory:
        """
        Categorize error by exception type hierarchy.
        
        Args:
            exception_type: Exception class
            
        Returns:
            ErrorCategory if matched, else UNKNOWN
        """
        type_name = exception_type.__name__.lower()
        
        # Permanent exceptions
        permanent_types = {
            "filenotfounderror", "notfounderror", "permissionerror",
            "valueerror", "typeerror", "syntaxerror", "importerror",
            "attributeerror", "keyerror", "indexerror", "isadirectoryerror",
        }
        if type_name in permanent_types:
            return ErrorCategory.PERMANENT
        
        # Resource exceptions
        resource_types = {
            "memoryerror", "oserror", "ioerror",
        }
        if type_name in resource_types:
            return ErrorCategory.RESOURCE
        
        # Transient exceptions
        transient_types = {
            "timeout", "timeouterror", "connectionerror", "connectionrefused",
            "connectionreset", "connectionaborted", "connectionreseterror",
            "blockingerror", "runtimeerror", "brokenpipeerror", "connectionerror",
        }
        if type_name in transient_types:
            return ErrorCategory.TRANSIENT
        
        return ErrorCategory.UNKNOWN
    
    def should_retry(
        self,
        error_category: ErrorCategory,
        retry_count: int,
    ) -> bool:
        """
        Determine if a subtask should be retried.
        
        Retry logic:
        - If error is PERMANENT, never retry
        - If retry_count >= max_retries for category, don't retry
        - Otherwise, retry (if transient or resource)
        
        Args:
            error_category: Classification of the error
            retry_count: Number of retry attempts so far (0-indexed)
            
        Returns:
            True if should retry, False if should fail permanently
        """
        if error_category == ErrorCategory.PERMANENT:
            logger.debug(
                f"Not retrying permanent error (category={error_category})"
            )
            return False
        
        strategy = self._get_retry_strategy(error_category)
        
        if retry_count >= strategy.max_retries:
            logger.debug(
                f"Not retrying: max_retries ({strategy.max_retries}) exceeded"
            )
            return False
        
        logger.debug(
            f"Will retry: category={error_category}, "
            f"retry_count={retry_count}, max_retries={strategy.max_retries}"
        )
        return True
    
    def calculate_backoff_delay(
        self,
        retry_count: int,
        error_category: ErrorCategory,
    ) -> int:
        """
        Calculate exponential backoff delay for retry attempt.
        
        Formula: delay = min(initial_delay × multiplier^(retry_count-1), max_delay)
        
        For retry_count=1: delay = initial_delay
        For retry_count=2: delay = initial_delay × multiplier
        For retry_count=3: delay = initial_delay × multiplier^2
        etc.
        
        Args:
            retry_count: Retry attempt number (1-indexed)
            error_category: Category of error for strategy lookup
            
        Returns:
            Delay in milliseconds
        """
        strategy = self._get_retry_strategy(error_category)
        delay_ms = strategy.calculate_delay_ms(retry_count)
        
        logger.debug(
            f"Calculated backoff delay: {delay_ms}ms "
            f"(attempt={retry_count}, category={error_category.value}, "
            f"initial={strategy.initial_delay_ms}ms, "
            f"multiplier={strategy.backoff_multiplier}, "
            f"max={strategy.max_delay_ms}ms)"
        )
        
        return delay_ms
    
    def _get_retry_strategy(
        self,
        error_category: ErrorCategory,
    ) -> RetryStrategy:
        """
        Get retry strategy for an error category.
        
        Args:
            error_category: Category of error
            
        Returns:
            RetryStrategy configuration
        """
        # Map unknown/transient errors to transient strategy
        category_key = error_category.value
        if error_category == ErrorCategory.UNKNOWN:
            category_key = "transient"
        
        if category_key in self._retry_strategy_cache:
            return self._retry_strategy_cache[category_key]
        
        # Fallback to transient strategy if not found
        logger.warning(
            f"Retry strategy not found for {category_key}, "
            f"using default transient strategy"
        )
        return self._retry_strategy_cache["transient"]
    
    def format_error_log(
        self,
        error_code: str,
        error_message: str,
        error_category: ErrorCategory,
        retry_count: int,
        max_retries: int,
        action: Optional[str] = None,
        parameters: Optional[Dict[str, Any]] = None,
        stack_trace: Optional[str] = None,
    ) -> str:
        """
        Format detailed error log for debugging.
        
        Includes error details, categorization, retry information, and context.
        
        Args:
            error_code: Error code
            error_message: Error message
            error_category: Categorization result
            retry_count: Number of retry attempts
            max_retries: Maximum allowed retries
            action: Optional action being performed
            parameters: Optional action parameters
            stack_trace: Optional exception stack trace
            
        Returns:
            Formatted error log string
        """
        timestamp = datetime.now().isoformat()
        
        log_parts = [
            f"[{timestamp}] Error occurred during execution",
            f"  Error Code: {error_code}",
            f"  Error Message: {error_message}",
            f"  Category: {error_category.value}",
            f"  Retry: {retry_count}/{max_retries}",
        ]
        
        if action:
            log_parts.append(f"  Action: {action}")
        
        if parameters:
            log_parts.append(f"  Parameters: {parameters}")
        
        if stack_trace:
            log_parts.append(f"  Stack Trace:\n{stack_trace}")
        
        return "\n".join(log_parts)
    
    def set_cursor(self, cursor: sqlite3.Cursor) -> None:
        """
        Update database cursor and reload strategies.
        
        Args:
            cursor: New database cursor
        """
        self.cursor = cursor
        self._load_retry_strategies()


# Singleton instance for error handling
_error_handler: Optional[ErrorHandler] = None


def get_error_handler(cursor: Optional[sqlite3.Cursor] = None) -> ErrorHandler:
    """
    Get or create the global ErrorHandler instance.
    
    Args:
        cursor: Optional database cursor for querying strategies
        
    Returns:
        ErrorHandler instance
    """
    global _error_handler
    
    if _error_handler is None:
        _error_handler = ErrorHandler(cursor)
    elif cursor and _error_handler.cursor != cursor:
        _error_handler.set_cursor(cursor)
    
    return _error_handler
