"""
DAG validation for task decomposition.

This module validates that subtask dependencies form a valid directed acyclic graph
(DAG) with no circular dependencies and can be topologically sorted for execution.
"""

from typing import Dict, Set, List, Tuple
from collections import defaultdict, deque


class DAGValidator:
    """Validates subtask DAGs for correctness and provides topological sorting."""
    
    def __init__(self):
        """Initialize DAG validator."""
        self.cycles: List[List[str]] = []
        self.error_messages: List[str] = []
    
    def validate_dag(self, subtask_ids: Set[str], 
                     dependencies: Dict[str, List[str]]) -> Tuple[bool, List[str]]:
        """
        Validate that subtask dependencies form a valid DAG (no cycles).
        
        Args:
            subtask_ids: Set of all subtask IDs
            dependencies: Dict mapping subtask_id -> list of depends_on_subtask_ids
            
        Returns:
            Tuple of (is_valid, error_messages)
            - is_valid: True if DAG is valid (no cycles)
            - error_messages: List of error messages if validation fails
        """
        self.cycles = []
        self.error_messages = []
        
        # Check for missing dependencies
        for subtask_id, deps in dependencies.items():
            if subtask_id not in subtask_ids:
                self.error_messages.append(f"Subtask {subtask_id} not in subtask_ids set")
            
            for dep_id in deps:
                if dep_id not in subtask_ids:
                    self.error_messages.append(
                        f"Subtask {subtask_id} depends on {dep_id} which is not in subtask_ids"
                    )
        
        if self.error_messages:
            return False, self.error_messages
        
        # Check for self-loops
        for subtask_id, deps in dependencies.items():
            if subtask_id in deps:
                self.error_messages.append(f"Subtask {subtask_id} has self-loop dependency")
        
        if self.error_messages:
            return False, self.error_messages
        
        # Check for cycles using DFS
        is_acyclic = self._check_acyclic(subtask_ids, dependencies)
        
        if not is_acyclic:
            for cycle in self.cycles:
                self.error_messages.append(f"Circular dependency detected: {' -> '.join(cycle)}")
        
        return is_acyclic, self.error_messages
    
    def _check_acyclic(self, subtask_ids: Set[str], 
                       dependencies: Dict[str, List[str]]) -> bool:
        """
        Check for cycles using depth-first search.
        
        Args:
            subtask_ids: Set of all subtask IDs
            dependencies: Dict mapping subtask_id -> list of depends_on_subtask_ids
            
        Returns:
            True if acyclic (no cycles), False otherwise
        """
        visited = set()  # Nodes completely processed
        rec_stack = set()  # Nodes in current recursion stack
        path = []  # Track path for cycle detection
        
        def dfs(node: str) -> bool:
            """DFS helper to detect cycles."""
            visited.add(node)
            rec_stack.add(node)
            path.append(node)
            
            # Check all outgoing edges (dependencies this node has)
            for dep_id in dependencies.get(node, []):
                if dep_id not in visited:
                    if not dfs(dep_id):
                        return False
                elif dep_id in rec_stack:
                    # Found a cycle
                    cycle_start = path.index(dep_id)
                    cycle = path[cycle_start:] + [dep_id]
                    self.cycles.append(cycle)
                    return False
            
            path.pop()
            rec_stack.remove(node)
            return True
        
        # Run DFS from each unvisited node
        for subtask_id in subtask_ids:
            if subtask_id not in visited:
                if not dfs(subtask_id):
                    return False
        
        return True
    
    def topological_sort(self, subtask_ids: Set[str], 
                        dependencies: Dict[str, List[str]]) -> List[str]:
        """
        Perform topological sort on subtask DAG.
        
        Returns subtasks in execution order where all dependencies are satisfied
        before executing each subtask.
        
        Args:
            subtask_ids: Set of all subtask IDs
            dependencies: Dict mapping subtask_id -> list of depends_on_subtask_ids
            
        Returns:
            List of subtask IDs in topological order
            
        Raises:
            ValueError: If DAG contains cycles
        """
        # Build reverse dependency graph (dependents instead of dependencies)
        in_degree = {sid: 0 for sid in subtask_ids}
        dependents = defaultdict(list)
        
        for subtask_id, deps in dependencies.items():
            in_degree[subtask_id] = len(deps)
            for dep_id in deps:
                dependents[dep_id].append(subtask_id)
        
        # Kahn's algorithm for topological sorting
        queue = deque([sid for sid in subtask_ids if in_degree[sid] == 0])
        result = []
        
        while queue:
            node = queue.popleft()
            result.append(node)
            
            # Reduce in-degree for all dependents
            for dependent in dependents[node]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)
        
        if len(result) != len(subtask_ids):
            raise ValueError("Topological sort failed: DAG contains cycles")
        
        return result
    
    def get_subtasks_with_satisfied_dependencies(
        self,
        completed_subtask_ids: Set[str],
        subtask_ids: Set[str],
        dependencies: Dict[str, List[str]]
    ) -> Set[str]:
        """
        Get subtasks that are ready to execute (all dependencies satisfied).
        
        Args:
            completed_subtask_ids: Set of subtasks that have completed
            subtask_ids: Set of all subtask IDs
            dependencies: Dict mapping subtask_id -> list of depends_on_subtask_ids
            
        Returns:
            Set of subtask IDs that can execute now
        """
        ready = set()
        
        for subtask_id in subtask_ids:
            # Check if this subtask has already completed or is already ready
            if subtask_id in completed_subtask_ids:
                continue
            
            # Get dependencies for this subtask
            deps = dependencies.get(subtask_id, [])
            
            # Check if all dependencies are satisfied
            if all(dep_id in completed_subtask_ids for dep_id in deps):
                ready.add(subtask_id)
        
        return ready
