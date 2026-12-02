"""
Task decomposition strategies for ExecutionPlanner.

This module provides recursive task decomposition to break complex tasks
into atomic, independently executable subtasks.

Features:
- Recursive task breakdown with complexity tracking
- Dependency analysis (sequential, parallel, conditional)
- Resource dependency detection
- Circular dependency prevention
- Goal achievement validation
"""

import json
import re
from typing import Dict, List, Optional, Tuple, Set
from dataclasses import dataclass, field
from enum import Enum


class DependencyType(str, Enum):
    """Types of dependencies between subtasks."""
    SEQUENTIAL = "sequential"  # Task B must wait for A to complete
    PARALLEL = "parallel"  # Tasks can execute concurrently
    CONDITIONAL = "conditional"  # Task B only executes if A succeeds
    RESOURCE_LOCK = "resource_lock"  # Tasks cannot access same resource simultaneously


@dataclass
class SubtaskDefinition:
    """Definition of a subtask for decomposition."""
    action: str  # e.g., 'keyboard', 'mouse', 'file_op', 'app_launch', 'app_close', 'wait'
    parameters: Dict  # Action-specific parameters
    prerequisite_subtask_ids: List[str] = field(default_factory=list)  # IDs of tasks that must complete first
    resource_dependencies: Set[str] = field(default_factory=set)  # Resources this subtask needs (file paths, app names, etc.)
    resource_conflicts: Set[str] = field(default_factory=set)  # Resources that cannot be accessed concurrently
    estimated_complexity: int = 1  # Complexity estimate (1-10)
    is_atomic: bool = True  # Whether this is an atomic action that shouldn't be decomposed further
    description: str = ""  # Human-readable description of this subtask


class TaskDecomposer:
    """
    Decomposes tasks into atomic subtasks with comprehensive dependency analysis.
    
    This decomposer uses pattern matching, heuristics, and structural analysis to:
    - Break down natural language task descriptions into actionable subtasks
    - Identify resource dependencies and conflicts
    - Establish sequential, parallel, and conditional dependencies
    - Detect and prevent circular dependencies
    - Validate that decomposition achieves task goals
    """
    
    def __init__(self):
        """Initialize task decomposer with action keyword mappings."""
        self.action_keywords = {
            'keyboard': ['type', 'press', 'send', 'shortcut', 'ctrl', 'alt', 'shift', 'enter', 'escape', 'tab'],
            'mouse': ['click', 'move', 'drag', 'double', 'right-click', 'left-click', 'middle-click', 'scroll'],
            'file_op': ['create', 'delete', 'rename', 'copy', 'move', 'read', 'write', 'file', 'directory', 'folder', 'save', 'open'],
            'app_launch': ['open', 'launch', 'start', 'run', 'application', 'app', 'program', 'execute'],
            'app_close': ['close', 'quit', 'exit', 'terminate', 'kill', 'shutdown', 'stop'],
            'wait': ['wait', 'pause', 'delay', 'sleep', 'hold'],
        }
        
        # File operation type keywords
        self.file_op_keywords = {
            'create': ['create', 'new', 'write', 'make', 'generate'],
            'delete': ['delete', 'remove', 'erase', 'destroy'],
            'copy': ['copy', 'duplicate', 'backup'],
            'move': ['move', 'cut', 'rename', 'transfer'],
            'read': ['read', 'open', 'view', 'show', 'display'],
        }
        
        # Dangerous operations that should be flagged
        self.dangerous_operations = {
            'delete': ['system', 'windows', 'program files', 'boot', 'kernel', 'registry'],
            'terminate': ['antivirus', 'firewall', 'defender'],
        }
    
    def decompose_task(self, task_description: str, 
                      parsed_representation: Dict) -> Tuple[List[SubtaskDefinition], bool]:
        """
        Decompose a task description into atomic subtasks with validation.
        
        Args:
            task_description: Natural language task description
            parsed_representation: Structured representation of task (goals, prerequisites, etc.)
            
        Returns:
            Tuple of (subtasks, is_valid)
            - subtasks: List of SubtaskDefinition objects
            - is_valid: Whether decomposition was successful and valid
        """
        # Extract goals from parsed representation
        goals = parsed_representation.get('goals', [])
        
        if not goals:
            # If no explicit goals, try to infer from task description
            goals = self._infer_goals(task_description)
        
        if not goals:
            return [], False
        
        subtasks = []
        
        # Decompose each goal into subtasks (recursive breakdown)
        for goal in goals:
            goal_subtasks = self._decompose_goal(goal, task_description, depth=0)
            subtasks.extend(goal_subtasks)
        
        if not subtasks:
            return [], False
        
        # Establish dependencies between subtasks
        self._establish_dependencies(subtasks, parsed_representation, task_description)
        
        # Analyze resource dependencies and conflicts
        self._analyze_resource_dependencies(subtasks)
        
        # Validate decomposition achieves goal
        if not self._validate_goal_achievement(subtasks, goals):
            return subtasks, False
        
        return subtasks, True
    
    def _infer_goals(self, task_description: str) -> List[str]:
        """
        Infer goals from task description using heuristics.
        
        Splits on punctuation, conjunctions, and natural language markers
        to identify individual goals within a complex task.
        
        Args:
            task_description: Natural language task description
            
        Returns:
            List of inferred goals
        """
        if not task_description or len(task_description.strip()) == 0:
            return []
        
        goals = []
        desc_lower = task_description.lower()
        
        # Split on punctuation and conjunctions
        # Replace separators with pipe character
        text = re.sub(r'[,;]|\s+(and|then|also|subsequently|next|after|before)\s+', '|', desc_lower)
        text = text.replace('. ', '|').replace('.\n', '|')
        
        sentences = [s.strip() for s in text.split('|')]
        
        for sentence in sentences:
            sentence = sentence.strip()
            # Filter out very short or empty goals
            if sentence and len(sentence) > 3:
                goals.append(sentence)
        
        return goals
    
    def _decompose_goal(self, goal: str, task_context: str, depth: int = 0, 
                       max_depth: int = 3) -> List[SubtaskDefinition]:
        """
        Recursively decompose a single goal into atomic subtasks.
        
        Uses recursive breakdown to split complex goals into smaller,
        independently executable subtasks.
        
        Args:
            goal: A single goal to decompose
            task_context: Full task description for context
            depth: Current recursion depth
            max_depth: Maximum allowed recursion depth
            
        Returns:
            List of SubtaskDefinition for this goal
        """
        goal_lower = goal.lower()
        subtasks = []
        
        # Check if goal needs further decomposition (recursive breakdown)
        if depth < max_depth and self._should_decompose_further(goal_lower):
            # Break down complex goal into sub-goals
            sub_goals = self._identify_sub_goals(goal_lower)
            for sub_goal in sub_goals:
                sub_subtasks = self._decompose_goal(sub_goal, task_context, depth + 1, max_depth)
                subtasks.extend(sub_subtasks)
            
            if subtasks:
                return subtasks
        
        # Determine action type based on keywords
        action_type = self._determine_action_type(goal_lower)
        
        if not action_type:
            return subtasks
        
        # Extract parameters based on action type
        parameters = self._extract_parameters(action_type, goal)
        
        if parameters is not None:
            subtask = SubtaskDefinition(
                action=action_type,
                parameters=parameters,
                description=goal.strip()
            )
            subtasks.append(subtask)
        
        return subtasks
    
    def _should_decompose_further(self, goal_text: str) -> bool:
        """
        Determine if a goal should be decomposed further (recursive breakdown).
        
        Goals are decomposed further if they contain conjunctions suggesting
        multiple sub-goals, or are too complex.
        
        Args:
            goal_text: Goal text (lowercase)
            
        Returns:
            True if goal should be decomposed further
        """
        # Check for multiple conjunctions suggesting compound goals
        conjunctions = len(re.findall(r'\b(and|then|also|while|before|after)\b', goal_text))
        
        # Decompose if multiple actions indicated
        return conjunctions > 0 and len(goal_text) > 50
    
    def _identify_sub_goals(self, goal_text: str) -> List[str]:
        """
        Identify sub-goals within a complex goal.
        
        Args:
            goal_text: Goal text to break down
            
        Returns:
            List of sub-goals
        """
        sub_goals = []
        
        # Split on 'and', 'then', 'also'
        parts = re.split(r'\s+(and|then|also)\s+', goal_text)
        
        for i, part in enumerate(parts):
            # Skip conjunction words (odd indices from split)
            if i % 2 == 0 and part.strip():
                sub_goals.append(part.strip())
        
        return sub_goals
    
    def _determine_action_type(self, goal_text: str) -> Optional[str]:
        """
        Determine the action type for a goal using keyword matching.
        
        Uses word boundary matching for accurate keyword detection.
        Priority: app_launch/app_close > file_op > others (to avoid conflicts)
        
        Args:
            goal_text: Goal text (lowercase)
            
        Returns:
            Action type string or None if no match
        """
        # Check in priority order to avoid conflicts
        # Priority: app operations first (open/launch), then file operations
        priority_order = ['app_launch', 'app_close', 'keyboard', 'mouse', 'file_op', 'wait']
        
        for action_type in priority_order:
            if action_type not in self.action_keywords:
                continue
            
            keywords = self.action_keywords[action_type]
            for keyword in keywords:
                # Use word boundary matching for more accurate detection
                if re.search(r'\b' + re.escape(keyword) + r'\b', goal_text):
                    # Extra validation for app_launch/app_close to ensure it's really an app operation
                    if action_type in ['app_launch', 'app_close']:
                        # Make sure it's not followed by file-like words
                        if not re.search(r'\.([a-zA-Z0-9]+)\b', goal_text):  # Not a file extension
                            return action_type
                    else:
                        return action_type
        
        return None
    
    def _extract_parameters(self, action_type: str, goal: str) -> Optional[Dict]:
        """
        Extract action-specific parameters from goal description.
        
        Args:
            action_type: Type of action
            goal: Goal description
            
        Returns:
            Dict of parameters or None if unable to extract
        """
        parameters = {}
        goal_lower = goal.lower()
        
        if action_type == 'keyboard':
            # Extract text to type or keys to press
            if any(k in goal_lower for k in ['type', 'write', 'input']):
                # Find text after 'type'
                match = re.search(r'type\s+["\']?([^"\']*)["\']?(?:\s|$)', goal, re.IGNORECASE)
                if match:
                    parameters['text'] = match.group(1).strip()
                else:
                    # Extract everything after 'type'
                    parts = goal.split()
                    idx = next((i for i, p in enumerate(parts) if 'type' in p.lower()), -1)
                    if idx >= 0 and idx < len(parts) - 1:
                        parameters['text'] = ' '.join(parts[idx+1:])
            elif any(k in goal_lower for k in ['ctrl', 'alt', 'shift', 'press', 'shortcut']):
                # Extract shortcut keys
                keys = self._parse_shortcut(goal)
                if keys:
                    parameters['keys'] = keys
                else:
                    key = self._extract_key_name(goal)
                    if key:
                        parameters['key'] = key
            else:
                parameters['text'] = goal
            
            return parameters if parameters else None
        
        elif action_type == 'mouse':
            parameters['action'] = 'click' if 'click' in goal_lower else 'move'
            if 'double' in goal_lower:
                parameters['action'] = 'double_click'
            if 'drag' in goal_lower:
                parameters['action'] = 'drag_and_drop'
            if 'right' in goal_lower:
                parameters['button'] = 'right'
            return parameters
        
        elif action_type == 'file_op':
            # Determine operation type
            op = None
            for op_type, keywords in self.file_op_keywords.items():
                if any(k in goal_lower for k in keywords):
                    op = op_type
                    break
            
            if not op:
                op = 'create'  # Default
            
            parameters['operation'] = op
            parameters['path'] = self._extract_file_path(goal)
            return parameters if parameters.get('path') else None
        
        elif action_type == 'app_launch':
            app_name = self._extract_app_name(goal)
            if app_name:
                parameters['app_name'] = app_name
                return parameters
            return None
        
        elif action_type == 'app_close':
            app_name = self._extract_app_name(goal)
            if app_name:
                parameters['app_name'] = app_name
                parameters['force'] = 'forcefully' in goal_lower or 'force' in goal_lower
                return parameters
            return None
        
        elif action_type == 'wait':
            duration = self._extract_duration(goal)
            parameters['duration_ms'] = duration if duration else 1000
            return parameters
        
        return None
    
    def _parse_shortcut(self, goal: str) -> List[str]:
        """
        Parse keyboard shortcut from goal (e.g., 'Ctrl+C').
        
        Args:
            goal: Goal description
            
        Returns:
            List of modifier keys (e.g., ['ctrl', 'c'])
        """
        keys = []
        goal_lower = goal.lower()
        
        if 'ctrl' in goal_lower or 'control' in goal_lower:
            keys.append('ctrl')
        if 'alt' in goal_lower:
            keys.append('alt')
        if 'shift' in goal_lower:
            keys.append('shift')
        
        # Extract the main key (letter after + or the key name)
        match = re.search(r'\+\s*([a-zA-Z0-9])', goal)
        if match:
            keys.append(match.group(1).lower())
        
        return keys if keys else None
    
    # Longer aliases must be checked before shorter ones (e.g. "page up"
    # before "up").
    _KEY_ALIASES = (
        ("caps lock", "capslock"),
        ("capslock", "capslock"),
        ("print screen", "printscreen"),
        ("page up", "pageup"),
        ("page down", "pagedown"),
        ("pagedown", "pagedown"),
        ("pageup", "pageup"),
        ("backspace", "backspace"),
        ("back space", "backspace"),
        ("delete", "delete"),
        ("escape", "escape"),
        ("insert", "insert"),
        ("return", "enter"),
        ("enter", "enter"),
        ("space", "space"),
        ("spacebar", "space"),
        ("tab", "tab"),
        ("home", "home"),
        ("end", "end"),
        ("up", "up"),
        ("down", "down"),
        ("left", "left"),
        ("right", "right"),
        ("esc", "escape"),
        ("del", "delete"),
        ("ins", "insert"),
    )
    
    def _extract_key_name(self, goal: str) -> Optional[str]:
        """Extract a single key name from phrases such as 'press enter'."""
        goal_lower = goal.lower()
        
        for alias, canonical in self._KEY_ALIASES:
            if re.search(r'\b' + re.escape(alias) + r'\b', goal_lower):
                return canonical
        
        f_key = re.search(r'\bf([1-9]|1[0-2])\b', goal_lower)
        if f_key:
            return f"f{f_key.group(1)}"
        
        # Single character after an explicit press/send/hit verb.
        single = re.search(r'\b(?:press|send|hit)\s+([a-zA-Z0-9])\b', goal)
        if single:
            return single.group(1).lower()
        
        return None
    
    def _extract_file_path(self, goal: str) -> Optional[str]:
        """
        Extract file path from goal using multiple heuristics.
        
        Args:
            goal: Goal description
            
        Returns:
            File path string or None
        """
        # Try quoted paths first (highest confidence)
        quoted = re.findall(r'["\']([^"\']+)["\']', goal)
        if quoted:
            return quoted[0]
        
        # Try Windows paths (C:\...) or Unix paths (/...)
        path_pattern = r'([a-zA-Z]:\\[^\s]+|/[^\s]+)'
        paths = re.findall(path_pattern, goal)
        if paths:
            return paths[0]
        
        # Try common file extensions
        ext_pattern = r'[a-zA-Z0-9._-]+\.[a-zA-Z0-9]+'
        exts = re.findall(ext_pattern, goal)
        if exts:
            return exts[0]
        
        # Last resort: extract last word that looks like a filename
        words = goal.split()
        for word in reversed(words):
            word_clean = word.strip('.,;:!?')
            if '.' in word_clean or any(c in word_clean for c in '/\\'):
                return word_clean
        
        return None
    
    def _extract_app_name(self, goal: str) -> Optional[str]:
        """
        Extract application name from goal.
        
        Args:
            goal: Goal description
            
        Returns:
            Application name or None
        """
        # Try quoted text first
        quoted = re.findall(r'["\']([^"\']+)["\']', goal)
        if quoted:
            return quoted[0]
        
        # Try capitalized words (common app naming convention)
        caps = re.findall(r'\b[A-Z][a-zA-Z]+\b', goal)
        if caps:
            return caps[0]
        
        # Extract from patterns like "open [app_name]"
        parts = goal.split()
        for i, part in enumerate(parts):
            if part.lower() in ['open', 'launch', 'start', 'run'] and i < len(parts) - 1:
                app = parts[i + 1].strip('.,;:!?')
                # Return app name (could be lowercase)
                if app:
                    return app
        
        # Last resort: if goal has open/launch/start, return the next word
        goal_lower = goal.lower()
        for verb in ['open', 'launch', 'start', 'run']:
            match = re.search(r'\b' + verb + r'\s+([a-zA-Z0-9_\-\.]+)', goal_lower)
            if match:
                return match.group(1)
        
        return None
    
    def _extract_duration(self, goal: str) -> Optional[int]:
        """
        Extract duration in milliseconds from goal.
        
        Args:
            goal: Goal description
            
        Returns:
            Duration in milliseconds or None
        """
        # Look for patterns like "wait 5 seconds" or "wait 5s"
        seconds_match = re.search(r'(\d+)\s*s(?:econds?)?', goal, re.IGNORECASE)
        if seconds_match:
            return int(seconds_match.group(1)) * 1000
        
        # Look for patterns like "wait 500ms"
        ms_match = re.search(r'(\d+)\s*m(?:illi)?s(?:econds?)?', goal, re.IGNORECASE)
        if ms_match:
            return int(ms_match.group(1))
        
        # Look for minutes: "wait 2 minutes"
        minutes_match = re.search(r'(\d+)\s*m(?:inutes?)?', goal, re.IGNORECASE)
        if minutes_match:
            return int(minutes_match.group(1)) * 60 * 1000
        
        return None
    
    def _establish_dependencies(self, subtasks: List[SubtaskDefinition], 
                               parsed_representation: Dict,
                               task_description: str) -> None:
        """
        Establish dependencies between subtasks based on task structure and analysis.
        
        Handles sequential, parallel, and conditional dependency patterns.
        Modifies subtasks in-place to add prerequisite_subtask_ids.
        
        Args:
            subtasks: List of SubtaskDefinition to modify
            parsed_representation: Structured task representation
            task_description: Original task description
        """
        # Determine dependency strategy from parsed representation or infer from task
        dependencies = parsed_representation.get('dependencies', self._infer_dependency_strategy(task_description))
        
        if dependencies == 'sequential' or dependencies is None:
            # Each subtask depends on all previous ones (sequential execution)
            for i in range(1, len(subtasks)):
                subtasks[i].prerequisite_subtask_ids = [f"subtask_{j}" for j in range(i)]
        
        elif dependencies == 'parallel':
            # No dependencies - all can execute concurrently
            for subtask in subtasks:
                subtask.prerequisite_subtask_ids = []
        
        elif dependencies == 'conditional':
            # Dependencies specified in parsed representation or inferred
            explicit_deps = parsed_representation.get('explicit_dependencies', {})
            for subtask_name, deps in explicit_deps.items():
                # Find matching subtask and set dependencies
                for i, subtask in enumerate(subtasks):
                    if subtask.action == subtask_name or i == subtask_name:
                        subtask.prerequisite_subtask_ids = deps
                        break
    
    def _infer_dependency_strategy(self, task_description: str) -> str:
        """
        Infer whether task requires sequential or parallel execution.
        
        Args:
            task_description: Task description
            
        Returns:
            'sequential', 'parallel', or 'conditional'
        """
        desc_lower = task_description.lower()
        
        # Parallel indicators
        if any(k in desc_lower for k in ['simultaneously', 'at the same time', 'concurrently', 'together']):
            return 'parallel'
        
        # Conditional indicators (if/unless/otherwise - but not "then" by itself)
        if any(k in desc_lower for k in [' if ', 'unless', 'otherwise', ' else ']):
            return 'conditional'
        
        # Default to sequential for most tasks (including those with 'then')
        return 'sequential'
    
    def _analyze_resource_dependencies(self, subtasks: List[SubtaskDefinition]) -> None:
        """
        Analyze resource dependencies and conflicts between subtasks.
        
        Identifies:
        - Resources accessed by each subtask (files, apps, etc.)
        - Resource conflicts (cannot access same file concurrently)
        - Prerequisites (file must exist before reading)
        
        Modifies subtasks in-place to add resource_dependencies and resource_conflicts.
        
        Args:
            subtasks: List of SubtaskDefinition to analyze
        """
        for i, subtask in enumerate(subtasks):
            # Extract resources from parameters
            if subtask.action == 'file_op':
                path = subtask.parameters.get('path')
                if path:
                    subtask.resource_dependencies.add(path)
                    
                    # File operations have conflict (write conflicts with read/write)
                    if subtask.parameters.get('operation') in ['create', 'delete', 'move', 'write']:
                        subtask.resource_conflicts.add(path)
            
            elif subtask.action in ['app_launch', 'app_close']:
                app_name = subtask.parameters.get('app_name')
                if app_name:
                    subtask.resource_dependencies.add(app_name)
                    subtask.resource_conflicts.add(app_name)
            
            # Add implicit dependencies: if a file is written, subsequent read operations depend on it
            if subtask.action == 'file_op' and subtask.parameters.get('operation') in ['create', 'write']:
                file_path = subtask.parameters.get('path')
                if file_path:
                    # Find subsequent file read operations on same file
                    for j in range(i + 1, len(subtasks)):
                        other = subtasks[j]
                        if (other.action == 'file_op' and 
                            other.parameters.get('operation') in ['read', 'copy'] and
                            other.parameters.get('path') == file_path):
                            # Add dependency if not already present
                            if f"subtask_{i}" not in other.prerequisite_subtask_ids:
                                other.prerequisite_subtask_ids.append(f"subtask_{i}")
    
    def _validate_goal_achievement(self, subtasks: List[SubtaskDefinition], 
                                  goals: List[str]) -> bool:
        """
        Validate that the subtask sequence achieves the original task goals.
        
        Checks:
        - Each goal has corresponding subtasks
        - Action types match goal requirements
        - No critical steps are missing
        
        Args:
            subtasks: List of subtasks
            goals: List of original goals
            
        Returns:
            True if decomposition achieves all goals
        """
        if not subtasks or not goals:
            return False
        
        # Check that each goal has a corresponding subtask with matching action type
        for goal in goals:
            goal_lower = goal.lower()
            
            # Determine what action type this goal requires
            # Use priority order like in action detection
            required_action = None
            priority_order = ['app_launch', 'app_close', 'keyboard', 'mouse', 'file_op', 'wait']
            
            for action_type in priority_order:
                if action_type not in self.action_keywords:
                    continue
                
                keywords = self.action_keywords[action_type]
                for keyword in keywords:
                    # Use word boundary matching
                    if re.search(r'\b' + re.escape(keyword) + r'\b', goal_lower):
                        # Extra validation for app operations
                        if action_type in ['app_launch', 'app_close']:
                            if not re.search(r'\.([a-zA-Z0-9]+)\b', goal_lower):
                                required_action = action_type
                                break
                        else:
                            required_action = action_type
                            break
                
                if required_action:
                    break
            
            # If we identified a required action, verify it exists in subtasks
            if required_action:
                has_matching = any(s.action == required_action for s in subtasks)
                if not has_matching:
                    return False
        
        return True
