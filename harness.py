"""Open Interpreter harness client for SamuraiAgent.

The GUI runs on the system Python (3.13/3.14), while Open Interpreter 0.4.3
needs Python 3.12.  The two are connected through ``harness_worker.py``: a
persistent child process that speaks a small JSON-lines protocol.

This module only depends on the standard library, so importing it can never
break application startup.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional

import config as C

log = logging.getLogger("harness")


class HarnessError(RuntimeError):
    """Base class for harness failures."""


class HarnessUnavailable(HarnessError):
    """The Python 3.12/Open Interpreter runtime is not installed."""


class HarnessCancelled(HarnessError):
    """The user cancelled the current harness turn."""


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def _worker_base() -> Path:
    """Directory that holds the worker and its plain-Python modules.

    A one-file PyInstaller build extracts to a temporary ``_MEIPASS`` folder
    that also contains Python 3.13 extension modules and DLLs.  Putting that
    folder on a Python 3.12 worker's ``sys.path`` makes it import the wrong
    ``_socket.pyd`` (the "python313.dll conflicts" failure).  ``build.py``
    copies the worker files beside the ``.exe`` instead, so use that directory.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _start_ollama() -> None:
    """Start the native agent's Ollama daemon before choosing a model."""
    try:
        import agent as _agent

        _agent._ensure_ollama()
    except Exception:
        log.debug("Could not start Ollama for the harness", exc_info=True)


def _prefixed(prefix: str, model: str) -> str:
    model = model.strip()
    if not model:
        return prefix + "/unknown"
    if "/" in model:
        return model
    return f"{prefix}/{model}"


def _ollama_openai_base(base: str) -> str:
    base = (base or "http://localhost:11434").strip().rstrip("/")
    if base.endswith("/v1"):
        return base
    return base + "/v1"


def _ollama_models(base: str, timeout: float = 2.0) -> list[str]:
    """Return installed Ollama model names, or [] when Ollama is not running."""
    base = (base or "http://localhost:11434").strip().rstrip("/")
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    models = data.get("models", []) if isinstance(data, dict) else []
    names: list[str] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if name:
            names.append(name)
    return names


def _safe_int(value: str, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


class OpenInterpreterHarness:
    """Owns one persistent Open Interpreter worker process."""

    def __init__(
        self,
        python_exe: Optional[str] = None,
        worker_script: Optional[str] = None,
        model: Optional[str] = None,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Optional[int] = None,
        startup_timeout: Optional[int] = None,
        log_path: Optional[str] = None,
    ) -> None:
        self.python_exe = python_exe
        self.worker_script = worker_script
        self.model = model
        self.api_base = api_base
        self.api_key = api_key
        self.timeout = timeout or C.OPEN_INTERPRETER_TIMEOUT
        self.startup_timeout = startup_timeout or C.OPEN_INTERPRETER_STARTUP_TIMEOUT
        self.log_path = log_path or self._default_log_path()

        self.model_name = ""
        self.tools_ready = False
        self.detail = ""

        self._lock = threading.RLock()
        self._request_lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._events: "queue.Queue[dict]" = queue.Queue()
        self._stdout_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._stderr_lines: list[str] = []
        self._closed = False
        self._ollama_started = False

    # ------------------------------------------------------------ discovery --
    @staticmethod
    def _default_log_path() -> str:
        candidates: list[Path] = []
        try:
            candidates.append(Path(C.LOG_PATH).parent / "open_interpreter.log")
        except (TypeError, ValueError, OSError):
            pass
        local = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        candidates.append(Path(local) / C.APP_NAME / "open_interpreter.log")
        for candidate in candidates:
            try:
                candidate.parent.mkdir(parents=True, exist_ok=True)
                with open(candidate, "a", encoding="utf-8"):
                    pass
                return str(candidate)
            except OSError:
                continue
        return str(Path(tempfile.gettempdir()) / "samurai_open_interpreter.log")

    def _runtime_candidates(self) -> list[Path]:
        base = _base_dir()
        candidates: list[Path] = []
        if self.python_exe:
            candidates.append(Path(self.python_exe))
        if C.OPEN_INTERPRETER_PYTHON:
            candidates.append(Path(C.OPEN_INTERPRETER_PYTHON))

        roots = [base]
        if getattr(sys, "frozen", False):
            # A one-file exe runs from a temporary _MEIPASS directory.  The
            # external 3.12 runtime lives beside the .exe so it survives.
            roots.insert(0, Path(sys.executable).resolve().parent)
        for root in roots:
            candidates.extend(
                [
                    root / "runtime" / "open_interpreter" / "Scripts" / "python.exe",
                    root / "runtime" / "open_interpreter" / "bin" / "python",
                    root / ".venv-oi" / "Scripts" / "python.exe",
                    root / ".venv-oi" / "bin" / "python",
                ]
            )
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(
                Path(local) / C.APP_NAME / "open_interpreter" / "Scripts" / "python.exe"
            )
        found = shutil.which("python3.12")
        if found:
            candidates.append(Path(found))
        return candidates

    def _resolve_python(self) -> Path:
        for candidate in self._runtime_candidates():
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        raise HarnessUnavailable(
            "Open Interpreter runtime not found. Create it with Python 3.12 and "
            "`pip install open-interpreter==0.4.3`, or set SAMURAI_OI_PYTHON to "
            "that interpreter's python.exe."
        )

    def _resolve_worker(self) -> Path:
        base = _worker_base()
        candidates = []
        if self.worker_script:
            candidates.append(Path(self.worker_script))
        candidates.extend(
            [
                base / "harness_worker.py",
                base / "worker" / "harness_worker.py",
            ]
        )
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        raise HarnessUnavailable(
            "harness_worker.py was not found next to the app. Rebuild with "
            "`python build.py` so the worker files are copied beside the exe."
        )

    def available(self) -> tuple[bool, str]:
        """Cheap check used by the router before trying a harness turn."""
        try:
            self._resolve_python()
            self._resolve_worker()
        except HarnessUnavailable as exc:
            return False, str(exc)
        return True, ""

    @property
    def running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    # --------------------------------------------------------------- config --
    def _default_model(self) -> tuple[str, str, str]:
        """Choose a model/API base/key from the app's existing LLM settings.

        Ollama is exposed through its OpenAI-compatible endpoint.  That avoids
        Open Interpreter's `ollama/` branch, which calls `exit()` when the
        daemon is not running.
        """
        if self.model:
            return self.model, self.api_base or "", self.api_key or ""

        if C.AGENT_BASE_URL:
            return (
                _prefixed("openai", C.AGENT_MODEL),
                C.AGENT_BASE_URL,
                C.AGENT_API_KEY or "local",
            )
        if C.AGENT_PROVIDER in ("auto", "ollama") or C.LLM_PROVIDER == "ollama":
            configured = (C.AGENT_MODEL or "").strip()
            installed = _ollama_models(C.OLLAMA_BASE)
            if not installed and not self._ollama_started:
                # The native coding agent starts Ollama lazily, but the harness
                # may get the first command.  Start it here so the configured
                # model can be resolved instead of falling back to a model that
                # is not installed.
                self._ollama_started = True
                _start_ollama()
                installed = _ollama_models(C.OLLAMA_BASE)
            selected = configured
            if installed and configured not in installed:
                coders = [name for name in installed if "coder" in name.casefold()]
                selected = (coders or installed)[0]
                log.info(
                    "Ollama model %r is not installed; using %r instead",
                    configured,
                    selected,
                )
            return (
                _prefixed("openai", selected),
                _ollama_openai_base(C.OLLAMA_BASE),
                C.AGENT_API_KEY or "local",
            )
        if C.AGENT_PROVIDER == "openai":
            return (
                _prefixed("openai", C.AGENT_MODEL),
                C.AGENT_BASE_URL,
                C.AGENT_API_KEY or C.LLM_API_KEY,
            )
        if C.LLM_PROVIDER == "anthropic":
            return (
                _prefixed("anthropic", C.LLM_MODEL),
                "",
                C.LLM_API_KEY,
            )
        if C.LLM_PROVIDER == "gemini":
            return (
                _prefixed("gemini", C.LLM_MODEL),
                "",
                C.LLM_API_KEY,
            )
        return (
            _prefixed("openai", C.AGENT_MODEL or C.LLM_MODEL),
            C.AGENT_BASE_URL,
            C.AGENT_API_KEY or C.LLM_API_KEY,
        )

    def _build_env(self) -> dict[str, str]:
        model, api_base, api_key = self._default_model()
        self.model_name = model
        env = os.environ.copy()
        base = str(_worker_base())
        env["PYTHONPATH"] = base
        env["PYTHONSAFEPATH"] = "1"
        # A frozen one-file app must not leak its 3.13 stdlib/DLL directory to
        # the Python 3.12 worker.
        env.pop("PYTHONHOME", None)
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass and env.get("PATH"):
            env["PATH"] = os.pathsep.join(
                part
                for part in env["PATH"].split(os.pathsep)
                if part and os.path.normcase(part) != os.path.normcase(meipass)
            )
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["SAMURAI_OI_MODEL"] = model
        env["SAMURAI_OI_API_BASE"] = api_base or ""
        env["SAMURAI_OI_API_KEY"] = api_key or ""
        env["SAMURAI_OI_LOG"] = self.log_path
        env["SAMURAI_OI_CONTEXT_WINDOW"] = str(C.OPEN_INTERPRETER_CONTEXT_WINDOW)
        env["SAMURAI_OI_MAX_TOKENS"] = str(C.OPEN_INTERPRETER_MAX_TOKENS)
        env["SAMURAI_OI_MAX_OUTPUT"] = str(C.OPEN_INTERPRETER_MAX_OUTPUT)
        env["SAMURAI_OI_TEMPERATURE"] = str(C.OPEN_INTERPRETER_TEMPERATURE)
        env["SAMURAI_OI_VISION"] = "true" if C.OPEN_INTERPRETER_VISION else "false"
        env["SAMURAI_OI_AUTO_RUN"] = "true"
        return env

    # ------------------------------------------------------------- lifecycle --
    def _start_process(self) -> None:
        with self._lock:
            if self._closed:
                raise HarnessError("The harness has already been closed")
            if self._proc is not None and self._proc.poll() is None:
                return

            python = self._resolve_python()
            worker = self._resolve_worker()
            env = self._build_env()
            creationflags = 0
            if os.name == "nt":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

            log.info("Starting Open Interpreter: python=%s model=%s", python, self.model_name)
            self._stderr_lines = []
            self._events = queue.Queue()
            try:
                self._proc = subprocess.Popen(
                    [str(python), str(worker)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=str(_worker_base()),
                    env=env,
                    creationflags=creationflags,
                )
            except OSError as exc:
                raise HarnessUnavailable(f"Could not launch Open Interpreter: {exc}") from exc

            self._stdout_thread = threading.Thread(
                target=self._read_stdout,
                args=(self._proc, self._events),
                name="oi-stdout",
                daemon=True,
            )
            self._stderr_thread = threading.Thread(
                target=self._read_stderr,
                args=(self._proc,),
                name="oi-stderr",
                daemon=True,
            )
            self._stdout_thread.start()
            self._stderr_thread.start()

            deadline = time.monotonic() + max(10, self.startup_timeout)
            while True:
                event = self._next_event(deadline, cancel_event=None)
                kind = event.get("type")
                if kind == "ready":
                    self.tools_ready = bool(event.get("tools"))
                    self.detail = str(event.get("detail", ""))
                    if not self.tools_ready:
                        log.warning("Open Interpreter started without Samurai tools: %s", self.detail)
                    log.info(
                        "Open Interpreter ready: model=%s python=%s tools=%s",
                        event.get("model", self.model_name),
                        event.get("python", "?"),
                        self.tools_ready,
                    )
                    return
                if kind == "error":
                    detail = str(event.get("detail", ""))
                    self._terminate_process()
                    raise HarnessError(
                        str(event.get("content") or "Open Interpreter failed to start")
                        + (f"\n{detail}" if detail else "")
                    )
                if kind == "eof":
                    detail = "\n".join(self._stderr_lines[-8:])
                    self._terminate_process()
                    raise HarnessError(
                        "Open Interpreter exited before becoming ready"
                        + (f"\n{detail}" if detail else "")
                    )

    def _read_stdout(self, proc: subprocess.Popen, events: "queue.Queue[dict]") -> None:
        try:
            if proc.stdout is None:
                return
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    log.debug("Open Interpreter non-protocol output: %s", line[:400])
                    continue
                if isinstance(event, dict):
                    events.put(event)
        except (OSError, ValueError):
            pass
        finally:
            events.put({"type": "eof"})

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            if proc.stderr is None:
                return
            for line in proc.stderr:
                line = line.rstrip()
                if not line:
                    continue
                self._stderr_lines.append(line)
                del self._stderr_lines[:-30]
                log.warning("Open Interpreter stderr: %s", line[:800])
        except OSError:
            pass

    def _next_event(
        self,
        deadline: float,
        cancel_event: Optional[threading.Event],
    ) -> dict:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise HarnessCancelled("Open Interpreter turn cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HarnessError("Open Interpreter timed out")
            try:
                return self._events.get(timeout=min(0.2, remaining))
            except queue.Empty:
                proc = self._proc
                if proc is not None and proc.poll() is not None and self._events.empty():
                    return {"type": "eof"}

    def start(self) -> None:
        """Start the worker now (optional; ask() starts it lazily)."""
        self._start_process()

    def ask(
        self,
        text: str,
        cancel_event: Optional[threading.Event] = None,
        workspace: Optional[str] = None,
        on_event: Optional[Callable[[dict], None]] = None,
    ) -> str:
        """Run one turn and return Open Interpreter's final spoken answer."""
        text = str(text).strip()
        if not text:
            return ""

        with self._request_lock:
            self._start_process()
            proc = self._proc
            if proc is None or proc.stdin is None:
                raise HarnessError("Open Interpreter is not running")

            request = {"text": text, "workspace": str(workspace or "")}
            try:
                proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._terminate_process()
                raise HarnessError(f"Could not send the command to Open Interpreter: {exc}") from exc

            deadline = time.monotonic() + max(30, self.timeout)
            while True:
                event = self._next_event(deadline, cancel_event)
                kind = event.get("type")
                if kind in ("assistant", "code", "output", "warning"):
                    if on_event is not None:
                        try:
                            on_event(event)
                        except Exception:
                            log.debug("Harness event callback failed", exc_info=True)
                    if kind == "code":
                        log.debug("Open Interpreter code:\n%s", event.get("content", ""))
                    elif kind == "output":
                        log.debug("Open Interpreter output:\n%s", event.get("content", ""))
                    elif kind == "warning":
                        log.warning("Open Interpreter: %s", event.get("content", ""))
                    continue
                if kind == "done":
                    return str(event.get("content", "")).strip() or "Done."
                if kind == "error":
                    detail = str(event.get("detail", ""))
                    self._terminate_process()
                    raise HarnessError(
                        str(event.get("content") or "Open Interpreter failed")
                        + (f"\n{detail}" if detail else "")
                    )
                if kind == "eof":
                    detail = "\n".join(self._stderr_lines[-8:])
                    self._terminate_process()
                    raise HarnessError(
                        "Open Interpreter stopped unexpectedly"
                        + (f"\n{detail}" if detail else "")
                    )

    # ----------------------------------------------------------- shutdown ----
    def _terminate_process(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                    )
                else:
                    proc.terminate()
        except Exception:
            log.debug("Could not terminate Open Interpreter cleanly", exc_info=True)
        try:
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def cancel(self) -> None:
        """Stop the current turn. Safe to call from any thread."""
        self._terminate_process()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            proc = self._proc
            if proc is not None and proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write('{"command": "shutdown"}\n')
                    proc.stdin.flush()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            self._terminate_process()
