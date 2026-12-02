import pytest

import tasks
import voice


def test_open_app_launches_resolved_executable(monkeypatch):
    launched = []
    monkeypatch.setattr(tasks.C, "PLATFORM", "win32")
    monkeypatch.setattr(tasks, "_windows_app_path", lambda name: r"C:\Apps\Code.exe")
    monkeypatch.setattr(tasks, "_run", lambda command: launched.append(command))

    tasks.open_app("Visual Studio Code")

    assert launched == [[r"C:\Apps\Code.exe"]]


def test_open_app_reports_missing_installed_application(monkeypatch):
    monkeypatch.setattr(tasks.C, "PLATFORM", "win32")
    monkeypatch.setattr(tasks, "_windows_app_path", lambda name: None)

    with pytest.raises(FileNotFoundError, match="Start Menu shortcuts"):
        tasks.open_app("Firefox")


def test_windows_app_lookup_maps_edge_alias_to_executable(monkeypatch):
    looked_up = []

    def find_executable(name):
        looked_up.append(name)
        return r"C:\Program Files\Microsoft\Edge\Application\msedge.exe" if name == "msedge.exe" else None

    monkeypatch.setattr(tasks.C, "PLATFORM", "linux")
    monkeypatch.setattr(tasks.shutil, "which", find_executable)

    assert tasks._windows_app_path("Edge") == r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
    assert "msedge.exe" in looked_up


def test_web_search_launches_requested_browser_with_encoded_query(monkeypatch):
    opened = []
    monkeypatch.setattr(
        tasks,
        "open_app",
        lambda browser, arguments: opened.append((browser, arguments)),
    )

    response = tasks.web_search("weather today on Edge")

    assert opened == [
        ("Edge", ["https://www.google.com/search?q=weather+today"])
    ]
    assert "Searching the web for weather today in Edge." == response


def test_web_search_opens_a_default_browser_search(monkeypatch):
    opened = []
    monkeypatch.setattr(tasks.C, "PLATFORM", "linux")
    monkeypatch.setattr(tasks.webbrowser, "open", lambda url, new: opened.append((url, new)) or True)

    response = tasks.web_search("weather today")

    assert opened == [("https://www.google.com/search?q=weather+today", 2)]
    assert "your browser" in response


def test_search_the_web_intent_keeps_browser_choice_in_query():
    assert tasks._match("Search the web for weather in Edge") == (
        "search_web",
        "weather in Edge",
    )


def test_all_wake_phrases_are_recognised():
    for phrase in (
        "samurai wake",
        "samurai prakat ho",
        "Samurai Haazir Ho",
        "samurai hazir ho",
        "wake",
        "jaago",
    ):
        assert tasks._match(phrase) == ("wake_agent", None), phrase


def test_write_request_is_not_treated_as_typing():
    assert tasks._match("write a code for a localhost website") is None


def test_spoken_confirmation_accepts_i_am_sure(monkeypatch):
    monkeypatch.setattr(voice, "is_speaking", lambda: False)
    monkeypatch.setattr(voice, "listen_once", lambda **kwargs: "I am sure")
    assert tasks._confirm(lambda text: None, "en-US") is True


def test_open_app_and_search_splits_into_two_actions():
    assert tasks._match_open_and_search(
        "open anti gravity and search for Salman"
    ) == ("anti gravity", "Salman")
    assert tasks._match_open_and_search(
        "Could you open Chrome and then search the web for python?"
    ) == ("Chrome", "python?")
    assert tasks._match_open_and_search("open Chrome") is None


def test_open_and_search_executes_both(monkeypatch):
    calls = []
    monkeypatch.setattr(tasks, "open_app", lambda name: calls.append(("open", name)))
    monkeypatch.setattr(
        tasks,
        "web_search",
        lambda query, browser=None: calls.append(("search", query, browser)) or "Searching",
    )
    notes = []
    assert tasks.execute(
        "open Notepad and search for python tips", lambda text: notes.append(text)
    ) is True
    assert calls == [("open", "Notepad"), ("search", "python tips", None)]
    assert any("Searching" in note for note in notes)


def test_compound_browser_search_extracts_browser_and_query():
    assert tasks._match_browser_search("Open Firefox and search for cats") == (
        "Firefox",
        "cats",
    )
    assert tasks._match_browser_search("Could you open Edge and search the web for weather?") == (
        "Edge",
        "weather?",
    )


def test_open_browser_without_search_query_still_opens_and_prompts(monkeypatch):
    launched = []
    notifications = []
    monkeypatch.setattr(tasks.C, "PLATFORM", "win32")
    monkeypatch.setattr(tasks, "_windows_app_path", lambda name: r"C:\Apps\firefox.exe")
    monkeypatch.setattr(tasks, "_run", lambda command: launched.append(command))

    handled = tasks.execute("Open Firefox and search for", notifications.append)

    assert handled
    assert launched == [[r"C:\Apps\firefox.exe"]]
    assert any("What would you like me to search for?" in message for message in notifications)


def test_compound_browser_search_opens_search_in_requested_browser(monkeypatch):
    opened = []
    notifications = []
    monkeypatch.setattr(
        tasks,
        "open_app",
        lambda browser, arguments: opened.append((browser, arguments)),
    )

    handled = tasks.execute("Open Firefox and search for cats", notifications.append)

    assert handled
    assert opened == [
        ("Firefox", ["https://www.google.com/search?q=cats"])
    ]
