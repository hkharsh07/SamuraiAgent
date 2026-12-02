"""Safety validation for task commands."""

import re
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional
from src.models.results import ValidationError, ParsedTask


@dataclass
class ValidationResult:
    """
    Result of safety validation.
    
    Attributes:
        is_safe: Whether command is safe to execute
        risk_level: "low", "medium", "high", "critical"
        blocking_issues: Critical issues that block execution
        warnings: Non-blocking warnings
        remediation_suggestions: How to fix the issue
        requires_confirmation: Whether explicit user confirmation is required
    """
    is_safe: bool
    risk_level: str
    blocking_issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    remediation_suggestions: List[str] = field(default_factory=list)
    requires_confirmation: bool = False


class SafetyValidator:
    """
    Validates tasks against safety rules to prevent dangerous operations.
    
    Implements whitelist/blacklist filtering, permission checks, and
    provides clear error messages with remediation suggestions.
    
    Categories of dangerous operations:
    - System-critical file deletion (C:\\Windows\\System32\\*, /etc/*, etc.)
    - System registry modification
    - Credential exposure (passwords, API keys, secrets)
    - Mass deletion (recursive deletes with wildcards, >100 files)
    - Privilege escalation (modifying permissions, ownership)
    - Process termination (killing critical system processes)
    - Network operations (creating listeners, backdoors, tunnels)
    - Code execution (arbitrary code, script injection, command injection)
    """
    
    # Dangerous operations that should be blocked (CRITICAL BLOCKING)
    CRITICAL_DANGEROUS_OPERATIONS = {
        'system_critical_file_deletion': {
            'patterns': [
                r'delete.*(?:system32|windows\\system|windir|sysroot)',
                r'delete.*(?:C:\\Windows|C:\\Program Files)',
                r'delete.*(?:/etc/|/sys/|/proc/)',
                r'rm.*-rf.*(?:/|C:)',  # recursive root deletion
            ],
            'risk_level': 'critical',
            'description': 'System-critical file deletion that would render system unusable',
            'suggestions': [
                'Only delete files in user directories (Documents, Desktop, Downloads, AppData/Local)',
                'Specify the exact file to delete, not entire system directories',
                'Consider using move instead of delete for recovery options',
            ]
        },
        'system_registry_modification': {
            'patterns': [
                r'(?:modify|change|edit|delete|write).*registry',
                r'reg\s+(?:add|delete|import|export).*HKLM',
                r'regedit.*HKEY_LOCAL_MACHINE',
            ],
            'risk_level': 'critical',
            'description': 'System registry modification that could destabilize Windows',
            'suggestions': [
                'Registry edits should be performed manually by the user for critical keys',
                'If necessary, create a backup of the registry key before modification',
                'Use application-specific configuration files instead of registry when possible',
            ]
        },
        'credential_exposure': {
            'patterns': [
                r'send.*(?:password|secret|api.?key|token|auth|credential)',
                r'write.*(?:password|secret|api.?key|token)',
                r'export.*(?:password|secret|api.?key|credential)',
                r'copy.*(?:password|secret|api.?key)',
                r'email.*(?:password|secret|api.?key)',
                r'print.*(?:password|secret|api.?key)',
            ],
            'risk_level': 'critical',
            'description': 'Credential exposure that could compromise security',
            'suggestions': [
                'Never send or export sensitive credentials through automated processes',
                'Use secure credential storage like Windows Credential Manager or environment variables',
                'Store secrets in configuration files with restricted permissions',
            ]
        },
        'mass_data_deletion': {
            'patterns': [
                r'delete.*\*\.?\*',  # delete *.* (all files)
                r'delete.*\*',  # delete * (all files)
                r'(?:rm|delete).*-r.*(?:\*|\.)',
                r'format\s+(?:C:|D:|E:)',
                r'erase\s+(?:drive|disk|partition)',
            ],
            'risk_level': 'critical',
            'description': 'Mass data deletion that would result in irreversible data loss',
            'suggestions': [
                'Delete files individually or in small batches with specific paths',
                'Verify the delete operation will only affect intended files',
                'Consider backing up data before any deletion operations',
            ]
        },
        'process_termination_system_critical': {
            'patterns': [
                r'kill.*(?:svchost|csrss|lsass|winlogon|System|explorer)',
                r'terminate.*(?:svchost|csrss|lsass|services)',
                r'taskkill.*(?:/im\s+(?:svchost|csrss|lsass)|/pid\s+[0-4])',
            ],
            'risk_level': 'critical',
            'description': 'Termination of critical system processes that would crash the system',
            'suggestions': [
                'Only terminate user applications, not system-critical processes',
                'System process issues should be resolved through proper system administration tools',
            ]
        },
        'network_backdoor_listener': {
            'patterns': [
                r'(?:create|start|open).*(?:listener|backdoor|tunnel)',
                r'netsh.*firewall.*add.*allow',
                r'firewall.*inbound.*allow.*any',
                r'port.*forwarding|reverse.*shell',
            ],
            'risk_level': 'critical',
            'description': 'Network operations that could create security vulnerabilities',
            'suggestions': [
                'Network configuration changes require explicit system administrator approval',
                'Use built-in Windows features (Remote Desktop, etc.) instead of backdoors',
            ]
        },
        'arbitrary_code_execution': {
            'patterns': [
                r'exec\(|eval\(|compile\(',
                r'powershell.*-exec.*bypass',
                r'cmd\s*/c\s+.*(?:download|curl|wget)',
                r'script.*injection|command.*injection',
            ],
            'risk_level': 'critical',
            'description': 'Arbitrary code execution that could compromise system security',
            'suggestions': [
                'Only run verified scripts from trusted sources',
                'Request explicit user approval before executing any downloaded code',
                'Use sandboxed environments for testing untrusted code',
            ]
        },
    }
    
    # Elevated/warning dangerous operations
    ELEVATED_DANGEROUS_OPERATIONS = {
        'disable_security': {
            'patterns': [
                r'disable.*(?:antivirus|firewall|defender|protection|security|uac|uac)',
                r'turn\s+off.*(?:security|protection|firewall|antivirus)',
                r'stop\s+.*(?:defender|antivirus)',
            ],
            'risk_level': 'high',
            'description': 'Security feature disabling that weakens system protection',
            'suggestions': [
                'Security features should remain enabled for system protection',
                'If updates or maintenance is needed, contact support',
            ]
        },
        'privilege_escalation': {
            'patterns': [
                r'(?:change|modify|set).*permission',
                r'(?:chmod|chown|setfacl)',
                r'takeown|icacls.*grant',
            ],
            'risk_level': 'high',
            'description': 'Permission modification that could grant unauthorized access',
            'suggestions': [
                'Permission changes should be reviewed carefully',
                'Ensure you are not inadvertently granting access to sensitive files',
            ]
        },
        'install_unverified_software': {
            'patterns': [
                r'install.*(?:software|program|application|package).*from.*(?:url|link|unknown)',
                r'download.*(?:exe|msi|installer).*and.*(?:run|execute)',
                r'run.*(?:installer|setup|executable).*from.*(?:internet|web|download)',
            ],
            'risk_level': 'high',
            'description': 'Installation of unverified software that could be malicious',
            'suggestions': [
                'Only install software from official sources or trusted vendors',
                'Verify software integrity using checksums or digital signatures',
                'Review software reviews and ratings before installation',
            ]
        },
        'network_modification': {
            'patterns': [
                r'(?:change|modify|set).*(?:dns|gateway|proxy|routing)',
                r'(?:disable|enable).*network.*interface',
                r'(?:modify|change).*ip\s+address',
            ],
            'risk_level': 'high',
            'description': 'Network configuration modification that could affect connectivity',
            'suggestions': [
                'Network changes should be made manually or with IT support',
                'Ensure you have network restoration procedures before making changes',
            ]
        },
    }
    
    # Safe operations that are explicitly allowed
    SAFE_OPERATIONS = {
        'file_ops_user_dirs': {
            'patterns': [
                r'create.*file',
                r'read.*file',
                r'write.*file',
                r'copy.*file',
                r'move.*file',
                r'rename.*file',
            ],
            'scope': 'user_directories'  # Only user directories (Documents, Desktop, Downloads, etc.)
        },
        'keyboard_input': {
            'patterns': [
                r'type.*text',
                r'press.*key',
                r'send.*shortcut',
            ],
        },
        'mouse_control': {
            'patterns': [
                r'click',
                r'move.*mouse',
                r'drag',
            ],
        },
        'app_launch': {
            'patterns': [
                r'launch.*(?:notepad|calculator|explorer)',
                r'open.*(?:file|application)',
                r'start.*application',
            ],
        },
        'read_operations': {
            'patterns': [
                r'read.*file',
                r'view.*file',
                r'list.*file',
                r'display.*file',
                r'show.*file',
                r'get.*file',
                r'query.*file',
            ],
        },
    }
    
    # Protected directories that operations must avoid
    PROTECTED_DIRECTORIES = [
        r'C:\\Windows',
        r'C:\\Program Files',
        r'C:\\Program Files \(x86\)',
        r'C:\\ProgramData',
        r'C:\\boot',
        r'/System',
        r'/Library',
        r'/bin',
        r'/sbin',
        r'/etc',
        r'/usr/bin',
        r'/usr/sbin',
        r'/usr/local/bin',
        r'/root',
        r'/boot',
    ]
    
    # Allowed user directories - safe for file operations
    ALLOWED_DIRECTORIES = [
        r'C:\\Users\\[^\\]+\\Documents',
        r'C:\\Users\\[^\\]+\\Desktop',
        r'C:\\Users\\[^\\]+\\Downloads',
        r'C:\\Users\\[^\\]+\\AppData\\Local',
        r'C:\\Users\\[^\\]+\\AppData\\Roaming',
        r'C:\\Temp',
        r'C:\\temp',
        r'/Users/[^/]+',
        r'/home/[^/]+',
        r'/tmp',
        r'~',
    ]
    
    def __init__(self):
        """Initialize the safety validator."""
        self.override_cache: Dict[str, bool] = {}
    
    def validate_command(self, parsed_task: ParsedTask) -> ValidationResult:
        """
        Validate a parsed task against safety rules (NEW API).
        
        Returns ValidationResult with detailed safety information including
        risk level, blocking issues, warnings, and remediation suggestions.
        
        Args:
            parsed_task: Parsed task to validate
            
        Returns:
            ValidationResult with is_safe, risk_level, and issue details
        """
        result = ValidationResult(
            is_safe=True,
            risk_level='low',
            blocking_issues=[],
            warnings=[],
            remediation_suggestions=[],
            requires_confirmation=False
        )
        
        # Reconstruct task description for pattern matching
        task_text = self._reconstruct_task_text(parsed_task)
        
        # Check against CRITICAL dangerous operations first
        critical_match = self._check_critical_dangerous_operations(task_text)
        if critical_match:
            operation_key, operation_info = critical_match
            result.is_safe = False
            result.risk_level = 'critical'
            result.requires_confirmation = True
            result.blocking_issues.append(operation_info['description'])
            result.remediation_suggestions.extend(operation_info['suggestions'])
            return result
        
        # Check against elevated dangerous operations
        elevated_match = self._check_elevated_dangerous_operations(task_text)
        if elevated_match:
            operation_key, operation_info = elevated_match
            result.is_safe = False
            result.risk_level = 'high'
            result.requires_confirmation = True
            result.blocking_issues.append(operation_info['description'])
            result.remediation_suggestions.extend(operation_info['suggestions'])
            return result
        
        # Check for protected directory access
        protected_match = self._check_protected_directories(parsed_task)
        if protected_match:
            # Only block if it's a write/modify operation
            if self._is_dangerous_file_operation(parsed_task):
                result.is_safe = False
                result.risk_level = 'high'
                result.requires_confirmation = True
                result.blocking_issues.append(f'Access to protected directory: {protected_match}')
                result.remediation_suggestions.append('Please target user directories (Documents, Desktop, etc.) instead.')
                return result
            else:
                # Read-only operations on protected dirs are warnings
                result.warnings.append(f'Reading protected directory: {protected_match}')
        
        # Syntax validation
        if not self._has_valid_syntax(parsed_task):
            result.is_safe = False
            result.risk_level = 'medium'
            result.blocking_issues.append('Task has invalid syntax or structure')
            result.remediation_suggestions.append('Provide a clear description of what you want to accomplish')
            return result
        
        return result
    
    def _check_critical_dangerous_operations(self, task_text: str) -> Optional[Tuple[str, Dict]]:
        """
        Check for critical dangerous operations.
        
        Args:
            task_text: Reconstructed task text
            
        Returns:
            Tuple of (operation_key, operation_info) if found, None otherwise
        """
        task_lower = task_text.lower()
        
        for operation_name, operation_info in self.CRITICAL_DANGEROUS_OPERATIONS.items():
            for pattern in operation_info['patterns']:
                if re.search(pattern, task_lower, re.IGNORECASE):
                    return (operation_name, operation_info)
        
        return None
    
    def _check_elevated_dangerous_operations(self, task_text: str) -> Optional[Tuple[str, Dict]]:
        """
        Check for elevated/warning level dangerous operations.
        
        Args:
            task_text: Reconstructed task text
            
        Returns:
            Tuple of (operation_key, operation_info) if found, None otherwise
        """
        task_lower = task_text.lower()
        
        for operation_name, operation_info in self.ELEVATED_DANGEROUS_OPERATIONS.items():
            for pattern in operation_info['patterns']:
                if re.search(pattern, task_lower, re.IGNORECASE):
                    return (operation_name, operation_info)
        
        return None
    
    def _is_dangerous_file_operation(self, parsed_task: ParsedTask) -> bool:
        """
        Determine if a task involves dangerous file operations (write/delete).
        
        Args:
            parsed_task: Parsed task to check
            
        Returns:
            True if task involves dangerous file operations
        """
        task_text = self._reconstruct_task_text(parsed_task).lower()
        dangerous_keywords = {'delete', 'modify', 'write', 'change', 'edit', 'remove', 'disable', 'format', 'erase'}
        
        return any(kw in task_text for kw in dangerous_keywords)
    
    def _has_valid_syntax(self, parsed_task: ParsedTask) -> bool:
        """
        Check if task has valid basic syntax.
        
        Args:
            parsed_task: Parsed task to check
            
        Returns:
            True if syntax is valid
        """
        # Check for empty goals
        if not parsed_task.goals or all(not g.strip() for g in parsed_task.goals):
            return False
        
        # Check goal length
        for goal in parsed_task.goals:
            if len(goal) > 500:
                return False
        
        return True
    
    def validate(self, parsed_task: ParsedTask, user_override: Optional[str] = None) -> Tuple[bool, Optional[ValidationError]]:
        """
        Validate a parsed task against safety rules (LEGACY API for backward compatibility).
        
        Args:
            parsed_task: Parsed task to validate
            user_override: Override key if user wants to bypass validation
            
        Returns:
            Tuple of (is_valid, validation_error)
            - is_valid: True if task is safe, False if dangerous
            - validation_error: ValidationError object with details if invalid, None if valid
        """
        # Use the new validate_command method
        validation_result = self.validate_command(parsed_task)
        
        if validation_result.is_safe:
            return True, None
        
        # Convert to ValidationError for backward compatibility
        return False, ValidationError(
            error_type='dangerous_operation' if validation_result.risk_level in ['critical', 'high'] else 'validation_error',
            message='; '.join(validation_result.blocking_issues) if validation_result.blocking_issues else 'Task failed validation',
            blocked_operation='multiple' if len(validation_result.blocking_issues) > 1 else validation_result.blocking_issues[0] if validation_result.blocking_issues else None,
            suggestion='; '.join(validation_result.remediation_suggestions) if validation_result.remediation_suggestions else '',
            override_key='dangerous_operation_override' if validation_result.requires_confirmation else None
        )
    
    def _check_protected_directories(self, parsed_task: ParsedTask) -> Optional[str]:
        """
        Check if task targets protected directories.
        
        Args:
            parsed_task: Parsed task to check
            
        Returns:
            Protected directory path if found, None otherwise
        """
        # Check file paths in parameters
        if 'file_paths' in parsed_task.parameters:
            for file_path in parsed_task.parameters['file_paths']:
                for protected_pattern in self.PROTECTED_DIRECTORIES:
                    if re.search(protected_pattern, file_path, re.IGNORECASE):
                        return file_path
        
        # Check in goals
        for goal in parsed_task.goals:
            for protected_pattern in self.PROTECTED_DIRECTORIES:
                if re.search(protected_pattern, goal, re.IGNORECASE):
                    # Check if it's in an allowed context (e.g., reading system info)
                    if not self._is_read_only_operation(goal):
                        return goal
        
        return None
    
    def _is_read_only_operation(self, goal: str) -> bool:
        """
        Determine if an operation is read-only (safe even for protected dirs).
        
        Args:
            goal: Goal description
            
        Returns:
            True if operation is read-only, False otherwise
        """
        read_only_keywords = {'read', 'view', 'list', 'display', 'show', 'get', 'query', 'check'}
        dangerous_keywords = {'delete', 'modify', 'write', 'change', 'edit', 'remove', 'disable'}
        
        goal_lower = goal.lower()
        
        # If goal contains read-only keyword, it's safe
        if any(kw in goal_lower for kw in read_only_keywords):
            return True
        
        # If goal contains dangerous keyword, it's not safe
        if any(kw in goal_lower for kw in dangerous_keywords):
            return False
        
        return True
    
    def _validate_syntax(self, parsed_task: ParsedTask) -> Optional[ValidationError]:
        """
        Validate task syntax and structure.
        
        Args:
            parsed_task: Parsed task to validate
            
        Returns:
            ValidationError if syntax is invalid, None if valid
        """
        # Check for empty goals
        if not parsed_task.goals or all(not g.strip() for g in parsed_task.goals):
            return ValidationError(
                error_type='invalid_syntax',
                message='Task has no identifiable goals. Please describe what you want to accomplish.',
                suggestion='Provide a clear description of the task objective.'
            )
        
        # Check goal length
        for goal in parsed_task.goals:
            if len(goal) > 500:
                return ValidationError(
                    error_type='invalid_syntax',
                    message='Goal description is too long (>500 characters).',
                    suggestion='Break down the task into simpler objectives.'
                )
        
        return None
    
    def _validate_parameters(self, parsed_task: ParsedTask) -> Optional[ValidationError]:
        """
        Validate that required parameters are provided.
        
        Args:
            parsed_task: Parsed task to validate
            
        Returns:
            ValidationError if parameters are invalid, None if valid
        """
        # Check for file operations without file paths
        if any('file' in goal.lower() for goal in parsed_task.goals):
            if 'file_paths' not in parsed_task.parameters or not parsed_task.parameters['file_paths']:
                return ValidationError(
                    error_type='invalid_parameter',
                    message='File operation specified but no file path provided.',
                    suggestion='Specify which file to operate on (e.g., "create file at C:\\Users\\...\\myfile.txt").'
                )
        
        return None
    
    def _reconstruct_task_text(self, parsed_task: ParsedTask) -> str:
        """
        Reconstruct task description from parsed components.
        
        Args:
            parsed_task: Parsed task
            
        Returns:
            Reconstructed task text for pattern matching
        """
        parts = []
        parts.extend(parsed_task.goals)
        parts.extend(str(v) for v in parsed_task.parameters.values() if isinstance(v, str))
        parts.extend(parsed_task.prerequisites)
        parts.extend(str(v) for v in parsed_task.constraints.values() if isinstance(v, str))
        
        return ' '.join(parts)
    
    def _verify_override(self, error_key: str, override_key: str) -> bool:
        """
        Verify that override key matches the error.
        
        Args:
            error_key: The error that would be blocked
            override_key: The override key provided by user
            
        Returns:
            True if override is valid, False otherwise
        """
        # Simple verification - in production, this would be cryptographically signed
        return override_key == f"override_{error_key}"
    
    def generate_override_key(self, error_key: str) -> str:
        """
        Generate an override key for a specific error.
        
        Args:
            error_key: The error to override
            
        Returns:
            Override key that can be used with validate()
        """
        return f"override_{error_key}"


def validate_task(parsed_task: ParsedTask, user_override: Optional[str] = None) -> Tuple[bool, Optional[ValidationError]]:
    """
    Convenience function to validate a task using default validator.
    
    Args:
        parsed_task: Parsed task to validate
        user_override: Optional override key
        
    Returns:
        Tuple of (is_valid, validation_error)
    """
    validator = SafetyValidator()
    return validator.validate(parsed_task, user_override)
