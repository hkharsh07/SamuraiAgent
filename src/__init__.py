"""Desktop Automation Agent source package."""

from .desktop_interface import (
    DesktopInterface,
    OperationResult,
    PluginRegistry,
    PlatformCapabilities,
    get_desktop_interface,
    reset_desktop_interface,
)

__all__ = [
    "DesktopInterface",
    "OperationResult",
    "PluginRegistry",
    "PlatformCapabilities",
    "get_desktop_interface",
    "reset_desktop_interface",
]
