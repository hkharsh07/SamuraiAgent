"""
Interactive Voice AI Agent for SamuraiAgent.

Features:
- Robust speech recognition (STT) with Google + Vosk fallback
- Advanced speech synthesis (TTS) with Edge TTS + pyttsx3 fallback + Windows SAPI fallback
- Thread-safe microphone access with retry logic
- Background speaker worker for non-blocking audio playback
- Multi-language support with auto-detection
- Graceful handling of microphone permission errors
- No blocking UI: voice module runs independently in background threads
"""
from __future__ import annotations

import asyncio
import importlib
import io
import json
import logging
import os
import queue
import threading
import time
from typing import Callable, Optional

import config as C
import i18n

log = logging.getLogger("voice")

# ============================================================================
# Global State & Thread Safety
# ============================================================================

_MIC_LOCK = threading.Lock()
_SPEAK_STATE_LOCK = threading.Lock()
_MIC_RETRY_AFTER = 0.0
_MIC_ERROR_REPORTED = False
microphone_available: Optional[bool] = None
microphone_status_error: Optional[str] = None

# ============================================================================
# Optional Dependencies Initialization
# ============================================================================

# Speech Recognition (Google + Vosk)
sr = None
_SR = None
try:
    sr = importlib.import_module("speech_recognition")
    _SR = sr.Recognizer()
except Exception as e:
    log.warning("speech_recognition unavailable: %s", e)

# Offline STT (Vosk + Kaldi)
_VOSK_MODEL_DIR = os.getenv("VOSK_MODEL_DIR")
_vosk_kaldi = None
try:
    from vosk import Model, KaldiRecognizer  # type: ignore[import-not-found]
    if _VOSK_MODEL_DIR and os.path.exists(_VOSK_MODEL_DIR):
        _vosk_model = Model(_VOSK_MODEL_DIR)
        _vosk_kaldi = KaldiRecognizer(_vosk_model, 16000)
except Exception as e:
    log.debug("Vosk not initialized: %s", e)

# Text-to-Speech (Edge + pyttsx3)
edge_tts = None
_EDGE = False
_EDGE_FAILURES = 0
try:
    edge_tts = importlib.import_module("edge_tts")
    _EDGE = True
except Exception as e:
    log.warning("edge_tts unavailable, will fall back to pyttsx3: %s", e)

pyttsx3 = None
try:
    pyttsx3 = importlib.import_module("pyttsx3")
except Exception as e:
    log.warning("pyttsx3 unavailable: %s", e)

# ============================================================================
# Audio Playback Helpers
# ============================================================================

def _play_mp3(data: bytes) -> bool:
    """Play MP3 data using pygame mixer."""
    try:
        pygame = importlib.import_module("pygame")
        import tempfile

        # Initialize mixer only if needed
        if not pygame.mixer.get_init():
            pygame.mixer.init()

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(data)
            path = f.name

        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                pygame.time.Clock().tick(10)
            return True
        finally:
            pygame.mixer.quit()
            if os.path.exists(path):
                os.unlink(path)
    except Exception as e:
        log.debug("mp3 playback failed: %s", e)
        return False


def _play_edge(text: str, voice: str) -> bool:
    """Generate TTS via Edge TTS and play audio."""
    global _EDGE_FAILURES
    if edge_tts is None:
        raise RuntimeError("edge_tts is not available")

    async def _run():
        mp3 = io.BytesIO()
        comm = edge_tts.Communicate(text, voice)
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                mp3.write(chunk["data"])
        mp3.seek(0)
        return _play_mp3(mp3.read())

    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(asyncio.wait_for(_run(), timeout=15.0))
        raise RuntimeError("Edge TTS cannot start inside an active event loop")
    except Exception as e:
        _EDGE_FAILURES += 1
        log.error(
            "Edge TTS async error (%d/2): %s — using the local voice from now on",
            _EDGE_FAILURES,
            e,
        )
        return False


def _play_pyttsx3(text: str) -> bool:
    """Fallback TTS using pyttsx3, or Windows System.Speech.Synthesis."""
    global pyttsx3
    if C.PLATFORM == "win32":
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass

    try:
        if pyttsx3 is None:
            pyttsx3 = importlib.import_module("pyttsx3")
        engine = pyttsx3.init()
        engine.setProperty("rate", int(os.getenv("SAMURAI_TTS_RATE", "165")))
        wanted = os.getenv("SAMURAI_TTS_VOICE", "").strip().casefold()
        if wanted:
            for available in engine.getProperty("voices"):
                label = f"{available.name} {available.id}".casefold()
                if wanted in label:
                    engine.setProperty("voice", available.id)
                    log.info("TTS voice: %s", available.name)
                    break
        engine.say(text)
        engine.runAndWait()
        return True
    except Exception as e:
        log.error("pyttsx3 failed: %s", e)

    # Windows OS fallback: System.Speech.Synthesis (built into all Windows versions)
    if C.PLATFORM == "win32":
        try:
            import subprocess
            escaped = text.replace("'", "''").replace('"', '""')
            ps_cmd = f'Add-Type -AssemblyName System.speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak("{escaped}")'
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                creationflags=creationflags,
                timeout=12,
            )
            return True
        except Exception as pe:
            log.error("Windows System.Speech fallback failed: %s", pe)
    return False


# ============================================================================
# Speaker Worker Thread - Background Audio Output
# ============================================================================

_speak_q: queue.Queue[tuple[str, str, Optional[Callable[[bool], None]]]] = queue.Queue()
_speaking_event = threading.Event()

def _speaker_worker():
    """Background worker thread that processes the speech queue."""
    if C.PLATFORM == "win32":
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass

    while True:
        text, lang, on_complete = _speak_q.get()
        if not text:
            _speak_q.task_done()
            continue

        ok = False
        try:
            lang_config = C.LANGUAGES.get(lang, C.LANGUAGES.get("en-US", {}))
            tts_voice = lang_config.get("tts", "en-US-JennyNeural")
            log.info("TTS started: lang=%s text=%r", lang, text)

            if _EDGE and _EDGE_FAILURES < 2:
                try:
                    ok = _play_edge(text, tts_voice)
                except Exception:
                    log.exception("Edge TTS failed")

            if not ok:
                ok = _play_pyttsx3(text)

            if not ok:
                log.error("No TTS backend could speak: %r", text)
            else:
                log.info("TTS finished")
        except Exception:
            log.exception("TTS stage failed")
        finally:
            if on_complete is not None:
                try:
                    on_complete(ok)
                except Exception:
                    log.exception("TTS completion callback failed")

            _speak_q.task_done()
            with _SPEAK_STATE_LOCK:
                if _speak_q.empty():
                    _speaking_event.clear()

threading.Thread(target=_speaker_worker, daemon=True).start()

# ============================================================================
# Public TTS Interface
# ============================================================================

def speak(
    text: str,
    lang: Optional[str] = None,
    on_complete: Optional[Callable[[bool], None]] = None,
) -> None:
    """
    Queue text for asynchronous speech synthesis.
    Non-blocking; queues the text and returns immediately.
    """
    if not text:
        return

    lang = lang or C.RT.lang

    with _SPEAK_STATE_LOCK:
        _speak_q.put((text, lang, on_complete))
        _speaking_event.set()


def is_speaking() -> bool:
    """Check if the speaker is currently playing audio."""
    return _speaking_event.is_set()

# ============================================================================
# STT (Speech to Text) Interface
# ============================================================================

def microphone_error_message(error: Exception | str) -> str:
    """Return a short actionable explanation for common Windows audio errors."""
    detail = str(error).strip() or "Unknown microphone error"
    lowered = detail.lower()
    if "no module named" in lowered or "pyaudio is unavailable" in lowered:
        reason = "The PyAudio microphone dependency is unavailable."
    elif any(term in lowered for term in (
        "permission denied", "access denied", "not permitted", "permissionerror"
    )):
        reason = "Windows denied microphone access."
    elif any(term in lowered for term in ("busy", "unavailable", "invalid input device")):
        reason = "The microphone is busy or unavailable."
    elif any(term in lowered for term in ("unanticipated host error", "invalid device", "-9999", "-9996")):
        reason = "Windows could not open the microphone; it may be busy, unavailable, or blocked."
    else:
        reason = f"Could not open a microphone: {detail}"
    return (
        f"{reason} Enable Settings > Privacy & security > Microphone > "
        "Allow desktop apps to access your microphone."
    )


def enumerate_input_devices() -> tuple[list[tuple[int, str]], Optional[int]]:
    """List PortAudio input devices and return the Windows default input index."""
    try:
        pyaudio = importlib.import_module("pyaudio")
        audio = pyaudio.PyAudio()
    except Exception as e:
        raise RuntimeError(f"Could not initialize PyAudio: {e}") from e

    devices: list[tuple[int, str]] = []
    default_index: Optional[int] = None
    try:
        try:
            default_index = int(audio.get_default_input_device_info()["index"])
        except Exception as e:
            log.warning("Could not query the Windows default input device: %s", e)

        for index in range(audio.get_device_count()):
            try:
                info = audio.get_device_info_by_index(index)
                if int(info.get("maxInputChannels", 0)) <= 0:
                    continue
                name = str(info.get("name", f"Input device {index}"))
                devices.append((index, name))
                log.info(
                    "Microphone input device: index=%d name=%s%s",
                    index,
                    name,
                    " (system default)" if index == default_index else "",
                )
            except Exception:
                log.exception("Could not inspect audio device index=%d", index)
    finally:
        audio.terminate()

    if not devices:
        raise RuntimeError("No audio input devices were found.")
    return devices, default_index


class _DirectMicrophone(sr.AudioSource if sr is not None else object):
    """Open PortAudio directly so device-open errors are not swallowed by SR."""

    def __init__(self, device_index: int):
        pyaudio = importlib.import_module("pyaudio")
        self.audio = pyaudio.PyAudio()
        try:
            info = self.audio.get_device_info_by_index(device_index)
            self.SAMPLE_RATE = int(info["defaultSampleRate"])
            self.CHUNK = 1024
            sample_format = pyaudio.paInt16
            self.SAMPLE_WIDTH = pyaudio.get_sample_size(sample_format)
            stream = self.audio.open(
                format=sample_format,
                channels=1,
                rate=self.SAMPLE_RATE,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=self.CHUNK,
            )
            self.stream = sr.Microphone.MicrophoneStream(stream)
        except Exception:
            self.audio.terminate()
            raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self.stream.close()
        finally:
            self.stream = None
            self.audio.terminate()


def _prepare_microphone_locked(
    preferred_index: Optional[int],
) -> tuple[list[tuple[int, str]], Optional[int], Optional[str]]:
    """Try candidate devices in priority order and calibrate the first usable one."""
    global _SR, sr, _MIC_ERROR_REPORTED, _MIC_RETRY_AFTER
    global microphone_available, microphone_status_error
    global _active_microphone_index, _ambient_calibrated_device

    if sr is None or _SR is None:
        try:
            sr = importlib.import_module("speech_recognition")
            _SR = sr.Recognizer()
        except Exception as e:
            message = f"SpeechRecognition is unavailable: {e}"
            log.exception("Speech recognition initialization failed")
            microphone_available = False
            microphone_status_error = message
            return [], None, message

    try:
        devices, default_index = enumerate_input_devices()
    except Exception as e:
        log.exception("Microphone enumeration failed")
        microphone_available = False
        microphone_status_error = microphone_error_message(e)
        return [], None, microphone_status_error

    available_indices = {index for index, _ in devices}
    candidates: list[int] = []
    for candidate in (preferred_index, default_index):
        if candidate is not None and candidate in available_indices and candidate not in candidates:
            candidates.append(candidate)
    candidates.extend(index for index, _ in devices if index not in candidates)

    failures: list[str] = []
    for index in candidates:
        microphone = None
        try:
            microphone = _DirectMicrophone(device_index=index)
            source = microphone.__enter__()
            try:
                log.info("Calibrating microphone index=%d for ambient noise", index)
                _SR.adjust_for_ambient_noise(source, duration=0.8)
            finally:
                microphone.__exit__(None, None, None)
            _active_microphone_index = index
            _ambient_calibrated_device = index
            C.MICROPHONE_DEVICE_INDEX = index
            microphone_available = True
            microphone_status_error = None
            _MIC_ERROR_REPORTED = False
            _MIC_RETRY_AFTER = 0.0
            if preferred_index is not None and index != preferred_index:
                log.warning(
                    "Selected microphone index=%d failed; using working fallback index=%d",
                    preferred_index,
                    index,
                )
            else:
                log.info("Microphone ready: index=%d", index)
            return devices, index, None
        except Exception as e:
            if microphone is not None and microphone.stream is not None:
                microphone.__exit__(type(e), e, e.__traceback__)
            log.warning("Microphone open/calibration failed for index=%d: %s", index, e)
            failures.append(f"{index}: {e}")

    _active_microphone_index = None
    _ambient_calibrated_device = None
    microphone_available = False
    _MIC_ERROR_REPORTED = True
    _MIC_RETRY_AFTER = time.monotonic() + 5.0
    detail = failures[0] if failures else "No microphone devices are available."
    message = microphone_error_message(detail)
    microphone_status_error = message
    log.error("No working microphone was found; device errors: %s", failures)
    return devices, None, message


_active_microphone_index: Optional[int] = None
_ambient_calibrated_device: Optional[int] = None


def initialize_microphone(
    preferred_index: Optional[int] = None,
) -> tuple[list[tuple[int, str]], Optional[int], Optional[str]]:
    """Enumerate, open, and calibrate a preferred input with fallback devices."""
    with _MIC_LOCK:
        return _prepare_microphone_locked(preferred_index)


def listen_once(timeout: float = 5.0, phrase_limit: float = 8.0) -> Optional[str]:
    """Capture and recognize one utterance; call from a worker thread."""
    with _MIC_LOCK:
        return _listen_once_unlocked(timeout, phrase_limit)


def retry_microphone() -> None:
    """Clear microphone retry backoff after a settings or permission change."""
    global _MIC_RETRY_AFTER, _MIC_ERROR_REPORTED
    _MIC_RETRY_AFTER = 0.0
    _MIC_ERROR_REPORTED = False


def _listen_once_unlocked(timeout: float, phrase_limit: float) -> Optional[str]:
    """Capture audio using the calibrated device; this function blocks."""
    global _MIC_ERROR_REPORTED, _MIC_RETRY_AFTER, microphone_available
    global _active_microphone_index, _ambient_calibrated_device
    global microphone_status_error

    retry_wait = _MIC_RETRY_AFTER - time.monotonic()
    if retry_wait > 0:
        time.sleep(min(timeout, retry_wait))
        return None

    if sr is None or _SR is None:
        devices, _, error = _prepare_microphone_locked(C.MICROPHONE_DEVICE_INDEX)
        if error:
            raise RuntimeError(error)

    if _active_microphone_index is None:
        devices, active_index, error = _prepare_microphone_locked(C.MICROPHONE_DEVICE_INDEX)
        if error or active_index is None:
            raise RuntimeError(error or microphone_error_message("No microphone device is usable"))
        _active_microphone_index = active_index

    requested_device = _active_microphone_index
    microphone = None
    try:
        microphone = _DirectMicrophone(device_index=requested_device)
        source = microphone.__enter__()
        try:
            if _ambient_calibrated_device != requested_device:
                log.info("Calibrating newly selected microphone index=%s", requested_device)
                _SR.adjust_for_ambient_noise(source, duration=0.8)
                _ambient_calibrated_device = requested_device
            log.info("Microphone capture started: index=%s", requested_device)
            audio = _SR.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        finally:
            microphone.__exit__(None, None, None)
        microphone_available = True
        _MIC_ERROR_REPORTED = False
    except sr.WaitTimeoutError:
        log.debug("Microphone capture timed out waiting for speech")
        return None
    except Exception as e:
        if microphone is not None and microphone.stream is not None:
            microphone.__exit__(type(e), e, e.__traceback__)
        log.warning("Selected microphone index=%s failed: %s", requested_device, e)
        devices, active_index, fallback_error = _prepare_microphone_locked(None)
        if fallback_error or active_index is None:
            _MIC_RETRY_AFTER = time.monotonic() + 5.0
            microphone_available = False
            _MIC_ERROR_REPORTED = True
            microphone_status_error = fallback_error or microphone_error_message(e)
            raise RuntimeError(fallback_error or microphone_error_message(e)) from e
        return None

    locale = (
        os.getenv("SAMURAI_STT_LANG", "").strip()
        or C.LANGUAGES.get(C.RT.lang, {}).get("stt", "en-US")
    )
    log.info("Speech recognition started: locale=%s", locale)
    try:
        transcript = _SR.recognize_google(audio, language=locale)
        log.info("Speech recognition succeeded: %r", transcript)
        return transcript
    except sr.UnknownValueError:
        log.debug("Speech recognition received audio but found no words")
    except sr.RequestError as e:
        log.warning("Online speech recognition request failed: %s", e)
        if _vosk_kaldi is None:
            raise RuntimeError(
                "Online speech recognition is unavailable. Check your internet connection "
                "or install/configure an offline Vosk model."
            ) from e
    except Exception:
        log.exception("Speech recognition failed")
        if _vosk_kaldi is None:
            raise

    if _vosk_kaldi is not None:
        try:
            _vosk_kaldi.AcceptWaveform(
                audio.get_raw_data(convert_rate=16000, convert_width=2)
            )
            result = json.loads(_vosk_kaldi.FinalResult())
            transcript = result.get("text")
            if transcript:
                log.info("Offline Vosk recognition succeeded: %r", transcript)
                return transcript
        except Exception:
            log.exception("Offline Vosk recognition failed")
    return None

# ============================================================================
# Language Management
# ============================================================================

def cycle_language() -> str:
    """Cycle through available languages and return the new language code."""
    keys = list(C.LANGUAGES.keys())
    current_idx = keys.index(C.RT.lang) if C.RT.lang in keys else 0
    C.RT.lang = keys[(current_idx + 1) % len(keys)]
    return C.RT.lang


class ConversationalAgent:
    """Simple interactive loop that listens, processes, and speaks."""

    def __init__(self):
        self.running = False
        self.last_interaction_time = 0

    def get_ai_response(self, user_text: str) -> str:
        user_lower = user_text.lower()
        if "hello" in user_lower or "hi" in user_lower:
            return "Hello there! How can I help you today?"
        elif "time" in user_lower:
            return f"The current time is {time.strftime('%I:%M %p')}."
        elif "date" in user_lower:
            return f"Today is {time.strftime('%A, %B %d, %Y')}."
        elif "who are you" in user_lower:
            return "I am your voice assistant, ready to help."
        elif "stop" in user_lower or "quit" in user_lower:
            self.stop()
            return "Goodbye!"
        else:
            return f"I heard you say: {user_text}. Let me process that."

    def start(self):
        print("--- Voice AI Started. Say 'Hello' to begin. Say 'Stop' to exit. ---")
        self.running = True

        while self.running:
            print("Listening...", end="\r")
            text = listen_once(timeout=5.0)

            if text:
                print(f"\nYou said: {text}")
                response = self.get_ai_response(text)
                if response:
                    print(f"AI: {response}")
                    speak(response)
                    while is_speaking():
                        time.sleep(0.1)
            else:
                time.sleep(0.5)

    def stop(self):
        self.running = False
        print("\n--- Voice AI Stopped ---")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    if not hasattr(C, 'RT'):
        class RuntimeConfig:
            lang = "en-US"
        C.RT = RuntimeConfig()

    if not hasattr(C, 'LANGUAGES'):
        C.LANGUAGES = {
            "en-US": {"stt": "en-US", "tts": "en-US-JennyNeural"},
            "es-ES": {"stt": "es-ES", "tts": "es-ES-ElviraNeural"}
        }
    if not hasattr(C, 'MICROPHONE_DEVICE_INDEX'):
        C.MICROPHONE_DEVICE_INDEX = None

    agent = ConversationalAgent()
    try:
        agent.start()
    except KeyboardInterrupt:
        agent.stop()
