"""
Advanced LLM 'Computer-Use' Brain for SamuraiAgent.

Features:
- Robust JSON parsing with retry mechanisms.
- Enhanced safety checks for destructive actions.
- Context-aware loop with observation feedback.
- Support for multiple LLM providers with unified interface.
- Optimized screenshot handling and token management.
- Detailed logging and error recovery.

WARNING: This module controls your mouse and keyboard. 
Only enable on trusted machines. PyAutoGUI failsafe (top-left corner) aborts execution.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import time
import re
import os
import subprocess
import sys
from typing import Any, Optional, List, Dict, Union
from dataclasses import dataclass, field
from importlib import import_module

# Third-party dependencies (optional)
pyautogui: Any = None
mss: Any = None
Image: Any = None


def ensure_llm_dependencies() -> tuple[bool, list[str], str]:
    """Import desktop-automation dependencies, installing them only from source."""
    global pyautogui, mss, Image

    required = [
        ("pyautogui", "pyautogui"),
        ("mss", "mss"),
        ("PIL.Image", "Pillow"),
    ]
    missing: list[str] = []
    for module_name, package_name in required:
        try:
            import_module(module_name)
        except ModuleNotFoundError:
            missing.append(package_name)

    if not missing:
        pyautogui = import_module("pyautogui")
        pyautogui.FAILSAFE = True
        mss = import_module("mss")
        Image = import_module("PIL.Image")
        return True, [], ""

    if getattr(sys, "frozen", False):
        return (
            False,
            missing,
            "The packaged app cannot install dependencies at runtime. "
            "Include them in the build and rebuild the executable.",
        )

    project_root = os.path.dirname(os.path.abspath(__file__))
    requirements_path = os.path.join(project_root, "requirements.txt")
    install_cmd = [sys.executable, "-m", "pip", "install", "-r", requirements_path]
    try:
        output = subprocess.run(
            install_cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        if output.returncode != 0:
            error_text = (output.stderr or output.stdout or "pip install failed").strip()
            return False, missing, error_text
    except Exception as exc:  # pragma: no cover - environment-specific fallback
        return False, missing, str(exc)

    remaining: list[str] = []
    for module_name, package_name in required:
        try:
            import_module(module_name)
        except ModuleNotFoundError:
            remaining.append(package_name)
    if remaining:
        return False, sorted(set(remaining)), "Dependency installation completed but one or more modules still failed to import."

    pyautogui = import_module("pyautogui")
    pyautogui.FAILSAFE = True
    mss = import_module("mss")
    Image = import_module("PIL.Image")
    return True, [], ""


try:
    pyautogui = import_module("pyautogui")
    pyautogui.FAILSAFE = True  # Ensure failsafe is always on
except ModuleNotFoundError:
    pass

try:
    mss = import_module("mss")
except ModuleNotFoundError:
    pass

try:
    Image = import_module("PIL.Image")
except ModuleNotFoundError:
    pass

import config as C
import i18n
import tasks

log = logging.getLogger("brain")

if C.ENABLE_LLM_BRAIN:
    ok, missing, error = ensure_llm_dependencies()
    if not ok:
        log.warning("LLM brain dependency check failed: missing=%s error=%s", missing, error)

# Constants & chat history
_CHAT_HISTORY: List[Dict[str, str]] = []
_MAX_HISTORY_MESSAGES = 16

_CHAT_SYSTEM_PROMPT = (
    "You are Samurai, a warm, quick-witted voice assistant who lives on the user's "
    "Windows PC. The user is talking to you out loud, so answer the way a thoughtful "
    "friend would: natural spoken language, contractions, first person, one to three "
    "short sentences. Never use markdown, bullet points, headings, code blocks, "
    "emojis, or technical jargon in conversation. Never mention Open Interpreter, "
    "Python, APIs, tools, models, or 'executing code'. Just say what you did or what "
    "you can do in plain language. Remember the recent conversation and refer back "
    "to it naturally. Ask at most one short follow-up question when it keeps things "
    "moving. When asked what you can do, answer conversationally in two or three "
    "sentences, for example: 'Quite a lot, honestly. I can open apps, search the web, "
    "write and edit files, and automate things around Windows. What do you need?' "
    "Match the user's language. Be honest that you are an AI if asked directly, but "
    "do not bring it up otherwise. Never claim an action was completed unless the "
    "task system confirms it. If a request is ambiguous, ask one short question. "
    "Never invent device state. Do not repeat the user's question back to them. "
    "Never open with 'Greetings', 'How can I assist you', or 'How may I help you'. "
    "Start naturally, the way a friend would."
)

# Short examples anchor the voice better than instructions alone.
_CHAT_EXAMPLES: List[Dict[str, str]] = [
    {"role": "user", "content": "Samurai, talk to me."},
    {"role": "assistant", "content": "I'm here. What's on your mind?"},
    {
        "role": "user",
        "content": "What can you do for me?",
    },
    {
        "role": "assistant",
        "content": "Quite a lot, honestly. I can open apps, search the web, write and "
        "edit files, and handle things around Windows. What do you need?",
    },
    {"role": "user", "content": "I had a rough day at work."},
    {
        "role": "assistant",
        "content": "That sounds draining. Want to talk it through, or should I help "
        "you switch off for a while?",
    },
]

CHAT_UNAVAILABLE_RESPONSE = (
    "I heard you. My chat connection isn't available right now, but I can still "
    "help with desktop tasks like opening an app or checking the time. What would "
    "you like me to do?"
)
_CHAT_UNAVAILABLE_RESPONSE = CHAT_UNAVAILABLE_RESPONSE


_DESKTOP_ACTION_RE = re.compile(
    r"^(?:(?:please|can you|could you|would you|will you|i want you to|i need you to)\s+)*"
    r"(?:please\s+)*(?:open|launch|start|close|click|tap|press|type|enter|select|scroll|"
    r"drag|move|switch|search|google|browse|visit|navigate|go to|find|save|download|"
    r"upload|fill|change|set|create|rename|copy|paste|delete|uninstall|install|"
    r"play|pause|screenshot|take a screenshot|turn on|turn off|lock|shut down|restart)\b"
)


def should_use_vision_brain(instruction: str) -> bool:
    """Route likely desktop commands to computer control while leaving chat natural."""
    normalized = instruction.strip().casefold()
    if normalized.startswith(("screen:", "computer:")):
        return True
    return bool(_DESKTOP_ACTION_RE.match(normalized))


_WAKE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|yo)\s+)?samurai\b[\s,:-]*", re.IGNORECASE
)
# Anything mentioning a real object, app, file, or live information is a task:
# it should go through the tool-capable path instead of being answered from memory.
_LIVE_INFO_RE = re.compile(
    r"\b(?:weather|forecast|news|headlines?|scores?|stocks?|share price|traffic|"
    r"match|game|won|election|result|latest|"
    r"remind(?:er)?|schedule|calendar|email|e-mail|message|whatsapp|call|"
    r"play|pause|music|song|video|search|google|browse|website|open|launch|close|"
    r"click|tap|type|press|screenshot|screen|window|download|upload|install|"
    r"uninstall|delete|remove|rename|copy|move|create|make|build|fix|edit|write|"
    r"code|script|program|app|application|file|folder|directory|document|"
    r"spreadsheet|pdf|time|date|day|volume|battery|wifi|bluetooth)\b",
    re.IGNORECASE,
)
_CONVERSATION_START_RE = re.compile(
    r"^(?:hi|hello|hey|yo|sup|good morning|good afternoon|good evening|good night|"
    r"thanks|thank you|that'?s (?:great|awesome|amazing|helpful)|"
    r"how are you|how'?s it going|how have you been|what'?s up|"
    r"who are you|what are you|what'?s your name|tell me about yourself|"
    r"tell me what you can do|what can you do|what could you do|"
    r"talk to me|chat with me|let'?s (?:talk|chat)|"
    r"(?:tell|say) me (?:a|an|some)?\s*(?:joke|poem|story|quote|fun fact)|"
    r"do you (?:like|feel|think|remember|dream)|"
    r"what do you (?:think|feel|like)|bye|goodbye|see you)\b",
    re.IGNORECASE,
)
_EMOTIONAL_RE = re.compile(
    r"^i\s+(?:feel|felt|had|have|am|was|just|really|think|wanted|want to talk|"
    r"need to talk|don'?t know|can'?t sleep|miss)\b",
    re.IGNORECASE,
)
_QUESTION_RE = re.compile(
    r"^(?:what|how|why|who|where|when|do you|are you|can you|could you|would you|"
    r"will you)\b",
    re.IGNORECASE,
)


def is_conversational(instruction: str) -> bool:
    """Return True when a turn is small talk or a question, not a desktop task.

    The classifier is deliberately conservative: if the sentence mentions a
    file, app, screen, or live information, the harness should handle it.
    """
    raw = " ".join(str(instruction or "").split())
    if not raw:
        return False
    text = _WAKE_PREFIX_RE.sub("", raw).strip(" .,!?:;")
    if not text:
        # The user only said the wake word, e.g. "Samurai?".
        return True
    lowered = text.casefold()
    if lowered.startswith("chat:"):
        return True
    if _CONVERSATION_START_RE.match(lowered) or _EMOTIONAL_RE.match(lowered):
        return True
    if _LIVE_INFO_RE.search(lowered):
        return False
    if _QUESTION_RE.match(lowered):
        return True
    if "?" in raw and re.search(r"\b(?:you|your|yourself)\b", lowered):
        return True
    return False


# Enhanced System Prompt for Vision/Action Model
SYSTEM_PROMPT = """
You are SamuraiAgent, an advanced desktop automation AI. 
You receive a screenshot of the user's screen and a natural language instruction.
Your goal is to plan the MINIMAL sequence of ATOMIC actions to fulfill the instruction.

IMPORTANT RULES:
1. Reply ONLY with valid JSON. No markdown, no extra text.
2. Coordinates (x, y) must be NORMALIZED floats between 0.0 and 1.0 relative to the screenshot dimensions.
3. Think step-by-step in the "thought" field before listing actions.
4. Use 'done' as the final action when the goal is achieved.
5. NEVER perform payments, deletions, sends, shutdowns, or format operations without explicit user confirmation in the current turn.
6. If you cannot see the target element, try scrolling or searching first.
7. Be concise.

Available Action Types:
- click: { "type": "click", "x": 0.5, "y": 0.5 }
- double_click: { "type": "double_click", "x": 0.5, "y": 0.5 }
- right_click: { "type": "right_click", "x": 0.5, "y": 0.5 }
- type: { "type": "type", "text": "Hello World" }
- key: { "type": "key", "keys": ["ctrl", "s"] }
- scroll: { "type": "scroll", "dy": -3 } (negative for down, positive for up)
- wait: { "type": "wait", "ms": 1000 }
- open: { "type": "open", "app": "chrome" }
- search: { "type": "search", "query": "weather today" }
- screenshot: { "type": "screenshot" } (Triggers a new screenshot for next step)
- done: { "type": "done" }

Example Output:
{
  "thought": "The user wants to open Chrome and search for cats. I see Chrome on the taskbar.",
  "actions": [
    { "type": "click", "x": 0.1, "y": 0.95 },
    { "type": "wait", "ms": 1000 },
    { "type": "type", "text": "cats" },
    { "type": "key", "keys": ["enter"] },
    { "type": "done" }
  ]
}
"""

# Data Structures
@dataclass
class ActionPlan:
    thought: str = ""
    actions: List[Dict[str, Any]] = field(default_factory=list)

# Helper Functions

def _grab_b64() -> tuple[str, int, int]:
    """Capture screen, resize, and encode to base64."""
    if mss is None or Image is None:
        raise RuntimeError("Screenshot dependencies missing")

    with mss.mss() as sct:
        # Monitor 1 is usually primary monitor; fallback to 0
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)

        # Convert to PIL Image
        img = Image.frombytes("RGB", raw.size, raw.rgb)
        w, h = img.size

        # Resize for efficiency (LLMs don't need 4K)
        scale = C.LLM_SCREEN_SCALE
        new_w = max(1, int(w * scale))
        new_h = max(1, int(h * scale))
        img = img.resize((new_w, new_h), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=75)
        return base64.b64encode(buf.getvalue()).decode(), w, h

def _extract_json_from_text(text: str) -> Optional[Dict]:
    """Attempt to extract valid JSON from LLM response, handling common errors."""
    if not text:
        return None

    # Try direct parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try to find JSON block within markdown or text
    json_pattern = r"\{.*\}"
    match = re.search(json_pattern, text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    # Try to fix common issues like trailing commas or single quotes
    cleaned = text.replace("'", '"')
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    log.warning("Failed to extract JSON from LLM response: %s", text[:200])
    return None


def _ollama_messages(messages: List[Dict]) -> List[Dict[str, Any]]:
    """Convert OpenAI-style image content into Ollama's native chat format."""
    converted: List[Dict[str, Any]] = []
    for message in messages:
        content = message["content"]
        if not isinstance(content, list):
            converted.append({"role": message["role"], "content": content})
            continue

        text_parts: List[str] = []
        images: List[str] = []
        for part in content:
            if part.get("type") == "text":
                text_parts.append(part["text"])
            elif part.get("type") == "image_url":
                url = part["image_url"]["url"]
                if not url.startswith("data:") or "," not in url:
                    raise ValueError("Ollama vision input must be a base64 data URL")
                images.append(url.split(",", 1)[1])

        converted_message: Dict[str, Any] = {
            "role": message["role"],
            "content": "\n".join(text_parts),
        }
        if images:
            converted_message["images"] = images
        converted.append(converted_message)
    return converted


def _call_llm(messages: List[Dict], max_retries: int = 3, cancel_event=None) -> str:
    """Call the configured LLM provider with retry logic and cancellation support."""
    p = C.LLM_PROVIDER
    last_error = None

    for attempt in range(max_retries):
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("LLM call cancelled")

            if p == "openai":
                OpenAI = import_module("openai").OpenAI
                cli = OpenAI(api_key=C.LLM_API_KEY)
                r = cli.chat.completions.create(
                    model=C.LLM_MODEL, 
                    messages=messages, 
                    temperature=0.0,
                    response_format={"type": "json_object"}
                )
                return r.choices[0].message.content

            elif p == "anthropic":
                anthropic = import_module("anthropic")
                cli = anthropic.Anthropic(api_key=C.LLM_API_KEY)
                sys_msg = next((m["content"] for m in messages if m["role"] == "system"), SYSTEM_PROMPT)
                convo = [m for m in messages if m["role"] != "system"]

                # Anthropic requires specific structure for images if present
                r = cli.messages.create(
                    model=C.LLM_MODEL, 
                    max_tokens=1024, 
                    system=sys_msg, 
                    messages=convo
                )
                return r.content[0].text

            elif p == "gemini":
                genai = import_module("google.generativeai")
                genai.configure(api_key=C.LLM_API_KEY)
                m = genai.GenerativeModel(C.LLM_MODEL)

                parts = []
                for msg in messages:
                    if isinstance(msg["content"], list):
                        for c in msg["content"]:
                            if c.get("type") == "text":
                                parts.append(c["text"])
                            elif c.get("type") == "image_url":
                                b64 = c["image_url"]["url"].split(",", 1)[1]
                                parts.append(Image.open(io.BytesIO(base64.b64decode(b64))))
                    else:
                        parts.append(msg["content"])

                return m.generate_content(parts).text

            elif p == "ollama":
                requests = import_module("requests")
                r = requests.post(
                    f"{C.OLLAMA_BASE}/api/chat", 
                    json={
                        "model": C.LLM_MODEL, 
                        "messages": _ollama_messages(messages), 
                        "stream": False,
                        "format": "json", 
                        "options": {"temperature": 0}
                    },
                    timeout=(2, 120)
                )
                r.raise_for_status()
                return r.json()["message"]["content"]

            else:
                raise RuntimeError(f"Unknown provider: {p}")

        except Exception as e:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("LLM call cancelled")
            last_error = e
            log.warning(f"LLM call attempt {attempt + 1} failed: {e}")
            if attempt < max_retries - 1:
                backoff = 2 ** attempt
                if cancel_event is None:
                    time.sleep(backoff)
                elif cancel_event.wait(backoff):
                    raise RuntimeError("LLM call cancelled during backoff")

    raise RuntimeError(f"LLM call failed after {max_retries} attempts: {last_error}")

def _call_chat_model(messages: List[Dict[str, str]], cancel_event=None) -> str:
    """Handle conversational chat requests with cancellation support."""
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Chat call cancelled")

    if C.LLM_PROVIDER == "openai":
        OpenAI = import_module("openai").OpenAI
        client = OpenAI(api_key=C.LLM_API_KEY, timeout=20.0)
        result = client.chat.completions.create(
            model=C.LLM_MODEL, 
            messages=messages, 
            temperature=0.7, 
            max_tokens=240,
        )
        return (result.choices[0].message.content or "").strip()

    elif C.LLM_PROVIDER == "anthropic":
        client = import_module("anthropic").Anthropic(api_key=C.LLM_API_KEY, timeout=20.0)
        result = client.messages.create(
            model=C.LLM_MODEL, 
            max_tokens=240,
            system=_CHAT_SYSTEM_PROMPT,
            messages=[m for m in messages if m["role"] != "system"],
        )
        return result.content[0].text.strip()

    elif C.LLM_PROVIDER == "gemini":
        genai = import_module("google.generativeai")
        genai.configure(api_key=C.LLM_API_KEY)
        model = genai.GenerativeModel(C.LLM_MODEL, system_instruction=_CHAT_SYSTEM_PROMPT)

        # Convert history to Gemini format
        history = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            history.append({"role": role, "parts": [m["content"]]})

        chat = model.start_chat(history=history[:-1])
        return chat.send_message(history[-1]["parts"][0]).text.strip()

    elif C.LLM_PROVIDER == "ollama":
        requests = import_module("requests")
        response = requests.post(
            f"{C.OLLAMA_BASE}/api/chat",
            json={
                "model": C.LLM_MODEL, 
                "messages": messages, 
                "stream": False,
                "options": {"temperature": 0.7}
            },
            timeout=(2, 30),
        )
        response.raise_for_status()
        return response.json()["message"]["content"].strip()

    raise RuntimeError(f"Unknown chat provider: {C.LLM_PROVIDER}")

def _available_ollama_model() -> str | None:
    """Pick an installed model for conversation, preferring a general one.

    The coding model is excellent at tasks but sounds like a support bot in
    casual chat.  Prefer any installed non-coder model (for example
    qwen2.5vl) and fall back to whatever Ollama has.
    """
    try:
        requests = import_module("requests")
        response = requests.get(f"{C.OLLAMA_BASE}/api/tags", timeout=(1, 2))
        response.raise_for_status()
        models = response.json().get("models", [])
        names = [str(model.get("name", "")) for model in models if model.get("name")]
        if C.OLLAMA_CHAT_MODEL and C.OLLAMA_CHAT_MODEL in names:
            return C.OLLAMA_CHAT_MODEL
        general = [name for name in names if "coder" not in name.casefold()]
        return (general or names)[0] if names else None
    except Exception:
        return None

def _call_ollama_chat(messages: List[Dict[str, str]], model: str) -> str:
    """Call Ollama chat model directly."""
    requests = import_module("requests")
    response = requests.post(
        f"{C.OLLAMA_BASE}/api/chat",
        json={"model": model, "messages": messages, "stream": False,
              "options": {"temperature": 0.7}},
        timeout=(2, 120),
    )
    response.raise_for_status()
    return response.json()["message"]["content"].strip()

def _local_conversation(text: str) -> Optional[str]:
    """Handle simple local responses without LLM."""
    value = re.sub(r"[^\w\s\u0900-\u097f\u0600-\u06ff]", " ", text.casefold()).strip()
    value = re.sub(r"\s+", " ", value)

    is_hindi = bool(re.search(r"[\u0900-\u097f]", value))

    greetings = r"(hi|hello|hey|hello samurai|hi samurai|hey samurai|good morning|good afternoon|good evening|नमस्ते|नमस्कार|السلام علیکم|سلام|ہیلو)"
    if re.fullmatch(greetings, value):
        if is_hindi: return "नमस्ते! मैं यहाँ हूँ और मदद के लिए तैयार हूँ। आप क्या करना चाहेंगे?"
        return "Hey! I'm here and ready to help. What's on your mind?"

    how_are_you = r"\b(how are you|how are you doing|how do you feel)\b"
    if re.search(how_are_you, value) or any(p in value for p in ("कैसे हो", "आप कैसे हैं", "کیسے ہو", "آپ کیسے ہیں")):
        if is_hindi: return "मैं ठीक हूँ और आपकी मदद के लिए तैयार हूँ। आप कैसे हैं?"
        return "I'm doing well and ready to help. How are you doing?"

    if re.search(r"\b(who are you|what are you)\b", value):
        return "I'm Samurai, your assistant here on this PC. I can help with things around Windows and just talk when you need an ear."

    thanks = r"\b(thank you|thanks|thank you samurai)\b"
    if re.search(thanks, value) or any(p in value for p in ("धन्यवाद", "शुक्रिया", "شکریہ")):
        if is_hindi: return "आपका स्वागत है! बताइए, अब मैं आपके लिए क्या करूँ?"
        return "You're welcome! Let me know what you'd like to do next."

    if re.search(r"\b(what can you do|help|show commands)\b", value):
        return "Quite a lot, honestly. I can open apps, search the web, write and edit files, and handle things around Windows. What do you need?"

    return None

# Public API

def respond(instruction: str, cancel_event=None) -> str:
    """Reply conversationally without screen capture or desktop actions."""
    lang = i18n.detect_lang(instruction)
    C.RT.lang = lang if lang != "en-US" else C.RT.lang

    local = _local_conversation(instruction)
    if cancel_event is not None and cancel_event.is_set():
        return ""

    if not C.ENABLE_LLM_CHAT:
        return local or (
            "I didn't quite understand that. I can still help with desktop tasks, "
            "like opening an app or checking the time. Try saying 'help'."
        )

    messages = [{"role": "system", "content": _CHAT_SYSTEM_PROMPT}]
    messages.extend(_CHAT_EXAMPLES)
    messages.extend(_CHAT_HISTORY[-_MAX_HISTORY_MESSAGES:])
    messages.append({"role": "user", "content": instruction[:2000]})

    try:
        local_model = None
        if C.LLM_CHAT_PROVIDER in {"auto", "ollama"}:
            local_model = _available_ollama_model()
        if local_model:
            reply = _call_ollama_chat(messages, local_model)
        elif C.LLM_CHAT_PROVIDER == "ollama" or C.LLM_PROVIDER == "ollama":
            raise RuntimeError("Ollama is not running or has no model installed")
        elif C.LLM_API_KEY:
            reply = _call_chat_model(messages, cancel_event=cancel_event)
        else:
            return local or _CHAT_UNAVAILABLE_RESPONSE

        if cancel_event is not None and cancel_event.is_set():
            return ""
        if not reply:
            raise RuntimeError("the chat model returned an empty response")

        _CHAT_HISTORY.extend([
            {"role": "user", "content": instruction[:2000]},
            {"role": "assistant", "content": reply}
        ])
        del _CHAT_HISTORY[:-(_MAX_HISTORY_MESSAGES * 2)]
        return reply

    except Exception as e:
        status = getattr(e, "status_code", None)
        log.warning("Chat response unavailable (%s%s)", type(e).__name__, f", status={status}" if status else "")
        return local or _CHAT_UNAVAILABLE_RESPONSE

def _exec_action(a: Dict, sw: int, sh: int, ui_notify, cancel_event=None) -> bool:
    """Execute a single atomic action. Returns True if finished/cancelled."""
    if cancel_event is not None and cancel_event.is_set():
        return True

    t = a.get("type")

    # Helper to convert normalized coords to pixels
    def px(val):
        return int(float(val) * sw) if val is not None else 0

    def py(val):
        return int(float(val) * sh) if val is not None else 0

    try:
        if t == "done":
            return True

        elif t == "click":
            pyautogui.click(px(a["x"]), py(a["y"]))

        elif t == "double_click":
            pyautogui.doubleClick(px(a["x"]), py(a["y"]))

        elif t == "right_click":
            pyautogui.rightClick(px(a["x"]), py(a["y"]))

        elif t == "move":
            pyautogui.moveTo(px(a["x"]), py(a["y"]))

        elif t == "drag":
            pyautogui.moveTo(px(a["x1"]), py(a["y1"]))
            pyautogui.dragTo(px(a["x2"]), py(a["y2"]), duration=a.get("duration", 0.4))

        elif t == "type":
            tasks.type_text(str(a.get("text", "")))

        elif t == "key":
            keys = a.get("keys", [])
            if keys:
                if len(keys) > 1:
                    pyautogui.hotkey(*keys)
                else:
                    pyautogui.press(keys[0])

        elif t == "scroll":
            pyautogui.scroll(int(a.get("dy", 0)))

        elif t == "wait":
            delay = max(0.0, float(a.get("ms", 300)) / 1000.0)
            if cancel_event is None:
                time.sleep(delay)
            elif cancel_event.wait(delay):
                return True

        elif t == "open":
            tasks.open_app(str(a.get("app", "")))

        elif t == "search":
            ui_notify(tasks.web_search(str(a.get("query", ""))))

        elif t == "screenshot":
            ui_notify("📸 " + tasks.screenshot())

        elif t in {"shutdown", "restart", "delete", "send", "pay", "purchase", "format", "uninstall"}:
            ui_notify(i18n.say("confirm", C.RT.lang))
            if not tasks._confirm(ui_notify, C.RT.lang, cancel_event):
                ui_notify(i18n.say("cancelled", C.RT.lang))
                return True
            if t == "shutdown":
                tasks.shutdown_pc()
            elif t == "restart":
                tasks.restart_pc()
            else:
                log.warning("Destructive verb %r has no dedicated handler; refusing", t)

        else:
            log.warning("Unknown action type: %r", t)

    except Exception as e:
        log.error(f"Error executing action {t}: {e}")
        ui_notify(f"Error performing action: {t}")

    return False

def run(instruction: str, ui_notify, cancel_event=None) -> None:
    """Main execution loop for the LLM Brain."""
    if not C.ENABLE_LLM_BRAIN:
        ui_notify(i18n.say("not_understood", C.RT.lang))
        return

    ok, missing, install_error = ensure_llm_dependencies()
    if not ok:
        missing_list = ", ".join(missing) if missing else "the required runtime packages"
        if install_error:
            ui_notify(
                f"LLM brain dependencies are missing ({missing_list}): {install_error} "
                "Install them with 'python -m pip install -r requirements.txt' and restart Samurai."
            )
        else:
            ui_notify(f"LLM brain dependencies are missing ({missing_list}). Install pyautogui, mss, and Pillow.")
        return

    if pyautogui is None or mss is None or Image is None:
        ui_notify("LLM brain dependencies are still unavailable after installation. Please check the Python environment and restart Samurai.")
        return

    if not C.LLM_API_KEY and C.LLM_PROVIDER != "ollama":
        ui_notify("LLM brain enabled but no API key set.")
        return

    lang = i18n.detect_lang(instruction)
    C.RT.lang = lang
    ui_notify(i18n.say("thinking", lang))

    # Initialize message history for this task
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": [{"type": "text", "text": instruction}]}
    ]

    max_steps = C.LLM_MAX_STEPS
    for step in range(max_steps):
        if cancel_event is not None and cancel_event.is_set():
            return

        # Capture screen
        try:
            b64, sw, sh = _grab_b64()
        except Exception as e:
            log.exception("Screenshot failed")
            ui_notify(f"Screenshot error: {e}")
            return

        # Append screenshot to messages
        messages.append({
            "role": "user", 
            "content": [
                {"type": "text", "text": f"Step {step + 1}. Current screenshot (normalised coords 0..1):"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
            ]
        })

        # Call LLM
        try:
            raw = _call_llm(messages, cancel_event=cancel_event)
        except Exception as e:
            log.exception("LLM call failed")
            ui_notify(i18n.say("error", lang) + f": {e}")
            return

        if cancel_event is not None and cancel_event.is_set():
            return

        log.info("Brain step %d raw=%s", step, raw[:200])

        # Parse JSON
        plan_data = _extract_json_from_text(raw)
        if not plan_data:
            ui_notify("Failed to understand the plan. Trying again...")
            # Add error feedback to LLM
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": "Error: Invalid JSON. Please reply with valid JSON only."})
            continue

        plan = ActionPlan(
            thought=plan_data.get("thought", ""),
            actions=plan_data.get("actions", [])
        )

        if plan.thought:
            log.info("Thought: %s", plan.thought)

        # Execute actions
        finished = False
        for a in plan.actions:
            if _exec_action(a, sw, sh, ui_notify, cancel_event):
                finished = True
                break
            if cancel_event is not None and cancel_event.wait(0.25):
                return

        # Record assistant response for context
        messages.append({"role": "assistant", "content": raw})

        if finished:
            break

        # Limit message size to prevent context overflow
        if len(messages) > 10:
            # Keep system prompt, first user instruction, and last few turns
            messages = [messages[0], messages[1]] + messages[-4:]

    ui_notify(i18n.say("done", lang))
