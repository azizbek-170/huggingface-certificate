"""O'rnatiladigan dastur testlari: kalit kiritish, ism va ma'lumotlar papkasi."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from dotenv import dotenv_values

import main
import web
from fake_llm import FakeLLM, say
from llm import LLMError

ROOT = Path(__file__).resolve().parent.parent
KEY = "A" + "soxta-kalit-" * 3


@pytest.fixture
def app(storage, tmp_path):
    return web.App(web.NoLLM("kalit yo'q"), storage, tmp_path / "data", env_file=tmp_path / ".env")


def test_key_is_tested_then_saved(app, monkeypatch):
    llm = FakeLLM([say("Salom"), say("Javob")])
    monkeypatch.setattr(web, "create_llm", lambda env: llm)
    app.handle("/api/connect", {"provider": "gemini", "key": f" {KEY} ", "name": "Laylo"})
    saved = dotenv_values(app.env_file)
    assert (saved["LLM_PROVIDER"], saved["GEMINI_API_KEY"]) == ("gemini", KEY)
    assert saved["LLM_MODEL"] and app.voice_key == KEY
    assert "Sen Layloning shaxsiy" in app.system_prompt()
    assert app.handle("/api/chat", {"text": "Savol"})["answer"] == "Javob"
    assert KEY not in str(app.state())


def test_other_settings_in_env_are_kept(app, monkeypatch):
    app.env_file.write_text("TELEGRAM_OWNER_ID=5\nGEMINI_API_KEY=eski\n", encoding="utf-8")
    monkeypatch.setattr(web, "create_llm", lambda env: FakeLLM([say("ha")]))
    app.connect("gemini", KEY)
    saved = dotenv_values(app.env_file)
    assert (saved["TELEGRAM_OWNER_ID"], saved["GEMINI_API_KEY"]) == ("5", KEY)


def test_back_to_the_shared_key(app, monkeypatch):
    app.env_file.write_text("LLM_PROVIDER=gemini\nGEMINI_API_KEY=eski\n", encoding="utf-8")
    shared = web.create_llm({})
    monkeypatch.setattr(shared, "chat", lambda *args: say("Salom"))
    monkeypatch.setattr(web, "create_llm", lambda env: shared)
    app.handle("/api/connect", {"provider": "zukkobek", "key": ""})
    saved = dotenv_values(app.env_file)
    assert (saved["LLM_PROVIDER"], saved["GEMINI_API_KEY"]) == ("zukkobek", "eski")
    assert app.state()["shared"] and not app.state()["llm_problem"]


def test_wrong_key_is_not_saved(app, monkeypatch):
    class Refuses:
        def chat(self, system, messages, tools):
            raise LLMError("Kalit noto'g'ri")

    monkeypatch.setattr(web, "create_llm", lambda env: Refuses())
    with pytest.raises(web.AppError, match="Kalit noto'g'ri"):
        app.connect("gemini", KEY)
    assert not app.env_file.exists() and isinstance(app.llm, web.NoLLM)
    assert not app.busy.locked()


@pytest.mark.parametrize(
    "provider, key",
    [("boshqa", KEY), ("gemini", ""), ("gemini", KEY + "\nLLM_MODEL=x"), ("claude", KEY), ("gemini", KEY + "'")],
)
def test_bad_input_is_refused(app, provider, key):
    with pytest.raises(web.AppError):
        app.connect(provider, key)
    assert not app.env_file.exists()


def test_quit_button(app):
    app.handle("/api/quit", {})
    assert app.closed.is_set()


def test_prompt_names_azizbek_only_as_the_creator():
    prompt = main.build_system_prompt()
    assert prompt.count("Azizbek") == 1 and "Seni noldan Azizbek Abdiqodirov yaratgan" in prompt
    assert "foydalanuvchining shaxsiy yordamchisisan" in prompt and "{{" not in prompt


def test_installed_data_is_outside_the_program(tmp_path):
    code = "import sys; sys.frozen=True; import paths; print(paths.DATA, paths.ENV_FILE, sep='|')"
    # Uch tizimning uy papkasi ham vaqtinchalik papkaga qaratiladi.
    env = os.environ | {"LOCALAPPDATA": str(tmp_path), "HOME": str(tmp_path)}
    env.pop("XDG_DATA_HOME", None)
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    data, env_file = map(Path, out.stdout.strip().split("|"))
    assert tmp_path in data.parents and data.parent.name.lower() == "zukkobek"
    assert env_file == data.parent / ".env"
