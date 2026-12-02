"""Plugin registry system for platform-specific DesktopInterface implementations."""

from dataclasses import dataclass, field
from typing import Dict, Optional, Type, List, Any
import logging
import platform
import importlib
import sys
from abc import ABC, abstractmethod


logger = logging.getLogger(__name__)


@dataclass
class PlatformCapabilities:
    """
    Describes the capabilities of a platform implementation.
    
    Attributes:
        platform_name: Name of the platform (e.g., 'Windows', 'macOS', 'Linux')
        keyboard_supported: Whether keyboard operations are supported
        mouse_supported: Whether mouse operations are supported
        file_operations_supported: Whether file operations are supported
        app_management_supported: Whether application management is supported
        supported_features: Dict of feature names to availability status
        min_version: Minimum OS version required
        required_libraries: List of required libraries/dependencies
        available: Whether this platform is available on the current system
    """
    platform_name: str
    keyboard_supported: bool = True
    mouse_supported: bool = True
    file_operations_supported: bool = True
    app_management_supported: bool = True
    supported_features: Dict[str, bool] = field(default_factory=dict)
    min_version: Optional[str] = None
    required_libraries: List[str] = field(default_factory=list)
    available: bool = False


class PlatformPlugin(ABC):
    """Abstract base class for platform-specific implementations."""
    
    @staticmethod
    @abstractmethod
    def detect_platform() -> Optional[PlatformCapabilities]:
        """
        Detect if this plugin is available on the current system.
        
        Returns:
            PlatformCapabilities if platform is available, None otherwise.
        """
        pass
    
    @abstractmethod
    def get_capabilities(self) -> PlatformCapabilities:
        """Get the capabilities of this platform implementation."""
        pass


class PluginRegistry:
    """
    Registry for platform-specific DesktopInterface plugins.
    
    The registry discovers available platform implementations at startup,
    maps platform types to implementation classes, and supports runtime
    plugin loading and caching.
    """
    
    def __init__(self):
        """Initialize the plugin registry."""
        self._plugins: Dict[str, Type[PlatformPlugin]] = {}
        self._instances: Dict[str, Any] = {}
        self._detected_platform: Optional[str] = None
        self._platform_capabilities: Optional[PlatformCapabilities] = None
    
    def register_plugin(self, platform_name: str, plugin_class: Type[PlatformPlugin]) -> None:
        """
        Register a platform plugin.
        
        Args:
            platform_name: Name of the platform (e.g., 'Windows', 'macOS', 'Linux')
            plugin_class: The plugin class to register
        """
        self._plugins[platform_name] = plugin_class
        logger.info(f"Registered plugin for platform: {platform_name}")
    
    def detect_platform(self) -> Optional[str]:
        """
        Detect the current platform and find a matching plugin.
        
        Returns:
            Name of the detected platform, or None if no suitable plugin found
        """
        if self._detected_platform is not None:
            return self._detected_platform
        
        # Discover plugins automatically
        self._discover_plugins()
        
        # Try to detect available platform
        for platform_name, plugin_class in self._plugins.items():
            try:
                capabilities = plugin_class.detect_platform()
                if capabilities and capabilities.available:
                    self._detected_platform = platform_name
                    self._platform_capabilities = capabilities
                    logger.info(f"Detected platform: {platform_name}")
                    return platform_name
            except Exception as e:
                logger.debug(f"Failed to detect platform {platform_name}: {e}")
        
        logger.warning("No suitable platform plugin detected")
        return None
    
    def get_platform_capabilities(self) -> Optional[PlatformCapabilities]:
        """
        Get capabilities of the detected platform.
        
        Returns:
            PlatformCapabilities of the detected platform, or None if not detected
        """
        if self._platform_capabilities is None:
            self.detect_platform()
        return self._platform_capabilities
    
    def get_plugin_instance(self, platform_name: Optional[str] = None) -> Any:
        """
        Get or create an instance of a platform plugin.
        
        Args:
            platform_name: Name of the platform. If None, uses detected platform.
        
        Returns:
            Instance of the platform plugin, or None if not found
        
        Raises:
            ValueError: If platform not found or not available
        """
        if platform_name is None:
            platform_name = self.detect_platform()
            if platform_name is None:
                raise ValueError("No suitable platform plugin detected")
        
        # Return cached instance if available
        if platform_name in self._instances:
            return self._instances[platform_name]
        
        # Create new instance
        if platform_name not in self._plugins:
            raise ValueError(f"Platform plugin not registered: {platform_name}")
        
        try:
            plugin_class = self._plugins[platform_name]
            instance = plugin_class()
            self._instances[platform_name] = instance
            logger.info(f"Created plugin instance for platform: {platform_name}")
            return instance
        except Exception as e:
            logger.error(f"Failed to instantiate plugin for {platform_name}: {e}")
            raise
    
    def _discover_plugins(self) -> None:
        """Discover available platform plugins by trying to import them."""
        # Attempt to import platform-specific plugins
        plugin_modules = {
            'Windows': 'src.desktop_interface.windows.plugin',
            'Darwin': 'src.desktop_interface.macos.plugin',
            'Linux': 'src.desktop_interface.linux.plugin',
        }
        
        system = platform.system()
        
        # Map system names to our plugin names
        system_to_plugin = {
            'Windows': 'Windows',
            'Darwin': 'Darwin',  # macOS
            'Linux': 'Linux',
        }
        
        # Try to load Windows plugin (always available)
        try:
            from src.desktop_interface.windows.plugin import WindowsPlugin
            self.register_plugin('Windows', WindowsPlugin)
        except ImportError as e:
            logger.debug(f"Could not import Windows plugin: {e}")
        
        # Try to load platform-specific plugins if not on Windows
        if system == 'Darwin':
            try:
                from src.desktop_interface.macos.plugin import MacOSPlugin
                self.register_plugin('macOS', MacOSPlugin)
            except ImportError as e:
                logger.debug(f"Could not import macOS plugin: {e}")
        elif system == 'Linux':
            try:
                from src.desktop_interface.linux.plugin import LinuxPlugin
                self.register_plugin('Linux', LinuxPlugin)
            except ImportError as e:
                logger.debug(f"Could not import Linux plugin: {e}")
    
    def list_registered_plugins(self) -> List[str]:
        """Get list of registered platform plugins."""
        return list(self._plugins.keys())
    
    def list_available_plugins(self) -> List[str]:
        """Get list of plugins that are available on the current system."""
        available = []
        for platform_name, plugin_class in self._plugins.items():
            try:
                capabilities = plugin_class.detect_platform()
                if capabilities and capabilities.available:
                    available.append(platform_name)
            except Exception:
                pass
        return available
