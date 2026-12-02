# DesktopInterface Module

## Overview

The DesktopInterface module provides a unified, platform-agnostic interface for controlling desktop resources including keyboard, mouse, file system, and applications. It employs a plugin architecture to support multiple platforms (Windows, macOS, Linux, cloud APIs).

## Architecture

### Components

1. **DesktopInterface (Abstract Base Class)**
   - Defines the common interface for all platform implementations
   - Contains abstract methods for keyboard, mouse, file, and application operations
   - Enforces consistent operation result structures
   - Location: `desktop_interface.py`

2. **OperationResult Structures**
   - `OperationResult`: Generic result for all operations with success/failure status
   - `FileReadResult`: Specialized result for file read operations with content
   - `AppLaunchResult`: Specialized result for application launches with PID
   - `WindowInfo`: Information about a specific window
   - `AppInfo`: Information about a running application
   - Location: `operation_result.py`

3. **Plugin Registry**
   - Discovers available platform implementations at startup
   - Maps platform types to implementation classes
   - Manages plugin instance caching
   - Supports runtime plugin loading
   - Location: `plugin_registry.py`

4. **Platform Implementations**
   - **WindowsPlugin** (`windows/plugin.py`): Windows-specific implementation
   - **MacOSPlugin** (placeholder): macOS-specific implementation
   - **LinuxPlugin** (placeholder): Linux-specific implementation
   - Each implements the abstract DesktopInterface

### Information Flow

```
User Code
    |
    v
get_desktop_interface() [singleton]
    |
    v
PluginRegistry.detect_platform()
    |
    +---> WindowsPlugin.detect_platform()
    +---> MacOSPlugin.detect_platform()
    +---> LinuxPlugin.detect_platform()
    |
    v
Selected Platform Plugin Instance
    |
    v
Returns OperationResult objects
```

## Usage

### Basic Usage

```python
from src.desktop_interface import get_desktop_interface

# Get the platform-appropriate DesktopInterface
desktop = get_desktop_interface()

# Send keyboard input
result = desktop.send_key('a', duration_ms=100)
if result.success:
    print(f"Key sent successfully: {result.operation_type}")
else:
    print(f"Error: {result.error_message}")

# Move mouse
result = desktop.move_mouse(100, 200, speed_px_ms=5.0)

# Create a file
result = desktop.create_file('/path/to/file.txt', 'Hello, World!')

# Launch an application
result = desktop.launch_app('notepad.exe')
if result.success:
    print(f"Application launched with PID: {result.pid}")
```

### Keyboard Operations

```python
desktop = get_desktop_interface()

# Send single key
desktop.send_key('a')

# Send sequence of keys
desktop.send_keys(['h', 'e', 'l', 'l', 'o'], interval_ms=100)

# Send keyboard shortcut
desktop.send_shortcut(['ctrl'], 's')  # Ctrl+S
desktop.send_shortcut(['alt', 'shift'], 'tab')  # Alt+Shift+Tab
```

### Mouse Operations

```python
desktop = get_desktop_interface()

# Move mouse to coordinates
desktop.move_mouse(x=800, y=600, speed_px_ms=10.0)

# Click at position
desktop.click(x=100, y=200, button='left')
desktop.click(x=100, y=200, button='right', double_click=True)

# Drag and drop
desktop.drag_and_drop(start_x=100, start_y=100, end_x=300, end_y=300)
```

### File Operations

```python
desktop = get_desktop_interface()

# Create file (creates parent directories automatically)
desktop.create_file('/path/to/new/file.txt', 'Initial content')

# Read file
result = desktop.read_file('/path/to/file.txt')
if result.success:
    print(result.content)

# Copy file
desktop.copy_file('/path/to/src.txt', '/path/to/dst.txt')

# Move file
desktop.move_file('/path/to/old.txt', '/path/to/new.txt')

# Delete file
desktop.delete_file('/path/to/file.txt')

# Directory operations
desktop.create_directory('/path/to/new/dir')
desktop.delete_directory('/path/to/empty/dir', recursive=False)
desktop.delete_directory('/path/to/dir', recursive=True)
```

### Application Operations

```python
desktop = get_desktop_interface()

# Launch application
result = desktop.launch_app('notepad.exe', args=['myfile.txt'])
if result.success:
    print(f"App launched, PID: {result.pid}, Init time: {result.initialization_time_ms}ms")

# List running applications
apps = desktop.list_running_apps()
for app in apps:
    print(f"{app.app_name} (PID: {app.process_id})")

# Get active window
active = desktop.get_active_window()
if active:
    print(f"Active window: {active.title}")

# Window operations
desktop.minimize_window('window_id')
desktop.maximize_window('window_id')
desktop.focus_window('window_id')
desktop.close_window('window_id')
```

## Platform Detection

The system automatically detects the current platform at startup:

```python
from src.desktop_interface import PluginRegistry

registry = PluginRegistry()
detected = registry.detect_platform()
print(f"Detected platform: {detected}")

capabilities = registry.get_platform_capabilities()
print(f"Keyboard support: {capabilities.keyboard_supported}")
print(f"Mouse support: {capabilities.mouse_supported}")
```

## Error Handling

All operations return structured result objects with consistent error handling:

```python
result = desktop.read_file('/nonexistent/file.txt')

if not result.success:
    print(f"Error code: {result.error_code}")
    print(f"Error message: {result.error_message}")
    print(f"Context: {result.context}")
```

Common error codes:
- `FILE_NOT_FOUND`: File or directory does not exist
- `PERMISSION_DENIED`: Insufficient permissions for operation
- `FILE_OPERATION_ERROR`: Generic file operation failure
- `KEYBOARD_ERROR`: Keyboard input operation failed
- `MOUSE_ERROR`: Mouse operation failed
- `APP_OPERATION_ERROR`: Application management operation failed
- `WINDOW_OPERATION_ERROR`: Window operation failed

## Testing

Run the comprehensive unit test suite:

```bash
pytest tests/test_desktop_interface.py -v
```

Test coverage includes:
- Abstract base class enforcement
- Plugin registry functionality
- Platform detection
- Plugin instance caching
- All Windows plugin operations
- Operation result structures
- Singleton pattern verification

## Implementation Details

### Abstract Methods

The DesktopInterface defines these abstract methods that all platform plugins must implement:

**Keyboard Operations:**
- `send_key(key, duration_ms)`: Send single key press
- `send_keys(keys, interval_ms)`: Send sequence of keys
- `send_shortcut(modifiers, key)`: Send keyboard shortcut

**Mouse Operations:**
- `move_mouse(x, y, speed_px_ms)`: Move cursor
- `click(x, y, button, double_click)`: Click mouse button
- `drag_and_drop(start_x, start_y, end_x, end_y)`: Drag and drop

**File Operations:**
- `create_file(path, content, encoding)`: Create file with content
- `delete_file(path)`: Delete file
- `read_file(path, encoding)`: Read file contents
- `copy_file(src, dst)`: Copy file
- `move_file(src, dst)`: Move file
- `delete_directory(path, recursive)`: Delete directory
- `create_directory(path)`: Create directory

**Application Operations:**
- `launch_app(app_name_or_path, args, wait_time_ms)`: Launch application
- `terminate_app(app_name_or_pid, force)`: Terminate application
- `list_running_apps()`: List running applications
- `get_active_window()`: Get active window info
- `get_window_by_name(window_title)`: Find window by name
- `minimize_window(window_id)`: Minimize window
- `maximize_window(window_id)`: Maximize window
- `focus_window(window_id)`: Focus window
- `close_window(window_id)`: Close window

**Platform Detection:**
- `detect_platform()`: Detect if platform available
- `get_capabilities()`: Get platform capabilities

### Plugin Architecture

Plugins are discovered automatically:

1. **Discovery Phase**: `PluginRegistry._discover_plugins()` attempts to import platform-specific plugins
2. **Detection Phase**: `PluginRegistry.detect_platform()` calls each plugin's `detect_platform()` method
3. **Instantiation Phase**: `PluginRegistry.get_plugin_instance()` creates and caches plugin instances
4. **Routing Phase**: Operations are delegated to the detected platform plugin

### Windows Plugin Implementation

The Windows plugin (`WindowsPlugin`) provides:
- Platform detection via `platform.system()` check
- File operations using standard Python libraries (os, shutil)
- Application management via subprocess
- Keyboard/mouse operations stubs (ready for integration with pyautogui or similar)
- Window management stubs (ready for Windows API integration)

## Requirements Mapping

This implementation satisfies requirements:
- **REQ-11.1**: Integration_Manager SHALL support plugins for different Target Systems ✓
- **REQ-11.2**: Integration_Manager SHALL detect available Target Systems and their capabilities at startup ✓
- **REQ-11.3**: WHEN a Task targets a specific platform, THE Agent SHALL route to the appropriate integration ✓
- **REQ-11.6**: Initial implementation targets Windows; plugin architecture enables future macOS, Linux, cloud API integrations ✓

## Future Enhancements

### Windows Plugin Enhancements
- Integrate with `pyautogui` or `pynput` for advanced keyboard/mouse control
- Use Windows API for window management (via `ctypes` or PyWin32)
- Implement process enumeration with detailed app information

### macOS Plugin
- Implement keyboard/mouse operations using PyObjC
- Window management via Cocoa APIs
- Application management via LaunchServices

### Linux Plugin
- Keyboard/mouse operations via X11 or Wayland APIs
- Window management via X Window System
- Application management via process enumeration

### Cloud API Integrations
- AWS Systems Manager Session Manager
- Azure VM management APIs
- SSH-based remote execution
- Container orchestration APIs

## Troubleshooting

### Platform Not Detected
```python
from src.desktop_interface import PluginRegistry

registry = PluginRegistry()
print("Registered plugins:", registry.list_registered_plugins())
print("Available plugins:", registry.list_available_plugins())
```

### Plugin Instantiation Failure
```python
try:
    desktop = get_desktop_interface()
except RuntimeError as e:
    print(f"Failed to initialize: {e}")
```

### Operation Failures
All operations return result objects with error details:
```python
result = desktop.send_key('invalid_key')
if not result.success:
    print(f"Operation failed: {result.error_code} - {result.error_message}")
```

## API Reference

See `desktop_interface.py` for complete API documentation with docstrings for all abstract methods.

## License

Part of the Desktop Automation Agent project.
