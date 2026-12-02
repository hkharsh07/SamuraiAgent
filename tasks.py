"""Deterministic, offline-safe task engine.

Maps a transcript (any of the 5 languages) to concrete desktop actions using
keyword/regex intent tables + pyautogui + platform commands. This is the
SAFE default. The LLM brain (brain.py) is used only when this returns no
intent AND config.ENABLE_LLM_BRAIN is on.
"""
from __future__ import annotations
import os
import re
import time
import logging
import subprocess
import datetime
import shutil
import webbrowser
from urllib.parse import urlencode
from typing import Optional, Callable, Any

try:
    import pyautogui  # type: ignore[import-not-found]
except ModuleNotFoundError:  # optional dependency; handle gracefully at runtime
    pyautogui = None  # type: ignore[assignment]
import config as C
import i18n

try:
    from PIL import Image as PILImage  # type: ignore[import-not-found]
except ModuleNotFoundError:
    PILImage = None

if pyautogui is not None:
    pyautogui.FAILSAFE = True   # slam mouse to top-left corner to abort
    pyautogui.PAUSE = 0.05
log = logging.getLogger("tasks")


# ---------------------------------------------------------------- helpers --
def _run(cmd: list[str]) -> None:
    log.info("exec: %s", cmd)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if C.PLATFORM == "win32" else 0
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags)


_WINDOWS_APP_ALIASES = {
    "edge": ("msedge.exe", "microsoft edge"),
    "microsoft edge": ("msedge.exe", "edge"),
    "firefox": ("firefox.exe", "mozilla firefox"),
    "mozilla firefox": ("firefox.exe", "firefox"),
    "chrome": ("chrome.exe", "google chrome"),
    "google chrome": ("chrome.exe", "chrome"),
    "visual code": ("code.exe", "visual studio code", "vs code"),
    "visual studio code": ("code.exe", "visual code", "vs code"),
    "vs code": ("code.exe", "visual studio code", "visual code"),
    "calculator": ("calc.exe",),
    "file explorer": ("explorer.exe", "explorer"),
    "explorer": ("explorer.exe", "file explorer"),
    "notepad": ("notepad.exe",),
    "paint": ("mspaint.exe",),
}


def _app_name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold().removesuffix(".lnk").removesuffix(".exe"))


def _windows_app_path(name: str) -> Optional[str]:
    requested = os.path.expandvars(os.path.expanduser(name.strip().strip('"')))
    if os.path.exists(requested):
        return os.path.abspath(requested)

    aliases = _WINDOWS_APP_ALIASES.get(requested.casefold(), ())
    executable_names = []
    for candidate in (requested, *aliases):
        executable = candidate if candidate.casefold().endswith(".exe") else f"{candidate}.exe"
        if executable.casefold() not in {item.casefold() for item in executable_names}:
            executable_names.append(executable)

    for executable in executable_names:
        found = shutil.which(executable)
        if found:
            return found

    if C.PLATFORM == "win32":
        import winreg

        for executable in executable_names:
            app_path_key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{executable}"
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, app_path_key) as key:
                        value, _ = winreg.QueryValueEx(key, None)
                except OSError:
                    continue
                match = re.match(r'\s*"([^"]+)"|^\s*([^\s]+)', str(value))
                if match:
                    path = os.path.expandvars(match.group(1) or match.group(2))
                    if os.path.isfile(path):
                        return path

        known_paths = {
            "edge": (
                os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(os.environ.get("PROGRAMFILES", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
            ),
            "firefox": (
                os.path.join(os.environ.get("PROGRAMFILES", ""), "Mozilla Firefox", "firefox.exe"),
                os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Mozilla Firefox", "firefox.exe"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Mozilla Firefox", "firefox.exe"),
            ),
            "visual code": (
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Microsoft VS Code", "Code.exe"),
            ),
            "visual studio code": (
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Microsoft VS Code", "Code.exe"),
            ),
            "vs code": (
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Microsoft VS Code", "Code.exe"),
            ),
        }
        for path in known_paths.get(requested.casefold(), ()):
            if os.path.isfile(path):
                return path

        requested_keys = {_app_name_key(requested)}
        requested_keys.update(_app_name_key(alias) for alias in aliases)
        start_menu_roots = (
            os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
            os.path.join(os.environ.get("PROGRAMDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
        )
        for root in start_menu_roots:
            if not os.path.isdir(root):
                continue
            for current, directories, files in os.walk(root):
                depth = os.path.relpath(current, root).count(os.sep)
                if depth >= 3:
                    directories[:] = []
                for filename in files:
                    if filename.casefold().endswith(".lnk") and _app_name_key(filename) in requested_keys:
                        return os.path.join(current, filename)

    return None


def open_app(name: str, arguments: Optional[list[str]] = None) -> None:
    name = name.strip()
    if C.PLATFORM == "win32":
        target = _windows_app_path(name)
        if target is None:
            raise FileNotFoundError(
                f"Could not find '{name}' in PATH, installed-app registrations, or Start Menu shortcuts."
            )
        if target.casefold().endswith(".lnk") or not target.casefold().endswith(".exe"):
            if arguments:
                os.startfile(target, arguments=subprocess.list2cmdline(arguments))
            else:
                os.startfile(target)
        else:
            _run([target, *(arguments or [])])
    elif C.PLATFORM == "darwin":
        _run(["open", "-a", name, *(arguments or [])])
    else:
        _run(["xdg-open", name, *(arguments or [])] if ("." in name or "/" in name) else [name.lower(), *(arguments or [])])


def web_search(q: str, max_results: int = 3, browser: Optional[str] = None) -> str:
    """Open a browser search, optionally selecting Firefox or Edge."""
    del max_results
    query = q.strip()
    if browser is None:
        match = re.search(
            r"\s+(?:in|on|using|with)\s+(microsoft\s+)?(edge|firefox)\s*$",
            query,
            re.IGNORECASE,
        )
        if match:
            browser = f"{match.group(1) or ''}{match.group(2)}".strip()
            query = query[:match.start()].strip()
    if not query:
        raise ValueError("A search query is required.")

    url = f"https://www.google.com/search?{urlencode({'q': query})}"
    if browser:
        open_app(browser, [url])
    elif C.PLATFORM == "win32":
        os.startfile(url)
    elif not webbrowser.open(url, new=2):
        raise RuntimeError("Could not open the default web browser.")

    log.info("Opened web search in %s for query=%r", browser or "default browser", query)
    return f"Searching the web for {query} in {browser or 'your browser'}."


def screenshot(path: Optional[str] = None) -> str:
    try:
        import importlib
        mss = importlib.import_module("mss")
        Image = PILImage if PILImage is not None else importlib.import_module("PIL.Image")
    except ModuleNotFoundError as e:
        raise RuntimeError(
            "Screenshot support requires the optional packages 'mss' and 'Pillow'. "
            "Install them with: pip install mss pillow"
        ) from e

    with mss.mss() as sct:
        mon = sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.rgb)
    out = path or os.path.join(os.path.expanduser("~"), f"screenshot_{int(time.time())}.png")
    img.save(out)
    return out


def set_volume(pct: int) -> None:
    pct = max(0, min(100, pct))
    if C.PLATFORM == "win32":
        try:
            from ctypes import cast, POINTER
            import importlib
            comtypes = importlib.import_module("comtypes")
            CLSCTX_ALL = comtypes.CLSCTX_ALL
            pycaw_module = importlib.import_module("pycaw.pycaw")
            AudioUtilities = pycaw_module.AudioUtilities
            IAudioEndpointVolume = pycaw_module.IAudioEndpointVolume
            dev = AudioUtilities.GetSpeakers()
            iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            vol.SetMasterVolumeLevelScalar(pct / 100.0, None)
        except Exception as e:
            log.warning("volume (pycaw) failed: %s", e)
    elif C.PLATFORM == "darwin":
        _run(["osascript", "-e", f"set volume output volume {pct}"])
    else:
        _run(["amixer", "-D", "default", "sset", "Master", f"{pct}%"])


def set_brightness(pct: int) -> None:
    pct = max(0, min(100, pct))
    try:
        import importlib
        sbc = importlib.import_module("screen_brightness_control")
        sbc.set_brightness(pct)
    except Exception as e:
        log.warning("brightness failed: %s", e)


def lock_screen() -> None:
    if C.PLATFORM == "win32":
        _run(["rundll32.exe", "user32.dll,LockWorkStation"])
    elif C.PLATFORM == "darwin":
        _run(["pmset", "displaysleepnow"])
    else:
        _run(["loginctl", "lock-session"])


def sleep_pc() -> None:
    if C.PLATFORM == "win32":
        _run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    elif C.PLATFORM == "darwin":
        _run(["pmset", "sleepnow"])
    else:
        _run(["systemctl", "suspend"])


def shutdown_pc() -> None:
    if C.PLATFORM == "win32":
        _run(["shutdown", "/s", "/t", "0"])
    elif C.PLATFORM == "darwin":
        _run(["osascript", "-e", 'tell app "System Events" to shut down'])
    else:
        _run(["shutdown", "-h", "now"])


def restart_pc() -> None:
    if C.PLATFORM == "win32":
        _run(["shutdown", "/r", "/t", "0"])
    elif C.PLATFORM == "darwin":
        _run(["osascript", "-e", 'tell app "System Events" to restart'])
    else:
        _run(["shutdown", "-r", "now"])


def _hotkey(*keys: str) -> None:
    if pyautogui is None:
        raise RuntimeError("pyautogui is not installed. Install it with: pip install pyautogui")
    pyautogui.hotkey(*keys)


def minimize_all() -> None:
    if C.PLATFORM == "win32":
        _hotkey("winleft", "d")
    elif C.PLATFORM == "darwin":
        _hotkey("command", "option", "w")
    else:
        _hotkey("super", "d")


def type_text(t: str) -> None:
    # non-ascii-safe (Devanagari/Arabic) via clipboard paste
    try:
        import importlib
        pyperclip = importlib.import_module("pyperclip")
    except ModuleNotFoundError as e:
        raise RuntimeError(
            "Clipboard typing requires the optional package 'pyperclip'. "
            "Install it with: pip install pyperclip"
        ) from e

    pyperclip.copy(t)
    time.sleep(0.05)
    if C.PLATFORM == "darwin":
        _hotkey("command", "v")
    else:
        _hotkey("ctrl", "v")


def current_time_str(lang: str) -> str:
    now = datetime.datetime.now()
    fmt = {"hi-IN": "%H:%M", "en-US": "%I:%M %p", "en-GB": "%H:%M"}
    return now.strftime(fmt.get(lang, "%H:%M"))


# ------------------------------------------------------- intent patterns --
_NAME_CHARS = r"[\w \u0900-\u097F.\-&]+"

INTENTS: list[tuple[str, list[str]]] = [
    ("search_web", [r"search\s+the\s+web\s+for\s+(.+)"]),
    ("wake_agent", [r"\b(?:wake up|wake|samurai wake(?: up)?|hey samurai|hello samurai|ok samurai|samurai prakat ho|prakat ho|samurai haazir ho|samurai hazir ho|haazir ho|hazir ho|uth jao|jaago|जागो|उठो)\b"]),
    ("sleep_agent", [r"\b(?:go to sleep|take a nap|so jao|aaram karo|सो जाओ)\b"]),
    ("cancel", [r"\b(?:cancel|abort|stop|rok do|ruk jao|रद्द करो|रुको)\b"]),
    ("open_app", [rf"(?:open|kholo|khol|chalu karo|launch|खोलो|चालू करो)\s+(?:the\s+)?({_NAME_CHARS})",
                  rf"(?:मुझे|मेरे लिए)?\s*({_NAME_CHARS})\s*(?:खोलो|kholo)"]),
    ("search_web", [r"(?:search|google|dhundo|khojo|ढूंढो|खोजो|search for)\s+(?:for\s+)?(.+)",
                     r"(.+?)\s*(?:के बारे में|about|ke baare mein)"]),
    ("screenshot", [r"(screenshot|स्क्रीनशॉट|photo of screen|screen capture|पर्दा की तस्वीर)"]),
    ("volume_set", [r"volume\s*(?:to\s*)?(\d{1,3})", r"आवाज़\s*(\d{1,3})",
                     r"(?:volume|आवाज़)\s*(?:badha|ghata|increase|decrease|बढ़ा|घटा)\s*(\d{1,3})?"]),
    ("brightness", [r"brightness\s*(?:to\s*)?(\d{1,3})", r"चमक|brightness"]),
    ("lock", [r"(lock(?: the)? (?:pc|screen|computer)|स्क्रीन लॉक|pc lock|lock karo)"]),
    ("sleep", [r"(sleep|hibernate)"]),
    ("shutdown", [r"(shutdown|shut down|बंद करो pc|pc बंद|band karo computer)"]),
    ("restart", [r"(restart|reboot|रीस्टार्ट)"]),
    ("minimize", [r"(minimize all|show desktop|सब छोटा|desktop dikhao)"]),
    ("time", [r"(what(?:'s| is) the time|time kya hai|समय|kitne baje)"]),
    ("type", [r"(?:type|लिखो|likho)\s*[\"']?(.+?)[\"']?$"]),
    ("bye", [r"(bye|goodbye|अलविदा|quit)"]),
]


def _match(transcript: str) -> Optional[tuple[str, Optional[str]]]:
    t = transcript.strip()
    for name, pats in INTENTS:
        for p in pats:
            m = re.search(p, t, re.IGNORECASE)
            if m:
                arg = m.group(1) if m.groups() and m.group(1) else None
                return name, arg
    return None


_BROWSER_SEARCH_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you|would you)\s+)*"
    r"(?:open|launch|start)\s+(?:the\s+)?"
    r"(?P<browser>mozilla\s+firefox|firefox|microsoft\s+edge|edge)\s+"
    r"(?:and\s+then|and|then)\s+"
    r"(?:search(?:\s+the\s+web)?|google)(?:\s+for)?(?:\s+(?P<query>.*?))?\s*$",
    re.IGNORECASE,
)


_OPEN_AND_SEARCH_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)?"
    r"open\s+(?P<app>[^,]+?)\s+(?:and\s+then|and|then)\s+"
    r"(?:search(?:\s+the\s+web)?(?:\s+for)?|google)\s+(?P<query>.+?)\s*$",
    re.IGNORECASE,
)


def _match_open_and_search(transcript: str) -> Optional[tuple[str, str]]:
    """Handle 'open Chrome and search for X' without eating the whole phrase."""
    match = _OPEN_AND_SEARCH_RE.match(transcript)
    if not match:
        return None
    query = match.group("query").strip()
    if query.casefold() in {"for", "about", "the web"}:
        return None
    return match.group("app").strip(), query


def _match_browser_search(transcript: str) -> Optional[tuple[str, str]]:
    match = _BROWSER_SEARCH_RE.match(transcript)
    if not match:
        return None
    requested_browser = match.group("browser").casefold()
    browser = "Firefox" if "firefox" in requested_browser else "Edge"
    return browser, (match.group("query") or "").strip()


# --------------------------------------------------------- dispatcher -----
def execute(
    transcript: str,
    ui_notify: Callable[[str], None],
    on_quit: Optional[Callable[[], None]] = None,
    on_agent_wake: Optional[Callable[[], None]] = None,
    on_agent_sleep: Optional[Callable[[], None]] = None,
    on_cancel: Optional[Callable[[], None]] = None,
    cancel_event: Optional[Any] = None,
    **kwargs: Any,
) -> bool:
    """Returns True if an intent was handled (even partially)."""
    if cancel_event is not None and cancel_event.is_set():
        return True

    lang = i18n.detect_lang(transcript)
    C.RT.lang = lang if lang != "en-US" else C.RT.lang
    browser_search = _match_browser_search(transcript)
    compound = _match_open_and_search(transcript)
    if browser_search:
        browser, query = browser_search
        hit = ("search_web", query) if query else ("open_app", browser)
    elif compound:
        app_name, search_query = compound
        try:
            ui_notify(i18n.say("thinking", lang))
            browser = (
                app_name
                if any(key in app_name.casefold() for key in ("edge", "firefox", "chrome"))
                else None
            )
            open_app(app_name)
            ui_notify(web_search(search_query, browser=browser))
        except Exception as e:
            log.exception("compound open+search failed")
            ui_notify(i18n.say("error", lang) + f" ({e})")
        return True
    else:
        hit = _match(transcript)
    if not hit:
        log.info("intent parser found no deterministic match: %r", transcript)
        return False
    name, arg = hit
    log.info("task started: intent=%s arg=%r lang=%s", name, arg, lang)
    try:
        if name == "wake_agent":
            if on_agent_wake:
                on_agent_wake()
            ui_notify(i18n.say("greet", lang))
        elif name == "sleep_agent":
            if on_agent_sleep:
                on_agent_sleep()
            ui_notify(i18n.say("bye", lang))
        elif name == "cancel":
            if on_cancel:
                on_cancel()
            else:
                ui_notify(i18n.say("cancelled", lang))
        elif name == "open_app" and arg:
            ui_notify(i18n.say("thinking", lang))
            open_app(arg)
            ui_notify(i18n.say("done", lang))
            if browser_search:
                ui_notify(f"{arg} is open. What would you like me to search for?")
        elif name == "search_web" and arg:
            ui_notify(i18n.say("thinking", lang))
            ui_notify(web_search(arg, browser=browser_search[0] if browser_search else None))
        elif name == "screenshot":
            p = screenshot()
            ui_notify(f"📸 {p}")
        elif name == "volume_set":
            set_volume(int(arg or 50))
            ui_notify(i18n.say("done", lang))
        elif name == "brightness":
            set_brightness(int(arg or 70))
            ui_notify(i18n.say("done", lang))
        elif name == "lock":
            lock_screen()
        elif name == "sleep":
            sleep_pc()
        elif name in ("shutdown", "restart"):
            if not _confirm(ui_notify, lang, cancel_event):
                ui_notify(i18n.say("cancelled", lang))
                return True
            (shutdown_pc if name == "shutdown" else restart_pc)()
        elif name == "minimize":
            minimize_all()
            ui_notify(i18n.say("done", lang))
        elif name == "time":
            ui_notify(current_time_str(lang))
        elif name == "type" and arg:
            type_text(arg)
            ui_notify(i18n.say("done", lang))
        elif name == "bye":
            ui_notify(i18n.say("bye", lang))
            if on_quit:
                on_quit()
        else:
            return False
        log.info("task completed: intent=%s", name)
        return True
    except Exception as e:
        log.exception("task error")
        ui_notify(i18n.say("error", lang) + f" ({e})")
        return True


def _confirm(ui_notify, lang, cancel_event=None) -> bool:
    if cancel_event is not None and cancel_event.is_set():
        return False
    log.info("Awaiting spoken confirmation")
    ui_notify(i18n.say("confirm", lang))
    import voice

    C.RT.confirming = True
    try:
        deadline = time.monotonic() + 1.0
        while not voice.is_speaking() and time.monotonic() < deadline:
            time.sleep(0.05)
        while voice.is_speaking() and not (
            cancel_event is not None and cancel_event.is_set()
        ):
            time.sleep(0.05)
        txt = (voice.listen_once(timeout=5.0, phrase_limit=6.0) or "").lower()
        log.info("Confirmation transcript received: %r", txt)
    finally:
        C.RT.confirming = False
    if cancel_event is not None and cancel_event.is_set():
        return False
    confirmed = any(
        k in txt
        for k in (
            "yes", "haan", "हाँ", "y", "ok", "ठीक", "theek",
            "sure", "i am sure", "confirm", "definitely", "pakka",
        )
    )
    log.info("Spoken confirmation result: %s", confirmed)
    return confirmed
