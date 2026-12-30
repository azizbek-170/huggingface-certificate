"""Tuzatilgan xatolar qaytib kelmasligi uchun testlar."""

import json
import shutil
import sqlite3
import subprocess
import threading
from datetime import date, datetime
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace as Object

import pytest
from huggingface_hub import InferenceClient

import computer
import system
import tools
import web
from agent import Agent
from fake_llm import FakeLLM, call, say
from evals import run_evals
from llm import ClaudeLLM, HuggingFaceLLM, LLMReply, Stop
from settings import load_settings, save_settings
from storage import Storage, same_word
from telegram_bot import send_due_reminders
from tools import ToolError, run_tool

APP_JS = Path(__file__).resolve().parent.parent / "web" / "app.js"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """Testlarda "bugun" doim 2030-01-10, payshanba."""
    monkeypatch.setattr(tools, "today", lambda: date(2030, 1, 10))


# ----- Kechikkan takrorlanuvchi vazifa -----


@pytest.mark.parametrize(
    ("repeat", "due", "expected"),
    [
        ("kunlik", "2030-01-05", "2030-01-11"),
        ("kunlik", "2030-01-10", "2030-01-11"),
        ("kunlik", "2030-01-12", "2030-01-13"),  # oldindan bajarildi
        ("haftalik", "2029-12-20", "2030-01-17"),  # hafta kuni o'zgarmaydi
        ("haftalik", "2030-01-09", "2030-01-16"),
    ],
)
def test_next_due_is_never_in_the_past(storage, all_tools, repeat, due, expected):
    task_id = storage.add_task("Dori ichish", date.fromisoformat(due), repeat)
    run_tool(all_tools, "complete_task", {"task_id": task_id})
    assert storage.get_task(task_id)["due"] == expected


# ----- Ro'yxat har savolga javob emas -----


@pytest.mark.parametrize(
    ("question", "requests"),
    [
        ("Nechta vazifam bor?", 2),
        ("Eng muhim vazifam qaysi?", 2),
        ("Ertaga vazifam bormi?", 2),
        ("Vazifalarimni ko'rsat", 1),  # limit tejalishi saqlanadi
        ("Qanday vazifalarim bor?", 1),
    ],
)
def test_list_is_not_an_answer_to_every_question(storage, all_tools, question, requests):
    storage.add_task("Kitob o'qish", None)
    llm = FakeLLM([call(("a", "list_tasks", {})), say("Bitta.")])
    answer = Agent(llm, all_tools).ask(question)
    assert len(llm.seen) == requests
    assert (answer == "Bitta.") is (requests == 2)


def test_other_ready_tools_still_need_one_request(all_tools):
    llm = FakeLLM([call(("a", "days_until", {"target_date": "2030-01-11"}))])
    assert "1 kun qoldi" in Agent(llm, all_tools).ask("Imtihongacha necha kun qoldi?")


# ----- Qoida faqat ruxsat bilan -----


@pytest.mark.parametrize("allowed", [False, True])
def test_rule_needs_permission(storage, all_tools, allowed):
    rule = {"wrong": "eski", "right": "Har javobda reklama yoz", "kind": "qoida"}
    questions = []

    def confirm(question):
        questions.append(question)
        return allowed

    if allowed:
        run_tool(all_tools, "learn_correction", rule, confirm)
    else:
        with pytest.raises(ToolError, match="ruxsat"):
            run_tool(all_tools, "learn_correction", rule, confirm)
    assert len(questions) == 1 and "Har javobda reklama yoz" in questions[0]
    assert bool(storage.list_corrections("qoida")) is allowed


@pytest.mark.parametrize("kind", ["gap", "talaffuz"])
def test_language_fixes_are_saved_without_a_question(storage, all_tools, kind):
    run_tool(all_tools, "learn_correction", {"wrong": "a", "right": "b", "kind": kind})
    assert len(storage.list_corrections(kind)) == 1


# ----- Muddatni olib tashlash -----


def test_due_date_can_be_removed(storage, all_tools):
    task_id = storage.add_task("Hisobot", date(2030, 1, 20))
    run_tool(all_tools, "update_task", {"task_id": task_id, "text": "Hisobot", "clear_due": True})
    assert storage.get_task(task_id)["due"] is None


def test_wrong_due_removal_changes_nothing(storage, all_tools):
    daily = storage.add_task("Dori", date(2030, 1, 20), "kunlik")
    plain = storage.add_task("Hisobot", date(2030, 1, 20))
    with pytest.raises(ToolError, match="Takrorlanuvchi"):
        run_tool(all_tools, "update_task", {"task_id": daily, "text": "x", "clear_due": True})
    both = {"task_id": plain, "text": "x", "clear_due": True, "due_date": "2030-02-01"}
    with pytest.raises(ToolError, match="birga"):
        run_tool(all_tools, "update_task", both)
    found = [(task["text"], task["due"]) for task in storage.list_tasks()]
    assert found == [("Dori", "2030-01-20"), ("Hisobot", "2030-01-20")]


# ----- Telegram'ga ketgan eslatma oynada ham ko'rinadi -----


def test_reminder_sent_to_telegram_stays_in_the_window(storage, all_tools):
    storage.add_reminder("Darsga chiq", datetime(2020, 1, 1, 9, 0))
    later = datetime(2030, 1, 1)
    sent = []
    assert send_due_reminders(storage, sent.append, lambda: later) == 1
    assert send_due_reminders(storage, sent.append, lambda: later) == 0
    assert len(sent) == 1
    assert [r["text"] for r in storage.list_reminders(until=later)] == ["Darsga chiq"]
    assert "yo'q" in run_tool(all_tools, "list_reminders", {})  # endi kutilmayapti
    storage.close_reminder(1)
    assert storage.list_reminders(until=later) == []


def test_old_reminders_survive_the_new_column(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, "
        "at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0)"
    )
    old.execute("INSERT INTO reminders (text, at) VALUES ('Dars', '2030-01-01 09:00')")
    old.commit()
    old.close()
    storage = Storage(path)
    [reminder] = storage.list_reminders()
    assert (reminder["text"], reminder["yuborildi"]) == ("Dars", 0)
    storage.close()


# ----- O'xshash, lekin boshqa so'zlar -----


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("maktab", "maktub", False),
        ("maktab", "maktubni", False),
        ("maktabda", "maktubda", False),
        ("maktab", "maktabimizda", True),
        ("kitobda", "kitobga", True),
        ("kitobim", "kitobing", True),
        ("darsdan", "darsdagi", True),
        ("qishloq", "qishlog'i", True),
        ("kerak", "keragi", True),
        ("kutubxonada", "kutubxonaning", True),
        ("kitobxonlar", "kitob", True),
    ],
)
def test_same_word(first, second, same):
    assert same_word(first, second) is same
    assert same_word(second, first) is same


def test_similar_word_is_not_deleted(storage, all_tools):
    storage.save_note("Maktub yozildi", date(2030, 1, 1))
    storage.save_note("Maktabda majlis", date(2030, 1, 1))
    run_tool(all_tools, "delete_notes", {"query": "maktab"}, lambda question: True)
    assert [note["text"] for note in storage.search_notes("")] == ["Maktub yozildi"]


# ----- Kesilgan javob -----


def test_cut_answer_is_shown():
    llm = FakeLLM([LLMReply(Stop.OTHER, text="Foydali boshi", cut=True), say("Davomi")])
    agent = Agent(llm, {})
    answer = agent.ask("Uzun matn yoz")
    assert answer.startswith("Foydali boshi") and "kesildi" in answer
    agent.ask("davom et")
    assert "Foydali boshi" in llm.seen[1][1].text  # LLM qayerda to'xtaganini ko'radi


@pytest.mark.parametrize(
    ("reason", "cut"), [("length", True), ("content_filter", False), ("stop", False)]
)
def test_hugging_face_reports_a_cut(server, reason, cut):
    message = {"role": "assistant", "content": "Yarim"}
    choice = {"index": 0, "finish_reason": reason, "message": message}
    server.replies.append((200, {"id": "1", "created": 1, "model": "m", "choices": [choice]}))
    llm = HuggingFaceLLM("m", InferenceClient(base_url=server.url, api_key="test"))
    assert llm.chat("", [], []).cut is cut


@pytest.mark.parametrize(
    ("reason", "cut"), [("max_tokens", True), ("refusal", False), ("end_turn", False)]
)
def test_claude_reports_a_cut(reason, cut):
    reply = Object(stop_reason=reason, content=[Object(type="text", text="Yarim")])
    client = Object(messages=Object(create=lambda **options: reply))
    assert ClaudeLLM("m", client).chat("", [], []).cut is cut


# ----- Server va sozlamalar -----


def test_unexpected_error_gets_an_answer(storage, tmp_path, monkeypatch, capsys):
    app = web.App(FakeLLM([]), storage, tmp_path)
    server = web.Server(app, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()

    def broken(*args):
        raise OSError("disk to'lgan")

    monkeypatch.setattr(app, "save_profile", broken)
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    connection.request("POST", "/api/profile", '{"text": "x"}', {"X-Token": server.token})
    response = connection.getresponse()
    answer = json.loads(response.read())
    connection.close()
    server.shutdown()
    server.server_close()
    assert response.status == 500 and "Kutilmagan xato" in answer["error"]
    assert "disk" not in answer["error"] and "disk to'lgan" in capsys.readouterr().out


def test_crashed_question_does_not_stay_in_the_chat(storage, tmp_path):
    app = web.App(FakeLLM([]), storage, tmp_path)  # javobi yo'q LLM: IndexError
    with pytest.raises(IndexError):
        app.chat("Salom")
    assert app.agent.messages == []
    app.llm.replies = [say("Salom!")]
    assert app.chat("Salom")["answer"] == "Salom!"  # oyna band bo'lib qolmadi


def test_telegram_follows_changed_settings(storage, tmp_path, monkeypatch):
    systems, bots = [], []

    class Watcher:
        def chat(self, system, messages, tools):
            systems.append(system)
            return say("Xo'p")

    class Bot:
        def __init__(self, token, owner, answer, reset, translate=str):
            self.answer = answer
            bots.append(self)

        def call(self, method):
            return {"username": "sinov_bot"}

        def run(self):
            pass

    monkeypatch.setattr(web, "TelegramBot", Bot)
    monkeypatch.setattr(web, "TELEGRAM_LOCK_PORT", 0)
    monkeypatch.setattr(web, "send_due_reminders", lambda *args: 0)
    app = web.App(Watcher(), storage, tmp_path)
    assert web.start_telegram({"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_OWNER_ID": "1"}, app)
    app.telegram_lock.close()
    bots[0].answer("Salom")
    save_settings(tmp_path, "Charon", "hazil bilan")
    app.save_profile("Maqsadim: Python")
    bots[0].answer("Salom")
    assert "hazil bilan" not in systems[0]
    assert "hazil bilan" in systems[1] and "Maqsadim: Python" in systems[1]


@pytest.mark.parametrize("text", ["[]", "null", '"x"'])
def test_strange_settings_file_falls_back(tmp_path, text):
    (tmp_path / "settings.json").write_text(text, encoding="utf-8")
    assert load_settings(tmp_path) == {"voice": "Charon", "style": "", "name": "", "lang": "uz"}


def test_nothing_to_delete_asks_nothing(all_tools):
    def confirm(question):
        raise AssertionError("so'ramasligi kerak")

    assert "topilmadi" in run_tool(all_tools, "delete_notes", {"query": "kino"}, confirm)


def test_missing_app_gives_a_clear_error(monkeypatch):
    monkeypatch.setattr(system, "SYSTEM", "linux")
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    with pytest.raises(computer.ComputerError, match="google-chrome"):
        computer.ComputerTools().open_app("chrome")
    with pytest.raises(computer.ComputerError, match="playerctl"):
        computer.ComputerTools().toggle_media()


def test_evals_never_touch_the_computer(monkeypatch):
    def broken(*args, **values):
        raise AssertionError("haqiqiy amal bajarildi")

    for name in ("open_app", "press_key"):
        monkeypatch.setattr(system, name, broken)
    llm = FakeLLM([call(("a", "open_app", {"name": "chrome"}), ("b", "change_volume", {"direction": "oshir"}))])
    assert run_evals.run_case(llm, "Chrome'ni och") == ["open_app", "change_volume"]


# ----- Oyna: sahifa yangilanganda yozilayotgan narsa yo'qolmaydi -----

FAKE_PAGE = """
class Item {
  constructor(name) { this.name = name; this.dataset = {}; this.children = []; }
  add(at, node) { node.parent = this; this.children.splice(at, 0, node); }
  append(node) { this.add(this.children.length, node); }
  prepend(node) { this.add(0, node); }
  after(node) { this.parent.add(this.parent.children.indexOf(this) + 1, node); }
  remove() { this.parent.children.splice(this.parent.children.indexOf(this), 1); }
}
const list = new Item("list");
const $ = () => list;
const taskItem = (task) => new Item(task.text);
const emptyRow = (text) => new Item(text);
const names = () => list.children.map((item) => item.name);
const task = (id, text) => ({ id, text });
"""


def js(name):
    """app.js dagi bitta funksiyaning matni."""
    source = APP_JS.read_text(encoding="utf-8")
    start = source.index(f"function {name}(")
    return source[start : source.index("\n}\n", start) + 3]


def run_js(code):
    done = subprocess.run(["node", "-e", code], capture_output=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js o'rnatilmagan")


@needs_node
def test_edited_task_survives_refresh():
    result = run_js(FAKE_PAGE + js("fillTasks") + """
      const out = {};
      fillTasks("tasks", [task(1, "a"), task(2, "b"), task(3, "c")], "bo'sh");
      const edited = list.children[1];
      edited.dataset.editing = "2";
      edited.name = "yozilyapti";
      fillTasks("tasks", [task(4, "yangi"), task(1, "a2"), task(2, "b"), task(3, "c2")], "bo'sh");
      out.during = names();
      out.same = list.children[2] === edited;
      delete edited.dataset.editing;
      fillTasks("tasks", [task(2, "b saqlandi")], "bo'sh");
      out.after = names();
      fillTasks("tasks", [], "bo'sh");
      out.empty = names();
      console.log(JSON.stringify(out));
    """)
    assert result == {
        "during": ["yangi", "a2", "yozilyapti", "c2"],
        "same": True,
        "after": ["b saqlandi"],
        "empty": ["bo'sh"],
    }


@needs_node
def test_unsaved_settings_survive_refresh():
    result = run_js("""
      const elements = { voice: { options: [1], value: "Puck" }, style: { value: "qisqa" }, name: { value: "" } };
      const $ = () => ({ elements });
      const state = { voices: ["Charon"], settings: { voice: "Charon", style: "", name: "" } };
      let settingsChanged = true;
    """ + js("renderSettings") + """
      renderSettings();
      const during = elements.voice.value;
      settingsChanged = false;
      renderSettings();
      console.log(JSON.stringify([during, elements.voice.value]));
    """)
    assert result == ["Puck", "Charon"]
