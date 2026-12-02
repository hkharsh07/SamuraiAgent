"""DesktopInterface module for low-level desktop control primitives."""

from .desktop_interface import (
    DesktopInterface,
    get_desktop_interface,
    reset_desktop_interface,
)
from .operation_result import (
    OperationResult,
    FileReadResult,
    AppLaunchResult,
    WindowInfo,
    AppInfo,
)
from .plugin_registry import PluginRegistry, PlatformCapabilities

__all__ = [
    "DesktopInterface",
    "get_desktop_interface",
    "reset_desktop_interface",
    "OperationResult",
    "FileReadResult",
    "AppLaunchResult",
    "WindowInfo",
    "AppInfo",
    "PluginRegistry",
    "PlatformCapabilities",
]
