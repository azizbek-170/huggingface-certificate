"""Suhbat tarixi, zaxira nusxa va avtomatik ishga tushish testlari."""

import sqlite3
from datetime import date, timedelta

import pytest
from fake_llm import FakeLLM, call, say

import autostart
import backup
import history
import web
from llm import ClaudeLLM, LLMReply, Stop, ToolCall, ToolResult, ToolResults, UserMessage
from storage import MAX_SAVED_TURNS, Storage


def turn(number, result="natija"):
    return [
        UserMessage(f"savol {number}"),
        LLMReply(Stop.TOOL_USE, tool_calls=[ToolCall("c", "x", {"a": 1}, {"imzo": "z"})], raw=["asl"]),
        ToolResults([ToolResult("c", "x", result)]),
        LLMReply(Stop.DONE, text=f"javob {number}"),
    ]


def many(count, **options):
    return [message for n in range(count) for message in turn(n, **options)]


# ----- Qisqartirish -----


def test_long_chat_is_cut_at_a_question():
    seen = history.shorten(many(30))
    assert len(history.split_turns(seen)) == history.MAX_TURNS + 1
    assert isinstance(seen[0], UserMessage)
    assert seen[-4:] == turn(29)  # hozirgi navbat o'zgarmaydi, asl javobi bilan
    assert all(m.raw is None for m in seen[:-4] if isinstance(m, LLMReply))


def test_old_results_are_shortened_but_current_is_full():
    seen = history.shorten(many(3, result="n" * 5000))
    sizes = [len(m.results[0].content) for m in seen if isinstance(m, ToolResults)]
    assert sizes[-1] == 5000 and max(sizes[:-1]) < 1000


def test_previous_turn_stays_even_if_very_long():
    old = [UserMessage("m" * 50_000), LLMReply(Stop.DONE, text="ok")]
    seen = history.shorten(many(2) + old + [UserMessage("davom et")])
    assert [type(m) for m in seen] == [UserMessage, LLMReply, UserMessage]


def test_turn_survives_saving():
    loaded = history.load_turn(history.dump_turn(turn(1)))
    expected = turn(1)
    expected[1].raw = None
    assert loaded == expected


def test_claude_gets_tool_calls_back_from_saved_chat():
    sent = ClaudeLLM._messages(history.load_turn(history.dump_turn(turn(1))))
    assert sent[1]["content"] == [{"type": "tool_use", "id": "c", "name": "x", "input": {"a": 1}}]
    assert sent[2]["content"][0]["tool_use_id"] == "c"


# ----- Saqlash -----


def test_chat_continues_after_reopening(storage, tmp_path):
    first = web.App(FakeLLM([call(("c1", "calculate", {"expression": "2+2"})), say("4 bo'ladi")]), storage, tmp_path)
    first.chat("2+2 nechi va nega?")

    llm = FakeLLM([say("8")])
    second = web.App(llm, storage, tmp_path)
    [shown] = second.history()
    assert (shown["question"], shown["answer"]) == ("2+2 nechi va nega?", "4 bo'ladi")
    assert shown["steps"][0]["tool"] == "calculate"
    second.chat("ikki barobari?")
    assert llm.seen[0][0].text == "2+2 nechi va nega?"


def test_old_chats_can_be_opened_and_deleted(storage, tmp_path):
    app = web.App(FakeLLM([say("birinchi"), say("ikkinchi")]), storage, tmp_path)
    app.chat("salom")
    app.restart_chat()
    assert app.history() == [] and app.agent.messages == []
    app.chat("boshqa mavzu")

    [old] = app.chats()
    assert old["title"] == "salom"
    app.open_chat(old["id"])
    assert [turn["question"] for turn in app.history()] == ["salom"]
    assert app.agent.messages[0].text == "salom"  # LLM ham shu suhbatni davom ettiradi

    [other] = app.chats()
    assert other["title"] == "boshqa mavzu"
    app.delete_chat(other["id"])
    assert app.chats() == []
    for bad in ("oyna", "telegram", other["id"]):
        with pytest.raises(web.AppError):
            app.delete_chat(bad)
    assert len(app.history()) == 1


def test_saving_settings_keeps_the_chat(storage, tmp_path):
    app = web.App(FakeLLM([say("ha")]), storage, tmp_path)
    app.chat("salom")
    app.save_settings("Charon", "qisqa")
    assert len(app.agent.messages) == 2


def test_only_recent_turns_are_stored_and_broken_ones_skipped(storage):
    for n in range(MAX_SAVED_TURNS + 5):
        storage.add_turn("oyna", history.dump_turn(turn(n)))
    storage.add_turn("telegram", "buzuq {")
    assert len(storage.list_turns("oyna")) == MAX_SAVED_TURNS
    assert history.load_chat(storage, "oyna")[0].text == "savol 5"
    assert history.load_chat(storage, "telegram") == []


# ----- Zaxira nusxa -----


@pytest.fixture
def data(tmp_path):
    storage = Storage(tmp_path / "agent.db")
    storage.add_task("Muhim ish", None)
    storage.add_turn("oyna", '[{"user": "maxfiy suhbat"}]')
    yield storage, tmp_path
    storage.close()


def test_backup_is_daily_without_chat(data):
    storage, folder = data
    day = date(2030, 1, 1)
    assert backup.make_backup(storage, folder, day)
    assert not backup.make_backup(storage, folder, day)
    path = backup.backup_path(folder, "2030-01-01")
    assert b"maxfiy suhbat" not in path.read_bytes()
    copy = Storage(path)
    assert [t["text"] for t in copy.list_tasks()] == ["Muhim ish"]
    copy.close()
    assert storage.list_turns("oyna")  # asosiy bazada suhbat turibdi


def test_only_last_week_is_kept(data):
    storage, folder = data
    for n in range(9):
        backup.make_backup(storage, folder, date(2030, 1, 1) + timedelta(n))
    assert backup.list_backups(folder) == [f"2030-01-0{n}" for n in range(3, 10)]


def test_restore_returns_data_and_keeps_current(data):
    storage, folder = data
    backup.make_backup(storage, folder, date(2030, 1, 1))
    storage.delete_task(1)
    storage.close()
    kept = backup.restore(folder, "2030-01-01")
    again = Storage(folder / "agent.db")
    assert [t["text"] for t in again.list_tasks()] == ["Muhim ish"]
    again.close()
    assert kept.exists()


def test_broken_backup_is_not_restored(data):
    storage, folder = data
    backup.make_backup(storage, folder, date(2030, 1, 1))
    storage.close()
    backup.backup_path(folder, "2030-01-01").write_bytes(b"buzuq" * 1000)
    before = (folder / "agent.db").read_bytes()
    with pytest.raises(sqlite3.DatabaseError):
        backup.restore(folder, "2030-01-01")
    with pytest.raises(FileNotFoundError):
        backup.restore(folder, "../agent")
    assert (folder / "agent.db").read_bytes() == before


# ----- Avtomatik ishga tushish -----


def test_autostart_switch(monkeypatch, tmp_path):
    link = tmp_path / "Zukkobek.lnk"
    monkeypatch.setattr(autostart, "link_path", lambda: link)
    monkeypatch.setattr(autostart, "SYSTEM", "windows")
    seen = []

    def fake_run(command, env, **options):
        seen.append(env)
        link.write_bytes(b"x")

    monkeypatch.setattr(autostart.subprocess, "run", fake_run)
    autostart.switch(True)
    assert autostart.is_on() and seen[0]["ZB_ROOT"] == str(autostart.ROOT)
    autostart.switch(False)
    assert not autostart.is_on()
    autostart.switch(False)  # ikkinchi marta ham xato bermaydi


# ----- Internetsiz yongan kompyuter -----


class FakeBot:
    def __init__(self, *args, errors=(), **options):
        self.errors = list(FakeBot.errors)
        self.run = lambda: None
        FakeBot.last = self

    def call(self, method, **params):
        if self.errors:
            raise self.errors.pop(0)
        return {"username": "sinov_bot"}

    def send(self, *args):
        pass


@pytest.mark.parametrize(
    ("errors", "started", "connected"),
    [([], True, True), ([OSError("tarmoq yo'q")], True, True), ([RuntimeError("Unauthorized")], False, False)],
)
def test_bot_waits_for_internet(monkeypatch, storage, tmp_path, errors, started, connected):
    monkeypatch.setattr(web, "TelegramBot", FakeBot)
    monkeypatch.setattr(web, "TELEGRAM_LOCK_PORT", 0)
    monkeypatch.setattr(web, "TELEGRAM_RETRY", 0.01)
    FakeBot.errors = errors
    app = web.App(FakeLLM([]), storage, tmp_path)
    env = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_OWNER_ID": "1"}
    assert web.start_telegram(env, app) is started
    for _ in range(100):
        if app.telegram_on == connected:
            break
        web.threading.Event().wait(0.02)
    assert app.telegram_on is connected
    app.telegram_lock.close()
