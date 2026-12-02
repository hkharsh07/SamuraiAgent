"""Translate planner action vocabulary into executor action vocabulary.

The task decomposer speaks in broad categories (``keyboard``, ``mouse``,
``file_op``, ``app_launch``), while the orchestration layer expects concrete,
namespaced actions (``keyboard_send_keys``, ``file_create``, ...).  Keeping
the translation in one place means the planner can stay readable and the
executor can keep a single, explicit routing table.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple


_CANONICAL_PREFIXES = ("keyboard_", "mouse_", "file_", "app_", "window_")

_FILE_OPERATIONS = {
    "create": "file_create",
    "write": "file_create",
    "new": "file_create",
    "read": "file_read",
    "delete": "file_delete",
    "remove": "file_delete",
}


def normalize_action(action: str, parameters: Dict[str, Any] | None) -> Tuple[str, Dict[str, Any]]:
    """Return ``(canonical_action, canonical_parameters)``.

    Raises:
        ValueError: if the action cannot be mapped, or required parameters
            are missing.  Failing here is intentional: an unsupported action
            must not be reported to the user as a success.
    """

    params: Dict[str, Any] = dict(parameters or {})

    # Already concrete actions.  Planner aliases are handled first below
    # because they use broader names (file_op, app_launch, ...) and shorter
    # parameter names.
    planner_aliases = {"app_launch", "app_close", "file_op", "wait"}
    if action not in planner_aliases and action.startswith(_CANONICAL_PREFIXES):
        return action, params

    if action == "keyboard":
        text = params.get("text")
        keys = params.get("keys")
        key = params.get("key")

        if key and text in (None, ""):
            return "keyboard_send_key", {
                "key": str(key),
                "duration_ms": params.get("duration_ms", 100),
            }

        if text not in (None, ""):
            return "keyboard_type_text", {"text": str(text)}

        if keys:
            keys = list(keys)
            if len(keys) > 1:
                return "keyboard_shortcut", {
                    "modifiers": keys[:-1],
                    "key": keys[-1],
                }
            return "keyboard_send_key", {"key": keys[0]}

        raise ValueError("keyboard action requires a 'text' or 'keys' parameter")

    if action == "mouse":
        mouse_action = str(params.get("action", "click")).lower()

        if mouse_action in {"click", "double_click", "move"}:
            x, y = params.get("x"), params.get("y")
            if x is None or y is None:
                raise ValueError(
                    f"mouse {mouse_action} requires 'x' and 'y' coordinates"
                )
            if mouse_action == "move":
                return "mouse_move", {
                    "x": x,
                    "y": y,
                    "speed_px_ms": params.get("speed_px_ms", 10.0),
                }
            return "mouse_click", {
                "x": x,
                "y": y,
                "button": params.get("button", "left"),
                "double_click": mouse_action == "double_click",
            }

        if mouse_action == "drag_and_drop":
            required = ("start_x", "start_y", "end_x", "end_y")
            if any(params.get(key) is None for key in required):
                raise ValueError(
                    "mouse drag_and_drop requires start_x, start_y, end_x and end_y"
                )
            return "mouse_drag", {
                "start_x": params["start_x"],
                "start_y": params["start_y"],
                "end_x": params["end_x"],
                "end_y": params["end_y"],
                "duration_ms": params.get("duration_ms", 500),
            }

        raise ValueError(f"Unsupported mouse action: {mouse_action}")

    if action == "file_op":
        operation = str(params.get("operation", "create")).lower()
        canonical = _FILE_OPERATIONS.get(operation)

        if canonical is None:
            raise ValueError(
                f"File operation '{operation}' is not supported yet. "
                "Supported operations: create, read, delete."
            )

        if canonical == "file_create":
            path = params.get("path")
            if not path:
                raise ValueError("file create requires a 'path' parameter")
            return canonical, {
                "path": path,
                "content": params.get("content", ""),
                "encoding": params.get("encoding", "utf-8"),
            }

        if canonical in {"file_read", "file_delete"}:
            path = params.get("path")
            if not path:
                raise ValueError(f"{canonical} requires a 'path' parameter")
            result: Dict[str, Any] = {"path": path}
            if canonical == "file_read":
                result["encoding"] = params.get("encoding", "utf-8")
            return canonical, result

        raise ValueError(f"Unsupported file operation: {operation}")

    if action in {"app_launch", "app_close"}:
        name = (
            params.get("app_name_or_path")
            or params.get("app_name_or_pid")
            or params.get("app_name")
        )
        if not name:
            raise ValueError(f"{action} requires an application name")

        if action == "app_launch":
            return "app_launch", {
                "app_name_or_path": name,
                "args": params.get("args"),
                "wait_time_ms": params.get("wait_time_ms", 3000),
            }

        return "app_terminate", {
            "app_name_or_pid": name,
            "force": bool(params.get("force", False)),
        }

    if action == "wait":
        return "wait", {"duration_ms": int(params.get("duration_ms", 1000))}

    raise ValueError(f"Unsupported action: {action}")
