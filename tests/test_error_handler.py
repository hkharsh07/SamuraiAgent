"""
Unit tests for error categorization and retry strategy (Task 4.3).

Tests verify:
- Transient errors are categorized correctly
- Permanent errors are categorized correctly
- Exponential backoff calculation is correct
- Max retry limit is enforced
- Retry strategy queries work
- Error logging provides useful debugging context

Property 4 (Failure Categorization and Exponential Backoff):
- For any subtask execution failure, categorize as transient or permanent
- For transient failures, implement exponential backoff
- Enforce max_retries limit per subtask
"""

import pytest
import sqlite3
from datetime import datetime
from unittest.mock import Mock, MagicMock

from src.executor.error_handler import (
    ErrorHandler,
    ErrorCategory,
    RetryStrategy,
    get_error_handler,
)


class TestErrorCategorization:
    """Test error categorization logic."""
    
    def test_categorize_transient_timeout_error(self):
        """Verify timeout errors are categorized as TRANSIENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="TIMEOUT",
            error_message="Operation timed out after 5 seconds"
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_transient_connection_refused(self):
        """Verify connection refused errors are categorized as TRANSIENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="ECONNREFUSED",
            error_message="Connection refused (ECONNREFUSED)"
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_transient_resource_busy(self):
        """Verify resource busy errors are categorized as TRANSIENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="EAGAIN",
            error_message="Resource temporarily unavailable"
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_transient_lock_conflict(self):
        """Verify lock conflict is categorized as TRANSIENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="LOCK_CONFLICT",
            error_message="Resource locked by another process"
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_permanent_file_not_found(self):
        """Verify file not found errors are categorized as PERMANENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="ENOENT",
            error_message="File not found (ENOENT)"
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_permanent_permission_denied(self):
        """Verify permission denied errors are categorized as PERMANENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="EACCES",
            error_message="Permission denied (EACCES)"
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_permanent_invalid_parameter(self):
        """Verify invalid parameter errors are categorized as PERMANENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="EINVAL",
            error_message="Invalid parameter value"
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_permanent_syntax_error(self):
        """Verify syntax errors are categorized as PERMANENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="SYNTAX_ERROR",
            error_message="Syntax error in input"
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_permanent_unsupported_operation(self):
        """Verify unsupported operation errors are categorized as PERMANENT."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="ENOSYS",
            error_message="Operation not supported"
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_resource_out_of_memory(self):
        """Verify out of memory errors are categorized as RESOURCE."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="NOMEM",
            error_message="Out of memory"
        )
        
        assert result == ErrorCategory.RESOURCE
    
    def test_categorize_resource_disk_full(self):
        """Verify disk full errors are categorized as RESOURCE."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="ENOSPC",
            error_message="No space left on device"
        )
        
        assert result == ErrorCategory.RESOURCE
    
    def test_categorize_resource_process_limit(self):
        """Verify process limit errors are categorized as RESOURCE."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="EMFILE",
            error_message="Too many open files (EMFILE)"
        )
        
        assert result == ErrorCategory.RESOURCE
    
    def test_categorize_unknown_error_defaults_to_transient(self):
        """Verify unknown errors default to TRANSIENT for safety."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="UNKNOWN_ERROR_42",
            error_message="Some obscure error that we haven't seen before"
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_by_exception_type_file_not_found(self):
        """Verify categorization by exception type for FileNotFoundError."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="",
            error_message="",
            exception_type=FileNotFoundError
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_by_exception_type_permission_error(self):
        """Verify categorization by exception type for PermissionError."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="",
            error_message="",
            exception_type=PermissionError
        )
        
        assert result == ErrorCategory.PERMANENT
    
    def test_categorize_by_exception_type_memory_error(self):
        """Verify categorization by exception type for MemoryError."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="",
            error_message="",
            exception_type=MemoryError
        )
        
        assert result == ErrorCategory.RESOURCE
    
    def test_categorize_by_exception_type_timeout(self):
        """Verify categorization by exception type for TimeoutError."""
        handler = ErrorHandler()
        
        result = handler.categorize_error(
            error_code="",
            error_message="",
            exception_type=TimeoutError
        )
        
        assert result == ErrorCategory.TRANSIENT
    
    def test_categorize_case_insensitive(self):
        """Verify error categorization is case-insensitive."""
        handler = ErrorHandler()
        
        # Upper case
        result1 = handler.categorize_error(
            error_code="TIMEOUT",
            error_message="OPERATION TIMED OUT"
        )
        
        # Lower case
        result2 = handler.categorize_error(
            error_code="timeout",
            error_message="operation timed out"
        )
        
        assert result1 == result2 == ErrorCategory.TRANSIENT


class TestRetryDecisions:
    """Test retry decision logic."""
    
    def test_permanent_error_no_retry(self):
        """Verify permanent errors never retry."""
        handler = ErrorHandler()
        
        # First attempt
        assert not handler.should_retry(ErrorCategory.PERMANENT, retry_count=0)
        
        # Subsequent attempts
        assert not handler.should_retry(ErrorCategory.PERMANENT, retry_count=5)
    
    def test_transient_error_retries_within_limit(self):
        """Verify transient errors retry within max_retries."""
        handler = ErrorHandler()
        
        # Within limit (default max_retries=5 for transient)
        for i in range(5):
            assert handler.should_retry(ErrorCategory.TRANSIENT, retry_count=i)
    
    def test_transient_error_stops_after_max_retries(self):
        """Verify transient errors stop after max_retries."""
        handler = ErrorHandler()
        
        # Default max_retries=5 for transient
        assert handler.should_retry(ErrorCategory.TRANSIENT, retry_count=4)
        assert not handler.should_retry(ErrorCategory.TRANSIENT, retry_count=5)
        assert not handler.should_retry(ErrorCategory.TRANSIENT, retry_count=6)
    
    def test_resource_error_retries_within_limit(self):
        """Verify resource errors retry within max_retries."""
        handler = ErrorHandler()
        
        # Default max_retries=3 for resource
        assert handler.should_retry(ErrorCategory.RESOURCE, retry_count=0)
        assert handler.should_retry(ErrorCategory.RESOURCE, retry_count=1)
        assert handler.should_retry(ErrorCategory.RESOURCE, retry_count=2)
    
    def test_resource_error_stops_after_max_retries(self):
        """Verify resource errors stop after max_retries."""
        handler = ErrorHandler()
        
        # Default max_retries=3 for resource
        assert handler.should_retry(ErrorCategory.RESOURCE, retry_count=2)
        assert not handler.should_retry(ErrorCategory.RESOURCE, retry_count=3)
        assert not handler.should_retry(ErrorCategory.RESOURCE, retry_count=4)


class TestExponentialBackoff:
    """Test exponential backoff calculation."""
    
    def test_backoff_delay_first_retry_transient(self):
        """Verify first retry delay for transient errors."""
        handler = ErrorHandler()
        
        # First retry should be initial_delay (100ms by default for transient)
        delay_ms = handler.calculate_backoff_delay(
            retry_count=1,
            error_category=ErrorCategory.TRANSIENT
        )
        
        assert delay_ms == 100
    
    def test_backoff_delay_second_retry_transient(self):
        """Verify second retry delay (multiplied once)."""
        handler = ErrorHandler()
        
        # Second retry: 100 × 2^(2-1) = 100 × 2 = 200ms
        delay_ms = handler.calculate_backoff_delay(
            retry_count=2,
            error_category=ErrorCategory.TRANSIENT
        )
        
        assert delay_ms == 200
    
    def test_backoff_delay_third_retry_transient(self):
        """Verify third retry delay (multiplied twice)."""
        handler = ErrorHandler()
        
        # Third retry: 100 × 2^(3-1) = 100 × 4 = 400ms
        delay_ms = handler.calculate_backoff_delay(
            retry_count=3,
            error_category=ErrorCategory.TRANSIENT
        )
        
        assert delay_ms == 400
    
    def test_backoff_delay_respects_max_delay(self):
        """Verify backoff doesn't exceed max_delay."""
        handler = ErrorHandler()
        
        # Many retries should hit the cap (30000ms max for transient)
        delay_ms = handler.calculate_backoff_delay(
            retry_count=10,
            error_category=ErrorCategory.TRANSIENT
        )
        
        assert delay_ms <= 30000
    
    def test_backoff_delay_resource_category(self):
        """Verify backoff for resource errors."""
        handler = ErrorHandler()
        
        # First retry: 500ms (initial for resource)
        delay1 = handler.calculate_backoff_delay(
            retry_count=1,
            error_category=ErrorCategory.RESOURCE
        )
        assert delay1 == 500
        
        # Second retry: 500 × 1.5^1 = 750ms
        delay2 = handler.calculate_backoff_delay(
            retry_count=2,
            error_category=ErrorCategory.RESOURCE
        )
        assert delay2 == 750
        
        # Third retry: 500 × 1.5^2 = 1125ms
        delay3 = handler.calculate_backoff_delay(
            retry_count=3,
            error_category=ErrorCategory.RESOURCE
        )
        assert delay3 == 1125
    
    def test_backoff_formula_correctness(self):
        """Verify backoff formula: min(initial × multiplier^(n-1), max)."""
        handler = ErrorHandler()
        
        strategy = handler._get_retry_strategy(ErrorCategory.TRANSIENT)
        
        # Manually verify formula for multiple attempts
        for attempt in range(1, 6):
            expected = min(
                strategy.initial_delay_ms * (strategy.backoff_multiplier ** (attempt - 1)),
                strategy.max_delay_ms
            )
            actual = handler.calculate_backoff_delay(
                retry_count=attempt,
                error_category=ErrorCategory.TRANSIENT
            )
            assert actual == int(expected), \
                f"Attempt {attempt}: expected {int(expected)}, got {actual}"


class TestRetryStrategy:
    """Test retry strategy configuration."""
    
    def test_retry_strategy_from_row(self):
        """Verify RetryStrategy can be created from database row."""
        row = {
            "failure_category": "transient",
            "max_retries": 5,
            "initial_delay_ms": 100,
            "backoff_multiplier": 2.0,
            "max_delay_ms": 30000,
        }
        
        # Create a mock sqlite3.Row
        mock_row = MagicMock(spec=sqlite3.Row)
        for key, value in row.items():
            mock_row.__getitem__.side_effect = lambda k, r=row: r[k]
        
        strategy = RetryStrategy(
            failure_category=row["failure_category"],
            max_retries=row["max_retries"],
            initial_delay_ms=row["initial_delay_ms"],
            backoff_multiplier=row["backoff_multiplier"],
            max_delay_ms=row["max_delay_ms"],
        )
        
        assert strategy.failure_category == "transient"
        assert strategy.max_retries == 5
        assert strategy.initial_delay_ms == 100
        assert strategy.backoff_multiplier == 2.0
        assert strategy.max_delay_ms == 30000
    
    def test_retry_strategy_delay_calculation(self):
        """Verify RetryStrategy calculates delays correctly."""
        strategy = RetryStrategy(
            failure_category="transient",
            max_retries=5,
            initial_delay_ms=100,
            backoff_multiplier=2.0,
            max_delay_ms=30000,
        )
        
        # Test exponential growth
        assert strategy.calculate_delay_ms(1) == 100
        assert strategy.calculate_delay_ms(2) == 200
        assert strategy.calculate_delay_ms(3) == 400
        assert strategy.calculate_delay_ms(4) == 800
        assert strategy.calculate_delay_ms(5) == 1600
    
    def test_permanent_strategy_no_retries(self):
        """Verify permanent strategy has no retries."""
        handler = ErrorHandler()
        
        strategy = handler._get_retry_strategy(ErrorCategory.PERMANENT)
        
        assert strategy.max_retries == 0
        assert strategy.initial_delay_ms == 0


class TestErrorHandler:
    """Test ErrorHandler initialization and behavior."""
    
    def test_error_handler_initialization(self):
        """Verify ErrorHandler initializes correctly."""
        handler = ErrorHandler()
        
        assert handler.cursor is None
        assert len(handler._retry_strategy_cache) > 0
    
    def test_error_handler_loads_default_strategies(self):
        """Verify default retry strategies are loaded."""
        handler = ErrorHandler()
        
        assert "transient" in handler._retry_strategy_cache
        assert "permanent" in handler._retry_strategy_cache
        assert "resource_unavailable" in handler._retry_strategy_cache
    
    def test_error_handler_format_error_log(self):
        """Verify error log formatting."""
        handler = ErrorHandler()
        
        log = handler.format_error_log(
            error_code="TIMEOUT",
            error_message="Operation timed out",
            error_category=ErrorCategory.TRANSIENT,
            retry_count=2,
            max_retries=5,
            action="send_key",
            parameters={"key": "Enter"},
        )
        
        assert "TIMEOUT" in log
        assert "Operation timed out" in log
        assert "transient" in log
        assert "2/5" in log
        assert "send_key" in log
    
    def test_error_handler_singleton(self):
        """Verify get_error_handler returns singleton."""
        handler1 = get_error_handler()
        handler2 = get_error_handler()
        
        assert handler1 is handler2


class TestErrorCategoryEnum:
    """Test ErrorCategory enum."""
    
    def test_error_category_from_string(self):
        """Verify ErrorCategory can be created from string."""
        assert ErrorCategory.from_string("transient") == ErrorCategory.TRANSIENT
        assert ErrorCategory.from_string("permanent") == ErrorCategory.PERMANENT
        assert ErrorCategory.from_string("resource_unavailable") == ErrorCategory.RESOURCE
        assert ErrorCategory.from_string("unknown") == ErrorCategory.UNKNOWN
        assert ErrorCategory.from_string("invalid") == ErrorCategory.UNKNOWN


class TestErrorHandlingIntegration:
    """Integration tests for error handling workflow."""
    
    def test_transient_error_workflow(self):
        """Verify complete workflow for transient error."""
        handler = ErrorHandler()
        
        # Categorize error
        category = handler.categorize_error(
            error_code="TIMEOUT",
            error_message="Connection timeout"
        )
        assert category == ErrorCategory.TRANSIENT
        
        # Check if should retry
        assert handler.should_retry(category, retry_count=0)
        
        # Calculate delay
        delay_ms = handler.calculate_backoff_delay(retry_count=1, error_category=category)
        assert delay_ms > 0
    
    def test_permanent_error_workflow(self):
        """Verify complete workflow for permanent error."""
        handler = ErrorHandler()
        
        # Categorize error
        category = handler.categorize_error(
            error_code="ENOENT",
            error_message="File not found"
        )
        assert category == ErrorCategory.PERMANENT
        
        # Check if should retry (should not)
        assert not handler.should_retry(category, retry_count=0)
    
    def test_resource_error_workflow(self):
        """Verify complete workflow for resource error."""
        handler = ErrorHandler()
        
        # Categorize error
        category = handler.categorize_error(
            error_code="ENOSPC",
            error_message="Disk full"
        )
        assert category == ErrorCategory.RESOURCE
        
        # Check if should retry within limit
        assert handler.should_retry(category, retry_count=0)
        assert handler.should_retry(category, retry_count=1)
        assert handler.should_retry(category, retry_count=2)
        
        # After max_retries, don't retry
        assert not handler.should_retry(category, retry_count=3)
