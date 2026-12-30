"""Sozlamalar testlari: ovoz tanlovi, muomala uslubi, ulanishlar holati."""

import json

import pytest

from voice import gemini as gemini_voice
import settings
from telegram_account import TelegramAccount
from web import App


def test_defaults_when_nothing_saved(tmp_path):
    assert settings.load_settings(tmp_path) == {"voice": "Charon", "style": "", "name": "", "lang": "uz"}


def test_saved_choice_is_loaded(tmp_path):
    settings.save_settings(tmp_path, "Puck", "samimiy")
    assert settings.load_settings(tmp_path) == {"voice": "Puck", "style": "samimiy", "name": "", "lang": "uz"}


def test_unknown_voice_is_refused(tmp_path):
    with pytest.raises(settings.SettingsError, match="Bunday ovoz yo'q"):
        settings.save_settings(tmp_path, "Hacker", "")


def test_long_style_is_refused(tmp_path):
    with pytest.raises(settings.SettingsError):
        settings.save_settings(tmp_path, "Charon", "a" * 301)


def test_broken_file_falls_back_to_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("{buzilgan", encoding="utf-8")
    assert settings.load_settings(tmp_path)["voice"] == "Charon"


def test_file_with_unknown_voice_falls_back(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"voice": "X"}), encoding="utf-8")
    assert settings.load_settings(tmp_path)["voice"] == "Charon"


def test_style_is_added_to_prompt_only_when_set():
    assert settings.style_prompt("") == ""
    assert "samimiy" in settings.style_prompt("samimiy")


def test_voice_name_reaches_gemini(monkeypatch):
    sent = []

    class FakeSocket:
        def __init__(self):
            self.replies = [{"setupComplete": {}}, {"serverContent": {"turnComplete": True}}]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def send(self, message):
            sent.append(json.loads(message))

        def recv(self, timeout):
            return json.dumps(self.replies.pop(0))

    monkeypatch.setattr(gemini_voice, "connect", lambda url, **options: FakeSocket())
    list(gemini_voice.read_aloud("Salom", "AQ.x", "Puck"))
    setup = sent[0]["setup"]
    assert setup["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Puck"


def test_connections_report_presence_not_keys(tmp_path, storage):
    app = App.__new__(App)
    app.llm = object()
    app.voice_key = ""
    app.telegram_on = False
    app.account = TelegramAccount()
    assert app.connections() == {
        "ai": True, "voice": False, "telegram": False, "account": False,
    }
