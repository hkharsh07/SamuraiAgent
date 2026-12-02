import brain


def test_frozen_build_does_not_spawn_itself_to_install_missing_dependencies(monkeypatch):
    def import_module(name):
        if name == "mss":
            raise ModuleNotFoundError(name)
        return object()

    def unexpected_install(*args, **kwargs):
        raise AssertionError("A frozen app must not launch pip")

    monkeypatch.setattr(brain, "import_module", import_module)
    monkeypatch.setattr(brain.sys, "frozen", True, raising=False)
    monkeypatch.setattr(brain.subprocess, "run", unexpected_install)

    ok, missing, error = brain.ensure_llm_dependencies()

    assert not ok
    assert missing == ["mss"]
    assert "cannot install dependencies at runtime" in error


def test_responds_naturally_when_chat_service_is_unavailable(monkeypatch):
    def unavailable_chat(*args, **kwargs):
        raise RuntimeError("service unavailable")

    monkeypatch.setattr(brain.C, "ENABLE_LLM_CHAT", True)
    monkeypatch.setattr(brain.C, "LLM_CHAT_PROVIDER", "openai")
    monkeypatch.setattr(brain.C, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(brain.C, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(brain, "_call_chat_model", unavailable_chat)

    response = brain.respond("tell me something")

    assert response.startswith("I heard you.")
    assert "What would you like me to do?" in response


def test_ollama_messages_convert_vision_image_urls_to_native_images():
    converted = brain._ollama_messages([
        {"role": "system", "content": "Return JSON."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this screen."},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,c2NyZWVu"},
                },
            ],
        },
    ])

    assert converted == [
        {"role": "system", "content": "Return JSON."},
        {
            "role": "user",
            "content": "Describe this screen.",
            "images": ["c2NyZWVu"],
        },
    ]


def test_vision_brain_routes_desktop_commands_but_not_chat():
    assert brain.should_use_vision_brain("screen: click the save button")
    assert brain.should_use_vision_brain("COMPUTER: select the file")
    assert brain.should_use_vision_brain("Please click the save button")
    assert brain.should_use_vision_brain("Can you open Firefox?")
    assert not brain.should_use_vision_brain("How are you?")
    assert not brain.should_use_vision_brain("What should I click?")
