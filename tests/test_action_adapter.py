"""Unit tests for the planner-to-executor action contract."""

import pytest

from src.executor.action_adapter import normalize_action
from src.models.enums import Priority


def test_keyboard_text_maps_to_type_text():
    action, params = normalize_action("keyboard", {"text": "hello world"})
    assert action == "keyboard_type_text"
    assert params == {"text": "hello world"}


def test_keyboard_single_key():
    action, params = normalize_action("keyboard", {"key": "enter"})
    assert action == "keyboard_send_key"
    assert params["key"] == "enter"


def test_keyboard_shortcut():
    action, params = normalize_action("keyboard", {"keys": ["ctrl", "c"]})
    assert action == "keyboard_shortcut"
    assert params == {"modifiers": ["ctrl"], "key": "c"}


def test_keyboard_requires_text_or_keys():
    with pytest.raises(ValueError):
        normalize_action("keyboard", {})


def test_file_create():
    action, params = normalize_action(
        "file_op", {"operation": "create", "path": "notes.txt", "content": "hi"}
    )
    assert action == "file_create"
    assert params["path"] == "notes.txt"
    assert params["content"] == "hi"


def test_file_delete():
    action, params = normalize_action(
        "file_op", {"operation": "delete", "path": "old.txt"}
    )
    assert action == "file_delete"
    assert params == {"path": "old.txt"}


def test_unsupported_file_operation_fails_loudly():
    with pytest.raises(ValueError):
        normalize_action("file_op", {"operation": "copy", "path": "a.txt"})


def test_app_launch_renames_parameter():
    action, params = normalize_action("app_launch", {"app_name": "notepad"})
    assert action == "app_launch"
    assert params["app_name_or_path"] == "notepad"
    assert params["wait_time_ms"] == 3000


def test_app_close_maps_to_terminate():
    action, params = normalize_action(
        "app_close", {"app_name": "notepad", "force": True}
    )
    assert action == "app_terminate"
    assert params == {"app_name_or_pid": "notepad", "force": True}


def test_mouse_click_requires_coordinates():
    with pytest.raises(ValueError):
        normalize_action("mouse", {"action": "click"})


def test_mouse_click_with_coordinates():
    action, params = normalize_action(
        "mouse", {"action": "double_click", "x": 10, "y": 20}
    )
    assert action == "mouse_click"
    assert params["x"] == 10
    assert params["y"] == 20
    assert params["double_click"] is True


def test_canonical_action_passes_through():
    action, params = normalize_action(
        "keyboard_send_key", {"key": "a", "duration_ms": 50}
    )
    assert action == "keyboard_send_key"
    assert params == {"key": "a", "duration_ms": 50}


def test_wait_action():
    action, params = normalize_action("wait", {"duration_ms": 250})
    assert action == "wait"
    assert params == {"duration_ms": 250}


def test_invalid_parameter_is_a_permanent_error():
    from src.executor.executor import Executor

    assert Executor()._categorize_error(
        ValueError("keyboard action requires a 'text' parameter")
    ) == "permanent"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("high", Priority.HIGH),
        ("High", Priority.HIGH),
        ("urgent", Priority.HIGH),
        ("normal", Priority.NORMAL),
        ("medium", Priority.NORMAL),
        ("low", Priority.LOW),
        ("critical", Priority.CRITICAL),
        ("", Priority.NORMAL),
        (None, Priority.NORMAL),
        ("unexpected", Priority.NORMAL),
    ],
)
def test_priority_normalization(value, expected):
    assert Priority.normalize(value) is expected
