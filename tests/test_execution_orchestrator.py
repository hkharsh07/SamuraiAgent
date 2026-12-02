"""
Unit tests for ExecutionOrchestrator action routing.

These tests verify:
- Keyboard actions (send_key, send_keys, send_shortcut) are routed correctly
- Mouse actions (move, click, drag) are routed correctly
- File actions (create, read, delete, copy, move) are routed correctly
- App actions (launch, terminate, list) are routed correctly
- Window actions (focus, minimize, maximize, close) are routed correctly
- Parameters are validated before invocation
- Results are formatted consistently
- Errors are caught and reported with context
"""

import unittest
from unittest.mock import Mock, MagicMock, call
from src.executor.orchestrator import ExecutionOrchestrator


class MockDesktopInterface:
    """Mock DesktopInterface for testing orchestrator."""
    
    def __init__(self):
        self.call_log = []
        self.should_fail = False
        self.failure_message = "Operation failed"
    
    # Keyboard methods
    def send_key(self, key: str, duration_ms: int = 100):
        self.call_log.append(("send_key", key, duration_ms))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"key": key}}
    
    def send_keys(self, keys: list, interval_ms: int = 50):
        self.call_log.append(("send_keys", keys, interval_ms))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"count": len(keys)}}
    
    def send_shortcut(self, modifiers: list, key: str):
        self.call_log.append(("send_shortcut", modifiers, key))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"shortcut": f"{'+'.join(modifiers)}+{key}"}}
    
    # Mouse methods
    def move_mouse(self, x: int, y: int, speed_px_ms: float = 10.0):
        self.call_log.append(("move_mouse", x, y, speed_px_ms))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"position": (x, y)}}
    
    def click(self, x: int, y: int, button: str = 'left', double_click: bool = False):
        self.call_log.append(("click", x, y, button, double_click))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"clicked": (x, y), "button": button}}
    
    def drag_and_drop(self, start_x: int, start_y: int, end_x: int, end_y: int, duration_ms: int = 500):
        self.call_log.append(("drag_and_drop", start_x, start_y, end_x, end_y, duration_ms))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"start": (start_x, start_y), "end": (end_x, end_y)}}
    
    # File methods
    def create_file(self, path: str, content: str = "", encoding: str = "utf-8"):
        self.call_log.append(("create_file", path, content, encoding))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"path": path, "created": True}}
    
    def read_file(self, path: str, encoding: str = "utf-8"):
        self.call_log.append(("read_file", path, encoding))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"path": path, "content": "file content"}}
    
    def delete_file(self, path: str):
        self.call_log.append(("delete_file", path))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"path": path, "deleted": True}}
    
    def copy_file(self, src: str, dst: str):
        self.call_log.append(("copy_file", src, dst))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"src": src, "dst": dst, "copied": True}}
    
    def move_file(self, src: str, dst: str):
        self.call_log.append(("move_file", src, dst))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"src": src, "dst": dst, "moved": True}}
    
    def create_directory(self, path: str):
        self.call_log.append(("create_directory", path))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"path": path, "created": True}}
    
    def delete_directory(self, path: str, recursive: bool = False):
        self.call_log.append(("delete_directory", path, recursive))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"path": path, "deleted": True}}
    
    # App methods
    def launch_app(self, app_name_or_path: str, args=None, wait_time_ms: int = 3000):
        self.call_log.append(("launch_app", app_name_or_path, args, wait_time_ms))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"app": app_name_or_path, "pid": 12345}}
    
    def terminate_app(self, app_name_or_pid: str, force: bool = False):
        self.call_log.append(("terminate_app", app_name_or_pid, force))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"app": app_name_or_pid, "terminated": True}}
    
    def list_running_apps(self):
        self.call_log.append(("list_running_apps",))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return [
            type('AppInfo', (), {'name': 'notepad', 'pid': 100}),
            type('AppInfo', (), {'name': 'calc', 'pid': 101}),
        ]
    
    def get_active_window(self):
        self.call_log.append(("get_active_window",))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return type('WindowInfo', (), {'window_id': 'win1', 'title': 'Active Window'})
    
    # Window methods
    def focus_window(self, window_id: str):
        self.call_log.append(("focus_window", window_id))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"window_id": window_id, "focused": True}}
    
    def minimize_window(self, window_id: str):
        self.call_log.append(("minimize_window", window_id))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"window_id": window_id, "minimized": True}}
    
    def maximize_window(self, window_id: str):
        self.call_log.append(("maximize_window", window_id))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"window_id": window_id, "maximized": True}}
    
    def close_window(self, window_id: str):
        self.call_log.append(("close_window", window_id))
        if self.should_fail:
            raise RuntimeError(self.failure_message)
        return {"success": True, "data": {"window_id": window_id, "closed": True}}


class TestKeyboardActionRouting(unittest.TestCase):
    """Test routing of keyboard actions."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_keyboard_send_key(self):
        """Test keyboard_send_key routing."""
        result = self.orchestrator.route_action_to_interface(
            "keyboard_send_key",
            {"key": "a", "duration_ms": 100}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("send_key", "a", 100))
    
    def test_keyboard_send_key_default_duration(self):
        """Test keyboard_send_key with default duration."""
        result = self.orchestrator.route_action_to_interface(
            "keyboard_send_key",
            {"key": "return"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("send_key", "return", 100))
    
    def test_keyboard_send_key_missing_parameter(self):
        """Test keyboard_send_key fails without key parameter."""
        with self.assertRaises(ValueError) as context:
            self.orchestrator.route_action_to_interface(
                "keyboard_send_key",
                {"duration_ms": 100}
            )
        
        self.assertIn("key", str(context.exception))
    
    def test_keyboard_send_keys(self):
        """Test keyboard_send_keys routing."""
        result = self.orchestrator.route_action_to_interface(
            "keyboard_send_keys",
            {"keys": ["h", "e", "l", "l", "o"], "interval_ms": 50}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("send_keys", ["h", "e", "l", "l", "o"], 50))
    
    def test_keyboard_send_keys_missing_parameter(self):
        """Test keyboard_send_keys fails without keys parameter."""
        with self.assertRaises(ValueError):
            self.orchestrator.route_action_to_interface(
                "keyboard_send_keys",
                {"interval_ms": 50}
            )
    
    def test_keyboard_shortcut(self):
        """Test keyboard_shortcut routing."""
        result = self.orchestrator.route_action_to_interface(
            "keyboard_shortcut",
            {"modifiers": ["ctrl"], "key": "s"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("send_shortcut", ["ctrl"], "s"))
    
    def test_keyboard_shortcut_multiple_modifiers(self):
        """Test keyboard_shortcut with multiple modifiers."""
        result = self.orchestrator.route_action_to_interface(
            "keyboard_shortcut",
            {"modifiers": ["ctrl", "shift"], "key": "esc"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("send_shortcut", ["ctrl", "shift"], "esc"))


class TestMouseActionRouting(unittest.TestCase):
    """Test routing of mouse actions."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_mouse_move(self):
        """Test mouse_move routing."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_move",
            {"x": 100, "y": 200, "speed_px_ms": 5.0}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("move_mouse", 100, 200, 5.0))
    
    def test_mouse_move_default_speed(self):
        """Test mouse_move with default speed."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_move",
            {"x": 50, "y": 75}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("move_mouse", 50, 75, 10.0))
    
    def test_mouse_click(self):
        """Test mouse_click routing."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_click",
            {"x": 100, "y": 200, "button": "left"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("click", 100, 200, "left", False))
    
    def test_mouse_click_double_click(self):
        """Test mouse_click with double_click."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_click",
            {"x": 100, "y": 200, "button": "left", "double_click": True}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("click", 100, 200, "left", True))
    
    def test_mouse_drag(self):
        """Test mouse_drag routing."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_drag",
            {"start_x": 100, "start_y": 100, "end_x": 200, "end_y": 200, "duration_ms": 500}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("drag_and_drop", 100, 100, 200, 200, 500))


class TestFileActionRouting(unittest.TestCase):
    """Test routing of file actions."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_file_create(self):
        """Test file_create routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_create",
            {"path": "/tmp/test.txt", "content": "hello", "encoding": "utf-8"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("create_file", "/tmp/test.txt", "hello", "utf-8"))
    
    def test_file_read(self):
        """Test file_read routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_read",
            {"path": "/tmp/test.txt"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("read_file", "/tmp/test.txt", "utf-8"))
    
    def test_file_delete(self):
        """Test file_delete routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_delete",
            {"path": "/tmp/test.txt"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("delete_file", "/tmp/test.txt"))
    
    def test_file_copy(self):
        """Test file_copy routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_copy",
            {"src": "/tmp/source.txt", "dst": "/tmp/dest.txt"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("copy_file", "/tmp/source.txt", "/tmp/dest.txt"))
    
    def test_file_move(self):
        """Test file_move routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_move",
            {"src": "/tmp/old.txt", "dst": "/tmp/new.txt"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("move_file", "/tmp/old.txt", "/tmp/new.txt"))
    
    def test_file_mkdir(self):
        """Test file_mkdir routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_mkdir",
            {"path": "/tmp/newdir"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("create_directory", "/tmp/newdir"))
    
    def test_file_rmdir(self):
        """Test file_rmdir routing."""
        result = self.orchestrator.route_action_to_interface(
            "file_rmdir",
            {"path": "/tmp/olddir", "recursive": False}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("delete_directory", "/tmp/olddir", False))


class TestAppActionRouting(unittest.TestCase):
    """Test routing of application actions."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_app_launch(self):
        """Test app_launch routing."""
        result = self.orchestrator.route_action_to_interface(
            "app_launch",
            {"app_name_or_path": "notepad.exe", "args": ["/A"], "wait_time_ms": 3000}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("launch_app", "notepad.exe", ["/A"], 3000))
    
    def test_app_terminate(self):
        """Test app_terminate routing."""
        result = self.orchestrator.route_action_to_interface(
            "app_terminate",
            {"app_name_or_pid": "notepad.exe", "force": False}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("terminate_app", "notepad.exe", False))
    
    def test_app_list(self):
        """Test app_list routing."""
        result = self.orchestrator.route_action_to_interface(
            "app_list",
            {}
        )
        
        self.assertTrue(result["success"])
        self.assertIn("apps", result["data"])
        self.assertEqual(len(result["data"]["apps"]), 2)
    
    def test_app_get_active_window(self):
        """Test app_get_active_window routing."""
        result = self.orchestrator.route_action_to_interface(
            "app_get_active_window",
            {}
        )
        
        self.assertTrue(result["success"])
        self.assertIn("window_id", result["data"])
        self.assertEqual(result["data"]["title"], "Active Window")


class TestWindowActionRouting(unittest.TestCase):
    """Test routing of window actions."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_window_focus(self):
        """Test window_focus routing."""
        result = self.orchestrator.route_action_to_interface(
            "window_focus",
            {"window_id": "win123"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("focus_window", "win123"))
    
    def test_window_minimize(self):
        """Test window_minimize routing."""
        result = self.orchestrator.route_action_to_interface(
            "window_minimize",
            {"window_id": "win123"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("minimize_window", "win123"))
    
    def test_window_maximize(self):
        """Test window_maximize routing."""
        result = self.orchestrator.route_action_to_interface(
            "window_maximize",
            {"window_id": "win123"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("maximize_window", "win123"))
    
    def test_window_close(self):
        """Test window_close routing."""
        result = self.orchestrator.route_action_to_interface(
            "window_close",
            {"window_id": "win123"}
        )
        
        self.assertTrue(result["success"])
        self.assertEqual(self.mock_interface.call_log[-1], ("close_window", "win123"))


class TestErrorHandling(unittest.TestCase):
    """Test error handling in action routing."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_unknown_action_type(self):
        """Test routing unknown action type raises ValueError."""
        with self.assertRaises(ValueError) as context:
            self.orchestrator.route_action_to_interface(
                "invalid_action",
                {}
            )
        
        self.assertIn("Unknown action type", str(context.exception))
    
    def test_action_execution_failure(self):
        """Test handling of action execution failure."""
        self.mock_interface.should_fail = True
        self.mock_interface.failure_message = "Test failure"
        
        with self.assertRaises(RuntimeError):
            self.orchestrator.route_action_to_interface(
                "keyboard_send_key",
                {"key": "a"}
            )
    
    def test_parameter_validation_failure(self):
        """Test parameter validation failures."""
        with self.assertRaises(ValueError):
            self.orchestrator.route_action_to_interface(
                "mouse_click",
                {"x": 100}  # Missing 'y'
            )


class TestParameterExtraction(unittest.TestCase):
    """Test parameter extraction and default values."""
    
    def setUp(self):
        self.mock_interface = MockDesktopInterface()
        self.orchestrator = ExecutionOrchestrator(self.mock_interface)
    
    def test_optional_parameters_with_defaults(self):
        """Test that optional parameters use default values when not provided."""
        # keyboard_send_key with default duration
        result = self.orchestrator.route_action_to_interface(
            "keyboard_send_key",
            {"key": "enter"}
        )
        
        # Should use default duration of 100
        call_args = self.mock_interface.call_log[-1]
        self.assertEqual(call_args[2], 100)
    
    def test_parameter_types_preserved(self):
        """Test that parameter types are preserved."""
        result = self.orchestrator.route_action_to_interface(
            "mouse_move",
            {"x": 100, "y": 200, "speed_px_ms": 5.5}
        )
        
        # Verify types
        call_args = self.mock_interface.call_log[-1]
        self.assertIsInstance(call_args[1], int)
        self.assertIsInstance(call_args[2], int)
        self.assertIsInstance(call_args[3], float)


if __name__ == "__main__":
    unittest.main()
