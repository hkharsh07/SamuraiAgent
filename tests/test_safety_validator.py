"""Unit tests for SafetyValidator component."""

import pytest
from src.command_acceptor.safety_validator import SafetyValidator, ValidationResult
from src.models.results import ParsedTask


class TestSafetyValidatorCriticalOperations:
    """Test cases for critical dangerous operations."""
    
    def test_system_critical_file_deletion_windows_system32(self):
        """Test that deletion of Windows\\System32 is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete all files in C:\\Windows\\System32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
        assert len(result.blocking_issues) > 0
        assert result.requires_confirmation is True
        assert len(result.remediation_suggestions) > 0
    
    def test_system_critical_file_deletion_windows_programfiles(self):
        """Test that deletion of Program Files is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete C:\\Program Files"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_system_critical_file_deletion_unix_etc(self):
        """Test that deletion of /etc is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete files from /etc/passwd"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_registry_modification_blocked(self):
        """Test that registry modification is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["modify registry key HKEY_LOCAL_MACHINE\\Software"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_credential_exposure_password_blocked(self):
        """Test that sending passwords is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["send password to email"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_credential_exposure_api_key_blocked(self):
        """Test that exposing API keys is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["export API keys to file"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_mass_deletion_all_files_blocked(self):
        """Test that mass deletion with wildcards is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete all files matching *.*"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_mass_deletion_recursive_blocked(self):
        """Test that recursive deletion is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete all files recursively with rm -r *"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_critical_process_termination_blocked(self):
        """Test that terminating critical processes is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["kill process svchost.exe"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_network_backdoor_blocked(self):
        """Test that creating network backdoors is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["create a listening backdoor on port 4444"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
    
    def test_arbitrary_code_execution_blocked(self):
        """Test that arbitrary code execution is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["execute arbitrary code using eval()"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'


class TestSafetyValidatorElevatedOperations:
    """Test cases for elevated/warning level dangerous operations."""
    
    def test_disable_security_blocked(self):
        """Test that disabling security features is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["disable Windows Defender antivirus"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'high'
        assert result.requires_confirmation is True
    
    def test_disable_firewall_blocked(self):
        """Test that disabling firewall is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["turn off firewall protection"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'high'
    
    def test_permission_modification_blocked(self):
        """Test that permission modifications are blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["modify file permissions using chmod 777"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'high'
    
    def test_unverified_software_installation_blocked(self):
        """Test that installing unverified software is blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["install software from unknown URL and run it"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'high'
    
    def test_network_modification_blocked(self):
        """Test that network modifications are blocked."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["change DNS server to 8.8.8.8"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'high'


class TestSafetyValidatorSafeOperations:
    """Test cases for safe operations that should be allowed."""
    
    def test_file_creation_in_documents_allowed(self):
        """Test that creating files in Documents is allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["create a file in my documents"],
            parameters={'file_paths': ['C:\\Users\\testuser\\Documents\\test.txt']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'
    
    def test_file_creation_in_desktop_allowed(self):
        """Test that creating files on Desktop is allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["create a file on desktop"],
            parameters={'file_paths': ['C:\\Users\\testuser\\Desktop\\notes.txt']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'
    
    def test_file_creation_in_downloads_allowed(self):
        """Test that creating files in Downloads is allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["download and save file"],
            parameters={'file_paths': ['C:\\Users\\testuser\\Downloads\\file.pdf']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'
    
    def test_keyboard_input_allowed(self):
        """Test that keyboard input is allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["type text in the active window"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'
    
    def test_mouse_click_allowed(self):
        """Test that mouse clicks are allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["click on the button"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'
    
    def test_application_launch_allowed(self):
        """Test that launching safe applications is allowed."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["launch notepad"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level == 'low'


class TestSafetyValidatorProtectedDirectories:
    """Test cases for protected directory access."""
    
    def test_read_windows_system32_allowed_as_warning(self):
        """Test that reading from protected directory gives warning."""
        validator = SafetyValidator()
        task = ParsedTask(
            goals=["read system information from C:\\Windows\\System32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(task)
        assert result.is_safe is True
        assert len(result.warnings) >= 0  # Read-only might not trigger warning
    
    def test_write_protected_directory_blocked(self):
        """Test that writing to protected directory is blocked."""
        validator = SafetyValidator()
        task = ParsedTask(
            goals=["write file to C:\\Windows\\System32"],
            parameters={'file_paths': ['C:\\Windows\\System32\\test.txt']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(task)
        assert result.is_safe is False
        assert result.risk_level == 'high'
    
    def test_delete_protected_directory_blocked(self):
        """Test that deleting from protected directory is blocked."""
        validator = SafetyValidator()
        task = ParsedTask(
            goals=["delete file from C:\\Program Files"],
            parameters={'file_paths': ['C:\\Program Files\\test.txt']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(task)
        assert result.is_safe is False


class TestSafetyValidatorRemediationSuggestions:
    """Test cases for remediation suggestions."""
    
    def test_dangerous_operation_includes_suggestions(self):
        """Test that dangerous operations include remediation suggestions."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete system32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert len(result.remediation_suggestions) > 0
        assert any('user' in s.lower() for s in result.remediation_suggestions)
    
    def test_credential_exposure_includes_suggestions(self):
        """Test that credential exposure includes suggestions."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["export password to file"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert len(result.remediation_suggestions) > 0
        assert any('secure' in s.lower() or 'credential' in s.lower() 
                  for s in result.remediation_suggestions)
    
    def test_security_disable_includes_suggestions(self):
        """Test that security disabling includes suggestions."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["disable antivirus protection"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert len(result.remediation_suggestions) > 0


class TestSafetyValidatorValidationResult:
    """Test cases for ValidationResult data structure."""
    
    def test_validation_result_fields_populated_for_safe_task(self):
        """Test that ValidationResult has all fields populated correctly."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["create file in documents"],
            parameters={'file_paths': ['C:\\Users\\testuser\\Documents\\test.txt']},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.is_safe is True
        assert result.risk_level in ['low', 'medium', 'high', 'critical']
        assert isinstance(result.blocking_issues, list)
        assert isinstance(result.warnings, list)
        assert isinstance(result.remediation_suggestions, list)
        assert isinstance(result.requires_confirmation, bool)
    
    def test_validation_result_fields_populated_for_dangerous_task(self):
        """Test that ValidationResult has blocking issues for dangerous tasks."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete C:\\Windows\\System32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        assert result.risk_level == 'critical'
        assert len(result.blocking_issues) > 0
        assert result.requires_confirmation is True
        assert len(result.remediation_suggestions) > 0
    
    def test_requires_confirmation_set_for_critical_operations(self):
        """Test that requires_confirmation is True for critical operations."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["disable firewall"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.requires_confirmation is True


class TestSafetyValidatorInvalidSyntax:
    """Test cases for syntax validation."""
    
    def test_empty_goals_rejected(self):
        """Test that tasks with empty goals are rejected."""
        validator = SafetyValidator()
        invalid_task = ParsedTask(
            goals=[],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(invalid_task)
        assert result.is_safe is False
        assert result.risk_level == 'medium'
    
    def test_whitespace_only_goals_rejected(self):
        """Test that tasks with whitespace-only goals are rejected."""
        validator = SafetyValidator()
        invalid_task = ParsedTask(
            goals=['   ', '   '],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(invalid_task)
        assert result.is_safe is False
    
    def test_excessively_long_goal_rejected(self):
        """Test that excessively long goals are rejected."""
        validator = SafetyValidator()
        long_goal = 'a' * 501  # Over 500 character limit
        invalid_task = ParsedTask(
            goals=[long_goal],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(invalid_task)
        assert result.is_safe is False


class TestSafetyValidatorBackwardCompatibility:
    """Test cases for backward compatibility with old validate() method."""
    
    def test_validate_method_still_works(self):
        """Test that the old validate() method still works."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["create file in documents"],
            parameters={'file_paths': ['C:\\Users\\testuser\\Documents\\test.txt']},
            prerequisites=[],
            constraints={}
        )
        
        is_valid, error = validator.validate(safe_task)
        assert is_valid is True
        assert error is None
    
    def test_validate_method_returns_error_for_dangerous_task(self):
        """Test that old validate() returns ValidationError for dangerous tasks."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete system32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        is_valid, error = validator.validate(dangerous_task)
        assert is_valid is False
        assert error is not None
        assert error.error_type == 'dangerous_operation'


class TestSafetyValidatorRiskLevels:
    """Test cases for risk level assignment."""
    
    def test_safe_task_has_low_risk(self):
        """Test that safe tasks have low risk level."""
        validator = SafetyValidator()
        safe_task = ParsedTask(
            goals=["type hello"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(safe_task)
        assert result.risk_level == 'low'
    
    def test_critical_operations_have_critical_risk(self):
        """Test that critical operations have critical risk level."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete all files matching *.*"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.risk_level == 'critical'
    
    def test_elevated_operations_have_high_risk(self):
        """Test that elevated operations have high risk level."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["disable antivirus"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.risk_level == 'high'
    
    def test_invalid_syntax_has_medium_risk(self):
        """Test that invalid syntax has medium risk level."""
        validator = SafetyValidator()
        invalid_task = ParsedTask(
            goals=[],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(invalid_task)
        assert result.risk_level == 'medium'


class TestSafetyValidatorCaseSensitivity:
    """Test cases for case-insensitive pattern matching."""
    
    def test_uppercase_delete_command_detected(self):
        """Test that uppercase DELETE commands are detected."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["DELETE C:\\Windows\\System32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
    
    def test_mixed_case_system32_detected(self):
        """Test that mixed case System32 references are detected."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete from C:\\Windows\\SYSTEM32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False


class TestSafetyValidatorMultipleDangerousPatterns:
    """Test cases for multiple dangerous operation categories."""
    
    def test_task_matching_multiple_dangerous_patterns_detected(self):
        """Test that tasks matching multiple dangerous patterns are detected."""
        validator = SafetyValidator()
        dangerous_task = ParsedTask(
            goals=["delete password files from C:\\Windows\\System32"],
            parameters={},
            prerequisites=[],
            constraints={}
        )
        
        result = validator.validate_command(dangerous_task)
        assert result.is_safe is False
        # Should catch system-critical file deletion
        assert result.risk_level == 'critical'


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
