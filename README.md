# SamuraiAgent

## Download

Windows build: **[SamuraiAgent.exe](https://github.com/hkharsh07/SamuraiAgent/releases/latest)**

The executable includes the Qt UI, voice loop, deterministic desktop tasks, the
native coding agent, and the Open Interpreter client. To use the Open
Interpreter harness on a new machine, install the separate Python 3.12 runtime
described in [Open Interpreter harness](#open-interpreter-harness); without it
the app automatically falls back to the native agent.

Source: <https://github.com/hkharsh07/SamuraiAgent>

## Voice, microphone, and compact panel update

- Speech capture, task execution, and speech synthesis run on background
  workers. UI updates are delivered through Qt signals and the current stage
  is shown in the agent panel.
- Input devices are listed in `samurai_agent.log`; the Windows default is
  selected automatically, with fallback to other inputs. Choose another input
  in the panel to save that preference. If access is denied, enable **Settings
  → Privacy & security → Microphone → Allow desktop apps to access your
  microphone**.
- The time-based greeting and compact agent panel use the bundled idle image.
  The portrait MP4 is intentionally excluded from the one-file executable.
- The panel no longer has a Cancel button. Existing spoken task cancellation
  remains available.
- The log is written beside the executable (or beside `main.py` when running
  from source).

## Conversation, voice, and tasks

- Casual talk, greetings, feelings, and questions about Samurai go through a
  dedicated chat path with short-term memory. It prefers an installed
  general-purpose Ollama model (for example `qwen2.5vl:3b`) and is prompted to
  answer in one to three spoken sentences, without markdown or code jargon.
- Desktop requests still go to the Open Interpreter harness with the coding
  model. Its final message is also written for speech: a short, plain-English
  confirmation of what actually happened, never a log or code dump.
- Say `chat: ...` to force conversation, `agent: ...` or `code: ...` to force
  the coding agent, and `screen: ...` or `computer: ...` to force screen-aware
  computer control.
- `edge-tts>=7.4.2` is required for the natural neural voice. Older builds can
  intermittently receive HTTP 403 and fall back to the robotic Windows voice.

## Second pass — gaps closed in this update

The previous pass fixed the crash bugs (below). This pass closes four
functional gaps against what the agent was actually supposed to do:

1. **Voice output was never wired up.** `notify()` only ever drew the
   speech-bubble text — nothing but the startup greeting was actually
   spoken. Every task result, confirmation and error now goes through
   `Bridge.notify()`, which both shows the bubble *and* calls
   `voice.speak()`. (The one exception: the live "heard `<transcript>`"
   echo now goes through a separate `notify_silent()` so the agent
   doesn't parrot your own words back at you.)
2. **Web search opens your default browser** (or Firefox/Edge if you name
   one). `tasks.web_search()` deliberately launches a real search page;
   it does not scrape results in the background.
3. **Voice is the primary input, but not the only one.** The tray has a
   "Type a command" dialog and a "💬 Open chat / agent" window. Voice is
   still the main way to talk to the agent.
4. **`assets/idle.png` was empty** — the widget fell back to a text
   placeholder. The samurai artwork you provided is now in
   `assets/idle.png` with the white background removed (border-connected
   flood fill, feathered edge), so it floats as a proper transparent
   cutout instead of a white box.
5. **Hindi/Urdu "open `<app>`" mangled the app name.** Python's `\w`
   doesn't match Devanagari/Urdu combining vowel signs (the ु/ो/े "matras"
   that make up almost every Hindi word) — only their base letters. The
   `open_app` capture group used `[\w .\-&]+`, so "मुझे क्रोम खोलो" (open
   Chrome) was captured as a single mangled character instead of "क्रोम".
   Fixed by widening the capture class to the full Devanagari + Arabic
   Unicode blocks. Verified against a battery of standalone regex tests
   (see below) — English and Hindi "open" phrases all now capture
   the full app name correctly.

All of the above — intent matching across languages, the new headless
search parser (success/error/empty-result paths), and the `execute()`
dispatcher (including its error handling and the quit callback) — were
run against real inputs with only the OS-automation libraries
(`pyautogui`/`pyperclip`/`mss`) stubbed out, since this sandbox has no
display and no network to install PyQt6 itself. Everything that could be
tested without a real display passed.

Also: `requirements.txt` was missing `PyAudio` (required by
`speech_recognition` for `sr.Microphone()` — without it, mic input always
silently failed) and now lists `requests` + `beautifulsoup4` for the new
headless search.

## What was wrong (first pass)

The pasted code was actually **six different files concatenated into one**
(a build script, `voice.py`, `tasks.py`, `brain.py`, `ui.py`, `main.py`),
plus two modules that were imported everywhere but never existed at all:
`config.py` and `i18n.py`. On top of that there was a real crash bug:

- `main.py` called `Q_ARG(str=f"“{txt}”")` — `Q_ARG` doesn't take a keyword
  argument, so this raised `TypeError` the instant you spoke a command.
  Fixed to `Q_ARG(str, f"...")` everywhere.
- The "bye" voice command called `sys.exit(0)` from inside a background
  worker thread. That only kills the thread, not the app — the widget would
  look frozen/alive with no way to quit by voice. `tasks.execute()` now
  takes an `on_quit` callback wired to the real Qt shutdown path.
- `voice.py` used `log`, `_SR` (a `speech_recognition.Recognizer`), and
  `_EDGE` without ever defining them — this crashed the module on import.
- The build script's `if __name__ == "__main__": ...` block was followed by
  more code that would still execute at import time and launched an
  unrelated Tk placeholder window. Split into its own `build.py`.

## Files

| File | Purpose |
|---|---|
| `config.py` | All tunables: hotkeys, languages, LLM settings, autostart flag |
| `i18n.py` | Stock phrases per language + language detection |
| `voice.py` | Mic → text (Google/Vosk) and text → speech (edge-tts/pyttsx3) |
| `tasks.py` | Deterministic voice-command → OS action mapping (safe path) |
| `brain.py` | Optional LLM "computer-use" loop (mouse/keyboard control) |
| `agent.py` | **Codex-style coding agent** — files, shell commands, chat memory |
| `harness.py` | Open Interpreter client: JSON-lines bridge, model selection, fallback |
| `harness_worker.py` | Python 3.12 worker that runs Open Interpreter and its kernel |
| `samurai_tools.py` | SamuraiAgent desktop/file tools imported into the OI kernel |
| `ui.py` | Floating widget, speech bubble, chat window, system tray |
| `main.py` | Wires everything together, runs the Qt event loop |
| `build.py` | Packages a no-console `.exe` with PyInstaller |
| `run_background.pyw` | Double-click launcher with no console window (Windows) |

## Codex-style coding agent

The agent now has two levels of intelligence:

- `tasks.py` handles instant deterministic commands (open an app, volume, screenshot, time…).
- `agent.py` handles everything else like a coding agent: it inspects a folder, reads and writes files, searches code, runs shell commands, remembers project notes, and explains the result in plain conversational language (English or Hindi).

**Talking to it**

- Tray → **💬 Open chat / agent** to type, or click the samurai and speak.
- Prefix with `code:` or `agent:` to force agent mode, e.g. `code: fix the failing test in tasks.py`.
- Prefix with `chat:` to force ordinary conversation without tools.
- Say or type `work in <folder>` to choose which project it works on; the choice is remembered on the next launch.
- Say `call me <name>` and it will remember what to call you and use it naturally in conversation.
- A small chat window shows full replies, command output and approval buttons; short progress updates still appear in the speech bubble.
- Launch straight into chat with `py -3.13 main.py --chat --workspace "C:\path\to\project"`.

**Setup (free and local)**

```powershell
ollama pull qwen2.5-coder:7b
```

Ollama must be running; the agent picks the best available local model automatically (use `:14b` if you have the RAM). For stronger results you can set `SAMURAI_LLM_API_KEY` plus optionally `SAMURAI_AGENT_BASE_URL` and `SAMURAI_AGENT_MODEL` for any OpenAI-compatible endpoint.

**Safety**

- Every path is confined to the workspace (`SAMURAI_WORKSPACE`, or the folder the app was launched from). `..` escapes are refused.
- File writes, edits, shell commands and notes need approval: say **"yes"** or type **"yes"** in chat, or press **Yes, allow**.
- To approve everything until you restart, say or type **"allow all for this session"** (or "allow every permission for this session"). Say **"restrict permissions"** to put the checks back. `SAMURAI_AGENT_AUTO_APPROVE=true` makes this the default — only use that on a disposable project.
- Catastrophic commands (`format`, `rm -rf /`, `shutdown`, `mkfs`, …) are blocked by a denylist.
- Conversation history lives in `~/.samurai_agent/agent_history.json`; project notes in `<workspace>/.samurai_agent/memory.md`.

Other knobs in `config.py`: `ENABLE_CODING_AGENT`, `ENABLE_LLM_BRAIN` (off by default), `AGENT_MAX_STEPS`, `AGENT_COMMAND_TIMEOUT`, `AGENT_APPROVAL_TIMEOUT`, `AGENT_HISTORY_LIMIT`. For the offline speaking voice set `SAMURAI_TTS_VOICE` (e.g. `Zira`) and `SAMURAI_TTS_RATE`.

Tests: `py -3.13 -m pytest tests/test_agent.py -q` (10 tests, no network needed).

## Open Interpreter harness

The general command/execution path now runs on
[Open Interpreter](https://www.openinterpreter.com/) 0.4.3. The Qt widget,
voice loop, deterministic `tasks.py` shortcuts and the native coding agent stay
in place; Open Interpreter becomes the primary brain for everything that is
not a known fast command.

> **Safety note:** Open Interpreter executes the code it writes. The harness
> runs with `auto_run=True` so a voice command can complete without a terminal
> approval prompt. Its system prompt forbids destructive actions unless you
> explicitly ask for them, but this is not a hard sandbox. Set
> `SAMURAI_ENABLE_OPEN_INTERPRETER=false` to use the approval-gated native
> agent instead. Only enable the harness on a machine you trust.

**How it is wired**

- `main.py` sends unhandled commands to `harness.OpenInterpreterHarness`.
- The GUI process is Python 3.13/3.14, but Open Interpreter 0.4.3 needs 3.12,
  so `harness.py` launches `harness_worker.py` with a separate 3.12 runtime.
  They speak one JSON object per line; Open Interpreter's terminal prints are
  redirected to a log so they cannot corrupt the protocol.
- The worker preloads `samurai_tools` into Open Interpreter's Jupyter kernel as
  `samurai`. The model can call `samurai.open_app`, `samurai.web_search`,
  `samurai.read_file`, `samurai.write_file`, `samurai.run_command`,
  `samurai.screenshot`, `samurai.press`, and the rest of the app's desktop
  helpers alongside Open Interpreter's own `computer` API.
- `agent:` / `code:` still go to the native coding agent by default. Set
  `SAMURAI_OI_HANDLES_AGENT=true` to send those to Open Interpreter too.
- If the 3.12 runtime is missing, the model fails, or the user cancels, the app
  falls back to the native agent. Cancelling also terminates the worker and
  its Jupyter kernel.

**One-time runtime setup (Windows)**

```powershell
uv python install 3.12
uv venv --python 3.12 .venv-oi
uv pip install --python .venv-oi\Scripts\python.exe `
  "open-interpreter==0.4.3" pyautogui pyperclip mss pillow pywinctl `
  "setuptools<81"
```

`uv` is optional; any Python 3.12 venv works. Point the app at a runtime
elsewhere with `SAMURAI_OI_PYTHON=C:\path\to\python.exe`.

**Models**

By default the harness talks to Ollama through its OpenAI-compatible endpoint
(`http://localhost:11434/v1`) and automatically picks an installed model whose
name contains `coder` when the configured `AGENT_MODEL` is not installed.
Useful overrides:

```powershell
$env:SAMURAI_OI_MODEL = "openai/qwen2.5-coder:7b"
$env:SAMURAI_OI_API_BASE = "http://localhost:11434/v1"
$env:SAMURAI_OI_API_KEY = "local"
```

For an OpenAI-compatible or hosted provider, set `SAMURAI_OI_MODEL`,
`SAMURAI_OI_API_BASE`, and `SAMURAI_OI_API_KEY`. Other knobs:
`SAMURAI_OI_TIMEOUT`, `SAMURAI_OI_STARTUP_TIMEOUT`,
`SAMURAI_OI_CONTEXT_WINDOW`, `SAMURAI_OI_MAX_TOKENS`,
`SAMURAI_OI_MAX_OUTPUT`, `SAMURAI_OI_VISION`, and
`SAMURAI_ENABLE_OPEN_INTERPRETER=false` to disable the harness.

**Packaging**

`python build.py` copies `harness_worker.py`, `samurai_tools.py`, `agent.py`,
`tasks.py`, `config.py`, and `i18n.py` beside the exe so the external 3.12
worker can import them. They are deliberately **not** embedded in the
PyInstaller archive: its temporary `_MEIPASS` folder contains Python 3.13
extension modules, and loading those from a 3.12 process causes
`Module use of python313.dll conflicts with this version of Python`. The build
also links `.venv-oi` to `dist/runtime/open_interpreter` when that venv exists.
The link is local to this machine; for a portable build, install the 3.12
runtime beside the exe or set `SAMURAI_OI_PYTHON`. Open Interpreter is AGPL-3.0
and runs as a separate process; review its license before redistributing the
runtime.

## Running in the background

- **Dev/test:** `python main.py` (still shows a console).
- **No console window:** double-click `run_background.pyw` (Windows routes
  `.pyw` through `pythonw.exe` automatically), or run
  `pythonw.exe main.py` directly.
- **Packaged app:** `python build.py` produces `dist/SamuraiAgent.exe`
  built with `--windowed`, so it never opens a console either.
- **Start at login:** off by default. Set `AUTO_START_AT_BOOT = True` in `config.py`. This
  writes a registry Run key (Windows), a LaunchAgent plist (macOS), or an
  autostart `.desktop` file (Linux) pointing at `pythonw`/`python` + `main.py`.
- The app itself already keeps running after the widget is closed
  (`setQuitOnLastWindowClosed(False)`) and lives in the system tray, so the
  only "foreground" surface is the small draggable widget + tray icon —
  quit it from the tray menu or `Ctrl+Alt+Q`.

## Before you run it

1. `pip install -r requirements.txt`
2. Art is already in place: `assets/idle.png` is the samurai cutout you
   provided. Swap it for your own `assets/idle.png`, or a sprite sheet
   named `assets/frame_0.png`, `frame_1.png`, ... (glob pattern is
   `config.SPRITE_GLOB`), any time.
3. Chat and the screen-control LLM brain are enabled by default and use the
   local Ollama model `qwen2.5vl:3b`. Install Ollama, then run
   `ollama pull qwen2.5vl:3b`. The brain can see screenshots and control the
   mouse and keyboard; keep it enabled only if you trust this behavior.
4. `set_volume` needs `pycaw`/`comtypes` on Windows; autostart needs
   `pywin32` for `winreg` (stdlib on Windows already, no install needed).
   Mic input needs `PyAudio`, which sometimes needs a system package first
   (`sudo apt install portaudio19-dev` on Debian/Ubuntu, or
   `brew install portaudio` on macOS) before `pip install pyaudio` works.

## Voice-only commands (`tasks.py`)

Open installed apps by name, search the web in the default browser or request
Firefox/Edge (for example, "search the web for weather in Edge" or "open
Firefox and search for weather"), screenshot, set volume/brightness,
lock/sleep/shutdown/restart (with a spoken
confirmation), minimize all, tell the time, type dictated text, and quit — in
English or Hindi. App lookup checks executable registrations,
known install locations, PATH, and Start Menu shortcuts; missing apps report an
error instead of claiming success.

- **Voice:** click the samurai, `Ctrl+Alt+S`, or the tray's "🎙 Talk".
- If Windows cannot open the microphone, command entry remains unavailable.
  Check Windows Settings → Privacy & security → Microphone and enable
  **Let desktop apps access your microphone**. The tray has a shortcut to that
  settings page. If Windows has multiple inputs, set
  `SAMURAI_MIC_DEVICE_INDEX` to the zero-based input index printed by
  `python -c "import speech_recognition as sr; print(list(enumerate(sr.Microphone.list_microphone_names())))"`.

Every response — task result, confirmation, or error — is both shown in
the speech bubble and spoken aloud through the TTS pipeline
(edge-tts online, pyttsx3 offline fallback).

Ordinary conversation defaults to the local `qwen2.5vl:3b` Ollama model; no
Ollama API key is required. Set `SAMURAI_LLM_PROVIDER` and
`SAMURAI_LLM_MODEL` to select another provider/model. Chat requests do not
include screenshots or desktop-control actions. The separate screen-control
brain uses screenshots locally with Ollama by default; when configured for a
remote provider, screenshots are sent to that provider. Set
`SAMURAI_ENABLE_LLM_CHAT=false` to disable model chat.
Action-like requests such as "click the button", "open Firefox", or "change
this setting" are routed to the vision brain; ordinary questions and
conversation remain chat. Prefix a request with `screen:` or `computer:` to
explicitly invoke the vision brain.

## Compiling into a standalone app

Run the following command from the project directory on Windows:

```powershell
New-Item -ItemType Directory -Force build | Out-Null
python -m PyInstaller --clean --noconfirm --onefile --windowed --name SamuraiAgent --specpath build --add-data "assets\idle.png;assets" --collect-all speech_recognition --collect-all pyttsx3 --collect-all pyaudio --collect-all edge_tts --hidden-import pygame.mixer --hidden-import pyaudio --hidden-import pyaudio._portaudio --hidden-import pyttsx3.drivers.sapi5 --hidden-import comtypes.client --hidden-import comtypes.stream --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 main.py
```

This creates `dist/SamuraiAgent.exe`. `python build.py` runs the same
dependency-aware packaging command. Two things worth knowing:

- **PyInstaller builds natively** — run `build.py` *on* the OS you want
  the executable for (a Windows box for a `.exe`, a Mac for a `.app`,
  etc.). There's no reliable cross-compile from Linux to Windows without
  extra tooling (e.g. Wine), so this has to be run on your own machine,
  not in a sandboxed environment.
- Test with `python main.py` first — confirm the greeting, microphone list,
  panel-contained idle image, and a sample command — *then* build. Debugging
  is much easier before PyInstaller wraps everything into one file.
