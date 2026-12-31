"""Tool'larning testlari."""

from datetime import date, datetime

import pytest

import tools
from storage import Storage
from tools import ToolError, build_tools, current_context, make_tool, run_tool

TOOLS = {tool.__name__: make_tool(tool) for tool in (tools.days_until, tools.calculate)}


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("2030-01-11", "10 kun qoldi"),
        ("2030-01-01", "bu bugun"),
        ("2029-12-30", "2 kun oldin"),
    ],
)
def test_days_until(monkeypatch, target, expected):
    monkeypatch.setattr(tools, "today", lambda: date(2030, 1, 1))
    assert expected in run_tool(TOOLS, "days_until", {"target_date": target})


@pytest.mark.parametrize(
    "arguments",
    [
        {"target_date": "02.02.2027"},
        {"target_date": "20270202"},
        {"target_date": "2027-02-30"},  # bunday kun yo'q
        {"target_date": 1234567},
        {"target_date": "2027-02-02", "ortiqcha": 1},
        {},
        None,
        "matn",
    ],
)
def test_days_until_rejects_bad_input(arguments):
    with pytest.raises(ToolError):
        run_tool(TOOLS, "days_until", arguments)


def test_schema_is_built_from_function():
    tool = TOOLS["days_until"]
    field = tool.schema["properties"]["target_date"]

    assert "ishlat" in tool.description  # qachon ishlatilishi yozilgan
    assert field["type"] == "string"
    assert "YYYY-MM-DD" in field["description"]
    assert tool.schema["required"] == ["target_date"]
    assert tool.schema["additionalProperties"] is False


def test_every_tool_is_documented(all_tools):
    assert set(all_tools) == {
        "get_current_time",
        "days_until",
        "add_task",
        "list_tasks",
        "complete_task",
        "delete_task",
        "delete_notes",
        "add_reminder",
        "list_reminders",
        "search_documents",
        "get_news",
        "open_video",
        "save_note",
        "search_notes",
        "learn_correction",
        "calculate",
        "daily_summary",
        "open_app",
        "open_site",
        "change_volume",
        "take_screenshot",
        "toggle_media",
        "update_task",
        "look_at_screen",
        "send_telegram",
        "time_until",
        "search_wikipedia",
        "read_page",
        "cancel_reminders",
    }
    for tool in all_tools.values():
        assert "ishlat" in tool.description, tool.name
        for name, field in tool.schema["properties"].items():
            assert field.get("description"), f"{tool.name}.{name}"
    # Xavfli amallar (o'chirish, kompyuter) avval ruxsat so'raydi.
    assert sorted(t.name for t in all_tools.values() if t.question) == [
        "cancel_reminders", "delete_notes", "delete_task", "learn_correction", "look_at_screen", "open_app",
        "open_site", "read_page", "send_telegram", "take_screenshot",
    ]


def test_current_time(monkeypatch, all_tools):
    moment = datetime(2030, 1, 1, 9, 5, tzinfo=tools.TIMEZONE)
    monkeypatch.setattr(tools, "now", lambda: moment)
    answer = run_tool(all_tools, "get_current_time", {})
    assert answer.startswith("2030-01-01, seshanba, soat 09:05")


# ----- Hisoblagich -----


@pytest.mark.parametrize(
    ("expression", "answer"),
    [
        ("(12 + 8) * 3.5", "70"),
        ("0.1 + 0.2", "0.3"),
        ("250 * 15 / 100", "37.5"),
        ("-7 // 2", "-4"),
        ("7 % 4", "3"),
        ("2 ** 10", "1024"),
        ("1847 * 293", "541171"),
    ],
)
def test_calculate(expression, answer):
    result = run_tool(TOOLS, "calculate", {"expression": expression})
    assert result == f"{expression} = {answer}"


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('dir')",
        "open('x')",
        "().__class__",
        "[1, 2][0]",
        "lambda: 1",
        "x + 1",
        "'a' * 5",
        "True + 1",
        "2j * 2",
        "1 if 1 else 2",
        "9 ** 9 ** 9",
        "10.0 ** 1000",
        "1e999",
        "(-8) ** 0.5",
        "1 / 0",
        "2 +",
        "2 ^ 3",
        "",
        "1 + " * 100 + "1",
    ],
)
def test_calculate_rejects_dangerous_or_bad_input(expression):
    with pytest.raises(ToolError):
        run_tool(TOOLS, "calculate", {"expression": expression})


# ----- Vazifa va eslatmalar -----


def test_task_life_cycle(all_tools):
    added = run_tool(
        all_tools, "add_task", {"text": "Takrorlash", "due_date": "2030-01-05"}
    )
    assert "ID 1: Takrorlash (muddat: 2030-01-05)" in added
    run_tool(all_tools, "add_task", {"text": "Kitob"})

    run_tool(all_tools, "complete_task", {"task_id": 1})

    assert run_tool(all_tools, "list_tasks", {}) == "ID 2: Kitob"
    done = run_tool(all_tools, "list_tasks", {"status": "bajarilgan"})
    assert done == "ID 1: Takrorlash (muddat: 2030-01-05) (bajarilgan)"
    everything = run_tool(all_tools, "list_tasks", {"status": "hammasi"})
    assert len(everything.splitlines()) == 2


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("add_task", {"text": "   "}),
        ("add_task", {"text": "Ish", "due_date": "ertaga"}),
        ("list_tasks", {"status": "boshqa"}),
        ("complete_task", {"task_id": 99}),
        ("complete_task", {"task_id": -1}),
        ("delete_task", {"task_id": 99}),
        ("save_note", {"text": ""}),
    ],
)
def test_bad_task_input(all_tools, name, arguments):
    with pytest.raises(ToolError):
        run_tool(all_tools, name, arguments, confirm=lambda question: True)


def test_notes_search(storage, all_tools):
    assert "Hali bitta ham" in run_tool(all_tools, "search_notes", {"query": "kino"})
    run_tool(all_tools, "save_note", {"text": "O\u02bbqituvchi xonasi 12"})
    run_tool(all_tools, "save_note", {"text": "Chegirma 100% emas"})

    # Harf kattaligi va o' belgisining yozilishi farq qilmaydi.
    found = run_tool(all_tools, "search_notes", {"query": "o'qituvchi"})
    assert "xonasi 12" in found
    assert "Chegirma" not in found
    # Mos kelmasa, LLM oxirgi eslatmalarni ko'radi va "yo'q" deb shoshilmaydi.
    missing = run_tool(all_tools, "search_notes", {"query": "kino"})
    assert "topilmadi" in missing and "Chegirma" in missing
    assert len(run_tool(all_tools, "search_notes", {}).splitlines()) == 2
    assert "eslatmalar soni: 2" in current_context(storage)


def test_sql_injection_is_just_text(storage, all_tools):
    evil = "'); DROP TABLE tasks; --"
    run_tool(all_tools, "add_task", {"text": evil})
    assert storage.get_task(1)["text"] == evil


def test_data_survives_restart(tmp_path):
    path = tmp_path / "data" / "agent.db"
    first = Storage(path)
    run_tool(build_tools(first), "add_task", {"text": "Kitob o'qish"})
    run_tool(build_tools(first), "save_note", {"text": "Muhim fikr"})
    first.close()

    second = Storage(path)
    assert "Kitob o'qish" in run_tool(build_tools(second), "list_tasks", {})
    assert "Muhim fikr" in run_tool(build_tools(second), "search_notes", {})
    second.close()


def test_notes_are_deleted_only_after_confirmation(storage, all_tools):
    run_tool(all_tools, "save_note", {"text": "Kamol Sindarov qon bilan"})
    run_tool(all_tools, "save_note", {"text": "Kutubxona 18:00 da"})
    asked = []

    def deny(question):
        asked.append(question)
        return False

    try:
        run_tool(all_tools, "delete_notes", {"query": "Kamol"}, confirm=deny)
    except ToolError:
        pass
    assert asked and "2 ta" not in asked[0] and "Kamol" in asked[0]
    assert len(storage.search_notes("")) == 2  # rad etilsa, hech narsa o'chmaydi

    result = run_tool(all_tools, "delete_notes", {"query": "Kamol"}, confirm=lambda q: True)
    assert result == "1 ta eslatma o'chirildi."
    assert [n["text"] for n in storage.search_notes("")] == ["Kutubxona 18:00 da"]
