"""Open Interpreter worker process for SamuraiAgent.

This file is intentionally standalone: it is launched by ``harness.py`` with a
Python 3.12 interpreter that has ``open-interpreter`` installed.  The GUI
process (Python 3.13/3.14) must not import this file directly.

Protocol (one JSON object per line on stdout):
    {"type": "ready", ...}
    {"type": "assistant", "content": "..."}
    {"type": "code", "format": "python", "content": "..."}
    {"type": "output", "content": "..."}
    {"type": "warning", "content": "..."}
    {"type": "done", "content": "final answer"}
    {"type": "error", "content": "short error", "detail": "traceback"}

Requests (one JSON object per line on stdin):
    {"text": "...", "workspace": "C:\\path"}
    {"command": "shutdown"}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path


def _redirect_output():
    """Keep OI's terminal output away from the JSON protocol stream.

    We duplicate the original stdout pipe, then point fd 1/2 at a log file.
    Everything Open Interpreter or a generated program prints goes to the log;
    only explicit ``emit()`` calls reach the parent.
    """
    try:
        protocol_fd = os.dup(1)
    except OSError:
        protocol_fd = None

    log_path = os.environ.get("SAMURAI_OI_LOG", "").strip()
    if log_path:
        try:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            log_fd = os.open(
                log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644
            )
            os.dup2(log_fd, 1)
            os.dup2(log_fd, 2)
            os.close(log_fd)
        except OSError:
            pass

    try:
        sys.stdout = os.fdopen(1, "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stderr = sys.stdout
    except OSError:
        pass

    if protocol_fd is None:
        return sys.stdout
    return os.fdopen(
        protocol_fd, "w", encoding="utf-8", errors="replace", buffering=1
    )


_PROTOCOL = _redirect_output()


def emit(event: dict) -> None:
    try:
        _PROTOCOL.write(json.dumps(event, ensure_ascii=False) + "\n")
        _PROTOCOL.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


SAMURAI_INSTRUCTIONS = """\
You are Samurai, a warm, human-sounding voice assistant living on this Windows PC.

The user is speaking to you through SamuraiAgent's Qt interface and your final
message is read aloud. Write it the way you would say it out loud:
- Conversation: one to three short sentences, first person, contractions.
- No markdown, headings, bullet lists, code blocks, emojis, or technical jargon.
- Never mention Open Interpreter, Python, Jupyter, APIs, tools, models, kernels, or
  "executing code". Say what you did or what you can do in plain language.
- Never open with "Greetings" or "How can I assist you". Talk like a friend.
- If the user is just chatting, answer naturally and do not write code.
- When asked what you can do, answer conversationally, for example: "Quite a lot,
  honestly. I can open apps, search the web, write and edit files, and automate
  things around Windows. What do you need?"
- Match the user's language (English or Hindi).

You can execute Python and shell code on this machine through Open Interpreter.
A Python module called `samurai` is already imported in the kernel. Prefer it
for SamuraiAgent-specific desktop actions:

  samurai.open_app("notepad")
  samurai.web_search("weather today")
  samurai.screenshot()
  samurai.type_text("hello")
  samurai.press("ctrl", "s")
  samurai.read_file("notes.txt")
  samurai.write_file("notes.txt", "hello")
  samurai.list_dir(".")
  samurai.run_command("dir")
  samurai.time_now()

Use the normal Open Interpreter computer API (computer.mouse, computer.keyboard,
computer.display, computer.clipboard) for GUI steps that are not covered by
`samurai`. Inspect the screen before clicking when you are unsure.

When the user asks you to do something on the computer, use the tools, then give
a short spoken confirmation in the past tense: what changed and anything they
need to know. Do not read code, logs, or file contents aloud. If something
failed, say so plainly and offer one next step. If a step needs clarification,
ask one short question instead of guessing.

Safety:
- Never delete files, uninstall software, shut down the PC, send messages, make
  payments, or change account settings unless the user explicitly asked for it
  in this turn.
- Do not run destructive shell commands. SamuraiAgent's `samurai.run_command`
  applies a denylist; use it instead of raw shell for commands.
- If a request is ambiguous or destructive, ask one short clarifying question
  instead of guessing.
- Do not ask for permission to run ordinary, reversible code. Execute it and
  report the result.
"""


class _Collector:
    """Convert Open Interpreter's start/content/end chunks into clean events."""

    def __init__(self) -> None:
        self.final = ""
        self.last_output = ""
        self._message = ""
        self._code = ""
        self._console = ""

    def feed(self, chunk) -> None:
        if not isinstance(chunk, dict):
            return
        kind = chunk.get("type")
        content = chunk.get("content", "")
        if content is None:
            content = ""
        if not isinstance(content, str):
            try:
                content = json.dumps(content, ensure_ascii=False)
            except (TypeError, ValueError):
                content = str(content)

        if kind == "message":
            self._feed_message(chunk, content)
        elif kind == "code":
            self._feed_code(chunk, content)
        elif kind == "console":
            self._feed_console(chunk, content)
        elif kind == "confirmation":
            emit({
                "type": "warning",
                "content": "Open Interpreter requested confirmation; auto-run is enabled.",
            })

    def _feed_message(self, chunk: dict, content: str) -> None:
        if chunk.get("start"):
            self._message = ""
        if chunk.get("role") in (None, "assistant"):
            self._message += content
        if chunk.get("end"):
            text = self._message.strip()
            if text:
                self.final = text
                emit({"type": "assistant", "content": text})
            self._message = ""

    def _feed_code(self, chunk: dict, content: str) -> None:
        if chunk.get("start"):
            self._code = ""
        self._code += content
        if chunk.get("end"):
            code = self._code.strip()
            if code:
                emit({
                    "type": "code",
                    "format": chunk.get("format", ""),
                    "content": code[:8000],
                })
            self._code = ""

    def _feed_console(self, chunk: dict, content: str) -> None:
        if chunk.get("format") == "active_line":
            return
        if chunk.get("start"):
            self._console = ""
        self._console += content
        if chunk.get("end"):
            output = self._console.strip()
            if output:
                self.last_output = output[-4000:]
                emit({"type": "output", "content": self.last_output})
            self._console = ""

    def finish(self) -> str:
        text = self._message.strip()
        if text:
            self.final = text
        if self.final:
            return self.final
        if self.last_output:
            return self.last_output[:1200]
        return "Done."


def _build_interpreter(args) -> object:
    # Imported only after stdout/stderr have been redirected.
    from interpreter import interpreter as oi

    model = _env("SAMURAI_OI_MODEL", "openai/qwen2.5-coder:3b")
    api_base = _env("SAMURAI_OI_API_BASE")
    api_key = _env("SAMURAI_OI_API_KEY")

    oi.auto_run = True
    oi.offline = True
    oi.verbose = False
    oi.conversation_history = False
    oi.max_output = _env_int("SAMURAI_OI_MAX_OUTPUT", 4000)
    oi.llm.model = model
    oi.llm.temperature = _env_float("SAMURAI_OI_TEMPERATURE", 0.3)
    oi.llm.context_window = _env_int("SAMURAI_OI_CONTEXT_WINDOW", 16000)
    oi.llm.max_tokens = _env_int("SAMURAI_OI_MAX_TOKENS", 2000)
    if api_base:
        oi.llm.api_base = api_base
        if model.startswith("ollama/"):
            os.environ.setdefault("OLLAMA_HOST", api_base)
    if api_key:
        oi.llm.api_key = api_key
    elif model.startswith("openai/") or model.startswith("ollama/"):
        # Ollama's OpenAI-compatible endpoint ignores the key; LiteLLM still
        # requires a non-empty value.
        oi.llm.api_key = "local"

    oi.computer.import_computer_api = True
    oi.computer.import_skills = False
    oi.computer.emit_images = _env_bool("SAMURAI_OI_VISION", False)
    oi.custom_instructions = SAMURAI_INSTRUCTIONS
    return oi


def _preload_tools(oi) -> tuple[bool, str]:
    """Import samurai_tools into the kernel and make `computer` available."""
    prelude = (
        "import samurai_tools as samurai\n"
        "from interpreter import interpreter as _samurai_oi\n"
        "computer = _samurai_oi.computer\n"
        "print('SamuraiAgent tools ready')\n"
    )
    try:
        messages = oi.computer.run("python", prelude, display=False)
    except Exception as exc:
        return False, str(exc)
    text = " ".join(
        str(item.get("content", ""))
        for item in (messages or [])
        if isinstance(item, dict)
    ).strip()
    if "Traceback" in text or "ModuleNotFoundError" in text or "ImportError" in text:
        return False, text[-800:]
    return True, text[-400:]


def _apply_workspace(workspace: str) -> None:
    if not workspace:
        return
    try:
        Path(workspace).expanduser().resolve().mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    try:
        os.chdir(workspace)
    except OSError:
        return
    try:
        import samurai_tools

        samurai_tools.set_workspace(workspace)
    except Exception:
        pass


def _run_turn(oi, text: str, workspace: str) -> None:
    _apply_workspace(workspace)

    # Point the Jupyter kernel at the same working directory.  This is a
    # separate process from the worker, so os.chdir() above is not enough.
    if workspace:
        try:
            quoted = json.dumps(str(Path(workspace).resolve()))
            oi.computer.run(
                "python",
                "import os\n"
                "import samurai_tools as samurai\n"
                f"samurai.set_workspace({quoted})\n"
                f"os.chdir({quoted})\n"
                "print(os.getcwd())",
                display=False,
            )
        except Exception:
            pass

    collector = _Collector()
    try:
        for chunk in oi.chat(text, display=False, stream=True):
            collector.feed(chunk)
    except Exception as exc:
        emit({
            "type": "error",
            "content": f"{type(exc).__name__}: {exc}",
            "detail": traceback.format_exc()[-4000:],
        })
        return
    finally:
        oi.responding = False
    emit({"type": "done", "content": collector.finish()})


def main() -> int:
    parser = argparse.ArgumentParser(description="SamuraiAgent Open Interpreter worker")
    parser.add_argument("--self-test", action="store_true")
    args, _ = parser.parse_known_args()

    try:
        oi = _build_interpreter(args)
    except Exception as exc:
        emit({
            "type": "error",
            "content": f"Could not start Open Interpreter: {exc}",
            "detail": traceback.format_exc()[-4000:],
        })
        return 2

    tools_ok, tools_detail = _preload_tools(oi)
    emit({
        "type": "ready",
        "model": oi.llm.model,
        "tools": tools_ok,
        "detail": tools_detail,
        "python": sys.version.split()[0],
    })
    if not tools_ok:
        emit({
            "type": "warning",
            "content": f"SamuraiAgent tools did not load: {tools_detail}",
        })

    if args.self_test:
        emit({"type": "done", "content": "self-test ok"})
        try:
            oi.computer.terminate()
        except Exception:
            pass
        return 0

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except ValueError:
                emit({"type": "error", "content": "Invalid JSON request"})
                continue
            if request.get("command") in ("shutdown", "exit"):
                break
            text = str(request.get("text", "")).strip()
            if not text:
                emit({"type": "done", "content": "Done."})
                continue
            _run_turn(oi, text, str(request.get("workspace", "")).strip())
    finally:
        try:
            oi.computer.terminate()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        emit({
            "type": "error",
            "content": "Open Interpreter worker crashed",
            "detail": traceback.format_exc()[-4000:],
        })
        sys.exit(1)
