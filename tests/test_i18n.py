"""Uch til: lug'at to'liqmi va tanlangan til javob, ovoz va xabarlarga yetib boradimi."""

import ast
import json
import re
from html.parser import HTMLParser

import pytest

import i18n
import news
from agent import Agent
from llm import LLMError, LLMReply, Stop, ToolCall
from main import build_system_prompt
from paths import ROOT
from settings import SettingsError, load_settings, save_settings
from storage import Storage
from voice.pronounce import speech_text, split_languages
from web import App, AppError

WORDS = json.loads((ROOT / "web" / "tarjima.json").read_text(encoding="utf-8"))
# Tarjima qilinmaydi: nomlar va til tugmalari.
SAME = {"Zukkobek", "UZ", "RU", "EN", "O'zbekcha", "Русский", "YouTube", "Instagram", "Facebook", "LinkedIn", "English", "×", "‹", "›", "{{TOKEN}}"}
# Oynada matni ko'rinadigan xatolar.
SHOWN = {
    "AppError", "SettingsError", "VoiceError", "RecordingError", "AutostartError",
    "DocumentError", "NewsError", "LLMError", "SocialError",
}  # fmt: skip


class FakeLLM:
    model = "soxta"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.systems = []

    def chat(self, system, messages, tools):
        self.systems.append(system)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def make_app(tmp_path, *replies):
    return App(FakeLLM(*replies), Storage(tmp_path / "agent.db"), tmp_path)


def test_every_translation_is_complete():
    for text, both in WORDS.items():
        assert len(both) == 2 and all(both), text
        for translated in both:
            assert sorted(re.findall(r"\{\d\}", text)) == sorted(re.findall(r"\{\d\}", translated)), text


def test_every_page_text_is_translated():
    found = set()

    class Page(HTMLParser):
        skip = False

        def handle_starttag(self, tag, attrs):
            self.skip = tag in ("script", "style")
            found.update(v for k, v in attrs if k in ("aria-label", "placeholder", "alt", "data-title") and v)

        def handle_data(self, data):
            if data.strip() and not self.skip:
                found.add(data.strip())

    Page().feed((ROOT / "web" / "index.html").read_text(encoding="utf-8"))
    assert found - WORDS.keys() - SAME == set()


def test_every_script_text_is_translated():
    code = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    code = re.sub(r"^\s*//.*$", "", code, flags=re.MULTILINE)
    used = {json.loads(text) for text in re.findall(r'\bt\(("(?:[^"\\]|\\.)*")', code)}
    moods = re.search(r"const MOODS = \{(.*?)\};", code, re.DOTALL)[1]
    used |= {json.loads(text) for text in re.findall(r'"[^"]*"', moods)}
    assert len(used) > 80
    assert used - WORDS.keys() == set()


def test_every_shown_error_is_translated():
    def template(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            numbers = iter(range(10))
            return "".join(
                v.value if isinstance(v, ast.Constant) else f"{{{next(numbers)}}}" for v in node.values
            )
        return None

    missing = []
    for path in [*ROOT.glob("*.py"), *(ROOT / "voice").glob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                if getattr(node.exc.func, "id", "") in SHOWN and node.exc.args:
                    text = template(node.exc.args[0])
                    if text and text not in WORDS:
                        missing.append(f"{path.name}: {text}")
    assert missing == []


def test_translate_fills_values_and_keeps_user_text():
    assert i18n.translate("Vazifa yozing", "en") == "Vazifa yozing"  # tarjimasi yo'q
    assert i18n.translate("Savolni yozing.", "uz") == "Savolni yozing."
    assert i18n.translate("Savolni yozing.", "en") == "Write a question."
    question = "Vazifa o'chirilsinmi? ID 3: Muhim (muddat: 2030-01-02) [muhim] (har kuni)"
    assert i18n.translate(question, "en") == (
        "Delete this task? ID 3: Muhim (due: 2030-01-02) [important] (every day)"
    )
    assert i18n.translate("Eslatma saqlandi. ID 1: Kalit", "ru") == "Заметка сохранена. ID 1: Kalit"


def test_language_is_saved_and_old_settings_stay_uzbek(tmp_path):
    (tmp_path / "settings.json").write_text('{"voice": "Puck", "style": ""}', encoding="utf-8")
    assert load_settings(tmp_path)["lang"] == "uz"
    save_settings(tmp_path, "Puck", "", "Ali", "ru")
    save_settings(tmp_path, "Orus", "qisqa")  # til berilmasa, eskisi qoladi
    assert load_settings(tmp_path)["lang"] == "ru"
    with pytest.raises(SettingsError):
        save_settings(tmp_path, "Puck", "", lang="../x")


def test_prompt_tells_the_language():
    assert "o'zbek tilini tanlagan" in build_system_prompt()
    assert "Seni noldan Azizbek Abdiqodirov yaratgan" in build_system_prompt(lang="en")
    assert "rus tilida" in build_system_prompt(lang="ru")
    assert "ingliz tilida" in build_system_prompt(lang="en")


def test_switching_language_keeps_the_chat(tmp_path):
    app = make_app(tmp_path, LLMReply(Stop.DONE, text="Salom!"), LLMReply(Stop.DONE, text="Hello!"))
    app.chat("salom")
    app.handle("/api/language", {"lang": "en"})
    app.chat("hi")
    assert "ingliz tilida" in app.llm.systems[-1]
    assert [turn["question"] for turn in app.history()] == ["salom", "hi"]
    with pytest.raises(AppError):
        app.set_language("de")


def test_ready_uzbek_result_goes_back_to_the_llm(tmp_path):
    call = LLMReply(Stop.TOOL_USE, tool_calls=[ToolCall("1", "add_task", {"text": "Read"})])
    app = make_app(tmp_path, call, LLMReply(Stop.DONE, text="Added: Read"))
    app.set_language("en")
    result = app.chat("add a task: Read")
    assert result["answer"] == "Added: Read"
    assert result["steps"][0]["result"].startswith("Task added. ID 1: Read")


def test_llm_error_is_shown_in_the_chosen_language(tmp_path):
    app = make_app(tmp_path, LLMError("LLM xizmatida vaqtincha nosozlik bor (kod 503). Keyinroq urining."))
    app.set_language("ru")
    assert app.chat("привет")["answer"] == "У AI-сервиса временный сбой (код 503). Попробуйте позже."


def test_agent_stop_reason_is_translated():
    reply = LLMReply(Stop.OTHER, stop_detail="LLM bu savolga javob berishdan bosh tortdi (refusal)")
    agent = Agent(FakeLLM(reply), {}, translate=lambda text: i18n.translate(text, "en"))
    assert "declined to answer this question (refusal)" in agent.ask("x")


def test_speech_reads_dates_and_signs_in_the_language():
    assert speech_text("2027-02-02: 7 * 8 = 56", lang="ru") == "2 февраля 2027 года: 7 умножить на 8 равно 56"
    assert speech_text("2027-02-02: 7 * 8 = 56", lang="en") == "February 2, 2027: 7 times 8 equals 56"
    assert "buk" not in speech_text('Word: "book"\nPronunciation: buk', lang="en")


def test_local_voices_follow_the_language():
    assert split_languages("Hello! How are you?", lang="en") == [("en", "Hello!"), ("en", "How are you?")]
    assert split_languages("Слово Python простое.", lang="ru") == [
        ("ru", "Слово"), ("en", "Python"), ("ru", "простое."),
    ]  # fmt: skip


def test_news_sources_follow_the_language(tmp_path):
    app = make_app(tmp_path)
    app.set_language("en")
    assert news._lang == "en"
    app.set_language("uz")
    assert news._lang == "uz"
    assert set(news.SOURCES) == set(i18n.LANGS)


def test_answer_in_a_strange_script_is_asked_once_more(tmp_path):
    strange = LLMReply(Stop.DONE, text="\u05d5\u05e4")
    app = make_app(tmp_path, strange, LLMReply(Stop.DONE, text="Salom!"))
    assert app.chat("salom")["answer"] == "Salom!"
    assert len(app.history()) == 1  # noto'g'ri javob suhbatda qolmaydi
    app = make_app(tmp_path / "b", strange, strange)  # ikkinchi marta: qabul qilinadi
    assert app.chat("salom")["answer"] == "\u05d5\u05e4"


@pytest.mark.parametrize(
    "text, lang, right",
    [
        ("Salom", "uz", True), ("Салом", "uz", True), ("مرحباً", "uz", False), ("42", "en", True),
        ("Привет", "en", False), ("Hello", "ru", False), ('In Korean: "안녕"', "en", True),
    ],
)  # fmt: skip
def test_has_right_letters(text, lang, right):
    assert i18n.has_right_letters(text, lang) is right
