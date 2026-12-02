"""Central configuration for SamuraiAgent.

This module was `import config as C`-ed from every other file in the
original code but never actually existed, which is the #1 reason nothing
ran. Fill in real values (especially LLM_API_KEY) before shipping.
"""
from __future__ import annotations
import json
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

APP_NAME = "SamuraiAgent"
PLATFORM = sys.platform  # 'win32' | 'darwin' | 'linux'

def resource_path(relative_path: str) -> str:
    """Resolve a bundled resource in development and PyInstaller builds."""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


_APP_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
LOG_PATH = os.path.join(_APP_DIR, "samurai_agent.log")

# --------------------------------------------------------------------- UI --
AGENT_CM_W = 5.0
AGENT_CM_H = 5.0
CORNER_MARGIN_PX = 24
FLOAT_ABOVE_TASKBAR = True

# Point these at real assets. SPRITE_GLOB (e.g. "assets/frame_*.png") wins
# if it matches anything; otherwise IDLE_IMAGE is used; otherwise the app
# draws a text placeholder so it still runs with no art at all.
ASSET_DIR = resource_path("assets")
SPRITE_GLOB = os.path.join(ASSET_DIR, "frame_*.png")
IDLE_IMAGE = os.path.join(ASSET_DIR, "idle.png")

# ------------------------------------------------------------------ hotkeys --
# pynput.keyboard.GlobalHotKeys format
HK_TOGGLE_LISTEN = "<ctrl>+<alt>+s"
HK_QUIT = "<ctrl>+<alt>+q"
HK_CYCLE_LANG = "<ctrl>+<alt>+l"

# ------------------------------------------------------------------ startup --
AUTO_START_AT_BOOT = False  # do not launch automatically at Windows login

# --------------------------------------------------------------------- LLM --
# WARNING: the LLM brain can control the mouse and keyboard and sends screenshots
# to the configured provider. Enable only on a trusted machine. It is off by
# default; the coding agent handles ordinary requests. Say "screen: ..." or set
# SAMURAI_ENABLE_LLM_BRAIN=true to use computer control explicitly.
ENABLE_LLM_BRAIN = os.getenv(
    "SAMURAI_ENABLE_LLM_BRAIN", "false"
).strip().lower() in {"1", "true", "yes", "on"}
LLM_PROVIDER = os.getenv("SAMURAI_LLM_PROVIDER", "ollama")  # anthropic|openai|gemini|ollama
LLM_API_KEY = os.getenv("SAMURAI_LLM_API_KEY", "")
LLM_MODEL = os.getenv(
    "SAMURAI_LLM_MODEL",
    "qwen2.5vl:3b" if LLM_PROVIDER == "ollama" else "claude-sonnet-4-6",
)
ENABLE_LLM_CHAT = os.getenv(
    "SAMURAI_ENABLE_LLM_CHAT", "true"
).strip().lower() in {"1", "true", "yes", "on"}
LLM_CHAT_PROVIDER = os.getenv("SAMURAI_CHAT_PROVIDER", "auto").strip().lower()
OLLAMA_CHAT_MODEL = os.getenv("SAMURAI_OLLAMA_CHAT_MODEL", "").strip()
try:
    MICROPHONE_DEVICE_INDEX = int(os.getenv("SAMURAI_MIC_DEVICE_INDEX", ""))
except ValueError:
    MICROPHONE_DEVICE_INDEX = None
LLM_SCREEN_SCALE = 0.5   # downscale screenshots before sending to the LLM
LLM_MAX_STEPS = 8
OLLAMA_BASE = os.getenv("OLLAMA_BASE", "http://localhost:11434")

# NOTE: set SAMURAI_LLM_API_KEY in the environment for remote providers (OpenAI/Anthropic/Gemini).

# ----------------------------------------------------------- coding agent --
# Codex-style agent: reads/writes files, runs commands, keeps conversation
# context, and answers in plain language. Tools are confined to AGENT_WORKSPACE.
def _env_flag(name: str, default: bool) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in {
        "1", "true", "yes", "on"
    }


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except (TypeError, ValueError):
        return default


ENABLE_CODING_AGENT = _env_flag("SAMURAI_ENABLE_CODING_AGENT", True)
# Empty workspace means "the folder the app was started from". Override with
# SAMURAI_WORKSPACE or say "work in <path>" to the agent at runtime.
AGENT_WORKSPACE = os.getenv("SAMURAI_WORKSPACE", "").strip()
AGENT_PROVIDER = os.getenv("SAMURAI_AGENT_PROVIDER", "auto").strip().lower()  # auto|ollama|openai
AGENT_MODEL = os.getenv("SAMURAI_AGENT_MODEL", "qwen2.5-coder:3b").strip()
AGENT_BASE_URL = os.getenv("SAMURAI_AGENT_BASE_URL", "").strip()  # OpenAI-compatible endpoint
AGENT_API_KEY = os.getenv("SAMURAI_AGENT_API_KEY", "").strip()
AGENT_MAX_STEPS = int(os.getenv("SAMURAI_AGENT_MAX_STEPS", "12"))
AGENT_HISTORY_LIMIT = int(os.getenv("SAMURAI_AGENT_HISTORY_LIMIT", "8"))
AGENT_REQUEST_TIMEOUT = int(os.getenv("SAMURAI_AGENT_TIMEOUT", "180"))
AGENT_COMMAND_TIMEOUT = int(os.getenv("SAMURAI_AGENT_CMD_TIMEOUT", "60"))
AGENT_APPROVAL_TIMEOUT = int(os.getenv("SAMURAI_AGENT_APPROVAL_TIMEOUT", "30"))
# Off by default: every file write / command needs a spoken or typed "yes".
# Saying "allow all for this session" stores a 12-hour expiry, so the choice
# survives an app restart but still expires on its own.
_AGENT_SETTINGS = Path.home() / ".samurai_agent" / "settings.json"


def _session_auto_approve() -> bool:
    try:
        data = json.loads(_AGENT_SETTINGS.read_text(encoding="utf-8"))
        raw = data.get("auto_approve_until")
        if isinstance(raw, (int, float)):
            return float(raw) > time.time()
        if isinstance(raw, str):
            return datetime.fromisoformat(raw).timestamp() > time.time()
        return False
    except (OSError, ValueError, TypeError):
        return False


AGENT_AUTO_APPROVE = _env_flag("SAMURAI_AGENT_AUTO_APPROVE", False) or _session_auto_approve()

# ------------------------------------------- Open Interpreter harness --------
# The GUI runs on the system Python; Open Interpreter 0.4.3 runs in a separate
# Python 3.12 runtime (see harness.py).  It is enabled by default, but the app
# silently falls back to the native coding agent if the runtime is missing.
ENABLE_OPEN_INTERPRETER = _env_flag("SAMURAI_ENABLE_OPEN_INTERPRETER", True)
OPEN_INTERPRETER_PYTHON = os.getenv("SAMURAI_OI_PYTHON", "").strip()
OPEN_INTERPRETER_MODEL = os.getenv("SAMURAI_OI_MODEL", "").strip()
OPEN_INTERPRETER_API_KEY = os.getenv("SAMURAI_OI_API_KEY", "").strip()
OPEN_INTERPRETER_API_BASE = os.getenv("SAMURAI_OI_API_BASE", "").strip()
# Let `agent:` / `code:` commands go to Open Interpreter too.  Off by default
# because the dedicated coding agent has tighter workspace approvals.
OPEN_INTERPRETER_HANDLES_AGENT = _env_flag("SAMURAI_OI_HANDLES_AGENT", False)
OPEN_INTERPRETER_TIMEOUT = _env_int("SAMURAI_OI_TIMEOUT", 600)
OPEN_INTERPRETER_STARTUP_TIMEOUT = _env_int("SAMURAI_OI_STARTUP_TIMEOUT", 180)
OPEN_INTERPRETER_CONTEXT_WINDOW = _env_int("SAMURAI_OI_CONTEXT_WINDOW", 16000)
OPEN_INTERPRETER_MAX_TOKENS = _env_int("SAMURAI_OI_MAX_TOKENS", 2000)
OPEN_INTERPRETER_MAX_OUTPUT = _env_int("SAMURAI_OI_MAX_OUTPUT", 4000)
try:
    OPEN_INTERPRETER_TEMPERATURE = float(os.getenv("SAMURAI_OI_TEMPERATURE", "0.3"))
except ValueError:
    OPEN_INTERPRETER_TEMPERATURE = 0.3
OPEN_INTERPRETER_VISION = _env_flag("SAMURAI_OI_VISION", False)

# --------------------------------------------------------------- languages --
LANGUAGES = {
    "en-US": {"label": "English (US)", "stt": "en-US", "tts": "en-US-GuyNeural"},
    "en-GB": {"label": "English (UK)", "stt": "en-GB", "tts": "en-GB-RyanNeural"},
    "hi-IN": {"label": "हिन्दी",        "stt": "hi-IN", "tts": "hi-IN-MadhurNeural"},
}


@dataclass
class _Runtime:
    """Mutable process-wide state (was `C.RT` in the original code)."""
    lang: str = "en-US"
    busy: bool = False
    asleep: bool = False
    confirming: bool = False


RT = _Runtime()
