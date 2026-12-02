"""Natural Language Parsing for task descriptions."""

import re
from typing import List, Dict, Any, Optional, Set, Tuple
from src.models.results import ParsedTask


class NLPParser:
    """
    Parses natural language task descriptions into structured representations.
    
    Uses pattern matching and heuristics to extract:
    - Primary goals/objectives
    - Parameters and constraints
    - Prerequisites and conditions
    - Ambiguities requiring clarification
    """
    
    # Common action keywords for goal detection
    ACTION_KEYWORDS = {
        'file': {'create', 'write', 'read', 'open', 'delete', 'rename', 'copy', 'move', 'edit'},
        'keyboard': {'type', 'press', 'send', 'key', 'shortcut', 'ctrl', 'alt', 'shift'},
        'mouse': {'click', 'move', 'drag', 'double-click', 'right-click', 'scroll'},
        'application': {'launch', 'open', 'run', 'execute', 'close', 'terminate', 'start'},
        'directory': {'create', 'list', 'navigate', 'find', 'search'},
    }
    
    # Ambiguous keywords that indicate need for clarification
    AMBIGUOUS_KEYWORDS = {
        'file': ['a file', 'some files', 'the file'],
        'application': ['an application', 'a program', 'the app'],
        'location': ['there', 'here', 'the location', 'the folder'],
        'quantity': ['all', 'some', 'several', 'many'],
        'timing': ['soon', 'later', 'quickly', 'slowly'],
    }
    
    def __init__(self):
        """Initialize the NLP parser."""
        self.parsed_tasks: Dict[str, ParsedTask] = {}
    
    def parse(self, user_input: str) -> ParsedTask:
        """
        Parse natural language input into structured task representation.
        
        Args:
            user_input: Natural language task description
            
        Returns:
            ParsedTask with extracted goals, parameters, constraints
        """
        # Clean input
        cleaned = self._clean_input(user_input)
        
        # Extract goals
        goals = self._extract_goals(cleaned)
        
        # Extract parameters
        parameters = self._extract_parameters(cleaned)
        
        # Extract prerequisites
        prerequisites = self._extract_prerequisites(cleaned)
        
        # Extract constraints
        constraints = self._extract_constraints(cleaned)
        
        # Detect ambiguities
        ambiguities = self._detect_ambiguities(cleaned)
        
        # Estimate complexity
        complexity = self._estimate_complexity(goals, parameters, prerequisites)
        
        # Create parsed task
        parsed_task = ParsedTask(
            goals=goals,
            parameters=parameters,
            prerequisites=prerequisites,
            constraints=constraints,
            estimated_complexity=complexity,
            requires_clarification=len(ambiguities) > 0,
            ambiguities=ambiguities
        )
        
        return parsed_task
    
    def detect_ambiguity(self, parsed: ParsedTask) -> List[str]:
        """
        Detect and return ambiguous parts of a parsed task.
        
        This method provides a public interface to access ambiguities
        detected during parsing and identify missing information.
        
        Args:
            parsed: ParsedTask from parse() or similar method
            
        Returns:
            List of ambiguous parts requiring clarification
        """
        ambiguities = parsed.ambiguities
        
        # Check for missing required parameters based on goals
        for goal in parsed.goals:
            goal_lower = goal.lower()
            
            # File operations need file path
            if any(op in goal_lower for op in ['create', 'delete', 'copy', 'move', 'rename']):
                if not parsed.parameters.get('file_paths'):
                    ambiguities.append("File operation detected but no file path specified - which file?")
            
            # Application operations need app name
            if any(op in goal_lower for op in ['launch', 'open', 'close', 'terminate']):
                if not parsed.parameters.get('applications'):
                    ambiguities.append("Application operation detected but no application name specified - which application?")
            
            # Typing operations need text
            if 'type' in goal_lower or 'input' in goal_lower:
                if not parsed.parameters.get('text_to_type'):
                    ambiguities.append("Typing operation detected but no text specified - what should be typed?")
        
        # Check for missing numerical values when needed
        goals_str = str(parsed.goals).lower()
        if ('repeat' in goals_str or 'multiple' in goals_str or 'loop' in goals_str):
            if not parsed.parameters.get('numbers'):
                ambiguities.append("Repetition mentioned but no count specified - how many times?")
        
        # Check for contradictory constraints
        priority = parsed.constraints.get('priority', 'normal')
        if 'urgent' in str(parsed.goals).lower() and priority == 'low':
            ambiguities.append("Goal mentions urgency but priority is set to low - conflicting constraints")
        
        # Remove duplicates while preserving order
        seen = set()
        unique_ambiguities = []
        for amb in ambiguities:
            if amb not in seen:
                seen.add(amb)
                unique_ambiguities.append(amb)
        
        return unique_ambiguities
    
    def _clean_input(self, user_input: str) -> str:
        """
        Clean and normalize user input.
        
        Args:
            user_input: Raw user input
            
        Returns:
            Cleaned input string
        """
        # Convert to lowercase for processing
        cleaned = user_input.lower().strip()
        # Remove extra whitespace
        cleaned = re.sub(r'\s+', ' ', cleaned)
        return cleaned
    
    def _extract_goals(self, text: str) -> List[str]:
        """
        Extract primary goals from task description.
        
        Args:
            text: Cleaned task description
            
        Returns:
            List of identified goals
        """
        goals = []
        
        # Split by common conjunctions that indicate multiple goals
        sentences = re.split(r'(?:then|and|after|before|while)\s+', text)
        
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            
            # Check for action keywords
            for category, keywords in self.ACTION_KEYWORDS.items():
                for keyword in keywords:
                    if keyword in sentence:
                        # Extract goal phrase around the keyword
                        goal = self._extract_goal_phrase(sentence, keyword)
                        if goal:
                            goals.append(goal)
                        break
        
        # If no goals found via keywords, treat the whole input as a goal
        if not goals:
            goals = [text]
        
        # A sentence can match several action keywords (for example "open"
        # belongs to both the file and application categories).  Remove exact
        # duplicates so the planner does not create the same subtask twice.
        seen = set()
        unique_goals = []
        for goal in goals:
            if goal not in seen:
                seen.add(goal)
                unique_goals.append(goal)
        
        return unique_goals
    
    def _extract_goal_phrase(self, sentence: str, keyword: str) -> Optional[str]:
        """
        Extract a cohesive goal phrase containing the keyword.
        
        Args:
            sentence: Sentence containing the keyword
            keyword: The action keyword
            
        Returns:
            Extracted goal phrase or None
        """
        # Find the keyword position
        idx = sentence.find(keyword)
        if idx == -1:
            return None
        
        # Extract phrase around keyword (roughly 50 chars before and after)
        start = max(0, idx - 30)
        end = min(len(sentence), idx + len(keyword) + 30)
        
        phrase = sentence[start:end].strip()
        
        # Remove leading/trailing punctuation.  Keep digits and dots so that
        # targets such as "system32" or "report.txt" survive intact.
        phrase = re.sub(r'^[^\w]+', '', phrase)
        phrase = re.sub(r'[^\w.]+$', '', phrase)
        
        return phrase if phrase else None
    
    def _extract_parameters(self, text: str) -> Dict[str, Any]:
        """
        Extract task parameters and values.
        
        Args:
            text: Cleaned task description
            
        Returns:
            Dictionary of parameters
        """
        parameters = {}
        
        # Extract file paths (look for quoted strings, drive paths and bare
        # filenames such as "report.txt").
        file_paths = re.findall(r"['\"]([^'\"]+)['\"]", text)
        file_paths.extend(
            re.findall(
                r'\b(?:[a-zA-Z]:\\[^\s]+|[\w-]+(?:\.[\w-]+)*\.[A-Za-z0-9]{1,5})\b',
                text,
            )
        )
        
        # Preserve order while removing duplicates.
        seen_paths = set()
        unique_paths = []
        for path in file_paths:
            if path not in seen_paths:
                seen_paths.add(path)
                unique_paths.append(path)
        
        if unique_paths:
            parameters['file_paths'] = unique_paths
        
        # Extract numbers (for counts, times, coordinates)
        numbers = re.findall(r'\b(\d+)\b', text)
        if numbers:
            parameters['numbers'] = [int(n) for n in numbers]
        
        # Extract time references
        time_match = re.search(r'(in \d+ (hour|minute|second)s?|at \d+:\d+)', text)
        if time_match:
            parameters['time_reference'] = time_match.group(1)
        
        # Extract application names (capitalized words or common app names)
        common_apps = {'notepad', 'calculator', 'word', 'excel', 'chrome', 'firefox', 'explorer', 'cmd', 'powershell'}
        for app in common_apps:
            if app in text:
                if 'applications' not in parameters:
                    parameters['applications'] = []
                parameters['applications'].append(app)
        
        # Extract text to type
        typing_match = re.search(r"type\s+['\"]?([^'\"]+?)['\"]?(?:\s|$|\.)", text)
        if typing_match:
            parameters['text_to_type'] = typing_match.group(1).strip()
        
        return parameters
    
    def _extract_prerequisites(self, text: str) -> List[str]:
        """
        Extract prerequisites and conditions.
        
        Args:
            text: Cleaned task description
            
        Returns:
            List of prerequisites
        """
        prerequisites = []
        
        # Look for condition keywords
        condition_patterns = [
            r'(?:if|when|after|before)\s+([^,\.]+)',
            r'(?:assuming|provided)\s+([^,\.]+)',
            r'with\s+([^,\.]+)\s+(?:open|running|available)',
        ]
        
        for pattern in condition_patterns:
            matches = re.findall(pattern, text)
            prerequisites.extend(matches)
        
        return prerequisites
    
    def _extract_constraints(self, text: str) -> Dict[str, Any]:
        """
        Extract execution constraints (time, resources, etc.).
        
        Args:
            text: Cleaned task description
            
        Returns:
            Dictionary of constraints
        """
        constraints = {}
        
        # Priority/urgency
        if any(word in text for word in ['urgent', 'critical', 'asap', 'immediately']):
            constraints['priority'] = 'high'
        elif any(word in text for word in ['whenever', 'background', 'low priority']):
            constraints['priority'] = 'low'
        else:
            constraints['priority'] = 'normal'
        
        # Time constraint
        if any(word in text for word in ['wait', 'delay', 'pause']):
            time_match = re.search(r'(\d+)\s*(second|minute|hour)s?', text)
            if time_match:
                constraints['timeout_seconds'] = self._convert_to_seconds(time_match.group(1), time_match.group(2))
        
        # Resource constraints
        if any(word in text for word in ['limited', 'resource', 'low', 'cpu', 'memory']):
            constraints['resource_aware'] = True
        
        return constraints
    
    def _convert_to_seconds(self, value: str, unit: str) -> int:
        """Convert time value to seconds."""
        value = int(value)
        unit = unit.lower()
        
        if 'hour' in unit:
            return value * 3600
        elif 'minute' in unit:
            return value * 60
        else:  # seconds
            return value
    
    def _detect_ambiguities(self, text: str) -> List[str]:
        """
        Detect ambiguous parts of task description.
        
        Args:
            text: Cleaned task description
            
        Returns:
            List of ambiguous phrases requiring clarification
        """
        ambiguities = []
        
        # A concrete file name/path or a named application resolves the
        # otherwise-vague phrases below.  Without these checks "open notepad"
        # and "create file report.txt" were incorrectly sent to clarification.
        has_concrete_file = bool(
            re.search(r'\b[\w-]+(?:\.[\w-]+)*\.[A-Za-z0-9]{1,5}\b', text)
            or re.search(r'\b(?:named|called)\s+[^\s]+', text)
        )
        has_named_app = bool(
            re.search(
                r'\b(?:app|application|program)\s+(?:named|called)\s+[^\s]+',
                text,
            )
        )
        
        file_flagged = False
        app_flagged = False
        
        # Check for vague references
        for category, phrases in self.AMBIGUOUS_KEYWORDS.items():
            if category == 'file' and has_concrete_file:
                continue
            if category == 'application' and has_named_app:
                continue
            
            for phrase in phrases:
                if phrase in text:
                    ambiguities.append(f"Unclear {category}: '{phrase}' - please specify exactly which {category}")
                    if category == 'file':
                        file_flagged = True
                    elif category == 'application':
                        app_flagged = True
        
        # Check for missing subjects/objects.  These patterns only match when
        # the verb has no concrete object (or is followed by a vague pronoun);
        # a specific target such as "open notepad" is not ambiguous.
        subject_patterns = [
            ('file', r'\bcreate\s*$', "create - what should be created?"),
            ('file', r'\bcreate\s+(?:something|it|this|that)\b', "create - what should be created?"),
            ('file', r'\bcreate\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?(?:file|folder|directory)\s*$', "create - what should be created?"),
            ('file', r'\bdelete\s*$', "delete - what should be deleted?"),
            ('file', r'\bdelete\s+(?:something|it|this|that)\b', "delete - what should be deleted?"),
            ('file', r'\bdelete\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?(?:file|folder|directory)\s*$', "delete - what should be deleted?"),
            ('application', r'\bopen\s*$', "open - what should be opened?"),
            ('application', r'\bopen\s+(?:something|it|this|that)\b', "open - what should be opened?"),
            ('application', r'\bopen\s+(?:a\s+|an\s+|the\s+)?(?:application|program|app)\s*$', "open - what should be opened?"),
        ]
        
        for category, pattern, clarification in subject_patterns:
            if category == 'file' and file_flagged:
                continue
            if category == 'application' and app_flagged:
                continue
            if re.search(pattern, text):
                ambiguities.append(clarification)
        
        # Check for unclear sequences
        if any(word in text for word in ['repeatedly', 'multiple times', 'several times']):
            if 'how many' not in text and not re.search(r'\d+ times', text):
                ambiguities.append("Repetition unclear - please specify how many times or iterations")
        
        # Remove duplicates while preserving order.
        seen = set()
        unique_ambiguities = []
        for ambiguity in ambiguities:
            if ambiguity not in seen:
                seen.add(ambiguity)
                unique_ambiguities.append(ambiguity)
        
        return unique_ambiguities
    
    def _estimate_complexity(self, goals: List[str], parameters: Dict[str, Any], 
                            prerequisites: List[str]) -> int:
        """
        Estimate task complexity on a 1-10 scale.
        
        Args:
            goals: List of goals
            parameters: Task parameters
            prerequisites: List of prerequisites
            
        Returns:
            Complexity score (1-10)
        """
        complexity = 1
        
        # Add for number of goals
        complexity += min(len(goals) - 1, 3)  # +1 for each goal, max +3
        
        # Add for number of parameters
        complexity += min(len(parameters), 2)  # +1 for each param type, max +2
        
        # Add for prerequisites
        complexity += min(len(prerequisites), 2)  # +1 for each prerequisite, max +2
        
        # Add for estimated steps
        for goal in goals:
            if 'loop' in goal or 'repeat' in goal or 'multiple' in goal:
                complexity += 2
            if 'conditional' in goal or 'if' in goal:
                complexity += 1
        
        return min(complexity, 10)  # Cap at 10


def parse_command(user_input: str) -> ParsedTask:
    """
    Convenience function to parse a command using default parser.
    
    Args:
        user_input: Natural language task description
        
    Returns:
        ParsedTask with extracted structure
    """
    parser = NLPParser()
    return parser.parse(user_input)
