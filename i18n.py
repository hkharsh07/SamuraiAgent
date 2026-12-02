"""
Internationalization (i18n) Helper Module.

Provides lightweight translation lookups and heuristic language detection
for the Samurai Agent. Supports English (US/GB) and Hindi.
"""
from __future__ import annotations

import re
import logging
from typing import Dict, Literal, Optional

import config as C

log = logging.getLogger("i18n")

# --- Type Definitions ---
LangCode = Literal["en-US", "en-GB", "hi-IN"]
PhraseKey = Literal[
    "greet", "listening", "thinking", "done",
    "cancelled", "error", "not_understood", "confirm", "bye", "shutting_down"
]

# --- Translation Data ---
_PHRASES: Dict[PhraseKey, Dict[LangCode, str]] = {
    "greet": {
        "en-US": "Samurai Agent online.",
        "en-GB": "Samurai Agent online.",
        "hi-IN": "समुराई एजेंट तैयार है।"
    },
    "listening": {
        "en-US": "Listening…",
        "en-GB": "Listening…",
        "hi-IN": "सुन रहा हूँ…"
    },
    "thinking": {
        "en-US": "On it…",
        "en-GB": "On it…",
        "hi-IN": "कर रहा हूँ…"
    },
    "done": {
        "en-US": "Done.",
        "en-GB": "Done.",
        "hi-IN": "हो गया।"
    },
    "cancelled": {
        "en-US": "Cancelled.",
        "en-GB": "Cancelled.",
        "hi-IN": "रद्द किया।"
    },
    "error": {
        "en-US": "Something went wrong.",
        "en-GB": "Something went wrong.",
        "hi-IN": "कुछ गड़बड़ हो गई।"
    },
    "not_understood": {
        "en-US": "I didn't catch a command in that.",
        "en-GB": "I didn't catch a command in that.",
        "hi-IN": "मुझे कोई कमांड समझ नहीं आई।"
    },
    "confirm": {
        "en-US": "Are you sure? Say yes to confirm.",
        "en-GB": "Are you sure? Say yes to confirm.",
        "hi-IN": "क्या आप निश्चित हैं? हाँ कहें।"
    },
    "bye": {
        "en-US": "Goodbye.",
        "en-GB": "Goodbye.",
        "hi-IN": "अलविदा।"
    },
    "shutting_down": {
        "en-US": "Samurai Agent shutting down.",
        "en-GB": "Samurai Agent shutting down.",
        "hi-IN": "समुराई एजेंट बंद हो रहा है।"
    }
}

# --- Regex Patterns for Language Detection ---
# Devanagari script (Hindi)
_RE_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def say(key: PhraseKey, lang: Optional[str] = None) -> str:
    """
    Retrieve a localized phrase.

    Args:
        key: The identifier of the phrase (e.g. 'greet', 'error').
        lang: The language code (e.g. 'hi-IN', 'en-US').
              If None or invalid, falls back to config default, then en-US.

    Returns:
        The translated string.
    """
    if not lang:
        lang = C.RT.lang if hasattr(C, 'RT') and C.RT else "en-US"

    lang = lang.strip()

    table = _PHRASES.get(key)
    if not table:
        log.warning("Unknown i18n key: %s", key)
        return key

    return table.get(lang) or table.get("en-US") or key


def detect_lang(text: str) -> LangCode:
    """
    Heuristically detect the language of the input text.

    Priority:
    1. Devanagari script -> hi-IN
    2. Default -> en-US

    Args:
        text: The input string to analyze.

    Returns:
        A language code string.
    """
    if not text or not text.strip():
        return C.RT.lang if hasattr(C, 'RT') and C.RT else "en-US"

    if _RE_DEVANAGARI.search(text):
        return "hi-IN"

    return "en-US"
