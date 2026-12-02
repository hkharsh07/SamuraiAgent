import json
import sys
from pathlib import Path

import pytest

import config as C
import harness


def _fake_worker(tmp_path: Path) -> Path:
    script = tmp_path / "fake_worker.py"
    script.write_text(
        "import json, sys\n"
        "print(json.dumps({'type': 'ready', 'model': 'fake', 'tools': True}), flush=True)\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request.get('command') == 'shutdown':\n"
        "        break\n"
        "    text = request.get('text', '')\n"
        "    print(json.dumps({'type': 'assistant', 'content': 'working on ' + text}), flush=True)\n"
        "    print(json.dumps({'type': 'done', 'content': 'finished ' + text}), flush=True)\n",
        encoding="utf-8",
    )
    return script


def test_client_speaks_json_protocol_to_worker(tmp_path):
    client = harness.OpenInterpreterHarness(
        python_exe=sys.executable,
        worker_script=str(_fake_worker(tmp_path)),
        model="openai/fake",
        api_base="http://localhost:9/v1",
        api_key="x",
        log_path=str(tmp_path / "oi.log"),
    )

    assert client.available() == (True, "")
    assert client.ask("hello") == "finished hello"
    assert client.running

    client.close()
    assert not client.running


def test_client_surfaces_worker_errors(tmp_path):
    script = tmp_path / "broken_worker.py"
    script.write_text(
        "import json, sys\n"
        "print(json.dumps({'type': 'ready', 'model': 'fake', 'tools': True}), flush=True)\n"
        "sys.stdin.readline()\n"
        "print(json.dumps({'type': 'error', 'content': 'boom', 'detail': 'trace'}), flush=True)\n",
        encoding="utf-8",
    )
    client = harness.OpenInterpreterHarness(
        python_exe=sys.executable,
        worker_script=str(script),
        log_path=str(tmp_path / "oi.log"),
    )

    with pytest.raises(harness.HarnessError, match="boom"):
        client.ask("hello")


def test_missing_runtime_is_reported_not_raised(tmp_path, monkeypatch):
    client = harness.OpenInterpreterHarness(
        python_exe=str(tmp_path / "missing-python.exe"),
        worker_script=str(tmp_path / "missing-worker.py"),
        log_path=str(tmp_path / "oi.log"),
    )
    monkeypatch.setattr(client, "_runtime_candidates", lambda: [])

    available, reason = client.available()

    assert available is False
    assert "runtime not found" in reason.lower()


def test_default_model_uses_ollama_openai_compatibility(monkeypatch):
    monkeypatch.setattr(C, "AGENT_BASE_URL", "")
    monkeypatch.setattr(C, "AGENT_PROVIDER", "auto")
    monkeypatch.setattr(C, "AGENT_MODEL", "qwen2.5-coder:3b")
    monkeypatch.setattr(C, "AGENT_API_KEY", "")
    monkeypatch.setattr(C, "OLLAMA_BASE", "http://localhost:11434")
    monkeypatch.setattr(C, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(harness, "_ollama_models", lambda base: [])
    monkeypatch.setattr(harness, "_start_ollama", lambda: None)
    client = harness.OpenInterpreterHarness()

    model, api_base, api_key = client._default_model()

    assert model == "openai/qwen2.5-coder:3b"
    assert api_base == "http://localhost:11434/v1"
    assert api_key == "local"


def test_default_model_picks_an_installed_ollama_coder(monkeypatch):
    monkeypatch.setattr(C, "AGENT_BASE_URL", "")
    monkeypatch.setattr(C, "AGENT_PROVIDER", "auto")
    monkeypatch.setattr(C, "AGENT_MODEL", "qwen2.5-coder:3b")
    monkeypatch.setattr(C, "AGENT_API_KEY", "")
    monkeypatch.setattr(C, "OLLAMA_BASE", "http://localhost:11434")
    monkeypatch.setattr(C, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(
        harness,
        "_ollama_models",
        lambda base: ["qwen2.5vl:3b", "qwen2.5-coder:7b"],
    )
    client = harness.OpenInterpreterHarness()

    model, api_base, api_key = client._default_model()

    assert model == "openai/qwen2.5-coder:7b"
    assert api_base == "http://localhost:11434/v1"
    assert api_key == "local"


def test_default_model_honours_explicit_override(monkeypatch):
    client = harness.OpenInterpreterHarness(
        model="anthropic/claude-3-5-sonnet",
        api_base="https://example.invalid",
        api_key="secret",
    )

    assert client._default_model() == (
        "anthropic/claude-3-5-sonnet",
        "https://example.invalid",
        "secret",
    )


def test_build_env_exports_protocol_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "OPEN_INTERPRETER_CONTEXT_WINDOW", 12345)
    monkeypatch.setattr(C, "OPEN_INTERPRETER_MAX_TOKENS", 678)
    monkeypatch.setattr(C, "OPEN_INTERPRETER_MAX_OUTPUT", 9000)
    monkeypatch.setattr(C, "OPEN_INTERPRETER_VISION", True)
    client = harness.OpenInterpreterHarness(
        model="openai/fake",
        api_base="http://localhost:9/v1",
        api_key="x",
        log_path=str(tmp_path / "oi.log"),
    )

    env = client._build_env()

    assert env["SAMURAI_OI_MODEL"] == "openai/fake"
    assert env["SAMURAI_OI_API_BASE"] == "http://localhost:9/v1"
    assert env["SAMURAI_OI_API_KEY"] == "x"
    assert env["SAMURAI_OI_CONTEXT_WINDOW"] == "12345"
    assert env["SAMURAI_OI_MAX_TOKENS"] == "678"
    assert env["SAMURAI_OI_MAX_OUTPUT"] == "9000"
    assert env["SAMURAI_OI_VISION"] == "true"
    assert env["PYTHONSAFEPATH"] == "1"
    assert str(Path(harness._worker_base())) == env["PYTHONPATH"]


def test_worker_base_uses_exe_directory_when_frozen(tmp_path, monkeypatch):
    exe = tmp_path / "SamuraiAgent.exe"
    exe.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))

    assert harness._worker_base() == tmp_path.resolve()
