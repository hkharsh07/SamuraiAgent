"""
Execution Orchestrator for action routing.

The ExecutionOrchestrator implements the action dispatch logic that maps
subtask action types to DesktopInterface method calls. This decouples the
Executor from specific action implementations and provides a clean routing layer.

Supported actions:
- keyboard_send_key: Send single key press
- keyboard_send_keys: Send sequence of keys
- keyboard_shortcut: Send keyboard shortcut (Ctrl+C, Alt+Tab, etc.)
- mouse_move: Move mouse pointer
- mouse_click: Click at coordinates
- mouse_drag: Drag and drop operation
- file_create: Create file with content
- file_read: Read file contents
- file_delete: Delete file
- file_copy: Copy file
- file_move: Move file
- file_mkdir: Create directory
- file_rmdir: Delete directory
- app_launch: Launch application
- app_terminate: Terminate application
- app_list: List running applications
- app_get_active_window: Get active window info
- window_focus: Focus window
- window_minimize: Minimize window
- window_maximize: Maximize window
- window_close: Close window

Property 4 (Failure Categorization and Exponential Backoff):
- Maps action types reliably to DesktopInterface methods
- Validates parameters before invocation
- Captures and returns structured results
"""

import logging
import time
from typing import Optional, Dict, Any, List
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class OperationResult:
    """Structured result from an operation."""
    
    def __init__(self, success: bool, data: Optional[Dict[str, Any]] = None,
                 error: Optional[str] = None):
        self.success = success
        self.data = data or {}
        self.error = error
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for storage."""
        return {
            "success": self.success,
            "data": self.data,
            "error": self.error,
        }


class ExecutionOrchestrator:
    """
    Routes subtask actions to appropriate DesktopInterface methods.
    
    This class provides the action dispatch logic that:
    - Maps action type strings to DesktopInterface method calls
    - Validates action parameters
    - Handles parameter extraction and transformation
    - Captures results in structured format
    - Reports errors with context
    
    The orchestrator is stateless and thread-safe.
    """
    
    def __init__(self, desktop_interface: Any):
        """
        Initialize ExecutionOrchestrator.
        
        Args:
            desktop_interface: DesktopInterface instance with action methods
        """
        self.desktop_interface = desktop_interface
        self.logger = logging.getLogger(__name__)
    
    def route_action_to_interface(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Route an action to the appropriate DesktopInterface method.
        
        Maps action type strings to DesktopInterface method calls with
        parameter validation and error handling.
        
        Args:
            action: Action type (e.g., 'keyboard_send_key', 'mouse_click')
            parameters: Action-specific parameters
            
        Returns:
            Dictionary with operation result and data
            
        Raises:
            ValueError: If action type is not recognized or parameters invalid
            RuntimeError: If DesktopInterface method execution fails
        """
        self.logger.debug(f"Routing action: {action} with params: {parameters}")
        
        # Route to appropriate method based on action type
        if action.startswith("keyboard_"):
            return self._handle_keyboard_action(action, parameters)
        elif action.startswith("mouse_"):
            return self._handle_mouse_action(action, parameters)
        elif action.startswith("file_"):
            return self._handle_file_action(action, parameters)
        elif action.startswith("app_"):
            return self._handle_app_action(action, parameters)
        elif action.startswith("window_"):
            return self._handle_window_action(action, parameters)
        elif action == "wait":
            return self._handle_wait_action(parameters)
        else:
            raise ValueError(f"Unknown action type: {action}")
    
    def _handle_keyboard_action(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle keyboard-related actions."""
        try:
            if action == "keyboard_send_key":
                # Parameters: key (str), duration_ms (int, optional)
                key = parameters.get("key")
                duration_ms = parameters.get("duration_ms", 100)
                
                if not key:
                    raise ValueError("keyboard_send_key requires 'key' parameter")
                
                result = self.desktop_interface.send_key(key, duration_ms)
                return self._format_result(result, "keyboard_send_key")
            
            elif action == "keyboard_send_keys":
                # Parameters: keys (List[str]), interval_ms (int, optional)
                keys = parameters.get("keys")
                interval_ms = parameters.get("interval_ms", 50)
                
                if not keys:
                    raise ValueError("keyboard_send_keys requires 'keys' parameter")
                if not isinstance(keys, list):
                    raise ValueError("keyboard_send_keys 'keys' must be a list")
                
                result = self.desktop_interface.send_keys(keys, interval_ms)
                return self._format_result(result, "keyboard_send_keys")
            
            elif action == "keyboard_shortcut":
                # Parameters: modifiers (List[str]), key (str)
                modifiers = parameters.get("modifiers", [])
                key = parameters.get("key")
                
                if not key:
                    raise ValueError("keyboard_shortcut requires 'key' parameter")
                if not isinstance(modifiers, list):
                    raise ValueError("keyboard_shortcut 'modifiers' must be a list")
                
                result = self.desktop_interface.send_shortcut(modifiers, key)
                return self._format_result(result, "keyboard_shortcut")
            
            elif action == "keyboard_type_text":
                # Parameters: text (str)
                text = parameters.get("text")
                if text is None:
                    raise ValueError("keyboard_type_text requires 'text' parameter")
                
                type_text = getattr(self.desktop_interface, "type_text", None)
                if callable(type_text):
                    result = type_text(str(text))
                else:
                    # Backwards-compatible fallback for interfaces that only
                    # expose send_keys.
                    result = self.desktop_interface.send_keys(list(str(text)))
                return self._format_result(result, "keyboard_type_text")
            
            else:
                raise ValueError(f"Unknown keyboard action: {action}")
        
        except Exception as exc:
            self.logger.error(f"Keyboard action {action} failed: {exc}")
            raise
    
    def _handle_mouse_action(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle mouse-related actions."""
        try:
            if action == "mouse_move":
                # Parameters: x (int), y (int), speed_px_ms (float, optional)
                x = parameters.get("x")
                y = parameters.get("y")
                speed_px_ms = parameters.get("speed_px_ms", 10.0)
                
                if x is None or y is None:
                    raise ValueError("mouse_move requires 'x' and 'y' parameters")
                
                result = self.desktop_interface.move_mouse(x, y, speed_px_ms)
                return self._format_result(result, "mouse_move")
            
            elif action == "mouse_click":
                # Parameters: x (int), y (int), button (str, optional), double_click (bool, optional)
                x = parameters.get("x")
                y = parameters.get("y")
                button = parameters.get("button", "left")
                double_click = parameters.get("double_click", False)
                
                if x is None or y is None:
                    raise ValueError("mouse_click requires 'x' and 'y' parameters")
                
                result = self.desktop_interface.click(x, y, button, double_click)
                return self._format_result(result, "mouse_click")
            
            elif action == "mouse_drag":
                # Parameters: start_x (int), start_y (int), end_x (int), end_y (int), duration_ms (int, optional)
                start_x = parameters.get("start_x")
                start_y = parameters.get("start_y")
                end_x = parameters.get("end_x")
                end_y = parameters.get("end_y")
                duration_ms = parameters.get("duration_ms", 500)
                
                if any(v is None for v in [start_x, start_y, end_x, end_y]):
                    raise ValueError(
                        "mouse_drag requires 'start_x', 'start_y', 'end_x', 'end_y' parameters"
                    )
                
                result = self.desktop_interface.drag_and_drop(
                    start_x, start_y, end_x, end_y, duration_ms
                )
                return self._format_result(result, "mouse_drag")
            
            else:
                raise ValueError(f"Unknown mouse action: {action}")
        
        except Exception as exc:
            self.logger.error(f"Mouse action {action} failed: {exc}")
            raise
    
    def _handle_file_action(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle file-related actions."""
        try:
            if action == "file_create":
                # Parameters: path (str), content (str, optional), encoding (str, optional)
                path = parameters.get("path")
                content = parameters.get("content", "")
                encoding = parameters.get("encoding", "utf-8")
                
                if not path:
                    raise ValueError("file_create requires 'path' parameter")
                
                result = self.desktop_interface.create_file(path, content, encoding)
                return self._format_result(result, "file_create")
            
            elif action == "file_read":
                # Parameters: path (str), encoding (str, optional)
                path = parameters.get("path")
                encoding = parameters.get("encoding", "utf-8")
                
                if not path:
                    raise ValueError("file_read requires 'path' parameter")
                
                result = self.desktop_interface.read_file(path, encoding)
                return self._format_result(result, "file_read")
            
            elif action == "file_delete":
                # Parameters: path (str)
                path = parameters.get("path")
                
                if not path:
                    raise ValueError("file_delete requires 'path' parameter")
                
                result = self.desktop_interface.delete_file(path)
                return self._format_result(result, "file_delete")
            
            elif action == "file_copy":
                # Parameters: src (str), dst (str)
                src = parameters.get("src")
                dst = parameters.get("dst")
                
                if not src or not dst:
                    raise ValueError("file_copy requires 'src' and 'dst' parameters")
                
                result = self.desktop_interface.copy_file(src, dst)
                return self._format_result(result, "file_copy")
            
            elif action == "file_move":
                # Parameters: src (str), dst (str)
                src = parameters.get("src")
                dst = parameters.get("dst")
                
                if not src or not dst:
                    raise ValueError("file_move requires 'src' and 'dst' parameters")
                
                result = self.desktop_interface.move_file(src, dst)
                return self._format_result(result, "file_move")
            
            elif action == "file_mkdir":
                # Parameters: path (str)
                path = parameters.get("path")
                
                if not path:
                    raise ValueError("file_mkdir requires 'path' parameter")
                
                result = self.desktop_interface.create_directory(path)
                return self._format_result(result, "file_mkdir")
            
            elif action == "file_rmdir":
                # Parameters: path (str), recursive (bool, optional)
                path = parameters.get("path")
                recursive = parameters.get("recursive", False)
                
                if not path:
                    raise ValueError("file_rmdir requires 'path' parameter")
                
                result = self.desktop_interface.delete_directory(path, recursive)
                return self._format_result(result, "file_rmdir")
            
            else:
                raise ValueError(f"Unknown file action: {action}")
        
        except Exception as exc:
            self.logger.error(f"File action {action} failed: {exc}")
            raise
    
    def _handle_app_action(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle application-related actions."""
        try:
            if action == "app_launch":
                # Parameters: app_name_or_path (str), args (List[str], optional), wait_time_ms (int, optional)
                app_name_or_path = parameters.get("app_name_or_path")
                args = parameters.get("args")
                wait_time_ms = parameters.get("wait_time_ms", 3000)
                
                if not app_name_or_path:
                    raise ValueError("app_launch requires 'app_name_or_path' parameter")
                
                result = self.desktop_interface.launch_app(
                    app_name_or_path, args, wait_time_ms
                )
                return self._format_result(result, "app_launch")
            
            elif action == "app_terminate":
                # Parameters: app_name_or_pid (str), force (bool, optional)
                app_name_or_pid = parameters.get("app_name_or_pid")
                force = parameters.get("force", False)
                
                if not app_name_or_pid:
                    raise ValueError("app_terminate requires 'app_name_or_pid' parameter")
                
                result = self.desktop_interface.terminate_app(app_name_or_pid, force)
                return self._format_result(result, "app_terminate")
            
            elif action == "app_list":
                # No parameters
                apps = self.desktop_interface.list_running_apps()
                return {
                    "success": True,
                    "data": {
                        "apps": [
                            {
                                "name": app.name,
                                "pid": app.pid,
                            } if hasattr(app, 'name') else app
                            for app in apps
                        ]
                    },
                }
            
            elif action == "app_get_active_window":
                # No parameters
                window = self.desktop_interface.get_active_window()
                if window:
                    return {
                        "success": True,
                        "data": {
                            "window_id": window.window_id if hasattr(window, 'window_id') else None,
                            "title": window.title if hasattr(window, 'title') else None,
                        }
                    }
                else:
                    return {
                        "success": False,
                        "data": {},
                        "error": "No active window found",
                    }
            
            else:
                raise ValueError(f"Unknown app action: {action}")
        
        except Exception as exc:
            self.logger.error(f"App action {action} failed: {exc}")
            raise
    
    def _handle_window_action(
        self, action: str, parameters: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle window-related actions."""
        try:
            window_id = parameters.get("window_id")
            
            if not window_id:
                raise ValueError(f"{action} requires 'window_id' parameter")
            
            if action == "window_focus":
                result = self.desktop_interface.focus_window(window_id)
                return self._format_result(result, "window_focus")
            
            elif action == "window_minimize":
                result = self.desktop_interface.minimize_window(window_id)
                return self._format_result(result, "window_minimize")
            
            elif action == "window_maximize":
                result = self.desktop_interface.maximize_window(window_id)
                return self._format_result(result, "window_maximize")
            
            elif action == "window_close":
                result = self.desktop_interface.close_window(window_id)
                return self._format_result(result, "window_close")
            
            else:
                raise ValueError(f"Unknown window action: {action}")
        
        except Exception as exc:
            self.logger.error(f"Window action {action} failed: {exc}")
            raise
    
    def _handle_wait_action(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Handle an explicit wait action."""
        duration_ms = max(0, min(int(parameters.get("duration_ms", 1000)), 60_000))
        self.logger.debug("Waiting for %dms", duration_ms)
        time.sleep(duration_ms / 1000.0)
        return {
            "success": True,
            "data": {"duration_ms": duration_ms},
        }
    
    def _format_result(self, interface_result: Any, action_type: str) -> Dict[str, Any]:
        """
        Format DesktopInterface result into standard structure.
        
        Args:
            interface_result: Result from DesktopInterface method
            action_type: Type of action for logging
            
        Returns:
            Standardized result dictionary
        """
        # Handle OperationResult-like objects
        if hasattr(interface_result, 'to_dict'):
            return interface_result.to_dict()
        
        # Handle dict-like results
        if isinstance(interface_result, dict):
            return interface_result
        
        # Handle None (success with no data)
        if interface_result is None:
            return {
                "success": True,
                "data": {},
            }
        
        # Default: wrap the result
        return {
            "success": True,
            "data": {"result": interface_result},
        }
