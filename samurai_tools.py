"""SamuraiAgent tools exposed to the Open Interpreter kernel.

The Open Interpreter harness runs in its own Python 3.12 process.  This module
is imported into that process' Jupyter kernel as ``samurai`` so the model can
use SamuraiAgent's existing desktop/file helpers instead of re-inventing them.

Keep this module free of PyQt imports: the harness must be able to load it
without starting the GUI.
"""
from __future__ import annotations

import datetime as _datetime
import os
from pathlib import Path
from typing import Optional

import agent
import tasks


HELP = """\
SamuraiAgent tools (already imported as `samurai`):
  samurai.info()
  samurai.open_app(name)
  samurai.web_search(query, browser=None)
  samurai.screenshot(path=None)
  samurai.set_volume(percent)
  samurai.set_brightness(percent)
  samurai.type_text(text)
  samurai.press(keys...)              # e.g. samurai.press("ctrl", "s")
  samurai.read_file(path, start_line=1, max_lines=250)
  samurai.write_file(path, content)
  samurai.edit_file(path, old_string, new_string, replace_all=False)
  samurai.list_dir(path=".")
  samurai.search_text(query, path=".", glob="*", max_results=50)
  samurai.run_command(command, cwd=".", timeout=60)
  samurai.compile_code(path, run=False)
  samurai.remember(note)
  samurai.time_now()
  samurai.set_workspace(path)
"""


def info() -> str:
    """Return the current workspace, platform and top-level entries."""
    return agent.get_info()


def open_app(name: str) -> str:
    """Launch a desktop application by name (Notepad, Chrome, Code, ...)."""
    return agent.open_app_tool(name)


def web_search(query: str, browser: Optional[str] = None) -> str:
    """Open a web search in the default browser, or in Edge/Firefox."""
    return agent.web_search_tool(query, browser=browser)


def screenshot(path: Optional[str] = None) -> str:
    """Capture the screen and return the saved image path."""
    return tasks.screenshot(path)


def set_volume(percent: int) -> str:
    """Set the system output volume (0-100)."""
    tasks.set_volume(int(percent))
    return f"Volume set to {max(0, min(100, int(percent)))}%."


def set_brightness(percent: int) -> str:
    """Set the display brightness (0-100) when supported."""
    tasks.set_brightness(int(percent))
    return f"Brightness set to {max(0, min(100, int(percent)))}%."


def type_text(text: str) -> str:
    """Paste text into the focused window (Unicode-safe)."""
    tasks.type_text(str(text))
    return "Typed the text into the focused window."


def press(*keys: str) -> str:
    """Press a key combination, for example press('ctrl', 's')."""
    if not keys:
        raise ValueError("press() needs at least one key")
    tasks._hotkey(*[str(key) for key in keys])
    return "Pressed " + " + ".join(str(key) for key in keys) + "."


def read_file(path: str, start_line: int = 1, max_lines: int = 250) -> str:
    """Read a text file inside the SamuraiAgent workspace."""
    return agent.read_file(str(path), int(start_line), int(max_lines))


def write_file(path: str, content: str) -> str:
    """Create or overwrite a text file inside the workspace."""
    return agent.write_file(str(path), str(content))


def edit_file(
    path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> str:
    """Replace an exact snippet in a workspace file."""
    return agent.edit_file(str(path), str(old_string), str(new_string), bool(replace_all))


def list_dir(path: str = ".") -> str:
    """List a directory inside the workspace."""
    return agent.list_dir(str(path))


def search_text(
    query: str,
    path: str = ".",
    glob: str = "*",
    max_results: int = 50,
) -> str:
    """Search text files inside the workspace."""
    return agent.search_text(str(query), str(path), str(glob), int(max_results))


def run_command(command: str, cwd: str = ".", timeout: int = 60) -> str:
    """Run a shell command inside the workspace with SamuraiAgent's safety checks."""
    return agent.run_command(str(command), str(cwd), int(timeout))


def compile_code(path: str, run: bool = False) -> str:
    """Compile/syntax-check a source file, optionally running it."""
    return agent.compile_code(str(path), bool(run))


def remember(note: str) -> str:
    """Save a short note in the workspace memory file."""
    return agent.remember(str(note))


def time_now() -> str:
    """Return the current local date and time."""
    return _datetime.datetime.now().strftime("%A, %d %B %Y at %I:%M %p")


def set_workspace(path: str) -> str:
    """Change the workspace used by file and command tools (not persisted)."""
    target = agent.set_workspace(str(path), persist=False)
    try:
        os.chdir(target)
    except OSError:
        pass
    return f"Workspace is now {target}"


def workspace_path() -> str:
    """Return the absolute workspace path without listing its contents."""
    return str(Path(agent.workspace()))
