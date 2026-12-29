"""1-bosqich: qayta urinish, takrorlanuvchi vazifalar, so'z shakli, kunlik hisobot, qoidalar."""

import sqlite3
from datetime import date, datetime

import httpx2
import pytest
from huggingface_hub.errors import HfHubHTTPError

import llm
import tools
from storage import Storage
from tools import ToolError, run_tool


def http_error(status):
    response = httpx2.Response(status, request=httpx2.Request("POST", "http://x"))
    return HfHubHTTPError(f"{status}", response=response)


def test_busy_server_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    replies = [http_error(503), http_error(503), "javob"]

    def send():
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    assert llm._retry(send) == "javob"
    assert replies == []


def test_busy_server_gives_up_after_three_tries(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    calls = []

    def send():
        calls.append(1)
        raise http_error(503)

    with pytest.raises(HfHubHTTPError):
        llm._retry(send)
    assert len(calls) == 3


def test_limit_and_bad_request_are_not_retried(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    calls = []

    def send():
        calls.append(1)
        raise http_error(400)

    with pytest.raises(HfHubHTTPError):
        llm._retry(send)
    assert len(calls) == 1


def test_old_database_gets_new_columns(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due TEXT, done INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO tasks (text) VALUES ('Eski vazifa')")
    old.commit()
    old.close()
    storage = Storage(path)
    [task] = storage.list_tasks()
    assert (task["text"], task["takror"], task["muhim"]) == ("Eski vazifa", None, 0)
    storage.close()


def test_daily_task_moves_to_next_day(storage, all_tools):
    run_tool(all_tools, "add_task", {"text": "Kitob o'qish", "due_date": "2030-01-05", "repeat": "kunlik"})
    answer = run_tool(all_tools, "complete_task", {"task_id": 1})
    assert "Keyingi muddat: 2030-01-06" in answer
    task = storage.get_task(1)
    assert (task["done"], task["due"]) == (0, "2030-01-06")  # tugamaydi, keyingi kunga o'tadi


def test_weekly_task_and_importance_are_shown(storage, all_tools):
    run_tool(all_tools, "add_task", {"text": "Imtihon", "due_date": "2030-01-05", "repeat": "haftalik", "important": True})
    listing = run_tool(all_tools, "list_tasks", {})
    assert "[muhim]" in listing and "(har hafta)" in listing


def test_repeat_needs_a_date(all_tools):
    with pytest.raises(ToolError, match="muddat"):
        run_tool(all_tools, "add_task", {"text": "Yuvish", "repeat": "kunlik"})


def test_word_forms_are_found(storage, all_tools):
    run_tool(all_tools, "save_note", {"text": "Kitob o'qish kerak"})
    run_tool(all_tools, "save_note", {"text": "Dars kuni payshanba"})
    assert "Kitob" in run_tool(all_tools, "search_notes", {"query": "kitobxonlar"})
    assert "payshanba" in run_tool(all_tools, "search_notes", {"query": "darsga"})
    assert "topilmadi" in run_tool(all_tools, "search_notes", {"query": "sana"})


def test_daily_summary_lists_today(storage, all_tools, monkeypatch):
    today = tools.today()
    storage.add_task("Bugungi ish", today)
    storage.add_date(date(today.year + 1, 1, 1), "Yangi yil")
    storage.add_reminder("Darsga chiq", datetime.combine(today, datetime.min.time()).replace(hour=9))
    text = run_tool(all_tools, "daily_summary", {})
    assert "Bugungi ish" in text and "Darsga chiq" in text and "Yangi yil" in text


def test_prompt_has_practice_and_privacy_rules():
    import main

    prompt = main.build_system_prompt()
    assert "Mashq so'ralsa" in prompt
    assert "saqlaymi?" in prompt


def test_task_text_and_due_can_be_updated(storage, all_tools):
    run_tool(all_tools, "add_task", {"text": "Eski matn", "due_date": "2030-01-01"})
    run_tool(all_tools, "update_task", {"task_id": 1, "text": "Yangi matn"})
    task = storage.get_task(1)
    assert (task["text"], task["due"]) == ("Yangi matn", "2030-01-01")  # muddat saqlanadi
    run_tool(all_tools, "update_task", {"task_id": 1, "text": "Yangi matn", "due_date": "2031-05-05"})
    assert storage.get_task(1)["due"] == "2031-05-05"
