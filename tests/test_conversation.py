"""Conversation routing should keep small talk out of the coding harness."""
import brain


def test_small_talk_routes_to_chat():
    for text in [
        "hey",
        "Samurai, talk to me",
        "how are you doing today",
        "tell me what you can do for me",
        "I had a rough day at work",
        "what do you think about that?",
        "tell me a joke",
        "who are you?",
    ]:
        assert brain.is_conversational(text) is True, text


def test_desktop_and_live_requests_stay_on_task_path():
    for text in [
        "open notepad",
        "write a quote for a website channel run on local host",
        "what's the weather today",
        "take a screenshot",
        "send an email to John",
        "write a python script",
        "what time is it",
    ]:
        assert brain.is_conversational(text) is False, text


def test_wake_word_alone_is_conversation():
    assert brain.is_conversational("Samurai?") is True


def test_chat_persona_avoids_console_language():
    prompt = brain._CHAT_SYSTEM_PROMPT
    assert "Never mention Open Interpreter" in prompt
    assert "Greetings" in prompt
    assert "one to three short sentences" in prompt
