"""Terminaldagi suhbat, system prompt va evals testlari."""

from datetime import datetime

import pytest

import main
from evals.run_evals import CASES, is_correct, run_all
from fake_llm import FakeLLM, say
from llm import LLMError
from tools import current_context


def test_system_prompt_has_profile():
    prompt = main.build_system_prompt("Maqsadim: Python")
    assert "shaxsiy yordamchisisan" in prompt
    assert "Maqsadim: Python" in prompt


def test_env_dates_are_copied_only_once(storage):
    dates = main.parse_important_dates("2030-06-15 Ikkinchi voqea; 2030-05-20 Birinchi")
    storage.import_dates([])  # .env bo'sh: hali hech narsa ko'chmadi
    storage.import_dates(dates)
    assert "- 2030-06-15: Ikkinchi voqea" in current_context(storage)
    first = storage.list_dates()[0]
    assert first["name"] == "Birinchi"
    storage.delete_date(first["id"])
    storage.import_dates(dates)  # o'chirilgan sana qaytib kelmaydi
    assert [d["name"] for d in storage.list_dates()] == ["Ikkinchi voqea"]


def test_bad_important_date():
    with pytest.raises(ValueError, match="IMPORTANT_DATES"):
        main.parse_important_dates("20-may Voqea")


def test_terminal_shows_due_reminder_once(storage, capsys):
    storage.add_reminder("Darsga chiqish", datetime(2020, 1, 1, 9, 0))
    main.show_due_reminders(storage)
    assert "Darsga chiqish" in capsys.readouterr().out
    main.show_due_reminders(storage)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("answer", "allowed"), [("ha", True), ("HA ", True), ("yo'q", False), ("", False)]
)
def test_only_ha_gives_permission(monkeypatch, answer, allowed):
    monkeypatch.setattr("builtins.input", lambda prompt: answer)
    assert main.ask_permission("O'chirilsinmi?") is allowed


def test_eval_scoring(capsys):
    assert len(CASES) == 16
    assert is_correct("add_task", ["get_current_time", "add_task"])
    assert not is_correct("add_task", [])
    assert is_correct(None, [])
    assert not is_correct(None, ["calculate"])

    # Soxta LLM tool chaqirmaydi. To'g'ri: tool'siz savol va soat (vaqt tayyor turadi).
    assert run_all(FakeLLM([say("Javob")] * 16)) == 2
    assert "16 tadan 2 tasi to'g'ri" in capsys.readouterr().out


def test_eval_stops_when_llm_is_down(capsys):
    class DeadLLM:
        def chat(self, system, messages, tools):
            raise LLMError("Kalit noto'g'ri")

    assert run_all(DeadLLM()) is None
    assert "Sinov to'xtadi: Kalit noto'g'ri" in capsys.readouterr().out


def test_prompt_forbids_pretending_to_search_the_web():
    prompt = main.build_system_prompt()
    assert "internetdan qidira olmaysan" in prompt
    assert "Odam haqida" in prompt


def test_agent_has_one_name_everywhere():
    root = main.ROOT
    assert main.build_system_prompt().startswith("Sening isming Zukkobek.")
    assert "<title>Zukkobek</title>" in (root / "web" / "index.html").read_text(encoding="utf-8")
    for name in ("web/index.html", "telegram_bot.py", "main.py", "prompts/system.md"):
        assert "Yordamchi" not in (root / name).read_text(encoding="utf-8"), name
