"""
Abstract base class for DesktopInterface.

The DesktopInterface provides a common interface for all platform implementations,
defining abstract methods for keyboard, mouse, file, and application operations.
"""

from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
import logging
import time

from .operation_result import (
    OperationResult, FileReadResult, AppLaunchResult, WindowInfo, AppInfo
)


logger = logging.getLogger(__name__)


class DesktopInterface(ABC):
    """
    Abstract base class for desktop control primitives.
    
    Provides a common interface for keyboard, mouse, file, and application operations.
    Platform-specific implementations (Windows, macOS, Linux) inherit from this class
    and implement platform-specific details.
    
    All operations return structured OperationResult objects for consistent error handling.
    """
    
    # ==================== Keyboard Operations ====================
    
    @abstractmethod
    def send_key(self, key: str, duration_ms: int = 100) -> OperationResult:
        """
        Send a single keyboard key press.
        
        Args:
            key: Key name (e.g., 'a', 'return', 'shift', 'ctrl')
            duration_ms: How long to hold the key (milliseconds)
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def send_keys(self, keys: List[str], interval_ms: int = 50) -> OperationResult:
        """
        Send a sequence of keyboard keys with configurable interval between them.
        
        Args:
            keys: List of key names to send
            interval_ms: Milliseconds to wait between keystrokes
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    def type_text(self, text: str, interval_ms: int = 50) -> OperationResult:
        """Type a string by sending each character as a key.
        
        Platform implementations may override this with a native "write"
        primitive (which handles layout and punctuation more faithfully).
        The default implementation keeps every plugin functional.
        
        Args:
            text: Text to type
            interval_ms: Milliseconds to wait between keystrokes
        
        Returns:
            OperationResult with success/failure status
        """
        return self.send_keys(list(text), interval_ms)
    
    @abstractmethod
    def send_shortcut(self, modifiers: List[str], key: str) -> OperationResult:
        """
        Send a keyboard shortcut (e.g., Ctrl+S, Alt+Tab).
        
        Args:
            modifiers: List of modifier keys (e.g., ['ctrl'], ['alt', 'shift'])
            key: The main key to press with modifiers
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    # ==================== Mouse Operations ====================
    
    @abstractmethod
    def move_mouse(self, x: int, y: int, speed_px_ms: float = 10.0) -> OperationResult:
        """
        Move the mouse pointer to specified screen coordinates.
        
        Args:
            x: X coordinate on screen
            y: Y coordinate on screen
            speed_px_ms: Movement speed in pixels per millisecond
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def click(self, x: int, y: int, button: str = 'left', 
              double_click: bool = False) -> OperationResult:
        """
        Click at specified coordinates.
        
        Args:
            x: X coordinate on screen
            y: Y coordinate on screen
            button: Which button to click ('left', 'right', 'middle')
            double_click: Whether to double-click instead of single-click
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def drag_and_drop(self, start_x: int, start_y: int, 
                      end_x: int, end_y: int, duration_ms: int = 500) -> OperationResult:
        """
        Perform a drag-and-drop operation from start coordinates to end coordinates.
        
        Args:
            start_x: Starting X coordinate
            start_y: Starting Y coordinate
            end_x: Ending X coordinate
            end_y: Ending Y coordinate
            duration_ms: Duration of drag operation in milliseconds
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    # ==================== File Operations ====================
    
    @abstractmethod
    def create_file(self, path: str, content: str = "", encoding: str = "utf-8") -> OperationResult:
        """
        Create a new file with optional content.
        
        Creates parent directories as needed (REQ-5.4).
        
        Args:
            path: Path to the file to create
            content: Optional initial content for the file
            encoding: File encoding (default: utf-8)
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def delete_file(self, path: str) -> OperationResult:
        """
        Delete a file.
        
        Args:
            path: Path to the file to delete
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def read_file(self, path: str, encoding: str = "utf-8") -> FileReadResult:
        """
        Read file contents.
        
        Args:
            path: Path to the file to read
            encoding: File encoding (default: utf-8)
        
        Returns:
            FileReadResult with content and metadata
        """
        pass
    
    @abstractmethod
    def copy_file(self, src: str, dst: str) -> OperationResult:
        """
        Copy a file from source to destination.
        
        Args:
            src: Source file path
            dst: Destination file path
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def move_file(self, src: str, dst: str) -> OperationResult:
        """
        Move a file from source to destination.
        
        Args:
            src: Source file path
            dst: Destination file path
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def delete_directory(self, path: str, recursive: bool = False) -> OperationResult:
        """
        Delete a directory.
        
        Args:
            path: Path to the directory to delete
            recursive: If True, delete recursively; if False, only delete if empty
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def create_directory(self, path: str) -> OperationResult:
        """
        Create a directory and parent directories as needed.
        
        Args:
            path: Path to the directory to create
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    # ==================== Application Operations ====================
    
    @abstractmethod
    def launch_app(self, app_name_or_path: str, 
                   args: Optional[List[str]] = None,
                   wait_time_ms: int = 3000) -> AppLaunchResult:
        """
        Launch an application by name or full path.
        
        Waits for initialization before returning (REQ-6.4).
        
        Args:
            app_name_or_path: Application name or full executable path
            args: Optional list of command-line arguments
            wait_time_ms: Time to wait for initialization (milliseconds)
        
        Returns:
            AppLaunchResult with PID and status
        """
        pass
    
    @abstractmethod
    def terminate_app(self, app_name_or_pid: str, force: bool = False) -> OperationResult:
        """
        Terminate a running application gracefully or forcefully.
        
        Args:
            app_name_or_pid: Application name or process ID
            force: If True, force kill; if False, graceful shutdown
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def list_running_apps(self) -> List[AppInfo]:
        """
        List all currently running applications.
        
        Returns:
            List of AppInfo objects for running applications
        """
        pass
    
    @abstractmethod
    def get_active_window(self) -> Optional[WindowInfo]:
        """
        Get information about the currently active/focused window.
        
        Returns:
            WindowInfo object for the active window, or None if unavailable
        """
        pass
    
    @abstractmethod
    def get_window_by_name(self, window_title: str) -> Optional[WindowInfo]:
        """
        Find a window by its title/name.
        
        Args:
            window_title: Window title to search for (can be partial match)
        
        Returns:
            WindowInfo object if found, None otherwise
        """
        pass
    
    @abstractmethod
    def minimize_window(self, window_id: str) -> OperationResult:
        """
        Minimize a window.
        
        Args:
            window_id: ID of the window to minimize
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def maximize_window(self, window_id: str) -> OperationResult:
        """
        Maximize a window.
        
        Args:
            window_id: ID of the window to maximize
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def focus_window(self, window_id: str) -> OperationResult:
        """
        Focus/activate a window.
        
        Args:
            window_id: ID of the window to focus
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    @abstractmethod
    def close_window(self, window_id: str) -> OperationResult:
        """
        Close a window.
        
        Args:
            window_id: ID of the window to close
        
        Returns:
            OperationResult with success/failure status
        """
        pass
    
    # ==================== Platform Detection ====================
    
    @staticmethod
    @abstractmethod
    def detect_platform() -> Optional['PlatformCapabilities']:
        """
        Detect if this platform implementation is available on the current system.
        
        Returns:
            PlatformCapabilities if platform is available, None otherwise
        """
        pass
    
    def get_capabilities(self) -> 'PlatformCapabilities':
        """
        Get the capabilities of this platform implementation.
        
        Returns:
            PlatformCapabilities object describing supported features
        """
        from .plugin_registry import PlatformCapabilities
        return PlatformCapabilities(
            platform_name="Unknown",
            available=False
        )


# Singleton instance cache
_desktop_interface_instance: Optional[DesktopInterface] = None


def get_desktop_interface() -> DesktopInterface:
    """
    Get or create the DesktopInterface singleton instance.
    
    Performs platform detection at startup and initializes the appropriate
    platform-specific implementation.
    
    Returns:
        DesktopInterface instance for the current platform
    
    Raises:
        RuntimeError: If no suitable platform plugin is available
    """
    global _desktop_interface_instance
    
    if _desktop_interface_instance is not None:
        return _desktop_interface_instance
    
    from .plugin_registry import PluginRegistry
    
    registry = PluginRegistry()
    detected_platform = registry.detect_platform()
    
    if detected_platform is None:
        raise RuntimeError("No suitable platform plugin detected for DesktopInterface")
    
    try:
        _desktop_interface_instance = registry.get_plugin_instance(detected_platform)
        logger.info(f"Initialized DesktopInterface for platform: {detected_platform}")
        return _desktop_interface_instance
    except Exception as e:
        logger.error(f"Failed to initialize DesktopInterface: {e}")
        raise RuntimeError(f"Failed to initialize DesktopInterface: {e}")


def reset_desktop_interface() -> None:
    """Reset the DesktopInterface singleton (useful for testing)."""
    global _desktop_interface_instance
    _desktop_interface_instance = None
