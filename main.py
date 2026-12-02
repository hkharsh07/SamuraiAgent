"""Application entry point and threaded voice/task pipeline."""
from __future__ import annotations

import os
import sys
import traceback

try:
    import voice  # noqa: F401
    import tasks  # noqa: F401
    import brain  # noqa: F401
    import agent  # noqa: F401
except Exception:
    base = (
        os.path.dirname(sys.executable)
        if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__))
    )
    with open(os.path.join(base, "startup_error.txt"), "w", encoding="utf-8") as f:
        traceback.print_exc(file=f)
    raise

import datetime
import logging
import queue
import re
import threading
import time
from typing import Callable, Optional

try:
    from PyQt6.QtCore import QObject, QSettings, QTimer, pyqtSignal, pyqtSlot
    from PyQt6.QtWidgets import QApplication, QInputDialog
except ImportError:
    from PySide6.QtCore import QObject, QSettings, QTimer, Signal as pyqtSignal, Slot as pyqtSlot
    from PySide6.QtWidgets import QApplication, QInputDialog

import config as C
import harness
import i18n
from ui import SamuraiWidget, ChatWindow, build_tray


def _configure_logging() -> str:
    """Write the diagnostic log beside the source or frozen executable."""
    try:
        os.makedirs(os.path.dirname(C.LOG_PATH), exist_ok=True)
        log_path = C.LOG_PATH
        handler = logging.FileHandler(log_path, encoding="utf-8")
    except OSError:
        log_path = os.path.join(os.path.expanduser("~"), "samurai_agent.log")
        handler = logging.FileHandler(log_path, encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[handler, logging.StreamHandler()],
        force=True,
    )
    return log_path


LOG_PATH = _configure_logging()
log = logging.getLogger("main")


class Bridge(QObject):
    """Qt signal bridge for all worker-to-UI updates."""

    status_changed = pyqtSignal(str)
    message_requested = pyqtSignal(str, bool)
    transcript_received = pyqtSignal(str)
    microphones_ready = pyqtSignal(object, object, object)
    greeting_done = pyqtSignal(bool)
    quit_requested = pyqtSignal()
    chat_message_requested = pyqtSignal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self._widget: Optional[SamuraiWidget] = None
        self._chat_window: Optional[ChatWindow] = None
        self._greeting_handler: Optional[Callable[[bool], None]] = None
        self._quit_handler: Optional[Callable[[], None]] = None
        self.message_requested.connect(self._display_message)
        self.transcript_received.connect(self._display_transcript)
        self.greeting_done.connect(self._on_greeting_done)
        self.quit_requested.connect(self._on_quit_requested)
        self.status_changed.connect(self._display_status)
        self.microphones_ready.connect(self._display_microphones)
        self.chat_message_requested.connect(self._display_chat_message)

    def attach(self, widget: SamuraiWidget, chat_window: Optional[ChatWindow] = None) -> None:
        self._widget = widget
        self._chat_window = chat_window

    def set_handlers(
        self,
        greeting_handler: Callable[[bool], None],
        quit_handler: Callable[[], None],
    ) -> None:
        self._greeting_handler = greeting_handler
        self._quit_handler = quit_handler

    @pyqtSlot(str)
    def _display_status(self, status: str) -> None:
        if self._widget is not None:
            self._widget.set_status(status)

    @pyqtSlot(object, object, object)
    def _display_microphones(self, devices, selected_index, error) -> None:
        if self._widget is not None:
            self._widget.set_microphones(devices, selected_index, error)

    @pyqtSlot(str, str)
    def _display_chat_message(self, role: str, text: str) -> None:
        if self._chat_window is not None:
            self._chat_window.append(role, text)

    @pyqtSlot(str, bool)
    def _display_message(self, text: str, should_speak: bool) -> None:
        if self._widget is not None:
            self._widget.notify(text)
        if should_speak:
            voice.speak(text, C.RT.lang)

    @pyqtSlot(str)
    def _display_transcript(self, text: str) -> None:
        log.info("Transcript displayed to user")
        if self._widget is not None:
            self._widget.notify(f"Heard: {text}")

    @pyqtSlot(bool)
    def _on_greeting_done(self, success: bool) -> None:
        if self._greeting_handler is not None:
            self._greeting_handler(success)

    @pyqtSlot()
    def _on_quit_requested(self) -> None:
        if self._quit_handler is not None:
            self._quit_handler()


def startup_greeting(now: Optional[datetime.datetime] = None) -> str:
    """Build the requested greeting using the device's local time."""
    current_hour = (now or datetime.datetime.now()).hour
    if 5 <= current_hour < 12:
        salutation = "Good morning"
    elif 12 <= current_hour < 17:
        salutation = "Good afternoon"
    elif 17 <= current_hour < 21:
        salutation = "Good evening"
    else:
        salutation = "Hello"
    return f"{salutation}! I'm here. What's on your mind?"


def _saved_microphone_index(settings: QSettings) -> Optional[int]:
    key = "microphone/device_index"
    if not settings.contains(key):
        return C.MICROPHONE_DEVICE_INDEX
    value = settings.value(key)
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        log.warning("Ignoring invalid saved microphone index: %r", value)
        return C.MICROPHONE_DEVICE_INDEX


def autostart_register(enable: bool) -> None:
    if not enable:
        try:
            if C.PLATFORM == "win32":
                import winreg

                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                    0,
                    winreg.KEY_SET_VALUE,
                )
                try:
                    winreg.DeleteValue(key, C.APP_NAME)
                except FileNotFoundError:
                    pass
                winreg.CloseKey(key)
            elif C.PLATFORM == "darwin":
                plist = os.path.expanduser(
                    f"~/Library/LaunchAgents/{C.APP_NAME}.plist"
                )
                if os.path.exists(plist):
                    os.remove(plist)
            else:
                path = os.path.expanduser(
                    f"~/.config/autostart/{C.APP_NAME}.desktop"
                )
                if os.path.exists(path):
                    os.remove(path)
            log.info("Autostart entry removed")
        except Exception:
            log.exception("Could not remove autostart entry")
        return
    try:
        if C.PLATFORM == "win32":
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
            if getattr(sys, "frozen", False):
                command = f'"{sys.executable}"'
            else:
                pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                executable = pythonw if os.path.exists(pythonw) else sys.executable
                command = f'"{executable}" "{os.path.abspath(__file__)}" --chat'
            winreg.SetValueEx(key, C.APP_NAME, 0, winreg.REG_SZ, command)
            winreg.CloseKey(key)
        elif C.PLATFORM == "darwin":
            plist = os.path.expanduser(f"~/Library/LaunchAgents/{C.APP_NAME}.plist")
            with open(plist, "w", encoding="utf-8") as file:
                file.write(
                    f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>{C.APP_NAME}</string>
<key>ProgramArguments</key><array><string>{sys.executable}</string><string>{os.path.abspath(__file__)}</string></array>
<key>RunAtLoad</key><true/></dict></plist>"""
                )
        else:
            directory = os.path.expanduser("~/.config/autostart")
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, f"{C.APP_NAME}.desktop")
            with open(path, "w", encoding="utf-8") as file:
                file.write(
                    "[Desktop Entry]\nType=Application\n"
                    f"Name={C.APP_NAME}\n"
                    f"Exec={sys.executable} {os.path.abspath(__file__)}\n"
                    "X-GNOME-Autostart-enabled=true\n"
                )
        log.info("Autostart registered")
    except Exception:
        log.exception("Autostart registration failed")


def main() -> int:
    mutex_handle = None
    try:
        if os.name == "nt":
            import ctypes

            mutex_name = f"Global\\{C.APP_NAME}_SingleInstance"
            mutex_handle = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
            if ctypes.windll.kernel32.GetLastError() == 183:
                log.info("Another instance of %s is already running", C.APP_NAME)
                return 0
    except Exception:
        log.exception("Single-instance check failed")

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(C.APP_NAME)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                         C.APP_NAME, C.APP_NAME)
    preferred_microphone = _saved_microphone_index(settings)

    widget = SamuraiWidget()
    chat_window = ChatWindow()
    bridge = Bridge()
    bridge.attach(widget, chat_window)
    tray = build_tray(app, widget, widget.sig)
    stop_event = threading.Event()
    command_queue: queue.Queue[Optional[str]] = queue.Queue()
    command_pending = threading.Event()
    task_active = threading.Event()
    cancel_event = threading.Event()

    interpreter_harness: Optional[harness.OpenInterpreterHarness] = None
    if C.ENABLE_OPEN_INTERPRETER:
        candidate = harness.OpenInterpreterHarness()
        available, reason = candidate.available()
        if available:
            interpreter_harness = candidate
            log.info("Open Interpreter harness configured: %s", candidate.model_name or "auto")
        else:
            log.info("Open Interpreter harness unavailable: %s", reason)

    def notify(text: str, should_speak: bool = True) -> None:
        log.info("Response stage: %s", text)
        bridge.message_requested.emit(text, False)
        bridge.chat_message_requested.emit("samurai", text)
        if should_speak:
            voice.speak(text, C.RT.lang)

    def request_quit() -> None:
        stop_event.set()
        command_queue.put(None)
        if interpreter_harness is not None:
            interpreter_harness.cancel()
        bridge.quit_requested.emit()

    def set_agent_asleep(asleep: bool) -> None:
        C.RT.asleep = asleep
        bridge.status_changed.emit("Sleeping" if asleep else "Listening...")

    def cancel_current() -> None:
        if task_active.is_set():
            cancel_event.set()
            if interpreter_harness is not None:
                interpreter_harness.cancel()
            notify("Cancelling the current task.")
        else:
            notify(i18n.say("cancelled", C.RT.lang))
            bridge.status_changed.emit("Listening...")

    def command_worker() -> None:
        log.info("Command worker started")
        while not stop_event.is_set():
            instruction = command_queue.get()
            if instruction is None:
                command_queue.task_done()
                break

            task_active.set()
            cancel_event.clear()
            log.info("Task execution started: %r", instruction)
            bridge.status_changed.emit("Processing...")
            try:
                text = instruction.strip()
                forced_mode = ""
                lowered = text.casefold()
                for prefix, mode in (
                    ("agent:", "agent"), ("code:", "agent"), ("chat:", "chat")
                ):
                    if lowered.startswith(prefix):
                        forced_mode = mode
                        text = text[len(prefix):].strip()
                        break
                if not text:
                    text = instruction.strip()

                if (
                    not tasks._match_browser_search(text)
                    and not tasks._match_open_and_search(text)
                ):
                    compound_open = re.match(
                        r"^(?:(?:please|can you)\s+)?open\s+(.+?)\s+and\s+(.+)$",
                        text,
                        re.IGNORECASE,
                    )
                    if compound_open:
                        app_name = compound_open.group(1).strip()
                        rest = compound_open.group(2).strip()
                        try:
                            tasks.open_app(app_name)
                            notify(f"{app_name} is open. Let me work in it.")
                        except Exception as exc:
                            notify(f"I couldn't open {app_name}: {exc}", should_speak=False)
                        text = rest
                        forced_mode = "gui"

                handled = tasks.execute(
                    text,
                    notify,
                    on_quit=request_quit,
                    on_agent_wake=lambda: set_agent_asleep(False),
                    on_agent_sleep=lambda: set_agent_asleep(True),
                    on_cancel=cancel_current,
                    cancel_event=cancel_event,
                )
                explicit_vision = lowered.startswith(("screen:", "computer:"))
                use_agent = C.ENABLE_CODING_AGENT and (
                    bool(forced_mode) or not (explicit_vision and C.ENABLE_LLM_BRAIN)
                )
                conversational = (
                    not handled
                    and not explicit_vision
                    and C.ENABLE_LLM_CHAT
                    and (
                        forced_mode == "chat"
                        or (not forced_mode and brain.is_conversational(text))
                    )
                )
                if conversational and not cancel_event.is_set():
                    log.info(
                        "Routing to conversational chat (mode=%s)",
                        forced_mode or "auto",
                    )
                    response = brain.respond(text, cancel_event=cancel_event)
                    if (
                        response
                        and response != brain.CHAT_UNAVAILABLE_RESPONSE
                        and not cancel_event.is_set()
                    ):
                        handled = True
                        notify(response)
                    else:
                        log.info(
                            "Conversational chat unavailable; continuing to task paths"
                        )
                harness_eligible = (
                    interpreter_harness is not None
                    and not handled
                    and not explicit_vision
                    and (
                        not forced_mode
                        or forced_mode in ("chat", "gui")
                        or (forced_mode == "agent" and C.OPEN_INTERPRETER_HANDLES_AGENT)
                    )
                )
                if cancel_event.is_set():
                    log.info("Task cancelled")
                elif harness_eligible:
                    log.info("Routing to Open Interpreter harness (mode=%s)", forced_mode or "auto")
                    if interpreter_harness is not None and not interpreter_harness.running:
                        bridge.status_changed.emit("Starting Open Interpreter...")
                    try:
                        workspace = ""
                        try:
                            workspace = str(agent.workspace())
                        except Exception:
                            log.debug("Could not resolve agent workspace", exc_info=True)
                        answer = interpreter_harness.ask(
                            text,
                            cancel_event=cancel_event,
                            workspace=workspace,
                        )
                        if cancel_event.is_set():
                            log.info("Open Interpreter turn cancelled")
                            handled = True
                        elif answer:
                            handled = True
                            notify(answer)
                        else:
                            log.info("Open Interpreter returned no answer; falling back")
                    except harness.HarnessCancelled:
                        log.info("Open Interpreter turn cancelled")
                        handled = True
                    except harness.HarnessUnavailable as exc:
                        log.info("Open Interpreter unavailable; using native fallback: %s", exc)
                    except harness.HarnessError as exc:
                        log.warning("Open Interpreter turn failed; using native fallback: %s", exc)
                    except Exception:
                        log.exception("Unexpected Open Interpreter failure; using native fallback")
                if not handled and not cancel_event.is_set() and forced_mode == "gui":
                    log.info("Driving the graphical app: %s", text)
                    time.sleep(2)
                    try:
                        answer = agent.computer_use_tool(text)
                        notify(answer or "Done in the app.")
                    except Exception as e:
                        log.exception("GUI action failed")
                        notify(f"Something went wrong in the app: {e}", should_speak=False)
                elif not handled and not cancel_event.is_set() and use_agent:
                    log.info("Routing to coding agent (mode=%s)", forced_mode or "auto")
                    agent.run(
                        text,
                        notify,
                        cancel_event=cancel_event,
                        approve=present_approval,
                    )
                elif (
                    not handled
                    and not cancel_event.is_set()
                    and explicit_vision
                    and C.ENABLE_LLM_BRAIN
                    and (C.LLM_API_KEY or C.LLM_PROVIDER == "ollama")
                ):
                    log.info("No deterministic intent; handing command to computer-use brain")
                    brain.run(text, notify, cancel_event=cancel_event)
                elif not handled and not cancel_event.is_set() and C.ENABLE_CODING_AGENT:
                    log.info("Fallback to coding agent for conversation")
                    agent.run(
                        text,
                        notify,
                        cancel_event=cancel_event,
                        approve=present_approval,
                    )
                elif not handled and not cancel_event.is_set():
                    log.info("No deterministic intent; requesting conversational response")
                    response = brain.respond(text, cancel_event=cancel_event)
                    if not cancel_event.is_set():
                        notify(response or i18n.say("not_understood", C.RT.lang))
                log.info("Task execution finished")
            except Exception as e:
                log.exception("Task execution stage failed")
                notify(f"Error while handling that command: {e}", should_speak=False)
            finally:
                task_active.clear()
                command_pending.clear()
                cancel_event.clear()
                bridge.status_changed.emit(
                    "Sleeping" if C.RT.asleep else "Done"
                )
                command_queue.task_done()

    def listen_loop() -> None:
        log.info("Voice listener worker started")
        while not stop_event.is_set():
            if task_active.is_set() or command_pending.is_set() or voice.is_speaking():
                stop_event.wait(0.2)
                continue
            if voice.microphone_available is False:
                status = voice.microphone_status_error or (
                    "Microphone is unavailable. Check Windows microphone permissions."
                )
                bridge.status_changed.emit(f"Error: {status}")
                stop_event.wait(2.0)
                continue
            try:
                bridge.status_changed.emit("Listening...")
                C.RT.busy = True
                transcript = voice.listen_once(timeout=5.0, phrase_limit=8.0)
                if not transcript:
                    continue
                log.info("Transcript received: %r", transcript)
                bridge.transcript_received.emit(transcript)
                bridge.chat_message_requested.emit("you", transcript)

                if agent.is_session_allow_request(transcript):
                    agent.enable_session_approval()
                    notify("All permissions approved for this session.", should_speak=False)
                    continue
                if agent.is_session_deny_request(transcript):
                    agent.disable_session_approval()
                    notify("Approvals are back on.", should_speak=False)
                    continue

                # Keep the speech-recognition locale stable. Auto-switching it
                # from every transcript made Google STT mangle Hinglish speech.
                # Use the tray / right-click "Cycle language" to change it.
                intent = tasks._match(transcript)
                log.info("Intent parser result: %r", intent)

                if C.RT.asleep and not (intent and intent[0] == "wake_agent"):
                    log.info("Ignoring command while agent is asleep")
                    continue
                if intent and intent[0] == "cancel":
                    cancel_current()
                    continue

                command_pending.set()
                bridge.status_changed.emit("Processing...")
                command_queue.put(transcript)
            except Exception as e:
                log.exception("Voice capture/recognition stage failed")
                bridge.status_changed.emit(f"Error: {e}")
                notify(str(e), should_speak=False)
                stop_event.wait(5.0)
            finally:
                C.RT.busy = False

    command_thread = threading.Thread(
        target=command_worker, name="command-worker", daemon=True
    )
    listener_thread = threading.Thread(
        target=listen_loop, name="voice-listener", daemon=True
    )
    command_thread.start()

    def prepare_microphone() -> None:
        devices, selected_index, error = voice.initialize_microphone(preferred_microphone)
        bridge.microphones_ready.emit(devices, selected_index, error)
        if error:
            log.error("Microphone initialization failed: %s", error)
        else:
            log.info("Microphone initialization completed: index=%s", selected_index)

    threading.Thread(
        target=prepare_microphone, name="microphone-setup", daemon=True
    ).start()

    def change_microphone(device_index: Optional[int]) -> None:
        settings.setValue(
            "microphone/device_index",
            "" if device_index is None else int(device_index),
        )
        bridge.status_changed.emit("Configuring microphone...")

        def configure() -> None:
            devices, selected_index, error = voice.initialize_microphone(device_index)
            bridge.microphones_ready.emit(devices, selected_index, error)
            if error:
                log.error("Selected microphone configuration failed: %s", error)
            else:
                log.info("Selected microphone configured: index=%s", selected_index)
                bridge.status_changed.emit("Listening...")

        threading.Thread(
            target=configure, name="microphone-selection", daemon=True
        ).start()

    def request_listen() -> None:
        voice.retry_microphone()
        C.RT.asleep = False
        bridge.status_changed.emit("Listening...")

    def submit_text_command(preselected: Optional[str] = None) -> None:
        if preselected is None:
            text, accepted = QInputDialog.getText(widget, C.APP_NAME, "What should I do?")
            if not accepted or not text.strip():
                return
        else:
            text = preselected
        instruction = text.strip()
        if not instruction:
            return
        log.info("Text command received: %r", instruction)
        command_pending.set()
        bridge.transcript_received.emit(instruction)
        bridge.status_changed.emit("Processing...")
        command_queue.put(instruction)

    def handle_chat_submit(text: str) -> None:
        value = text.strip()
        if not value:
            return
        if agent.is_session_allow_request(value):
            agent.enable_session_approval()
            if agent.has_pending_approval():
                agent.resolve_approval(True)
            bridge.chat_message_requested.emit(
                "system", "All edits and commands are now auto-approved for this session."
            )
            return
        if agent.is_session_deny_request(value):
            agent.disable_session_approval()
            bridge.chat_message_requested.emit("system", "Approvals are back on.")
            return
        if agent.has_pending_approval() and (
            agent.is_affirmative(value) or agent.is_negative(value)
        ):
            agent.resolve_approval(
                agent.is_affirmative(value) and not agent.is_negative(value)
            )
            return
        submit_text_command(value)

    def present_approval(description: str) -> None:
        """Show the proposed action and wait for a spoken or typed yes/no."""
        chat_window.ask_approval(description)
        notify(f"{description} Say yes to allow.", should_speak=False)
        threading.Thread(
            target=listen_for_approval, daemon=True, name="approval-listener"
        ).start()

    def listen_for_approval() -> None:
        try:
            spoken = voice.listen_once(timeout=8.0, phrase_limit=5.0) or ""
        except Exception as exc:
            log.warning("Approval listening failed: %s", exc)
            return
        log.info("Approval response heard: %r", spoken)
        if agent.is_negative(spoken):
            agent.resolve_approval(False)
        elif agent.is_affirmative(spoken):
            agent.resolve_approval(True)

    def open_microphone_settings() -> None:
        if C.PLATFORM == "win32":
            try:
                os.startfile("ms-settings:privacy-microphone")
            except Exception:
                log.exception("Could not open Windows microphone privacy settings")
                notify(
                    "Open Settings > Privacy & security > Microphone and allow desktop apps.",
                    should_speak=False,
                )
        else:
            notify(
                "Open your operating system's microphone privacy settings and allow access.",
                should_speak=False,
            )

    def greeting_finished(success: bool) -> None:
        log.info("Greeting speech completed: success=%s", success)
        widget.set_state("idle")
        if voice.microphone_available is False:
            error = voice.microphone_status_error or "Microphone is unavailable."
            bridge.status_changed.emit(f"Error: {error}")
        else:
            bridge.status_changed.emit("Listening...")
        if not listener_thread.is_alive():
            listener_thread.start()

    def shutdown() -> None:
        stop_event.set()
        command_queue.put(None)
        if interpreter_harness is not None:
            interpreter_harness.cancel()
        chat_window.close()
        QTimer.singleShot(1600, app.quit)

    bridge.set_handlers(greeting_finished, shutdown)
    widget.sig.mic_clicked.connect(request_listen)
    widget.sig.text_command_clicked.connect(submit_text_command)
    widget.sig.mic_settings_clicked.connect(open_microphone_settings)
    widget.sig.microphone_changed.connect(change_microphone)
    widget.sig.lang_cycle.connect(
        lambda: (
            voice.cycle_language(),
            notify(f"Language: {C.LANGUAGES[C.RT.lang]['label']}"),
        )
    )
    widget.sig.quit_app.connect(bridge._on_quit_requested)
    widget.sig.chat_opened.connect(chat_window.focus_input)
    chat_window.message_submitted.connect(handle_chat_submit)
    chat_window.approval_answered.connect(agent.resolve_approval)

    if "--workspace" in sys.argv[1:]:
        index = sys.argv.index("--workspace")
        if index + 1 < len(sys.argv):
            try:
                agent.set_workspace(sys.argv[index + 1])
            except Exception as exc:
                log.warning("Could not use --workspace path: %s", exc)

    autostart_register(C.AUTO_START_AT_BOOT)
    widget.show()
    if "--chat" in sys.argv[1:]:
        QTimer.singleShot(250, chat_window.focus_input)
    greeting = startup_greeting()
    log.info("Startup greeting selected for local hour %d: %s",
             datetime.datetime.now().hour, greeting)
    bridge.status_changed.emit("Greeting...")
    voice.speak(
        greeting,
        "en-US",
        on_complete=lambda success: bridge.greeting_done.emit(success),
    )
    log.info(
        "SamuraiAgent ready. LLM-chat=%s LLM-brain=%s OpenInterpreter=%s Log=%s",
        "ON" if C.ENABLE_LLM_CHAT else "off",
        "ON" if C.ENABLE_LLM_BRAIN else "off",
        "ON" if interpreter_harness is not None else "off",
        LOG_PATH,
    )

    try:
        return app.exec()
    finally:
        stop_event.set()
        command_queue.put(None)
        if interpreter_harness is not None:
            interpreter_harness.close()
        if tray is not None:
            tray.hide()
        if mutex_handle:
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(mutex_handle)
            except Exception:
                log.exception("Could not release application mutex")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log.exception("Fatal startup error")
        raise
