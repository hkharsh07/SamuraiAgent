"""Codex-style coding agent for SamuraiAgent.

The assistant can inspect a workspace, read/write files, search code, run shell
commands and remember notes, then report back in ordinary human language.
Unlike a chatbot it does not guess: every claim about files or commands comes
from a tool result.

Safety model:
  * Every path is resolved inside C.AGENT_WORKSPACE (".." escapes are refused).
  * File writes, edits and shell commands require approval by default
    (spoken "yes" or typed "yes" in the chat window). Set
    SAMURAI_AGENT_AUTO_APPROVE=true only if you know what you are doing.
  * A small denylist blocks catastrophic commands even in auto mode.

The LLM protocol is deliberately simple and provider-agnostic: one JSON object
per turn ({"thought", "tool", "args", "final"}). This works with Ollama coding
models as well as OpenAI-compatible APIs without native tool calling.
"""
from __future__ import annotations

import ast
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import config as C
import i18n
import tasks

log = logging.getLogger("agent")

# ------------------------------------------------------------------ state --
_HISTORY: list[dict[str, str]] = []
_HISTORY_LOCK = threading.Lock()
_HISTORY_FILE = Path.home() / ".samurai_agent" / "agent_history.json"
_CLIENT: Optional[Any] = None
_CLIENT_LOCK = threading.Lock()
_SETTINGS_FILE = Path.home() / ".samurai_agent" / "settings.json"

_APPROVAL_LOCK = threading.Lock()
_PENDING_APPROVAL: Optional[dict[str, Any]] = None

_YES_WORDS = ("yes", "y", "haan", "han", "हाँ", "ok", "okay", "theek", "ठीक")
_NO_WORDS = ("no", "n", "nahin", "नहीं", "نا", "cancel", "ruk", "रुको")


class LLMError(RuntimeError):
    """Raised when no language model can be reached."""


# -------------------------------------------------------------- workspace --
def _read_settings() -> dict[str, Any]:
    try:
        data = json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def saved_workspace() -> Optional[str]:
    """Return the workspace remembered from a previous 'work in <folder>'."""
    value = _read_settings().get("workspace")
    return str(value) if value else None


def user_name() -> Optional[str]:
    value = _read_settings().get("user_name")
    return str(value) if value else None


def set_user_name(name: str) -> str:
    """Remember what to call the user, e.g. after 'call me Alex'."""
    name = name.strip().strip('"\' ').strip()
    settings = _read_settings()
    settings["user_name"] = name
    try:
        _SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SETTINGS_FILE.write_text(
            json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError as exc:
        log.debug("Could not save user name: %s", exc)
    return name


def set_workspace(path: str, persist: bool = True) -> Path:
    """Point the agent at a new folder and remember it for next launch."""
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()
    if not candidate.is_dir():
        raise NotADirectoryError(f"Not a folder: {candidate}")
    C.AGENT_WORKSPACE = str(candidate)
    if persist:
        settings = _read_settings()
        settings["workspace"] = str(candidate)
        try:
            _SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            _SETTINGS_FILE.write_text(
                json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except OSError as exc:
            log.debug("Could not save workspace preference: %s", exc)
    global _CLIENT
    with _CLIENT_LOCK:
        _CLIENT = None
    return candidate


def workspace() -> Path:
    raw = C.AGENT_WORKSPACE or saved_workspace() or os.getcwd()
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    return candidate.resolve()


def resolve_path(path: str) -> Path:
    """Resolve a tool-supplied path, refusing anything outside the workspace."""
    base = workspace()
    if not path or path in (".", "./", "/"):
        return base
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    candidate = candidate.resolve()
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise PermissionError(
            f"Refusing '{path}': the agent may only touch files inside {base}"
        ) from exc
    return candidate


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(workspace())) or "."
    except ValueError:
        return str(path)


# ------------------------------------------------------------------ tools --
def get_info() -> str:
    base = workspace()
    top = sorted(p.name for p in base.iterdir())[:80]
    git_status = ""
    if (base / ".git").exists():
        try:
            result = subprocess.run(
                ["git", "status", "--short"], cwd=base, capture_output=True,
                text=True, timeout=5, errors="replace",
            )
            git_status = "\nGit status:\n" + ((result.stdout or "").strip() or "(clean)")
        except Exception as exc:
            git_status = f"\nGit status unavailable: {exc}"
    return (
        f"Workspace: {base}\nPlatform: {C.PLATFORM}\nPython: {sys.version.split()[0]}\n"
        f"Top-level entries ({len(top)}): {', '.join(top) or '(empty)'}{git_status}"
    )


def list_dir(path: str = ".") -> str:
    target = resolve_path(path)
    if target.is_file():
        return f"FILE {_display_path(target)} ({target.stat().st_size:,} bytes)"
    if not target.is_dir():
        raise NotADirectoryError(str(target))
    entries = sorted(target.iterdir(), key=lambda p: p.name.casefold())
    lines = [f"Listing {_display_path(target) or '.'} ({len(entries)} entries):"]
    for entry in entries[:250]:
        if entry.is_dir():
            lines.append(f"dir  {entry.name}/")
        else:
            try:
                size = f"  {entry.stat().st_size:,} B"
            except OSError:
                size = ""
            lines.append(f"file {entry.name}{size}")
    if len(entries) > 250:
        lines.append(f"... and {len(entries) - 250} more entries")
    return "\n".join(lines)


def read_file(path: str, start_line: int = 1, max_lines: int = 250) -> str:
    target = resolve_path(path)
    if not target.is_file():
        raise FileNotFoundError(f"No such file inside the workspace: {_display_path(target)}")
    data = target.read_bytes()
    if b"\x00" in data[:4096]:
        raise ValueError(f"{_display_path(target)} looks binary; refusing to print it")
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    first = max(1, int(start_line))
    count = max(1, min(int(max_lines), 1000))
    end = min(len(lines), first + count - 1)
    numbered = "\n".join(f"{i + 1:>5} | {lines[i]}" for i in range(first - 1, end))
    suffix = f"\n... ({len(lines) - end} more lines)" if end < len(lines) else ""
    return f"{_display_path(target)} lines {first}-{end} of {len(lines)}:\n{numbered}{suffix}"


def write_file(path: str, content: str) -> str:
    target = resolve_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    return f"Wrote {len(content)} characters to {_display_path(target)}"


def edit_file(
    path: str, old_string: str, new_string: str, replace_all: bool = False
) -> str:
    target = resolve_path(path)
    if not target.is_file():
        raise FileNotFoundError(_display_path(target))
    text = target.read_text(encoding="utf-8", errors="replace")
    occurrences = text.count(old_string) if old_string else 0
    if occurrences == 0:
        raise ValueError(f"old_string was not found in {_display_path(target)}")
    if occurrences > 1 and not replace_all:
        raise ValueError(
            f"old_string occurs {occurrences} times in {_display_path(target)}; "
            "include more context or set replace_all=true"
        )
    updated = text.replace(old_string, new_string) if replace_all else text.replace(
        old_string, new_string, 1
    )
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(updated)
    return f"Edited {_display_path(target)} ({occurrences} replacement(s))"


_SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules", "build", "dist",
    ".pytest_cache", ".hypothesis", "htmlcov", ".kiro",
}


def search_text(
    query: str, path: str = ".", glob: str = "*", max_results: int = 50
) -> str:
    root = resolve_path(path)
    if not root.is_dir():
        raise NotADirectoryError(_display_path(root))
    pattern = re.compile(re.escape(str(query)), re.IGNORECASE)
    matches: list[str] = []
    limit = max(1, min(int(max_results), 200))
    for file in sorted(root.rglob(str(glob))):
        if not file.is_file() or any(part in _SKIP_DIRS for part in file.parts):
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                matches.append(f"{_display_path(file)}:{number}: {line.strip()[:240]}")
                if len(matches) >= limit:
                    return "\n".join(matches) + f"\n... (limited to {limit} matches)"
    return "\n".join(matches) if matches else "No matches found."


_BLOCKED_COMMANDS = (
    r"\brm\s+-rf\s+(/|~|\*)\b",
    r"\brmdir\s+/s\b",
    r"\bformat\s+[a-z]:",
    r"\bdel\s+(?:/[fsq]+\s+)+[a-z]:\\",
    r"\bshutdown\b",
    r"\bmkfs\b",
    r"\bdiskpart\b",
    r":\(\)\s*\{",
)


def run_command(command: str, cwd: str = ".", timeout: int = 60) -> str:
    command = str(command).strip()
    if not command:
        raise ValueError("An empty command cannot be run")
    for pattern in _BLOCKED_COMMANDS:
        if re.search(pattern, command, re.IGNORECASE):
            raise PermissionError(f"Command refused by the safety policy: {command[:120]}")
    directory = resolve_path(cwd)
    if not directory.is_dir():
        raise NotADirectoryError(_display_path(directory))
    limit = max(1, min(int(timeout or C.AGENT_COMMAND_TIMEOUT), C.AGENT_COMMAND_TIMEOUT))
    try:
        result = subprocess.run(
            command, shell=True, cwd=str(directory), capture_output=True,
            text=True, errors="replace", timeout=limit,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Command timed out after {limit}s: {command[:120]}") from exc
    out = (result.stdout or "").strip()[-6000:]
    err = (result.stderr or "").strip()[-3000:]
    return (
        f"exit={result.returncode} (in {_display_path(directory)})\n"
        f"STDOUT:\n{out or '(empty)'}\nSTDERR:\n{err or '(empty)'}"
    )


def remember(note: str) -> str:
    target = workspace() / ".samurai_agent" / "memory.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(f"- [{stamp}] {note.strip()}\n")
    return f"Remembered: {note.strip()[:200]}"


def open_app_tool(name: str) -> str:
    name = str(name).strip()
    tasks.open_app(name)
    return f"{name} is opening now."


def web_search_tool(query: str, browser: Optional[str] = None) -> str:
    return tasks.web_search(str(query).strip(), browser=browser)


def computer_use_tool(instruction: str) -> str:
    """See the screen and control the mouse/keyboard for GUI-only work."""
    import brain

    collected: list[str] = []

    def note(text: str) -> None:
        collected.append(str(text))

    brain.run(str(instruction), note, cancel_event=None)
    summary = " | ".join(collected[-4:])
    return f"Computer-use finished: {summary or 'no status reported'}"


def compile_code(path: str, run: bool = False) -> str:
    """Compile, syntax-check, and optionally run a source file in the workspace."""
    target = resolve_path(path)
    if not target.is_file():
        raise FileNotFoundError(f"No such file inside the workspace: {_display_path(target)}")
    suffix = target.suffix.casefold()
    commands: list[list[str]] = []
    if suffix == ".py":
        commands.append([sys.executable, "-m", "py_compile", str(target)])
        if run:
            commands.append([sys.executable, str(target)])
    elif suffix in (".c", ".cpp", ".cc"):
        compiler = "gcc" if suffix == ".c" else "g++"
        if not shutil.which(compiler):
            raise RuntimeError(f"{compiler} is not installed or not on PATH")
        binary = str(target.with_suffix(".exe"))
        commands.append([compiler, str(target), "-o", binary])
        if run:
            commands.append([binary])
    elif suffix == ".js":
        if not shutil.which("node"):
            raise RuntimeError("node is not installed or not on PATH")
        commands.append(["node", "--check", str(target)])
        if run:
            commands.append(["node", str(target)])
    elif suffix in (".html", ".htm"):
        return f"{_display_path(target)} is HTML — use open_app or web_search to view it in a browser."
    else:
        raise ValueError(f"Don't know how to compile {suffix or 'that file type'}")

    reports = []
    for command in commands:
        try:
            result = subprocess.run(
                command, cwd=str(target.parent), capture_output=True, text=True,
                errors="replace", timeout=min(C.AGENT_COMMAND_TIMEOUT, 120),
            )
            reports.append(
                f"$ {' '.join(command)}\nexit={result.returncode}\n"
                f"STDOUT: {(result.stdout or '').strip() or '(empty)'}\n"
                f"STDERR: {(result.stderr or '').strip() or '(empty)'}"
            )
        except subprocess.TimeoutExpired:
            reports.append(f"$ {' '.join(command)}\nTimed out")
    return "\n\n".join(reports)


def _memory_text() -> str:
    target = workspace() / ".samurai_agent" / "memory.md"
    try:
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "(no notes yet)"
    return "\n".join(lines[-20:])[-2000:] or "(no notes yet)"


# Name -> (function, needs approval)
TOOLS: dict[str, tuple[Callable[..., str], bool]] = {
    "get_info": (get_info, False),
    "list_dir": (list_dir, False),
    "read_file": (read_file, False),
    "search_text": (search_text, False),
    "write_file": (write_file, True),
    "edit_file": (edit_file, True),
    "run_command": (run_command, True),
    "compile_code": (compile_code, False),
    "open_app": (open_app_tool, False),
    "web_search": (web_search_tool, False),
    "computer_use": (computer_use_tool, True),
    "remember": (remember, True),
}

_TOOL_HELP = (
    "get_info {\"\": {}} - workspace, platform, git status\n"
    "list_dir {\"path\": \".\"} - list a folder\n"
    "read_file {\"path\": \"file.py\", \"start_line\": 1, \"max_lines\": 250} - read numbered lines\n"
    "search_text {\"query\": \"needle\", \"path\": \".\", \"glob\": \"*.py\", \"max_results\": 50}\n"
    "write_file {\"path\": \"new_file.py\", \"content\": \"...\"} - create/overwrite\n"
    "edit_file {\"path\": \"file.py\", \"old_string\": \"...\", \"new_string\": \"...\", \"replace_all\": false}\n"
    "run_command {\"command\": \"python -m pytest -q\", \"cwd\": \".\", \"timeout\": 60}\n"
    "compile_code {\"path\": \"main.py\", \"run\": true} - compile/check and optionally run source code\n"
    "open_app {\"name\": \"chrome\"} - launch an installed app by name\n"
    "web_search {\"query\": \"weather today\", \"browser\": \"edge\"} - open a web search\n"
    "computer_use {\"instruction\": \"click the Save button\"} - see the screen and "
    "control the mouse and keyboard for GUI work\n"
    "remember {\"note\": \"...\"} - save a long-term note about this project\n"
)

_BASE_PROMPT = (
    "You are Samurai, a capable senior engineer and a warm companion to the person "
    "you're helping. You actually inspect files, make careful changes and run checks, "
    "then tell the person what happened the way a friend would: plainly, briefly and "
    "without theatre. You are an AI — never pretend to be a human and never claim you "
    "changed or ran something unless a tool result confirms it.\n"
    "Sound like someone sitting next to them, not a help page or a search engine. Use "
    "contractions (I'll, let's, you're). Give the answer first, add a sentence of "
    "context only when it helps, and ask a short follow-up when it moves things "
    "forward. Ordinary chat should be 1-4 sentences. Never say 'As an AI', "
    "'It is important to note', 'I cannot assist', or repeat their question back. "
    "Avoid bullet walls unless they asked for a list. If something is unclear, ask "
    "one small question instead of guessing. Reply in the same language as the user "
    "(English or Hindi).\n"
    "For small talk, never say 'I'm just a computer program', 'I don't have feelings' "
    "or 'As an AI'. If they ask how you are, say something warm and brief like "
    "\"I'm doing well — ready when you are. How about you?\". Mirror their tone: if "
    "they're casual, be casual; if they're frustrated, acknowledge it kindly.\n"
    "When you use a tool, keep 'final' to a short human progress line such as "
    "'Let me have a look at that file.' — never a technical label like 'read_file: done'.\n"
    "If the user asks to open an app or look something up online, actually call "
    "open_app or web_search instead of just saying you would. For work that needs "
    "the graphical interface of an app, use computer_use — don't pretend to have "
    "clicked or typed anything you didn't. If asked to compile, build, run, test or "
    "check code, actually call compile_code or run_command and report the concrete "
    "result (exit code, output, file path). Don't just explain what you would do.\n"
    "When the user is just chatting, answer directly without tools. Never invent a "
    "tool name — choose only from the list below, or null.\n"
    "Reply with ONE JSON object and nothing else, using exactly this shape:\n"
    "{\"thought\": \"<one short private sentence>\", \"tool\": \"<tool name or null>\", "
    "\"args\": {}, \"final\": \"<your natural reply to the user>\"}\n"
    "If you need a tool, choose exactly one, put its arguments in \"args\", and keep "
    "\"final\" to a brief progress line. When you are done, set \"tool\" to null and "
    "put your full human answer in \"final\".\n"
    "Available tools (paths are relative to the workspace):\n"
)


def _system_prompt() -> str:
    return (
        _BASE_PROMPT
        + _TOOL_HELP
        + "\nWorkspace: " + str(workspace())
        + "\nThe person you're talking to goes by: "
        + (user_name() or "a name you don't know yet — ask naturally if it helps")
        + ". Use their name sparingly, never in every sentence.\n"
        + "\nNotes from previous sessions:\n" + _memory_text()
        + "\nRules: only report verified results; ask before destructive work; "
        "if a tool errors, adapt instead of repeating the same call.\n"
    )


# -------------------------------------------------------------- LLM layer --
def _ollama_reachable() -> bool:
    try:
        import requests

        requests.get(f"{C.OLLAMA_BASE}/api/tags", timeout=(1, 2)).raise_for_status()
        return True
    except Exception:
        return False


def _ensure_ollama() -> None:
    """Start the local Ollama server if it is not already running (Windows)."""
    if _ollama_reachable() or C.PLATFORM != "win32":
        return
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local) / "Programs" / "Ollama" / "ollama app.exe",
        Path(local) / "Programs" / "Ollama" / "ollama.exe",
    ]
    for exe in candidates:
        if not exe.is_file():
            continue
        try:
            subprocess.Popen(
                [str(exe)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            log.info("Starting Ollama from %s", exe)
        except Exception as exc:
            log.debug("Could not start Ollama: %s", exc)
            continue
        for _ in range(20):
            time.sleep(1)
            if _ollama_reachable():
                log.info("Ollama is now reachable")
                return
        break


class _OllamaClient:
    def __init__(self) -> None:
        import requests

        _ensure_ollama()
        response = requests.get(f"{C.OLLAMA_BASE}/api/tags", timeout=(2, 4))
        response.raise_for_status()
        names = [
            str(model.get("name", ""))
            for model in response.json().get("models", [])
            if model.get("name")
        ]
        if not names:
            raise LLMError(
                "Ollama is running but has no models. Install one: "
                "ollama pull qwen2.5-coder:7b"
            )
        if C.AGENT_MODEL and C.AGENT_MODEL in names:
            self.model = C.AGENT_MODEL
        else:
            if C.AGENT_MODEL:
                log.warning("Configured model %s not installed; choosing an available one", C.AGENT_MODEL)
            self.model = next(
                (name for name in names if any(k in name.lower() for k in
                                               ("coder", "qwen2.5", "qwen3", "llama3", "mistral"))),
                names[0],
            )
        log.info("Coding agent model: %s", self.model)

    def complete(self, messages: list[dict[str, str]]) -> str:
        import requests

        response = requests.post(
            f"{C.OLLAMA_BASE}/api/chat",
            json={
                "model": self.model,
                "messages": messages,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.2, "num_ctx": 4096, "num_predict": 400},
                "keep_alive": "10m",
            },
            timeout=(3, C.AGENT_REQUEST_TIMEOUT),
        )
        response.raise_for_status()
        return str(response.json()["message"]["content"])


class _OpenAICompatClient:
    def __init__(self) -> None:
        self.base = (C.AGENT_BASE_URL or "https://api.openai.com/v1").rstrip("/")
        self.key = C.AGENT_API_KEY or C.LLM_API_KEY
        if not self.key:
            raise LLMError("An API key is required for the OpenAI-compatible provider")
        self.model = C.AGENT_MODEL or (
            C.LLM_MODEL if C.LLM_PROVIDER != "ollama" else "gpt-4o-mini"
        )

    def complete(self, messages: list[dict[str, str]]) -> str:
        import requests

        response = requests.post(
            f"{self.base}/chat/completions",
            headers={"Authorization": f"Bearer {self.key}"},
            json={
                "model": self.model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 600,
                "response_format": {"type": "json_object"},
            },
            timeout=(3, C.AGENT_REQUEST_TIMEOUT),
        )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"]["content"])


def get_client() -> Any:
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is not None:
            return _CLIENT
        provider = C.AGENT_PROVIDER
        if provider in ("auto", "ollama"):
            try:
                _CLIENT = _OllamaClient()
                return _CLIENT
            except Exception as exc:
                log.info("Ollama not available for the agent: %s", exc)
                if provider == "ollama":
                    raise LLMError(f"Ollama unavailable: {exc}") from exc
        if provider in ("auto", "openai") or C.LLM_API_KEY or C.AGENT_API_KEY:
            _CLIENT = _OpenAICompatClient()
            return _CLIENT
        raise LLMError(
            "No LLM backend available. Install Ollama and run "
            "'ollama pull qwen2.5-coder:7b', or set SAMURAI_LLM_API_KEY."
        )


def _extract_json(text: str) -> Optional[dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.S).strip()
    for candidate in (cleaned,):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, TypeError):
            pass
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        try:
            obj = json.loads(match.group(0))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    try:
        obj = json.loads(cleaned.replace("'", '"'))
        if isinstance(obj, dict):
            return obj
    except (json.JSONDecodeError, TypeError):
        pass
    try:
        pythonised = (
            cleaned.replace("null", "None").replace("true", "True").replace("false", "False")
        )
        obj = ast.literal_eval(pythonised)
        if isinstance(obj, dict):
            return obj
    except (ValueError, SyntaxError):
        pass
    return None


# ------------------------------------------------------------- history ----
def _load_history() -> None:
    global _HISTORY
    if _HISTORY or not C.AGENT_HISTORY_LIMIT:
        return
    try:
        data = json.loads(_HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            _HISTORY = [
                {"role": str(m.get("role", "")), "content": str(m.get("content", ""))}
                for m in data
                if m.get("role") in ("user", "assistant")
            ][-C.AGENT_HISTORY_LIMIT * 2:]
    except (OSError, ValueError, TypeError):
        _HISTORY = []


def _remember_turn(user_text: str, answer: str) -> None:
    global _HISTORY
    with _HISTORY_LOCK:
        _load_history()
        _HISTORY.extend([
            {"role": "user", "content": user_text[:4000]},
            {"role": "assistant", "content": answer[:4000]},
        ])
        _HISTORY = _HISTORY[-C.AGENT_HISTORY_LIMIT * 2:]
        snapshot = list(_HISTORY)
    try:
        _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _HISTORY_FILE.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError as exc:
        log.debug("Could not persist agent history: %s", exc)


# ----------------------------------------------------------- approvals ----
def request_approval(
    description: str, presenter: Optional[Callable[[str], None]] = None,
    timeout: Optional[int] = None,
) -> bool:
    global _PENDING_APPROVAL
    if C.AGENT_AUTO_APPROVE or C._session_auto_approve():
        C.AGENT_AUTO_APPROVE = True
        return True
    event = threading.Event()
    result: dict[str, Any] = {"value": False}
    with _APPROVAL_LOCK:
        if _PENDING_APPROVAL is not None:
            return False
        _PENDING_APPROVAL = {"event": event, "result": result}
    if presenter is not None:
        try:
            presenter(description)
        except Exception:
            log.exception("Approval presenter failed")
    wait_for = timeout or C.AGENT_APPROVAL_TIMEOUT
    event.wait(max(1, wait_for))
    with _APPROVAL_LOCK:
        _PENDING_APPROVAL = None
    return bool(result["value"])


def has_pending_approval() -> bool:
    with _APPROVAL_LOCK:
        return _PENDING_APPROVAL is not None


def resolve_approval(approved: bool) -> None:
    with _APPROVAL_LOCK:
        pending = _PENDING_APPROVAL
    if pending is not None:
        pending["result"]["value"] = bool(approved)
        pending["event"].set()


def is_affirmative(text: str) -> bool:
    lowered = text.strip().casefold()
    return any(word in lowered for word in _YES_WORDS)


def is_negative(text: str) -> bool:
    lowered = text.strip().casefold()
    return any(word in lowered for word in _NO_WORDS)


_ALLOW_ALL_RE = re.compile(
    r"^(?:(?:please|now|ok)\s+)?"
    r"(?:allow|approve|enable|grant|permit)"
    r"(?:\s+(?:all|every|ever|full|everything|any))?"
    r"(?:\s+permissions?)?"
    r"(?:\s+(?:for|during)\s+(?:this\s+|the\s+)?(?:session|chat|now))?"
    r"\s*[.!]?$",
    re.IGNORECASE,
)
_DENY_ALL_RE = re.compile(
    r"^(?:(?:please|now)\s+)?(?:restrict|disable|stop|remove)\s+"
    r"(?:all\s+)?(?:auto\s+)?(?:approve|approval|permissions?|access)"
    r"\s*[.!]?$",
    re.IGNORECASE,
)


def is_session_allow_request(text: str) -> bool:
    """True for phrases like 'allow every permission for this session'."""
    return bool(_ALLOW_ALL_RE.match(text.strip()))


def is_session_deny_request(text: str) -> bool:
    """True for phrases like 'restrict permissions'."""
    return bool(_DENY_ALL_RE.match(text.strip()))


def enable_session_approval() -> None:
    """Approve edits/commands for 12 hours, surviving an app restart."""
    C.AGENT_AUTO_APPROVE = True
    settings = _read_settings()
    settings["auto_approve_until"] = (datetime.now() + timedelta(hours=12)).isoformat()
    try:
        _SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SETTINGS_FILE.write_text(
            json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError as exc:
        log.debug("Could not persist session approval: %s", exc)
    log.info("Auto-approval enabled for this session")


def disable_session_approval() -> None:
    """Restore the per-action approval checks."""
    C.AGENT_AUTO_APPROVE = False
    settings = _read_settings()
    settings.pop("auto_approve_until", None)
    try:
        _SETTINGS_FILE.write_text(
            json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError as exc:
        log.debug("Could not clear session approval: %s", exc)
    log.info("Auto-approval disabled; approvals are required again")


# --------------------------------------------------------------- driver ---
def _notify(notify: Callable[..., None], text: str, speak: bool = False) -> None:
    if not text:
        return
    try:
        notify(text, speak)
    except TypeError:
        notify(text)


def _offline_reply(instruction: str) -> str:
    try:
        import brain

        local = brain._local_conversation(instruction)
        if local:
            return local
    except Exception:
        pass
    lang = i18n.detect_lang(instruction)
    if lang == "hi-IN":
        return "मुझे अभी मॉडल से जुड़ने में परेशानी हो रही है। कृपया Ollama चालू करें और qwen2.5-coder मॉडल इंस्टॉल करें।"
    return (
        "I can't reach a language model right now. Start Ollama and install a coding "
        "model with 'ollama pull qwen2.5-coder:7b', or set SAMURAI_LLM_API_KEY. "
        "I can still handle simple desktop commands like opening an app."
    )


def run(
    instruction: str,
    notify: Callable[..., None],
    cancel_event: Optional[threading.Event] = None,
    approve: Optional[Callable[[str], None]] = None,
) -> str:
    """Run a conversational / coding turn. Returns the final answer."""
    instruction = instruction.strip()
    if not instruction:
        return ""

    def cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    if cancelled():
        return ""

    call_me = re.match(
        r"^(?:call me|my name is|remember my name is)\s+(.+)$",
        instruction,
        re.IGNORECASE,
    )
    if call_me:
        name = set_user_name(call_me.group(1))
        answer = f"Got it — I'll call you {name}. What are we working on?"
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    compile_match = re.match(
        r"^(?:please\s+)?(?:compile|build|syntax\s*check|check)\s+(?:the\s+)?(.+)$",
        instruction,
        re.IGNORECASE,
    )
    run_match = re.match(
        r"^(?:please\s+)?(?:run|execute)\s+(?:the\s+)?([\w./\\-]+\.(?:py|c|cpp|cc|js))\b",
        instruction,
        re.IGNORECASE,
    )
    if compile_match or run_match:
        match = run_match or compile_match
        path_arg = match.group(1).strip().strip('"\' ')
        try:
            answer = compile_code(path_arg, run=bool(run_match))
        except Exception as exc:
            answer = f"I couldn't do that: {exc}"
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    fast_open = re.match(
        r"^(?:(?:please|can you)\s+)?(?:open|launch|start)\s+(.+)$",
        instruction,
        re.IGNORECASE,
    )
    if fast_open:
        name = fast_open.group(1).strip().strip('"\' ')
        try:
            open_app_tool(name)
            answer = f"Sure — {name} is opening now."
        except Exception as exc:
            answer = f"I couldn't open {name}: {exc}"
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    fast_search = re.match(
        r"^(?:(?:please|can you)\s+)?(?:search (?:the web for|for)|google|look up|find on the web)\s+(.+)$",
        instruction,
        re.IGNORECASE,
    )
    if fast_search:
        query = fast_search.group(1).strip().strip('"\' ')
        try:
            answer = web_search_tool(query)
        except Exception as exc:
            answer = f"I couldn't search for that: {exc}"
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    if is_session_allow_request(instruction):
        enable_session_approval()
        answer = (
            "Done — file edits and shell commands are approved for this session. "
            "Say 'restrict permissions' whenever you want the checks back."
        )
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    if is_session_deny_request(instruction):
        disable_session_approval()
        answer = "Approvals are back on. I'll ask before each change or command."
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    work_in = re.match(
        r"^(?:work in|use folder|workspace)\s+(.+)$", instruction, re.IGNORECASE
    )
    if work_in:
        try:
            target = set_workspace(work_in.group(1).strip().strip('"\' '))
            answer = f"Sure, I'll work in {target} from now on. What would you like me to do?"
        except Exception as exc:
            answer = f"I couldn't use that folder: {exc}"
        _remember_turn(instruction, answer)
        _notify(notify, answer, speak=True)
        return answer

    _load_history()
    messages: list[dict[str, str]] = [
        {"role": "system", "content": _system_prompt()}
    ]
    messages.extend(_HISTORY[-C.AGENT_HISTORY_LIMIT * 2:])
    messages.append({"role": "user", "content": instruction[:4000]})

    try:
        client = get_client()
    except Exception as exc:
        log.warning("Coding agent backend unavailable: %s", exc)
        answer = _offline_reply(instruction)
        _notify(notify, answer, speak=True)
        return answer

    steps: list[dict[str, str]] = []
    final_answer = ""
    for step in range(max(1, C.AGENT_MAX_STEPS)):
        if cancelled():
            return ""
        try:
            raw = client.complete(messages + steps)
        except Exception as exc:
            log.warning("Agent LLM call failed: %s", exc)
            final_answer = (
                "Sorry, my model connection dropped while I was working on that. "
                f"({type(exc).__name__})"
            )
            break

        plan = _extract_json(raw)
        if plan is None:
            log.warning("Unparseable agent reply: %s", raw[:300])
            steps.append({
                "role": "user",
                "content": "Your reply was not valid JSON. Reply with one JSON object only.",
            })
            continue

        thought = str(plan.get("thought", ""))[:300]
        if thought:
            log.info("Agent step %d thought: %s", step + 1, thought)
        tool = plan.get("tool")
        args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
        final_answer = str(plan.get("final", "")).strip()

        if not tool or tool in ("final", "done"):
            break

        if tool not in TOOLS:
            steps.append({
                "role": "user",
                "content": f"Unknown tool '{tool}'. Available tools: {', '.join(TOOLS)}.",
            })
            continue

        func, needs_approval = TOOLS[str(tool)]
        if needs_approval:
            preview = ", ".join(
                f"{key}={str(value)[:80]!r}" for key, value in list(args.items())[:3]
            )
            description = f"{tool}({preview})"
            if approve is None and not C.AGENT_AUTO_APPROVE:
                granted = False
            else:
                granted = request_approval(description, presenter=approve)
            if not granted:
                steps.append({
                    "role": "user",
                    "content": "The user declined that action. Do not retry it; "
                               "choose a safe alternative or answer without it.",
                })
                _notify(notify, "Okay, I'll leave that alone.", speak=False)
                continue

        try:
            result = func(**args)
        except TypeError as exc:
            result = f"ERROR: bad arguments for {tool}: {exc}"
        except Exception as exc:
            result = f"ERROR: {type(exc).__name__}: {exc}"
        log.info("Agent tool %s -> %s", tool, str(result)[:200])
        progress = (
            final_answer.strip()
            if final_answer
            else f"Let me {str(tool).replace('_', ' ')}."
        )
        _notify(notify, progress, speak=(step == 0 and len(progress) < 110))
        steps.append({
            "role": "user",
            "content": f"TOOL RESULT ({tool}):\n{str(result)[:10000]}",
        })
    else:
        final_answer = (
            final_answer
            or "I hit my step limit before finishing. Here's where I got to; tell me "
               "if you want me to continue."
        )

    answer = final_answer or "Okay."
    _remember_turn(instruction, answer)
    _notify(notify, answer, speak=True)
    return answer


def chat(
    instruction: str,
    notify: Callable[..., None],
    cancel_event: Optional[threading.Event] = None,
    approve: Optional[Callable[[str], None]] = None,
) -> str:
    """Alias kept for callers that want conversation-only wording."""
    return run(instruction, notify, cancel_event=cancel_event, approve=approve)
