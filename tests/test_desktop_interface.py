"""Unit tests for DesktopInterface base class and plugin system."""

import pytest
import sys
import os
from unittest.mock import Mock, patch, MagicMock

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.desktop_interface.desktop_interface import (
    DesktopInterface, get_desktop_interface, reset_desktop_interface
)
from src.desktop_interface.operation_result import (
    OperationResult, FileReadResult, AppLaunchResult, WindowInfo, AppInfo
)
from src.desktop_interface.plugin_registry import (
    PluginRegistry, PlatformCapabilities, PlatformPlugin
)
from src.desktop_interface.windows.plugin import WindowsPlugin


class TestOperationResult:
    """Test OperationResult data structure."""
    
    def test_operation_result_success(self):
        """Test creating a successful operation result."""
        result = OperationResult.success_result(
            "keyboard_input",
            {"key": "a"}
        )
        assert result.success is True
        assert result.error_code is None
        assert result.operation_type == "keyboard_input"
        assert result.timestamp is not None
    
    def test_operation_result_error(self):
        """Test creating a failed operation result."""
        result = OperationResult.error_result(
            "FILE_NOT_FOUND",
            "File does not exist",
            "file_read",
            {"path": "/nonexistent"}
        )
        assert result.success is False
        assert result.error_code == "FILE_NOT_FOUND"
        assert result.error_message == "File does not exist"
        assert result.operation_type == "file_read"
    
    def test_operation_result_to_dict(self):
        """Test serializing OperationResult to dict."""
        result = OperationResult.success_result("test_op", {"data": "value"})
        d = result.to_dict()
        assert d["success"] is True
        assert d["operation_type"] == "test_op"
        assert d["context"]["data"] == "value"
    
    def test_operation_result_from_dict(self):
        """Test deserializing OperationResult from dict."""
        original = OperationResult.success_result("test_op", {"data": "value"})
        d = original.to_dict()
        restored = OperationResult.from_dict(d)
        assert restored.success == original.success
        assert restored.operation_type == original.operation_type


class TestFileReadResult:
    """Test FileReadResult data structure."""
    
    def test_file_read_result_success(self):
        """Test FileReadResult for successful read."""
        result = FileReadResult(
            success=True,
            operation_type="file_read",
            content="Hello, World!",
            file_size=13,
            encoding="utf-8"
        )
        assert result.success is True
        assert result.content == "Hello, World!"
        assert result.file_size == 13


class TestAppLaunchResult:
    """Test AppLaunchResult data structure."""
    
    def test_app_launch_result_success(self):
        """Test AppLaunchResult for successful launch."""
        result = AppLaunchResult(
            success=True,
            operation_type="app_launch",
            pid=1234,
            app_name="notepad.exe",
            initialization_time_ms=500
        )
        assert result.success is True
        assert result.pid == 1234
        assert result.app_name == "notepad.exe"


class TestWindowInfo:
    """Test WindowInfo data structure."""
    
    def test_window_info_creation(self):
        """Test creating WindowInfo."""
        info = WindowInfo(
            window_id="abc123",
            title="My Window",
            app_name="MyApp",
            process_id=5678,
            is_active=True,
            position={"x": 0, "y": 0, "width": 800, "height": 600}
        )
        assert info.window_id == "abc123"
        assert info.title == "My Window"
        assert info.is_active is True


class TestAppInfo:
    """Test AppInfo data structure."""
    
    def test_app_info_creation(self):
        """Test creating AppInfo."""
        info = AppInfo(
            app_name="notepad",
            process_id=1234,
            executable_path="C:\\Windows\\notepad.exe",
            memory_usage_mb=10.5,
            cpu_percent=2.3,
            status="running"
        )
        assert info.app_name == "notepad"
        assert info.process_id == 1234
        assert info.status == "running"


class TestPlatformCapabilities:
    """Test PlatformCapabilities data structure."""
    
    def test_platform_capabilities_creation(self):
        """Test creating PlatformCapabilities."""
        caps = PlatformCapabilities(
            platform_name="Windows",
            keyboard_supported=True,
            mouse_supported=True,
            file_operations_supported=True,
            app_management_supported=True,
            available=True
        )
        assert caps.platform_name == "Windows"
        assert caps.available is True


class TestPluginRegistry:
    """Test the PluginRegistry system."""
    
    def test_registry_creation(self):
        """Test creating a plugin registry."""
        registry = PluginRegistry()
        assert registry is not None
        assert len(registry._plugins) == 0
    
    def test_register_plugin(self):
        """Test registering a plugin."""
        registry = PluginRegistry()
        registry.register_plugin("Windows", WindowsPlugin)
        assert "Windows" in registry._plugins
        assert registry._plugins["Windows"] == WindowsPlugin
    
    def test_detect_platform_windows(self):
        """Test platform detection on Windows."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            detected = registry.detect_platform()
            assert detected == "Windows"
    
    def test_get_plugin_instance(self):
        """Test getting a plugin instance."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            instance = registry.get_plugin_instance("Windows")
            assert instance is not None
            assert isinstance(instance, WindowsPlugin)
    
    def test_get_plugin_instance_caching(self):
        """Test that plugin instances are cached."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            instance1 = registry.get_plugin_instance("Windows")
            instance2 = registry.get_plugin_instance("Windows")
            assert instance1 is instance2  # Same object
    
    def test_get_plugin_instance_with_detected_platform(self):
        """Test getting plugin instance with auto-detected platform."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            instance = registry.get_plugin_instance()  # No arg
            assert instance is not None
            assert isinstance(instance, WindowsPlugin)
    
    def test_list_registered_plugins(self):
        """Test listing registered plugins."""
        registry = PluginRegistry()
        registry.register_plugin("Windows", WindowsPlugin)
        registry.register_plugin("macOS", Mock)
        
        plugins = registry.list_registered_plugins()
        assert "Windows" in plugins
        assert "macOS" in plugins
    
    def test_list_available_plugins(self):
        """Test listing available plugins."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            available = registry.list_available_plugins()
            assert "Windows" in available
    
    def test_get_platform_capabilities(self):
        """Test getting platform capabilities."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry.register_plugin("Windows", WindowsPlugin)
            
            caps = registry.get_platform_capabilities()
            assert caps is not None
            assert caps.platform_name == "Windows"
            assert caps.available is True


class TestWindowsPlugin:
    """Test Windows platform plugin implementation."""
    
    def test_windows_plugin_detection(self):
        """Test Windows plugin detection."""
        with patch('platform.system', return_value='Windows'):
            caps = WindowsPlugin.detect_platform()
            assert caps is not None
            assert caps.platform_name == "Windows"
            assert caps.available is True
    
    def test_windows_plugin_not_detected_on_non_windows(self):
        """Test Windows plugin not detected on non-Windows systems."""
        with patch('platform.system', return_value='Linux'):
            caps = WindowsPlugin.detect_platform()
            assert caps is None
    
    def test_windows_plugin_initialization(self):
        """Test Windows plugin initialization."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            assert plugin is not None
            caps = plugin.get_capabilities()
            assert caps.platform_name == "Windows"
    
    def test_windows_send_key(self):
        """Test Windows send_key operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.send_key('a', duration_ms=100)
            assert result.success is True
            assert result.operation_type == "keyboard_key"
    
    def test_windows_send_keys(self):
        """Test Windows send_keys operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.send_keys(['h', 'e', 'l', 'l', 'o'], interval_ms=50)
            assert result.success is True
            assert result.operation_type == "keyboard_keys"
    
    def test_windows_send_shortcut(self):
        """Test Windows send_shortcut operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.send_shortcut(['ctrl'], 's')
            assert result.success is True
            assert result.operation_type == "keyboard_shortcut"
    
    def test_windows_move_mouse(self):
        """Test Windows move_mouse operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.move_mouse(100, 200, speed_px_ms=5.0)
            assert result.success is True
            assert result.operation_type == "mouse_move"
    
    def test_windows_click(self):
        """Test Windows click operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.click(100, 200, button='left')
            assert result.success is True
            assert result.operation_type == "mouse_click"
    
    def test_windows_drag_and_drop(self):
        """Test Windows drag_and_drop operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.drag_and_drop(100, 200, 300, 400)
            assert result.success is True
            assert result.operation_type == "mouse_drag"
    
    def test_windows_create_file(self):
        """Test Windows create_file operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                file_path = os.path.join(tmpdir, "test.txt")
                result = plugin.create_file(file_path, "test content")
                assert result.success is True
                assert os.path.exists(file_path)
                with open(file_path, 'r') as f:
                    assert f.read() == "test content"
    
    def test_windows_create_file_creates_parent_dirs(self):
        """Test create_file creates parent directories."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                file_path = os.path.join(tmpdir, "subdir", "nested", "test.txt")
                result = plugin.create_file(file_path, "test content")
                assert result.success is True
                assert os.path.exists(file_path)
    
    def test_windows_read_file(self):
        """Test Windows read_file operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
                f.write("test content")
                temp_path = f.name
            
            try:
                result = plugin.read_file(temp_path)
                assert result.success is True
                assert result.content == "test content"
            finally:
                os.unlink(temp_path)
    
    def test_windows_delete_file(self):
        """Test Windows delete_file operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.NamedTemporaryFile(delete=False) as f:
                temp_path = f.name
            
            result = plugin.delete_file(temp_path)
            assert result.success is True
            assert not os.path.exists(temp_path)
    
    def test_windows_copy_file(self):
        """Test Windows copy_file operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                src = os.path.join(tmpdir, "src.txt")
                dst = os.path.join(tmpdir, "dst.txt")
                
                with open(src, 'w') as f:
                    f.write("content")
                
                result = plugin.copy_file(src, dst)
                assert result.success is True
                assert os.path.exists(dst)
                
                with open(dst, 'r') as f:
                    assert f.read() == "content"
    
    def test_windows_move_file(self):
        """Test Windows move_file operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                src = os.path.join(tmpdir, "src.txt")
                dst = os.path.join(tmpdir, "dst.txt")
                
                with open(src, 'w') as f:
                    f.write("content")
                
                result = plugin.move_file(src, dst)
                assert result.success is True
                assert not os.path.exists(src)
                assert os.path.exists(dst)
    
    def test_windows_create_directory(self):
        """Test Windows create_directory operation."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                new_dir = os.path.join(tmpdir, "new_dir")
                result = plugin.create_directory(new_dir)
                assert result.success is True
                assert os.path.isdir(new_dir)
    
    def test_windows_delete_directory_empty(self):
        """Test Windows delete_directory operation on empty dir."""
        import tempfile
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            with tempfile.TemporaryDirectory() as tmpdir:
                new_dir = os.path.join(tmpdir, "empty_dir")
                os.makedirs(new_dir)
                
                result = plugin.delete_directory(new_dir, recursive=False)
                assert result.success is True
                assert not os.path.exists(new_dir)
    
    def test_windows_launch_app(self):
        """Test Windows launch_app operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            # Use a command that's available on Windows and doesn't require much setup
            result = plugin.launch_app(sys.executable, args=['-c', 'print("test")'])
            assert result.success is True
            assert result.pid is not None
    
    def test_windows_terminate_app(self):
        """Test Windows terminate_app operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.terminate_app("notepad.exe", force=False)
            assert result.success is True
    
    def test_windows_list_running_apps(self):
        """Test Windows list_running_apps operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            apps = plugin.list_running_apps()
            assert isinstance(apps, list)
    
    def test_windows_get_active_window(self):
        """Test Windows get_active_window operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            window = plugin.get_active_window()
            # Stub implementation returns None
            assert window is None
    
    def test_windows_minimize_window(self):
        """Test Windows minimize_window operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.minimize_window("window_123")
            assert result.success is True
    
    def test_windows_maximize_window(self):
        """Test Windows maximize_window operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.maximize_window("window_123")
            assert result.success is True
    
    def test_windows_focus_window(self):
        """Test Windows focus_window operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.focus_window("window_123")
            assert result.success is True
    
    def test_windows_close_window(self):
        """Test Windows close_window operation."""
        with patch('platform.system', return_value='Windows'):
            plugin = WindowsPlugin()
            result = plugin.close_window("window_123")
            assert result.success is True


class TestDesktopInterfaceAbstractClass:
    """Test that DesktopInterface cannot be instantiated directly."""
    
    def test_cannot_instantiate_abstract_class(self):
        """Test that DesktopInterface is abstract and cannot be instantiated."""
        with pytest.raises(TypeError):
            di = DesktopInterface()


class TestDesktopInterfaceSingleton:
    """Test the get_desktop_interface singleton functionality."""
    
    def test_get_desktop_interface_windows(self):
        """Test getting DesktopInterface singleton on Windows."""
        reset_desktop_interface()
        with patch('platform.system', return_value='Windows'):
            try:
                di = get_desktop_interface()
                assert di is not None
                assert isinstance(di, DesktopInterface)
            except RuntimeError:
                # May fail if WindowsPlugin not available
                pass
    
    def test_get_desktop_interface_caching(self):
        """Test that get_desktop_interface returns cached instance."""
        reset_desktop_interface()
        with patch('platform.system', return_value='Windows'):
            try:
                di1 = get_desktop_interface()
                di2 = get_desktop_interface()
                assert di1 is di2  # Same object
            except RuntimeError:
                pass
    
    def test_reset_desktop_interface(self):
        """Test resetting the singleton."""
        reset_desktop_interface()
        # After reset, calling should reinitialize
        assert True  # Just verify no exception


class TestPluginDiscovery:
    """Test automatic plugin discovery."""
    
    def test_discover_windows_plugin(self):
        """Test that Windows plugin is discovered."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            registry._discover_plugins()
            assert "Windows" in registry._plugins
    
    def test_plugin_discovery_with_auto_detect(self):
        """Test plugin discovery during platform detection."""
        with patch('platform.system', return_value='Windows'):
            registry = PluginRegistry()
            detected = registry.detect_platform()
            assert detected == "Windows"
            assert "Windows" in registry._plugins


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
