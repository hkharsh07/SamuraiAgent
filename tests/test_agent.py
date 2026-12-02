"""Tests for the Codex-style coding agent (no network required)."""
from __future__ import annotations

import json
import threading

import pytest

import agent
import brain
import config as C


class FakeClient:
    """Returns scripted JSON replies instead of calling an LLM."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        assert self.replies, "the agent made more LLM calls than the test scripted"
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def isolated_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "AGENT_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(C, "AGENT_AUTO_APPROVE", True)
    monkeypatch.setattr(C, "AGENT_MAX_STEPS", 6)
    monkeypatch.setattr(agent, "_HISTORY", [])
    monkeypatch.setattr(agent, "_HISTORY_FILE", tmp_path / ".agent_history.json")
    monkeypatch.setattr(agent, "_SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(C, "_AGENT_SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(agent, "_CLIENT", None)
    yield
    agent.resolve_approval(False)


def scripted(monkeypatch, replies):
    client = FakeClient(replies)
    monkeypatch.setattr(agent, "get_client", lambda: client)
    return client


def test_resolve_path_refuses_workspace_escape(tmp_path):
    (tmp_path / "inside.txt").write_text("ok", encoding="utf-8")
    assert agent.resolve_path("inside.txt") == tmp_path / "inside.txt"
    with pytest.raises(PermissionError):
        agent.resolve_path("../outside.txt")
    with pytest.raises(PermissionError):
        agent.resolve_path(str(tmp_path.parent / "outside.txt"))


def test_write_read_edit_roundtrip(tmp_path):
    assert "Wrote" in agent.write_file("notes/hello.txt", "one\ntwo\nthree")
    assert "2 | two" in agent.read_file("notes/hello.txt")
    agent.edit_file("notes/hello.txt", "two", "TWO")
    assert (tmp_path / "notes" / "hello.txt").read_text(encoding="utf-8") == (
        "one\nTWO\nthree"
    )
    with pytest.raises(ValueError):
        agent.edit_file("notes/hello.txt", "missing", "x")


def test_search_text_finds_matches(tmp_path):
    (tmp_path / "a.py").write_text("needle = 1\nother = 2", encoding="utf-8")
    result = agent.search_text("needle", glob="*.py")
    assert "a.py:1" in result
    assert "No matches" in agent.search_text("absent", glob="*.py")


def test_run_command_and_safety_denylist():
    result = agent.run_command("echo samurai_ok")
    assert "samurai_ok" in result
    assert "exit=0" in result
    with pytest.raises(PermissionError):
        agent.run_command("format c:")


def test_extract_json_variants():
    assert agent._extract_json('{"tool": null, "final": "hi"}')["final"] == "hi"
    assert agent._extract_json(
        '```json\n{"tool": "get_info", "args": {}}\n```'
    )["tool"] == "get_info"
    assert agent._extract_json("{'tool': null, 'final': 'ok'}")["final"] == "ok"
    assert agent._extract_json("not json at all") is None


def test_agent_runs_tools_then_answers_naturally(monkeypatch):
    client = scripted(monkeypatch, [
        json.dumps({
            "thought": "Let me look at the workspace.",
            "tool": "get_info", "args": {}, "final": "Taking a look.",
        }),
        json.dumps({
            "thought": "I have enough information.",
            "tool": None, "args": {}, "final": "Everything looks good from here.",
        }),
    ])
    spoken = []

    def notify(text, speak=True):
        spoken.append((text, speak))

    answer = agent.run("How is the project looking?", notify)
    assert answer == "Everything looks good from here."
    assert len(client.calls) == 2
    assert "TOOL RESULT (get_info)" in client.calls[1][-1]["content"]
    assert any(text == answer and speak for text, speak in spoken)


def test_approval_can_be_granted_or_declined(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "AGENT_AUTO_APPROVE", False)
    scripted(monkeypatch, [
        json.dumps({
            "thought": "Create the file.",
            "tool": "write_file", "args": {"path": "approved.txt", "content": "yes"},
            "final": "Creating it.",
        }),
        json.dumps({
            "thought": "Report the outcome.", "tool": None, "args": {},
            "final": "I created the file you asked for.",
        }),
    ])

    def presenter(description):
        assert "write_file" in description
        agent.resolve_approval(True)

    agent.run("Create approved.txt", lambda text, speak=True: None, approve=presenter)
    assert (tmp_path / "approved.txt").read_text(encoding="utf-8") == "yes"

    scripted(monkeypatch, [
        json.dumps({
            "thought": "Try another write.",
            "tool": "write_file", "args": {"path": "denied.txt", "content": "no"},
            "final": "Writing.",
        }),
        json.dumps({"thought": "Stop.", "tool": None, "args": {}, "final": "No problem."}),
    ])
    agent.run("Create denied.txt", lambda text, speak=True: None, approve=lambda d: agent.resolve_approval(False))
    assert not (tmp_path / "denied.txt").exists()


def test_pending_approval_yes_no_helpers():
    assert agent.is_affirmative("yes please")
    assert agent.is_affirmative("हाँ")
    assert agent.is_negative("no, don't")
    assert not agent.is_affirmative("no")


def test_workspace_switch_command(tmp_path, monkeypatch):
    target = tmp_path / "project"
    target.mkdir()
    original = C.AGENT_WORKSPACE
    try:
        answer = agent.run(f"work in {target}", lambda text, speak=True: None)
        assert str(target) in answer
        assert agent.workspace() == target.resolve()
    finally:
        C.AGENT_WORKSPACE = original


def test_workspace_preference_is_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "_SETTINGS_FILE", tmp_path / "settings.json")
    project = tmp_path / "project"
    project.mkdir()
    C.AGENT_WORKSPACE = ""
    agent.set_workspace(str(project))
    assert agent.saved_workspace() == str(project.resolve())
    assert agent.workspace() == project.resolve()


def test_session_approval_toggle(monkeypatch):
    monkeypatch.setattr(C, "AGENT_AUTO_APPROVE", False)
    assert agent.is_session_allow_request("allow")
    assert agent.is_session_allow_request("allow ever permission for this session")
    assert agent.is_session_allow_request("Allow all for this session.")
    assert not agent.is_session_allow_request("allow me to delete everything")
    agent.enable_session_approval()
    assert C.AGENT_AUTO_APPROVE is True
    assert agent.is_session_deny_request("restrict permissions")
    agent.disable_session_approval()
    assert C.AGENT_AUTO_APPROVE is False


def test_config_honours_persisted_session_approval(tmp_path, monkeypatch):
    import time as clock

    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"auto_approve_until": clock.time() + 3600}), encoding="utf-8"
    )
    monkeypatch.setattr(C, "_AGENT_SETTINGS", settings)
    assert C._session_auto_approve() is True
    settings.write_text(json.dumps({"auto_approve_until": 1}), encoding="utf-8")
    assert C._session_auto_approve() is False


def test_request_approval_sees_persisted_session_flag(tmp_path, monkeypatch):
    import time as clock

    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"auto_approve_until": clock.time() + 3600}), encoding="utf-8"
    )
    monkeypatch.setattr(C, "_AGENT_SETTINGS", settings)
    monkeypatch.setattr(C, "AGENT_AUTO_APPROVE", False)
    assert agent.request_approval("write_file(test.txt)") is True


def test_computer_use_tool_delegates_to_brain(monkeypatch):
    calls = []

    def fake_run(instruction, notify, cancel_event=None):
        calls.append(instruction)
        notify("Clicked Save")

    monkeypatch.setattr(brain, "run", fake_run)
    result = agent.computer_use_tool("click the Save button")
    assert calls == ["click the Save button"]
    assert "Clicked Save" in result


def test_user_name_is_remembered_and_used(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "_SETTINGS_FILE", tmp_path / "settings.json")
    answer = agent.run("call me Sam", lambda text, speak=True: None)
    assert "Sam" in answer
    assert agent.user_name() == "Sam"
    assert "Sam" in agent._system_prompt()


def test_allow_all_command_changes_runtime_flag(monkeypatch):
    monkeypatch.setattr(C, "AGENT_AUTO_APPROVE", False)
    answer = agent.run(
        "allow every permission for this session", lambda text, speak=True: None
    )
    assert C.AGENT_AUTO_APPROVE is True
    assert "session" in answer


def test_open_app_and_web_search_tools(monkeypatch):
    calls = []
    monkeypatch.setattr(
        agent.tasks, "open_app", lambda name, arguments=None: calls.append(("open", name))
    )
    monkeypatch.setattr(
        agent.tasks,
        "web_search",
        lambda q, max_results=3, browser=None: (
            calls.append(("search", q, browser)) or "Searching the web for " + q
        ),
    )
    assert "opening" in agent.open_app_tool("notepad")
    assert "Searching" in agent.web_search_tool("weather", browser="edge")
    assert calls == [("open", "notepad"), ("search", "weather", "edge")]


def test_fast_paths_do_not_need_llm(monkeypatch):
    def no_llm():
        raise AssertionError("the LLM should not be called for these commands")

    monkeypatch.setattr(agent, "get_client", no_llm)
    opened = []
    monkeypatch.setattr(
        agent.tasks, "open_app", lambda name, arguments=None: opened.append(name)
    )
    answer = agent.run("open notepad", lambda text, speak=True: None)
    assert "notepad" in answer
    assert opened == ["notepad"]

    monkeypatch.setattr(
        agent.tasks,
        "web_search",
        lambda q, max_results=3, browser=None: "Searching the web for " + q,
    )
    answer = agent.run("search the web for weather", lambda text, speak=True: None)
    assert "weather" in answer


def test_compile_code_compiles_and_runs_python(tmp_path):
    (tmp_path / "hello.py").write_text("print('hello_from_agent')\n", encoding="utf-8")
    result = agent.compile_code("hello.py", run=True)
    assert "exit=0" in result
    assert "hello_from_agent" in result

    (tmp_path / "bad.py").write_text("def oops(:\n", encoding="utf-8")
    assert "exit=1" in agent.compile_code("bad.py")


def test_offline_fallback_when_no_backend(monkeypatch):
    def unavailable():
        raise agent.LLMError("no backend")

    monkeypatch.setattr(agent, "get_client", unavailable)
    spoken = []
    answer = agent.run("hello there", lambda text, speak=True: spoken.append(text))
    assert answer
    assert spoken[-1] == answer
